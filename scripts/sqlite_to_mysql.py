"""把现有的 SQLite 库整体搬到 MySQL。

    .venv/bin/python scripts/sqlite_to_mysql.py \
        --from couple_ai.db \
        --to 'mysql+pymysql://couple_ai:密码@127.0.0.1:3306/couple_ai?charset=utf8mb4'

## 它做什么

按「父表 → 子表」的顺序逐表复制，**保留主键 id**：`messages.conversation_id`
这类引用不用重映射，搬完就能直接用。AUTO_INCREMENT 不用手动设——显式插入
id 之后 MySQL 会自己把计数器抬到 max+1。

## 它不做什么

- 不建库：目标库要先建好且是 utf8mb4（语句见 `docs/部署说明.md`）
- 不增量、不合并：目标表必须全空，或者加 `--truncate` 清掉重来
- 不动 Chroma：向量索引是派生数据，搬完跑 `scripts/reindex_memories.py` 重建

## 为什么不用 Alembic 或现成工具

项目从第一天就是 `SQLModel.metadata.create_all`（只建不迁），没有版本链可依。
迁移这一件事只有「一次性搬走」一种形态，写 150 行看得懂的脚本比引入一套框架便宜。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import JSON, column, create_engine, func, inspect, select
from sqlalchemy.engine import URL, make_url
from sqlmodel import SQLModel

# 允许 `python scripts/sqlite_to_mysql.py` 直接跑：那种跑法 sys.path[0] 是
# scripts/，`import app` 会找不到。用 `python -m scripts.xxx` 则不需要这行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import (  # noqa: E402
    Conversation,
    ConversationQuarantine,
    CoupleSpace,
    LegacySpaceProfile,
    MemoryReplacement,
    Memory,
    MemoryProposal,
    Message,
    MessagePlaces,
    Reminder,
    PersonalSchedule, ScheduleException, ScheduleDraft, SharedActivity,
    RefreshToken,
    SpaceLifecycle,
    SpaceMember,
    User,
)

from scripts.migrate_message_places import snapshot_column  # noqa: E402

# 复制时先写父表，覆盖时先删子表。旧库可缺少整个快照表或提议表。
COPY_ORDER = [
    User, CoupleSpace, SpaceLifecycle, LegacySpaceProfile, SpaceMember, Conversation, ConversationQuarantine,
    Message, MessagePlaces,
    Memory, MemoryProposal, MemoryReplacement, Reminder, RefreshToken,
    PersonalSchedule, ScheduleException, ScheduleDraft, SharedActivity,
]
OPTIONAL = {
    MessagePlaces, MemoryProposal, Reminder, SpaceLifecycle, ConversationQuarantine,
    LegacySpaceProfile, MemoryReplacement, PersonalSchedule, ScheduleException, ScheduleDraft, SharedActivity,
}

BATCH = 500


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SQLite → MySQL 一次性搬迁")
    parser.add_argument(
        "--from",
        dest="source",
        default=os.getenv("SQLITE_PATH", "couple_ai.db"),
        help="源 SQLite 文件（默认 couple_ai.db）",
    )
    parser.add_argument(
        "--to",
        dest="target",
        default=os.getenv("DATABASE_URL", ""),
        help="目标 MySQL URL；不填则读 DATABASE_URL",
    )
    parser.add_argument(
        "--truncate",
        action="store_true",
        help="目标库已有数据时先清空（默认拒绝覆盖）",
    )
    return parser.parse_args(argv)


def fail(message: str) -> None:
    print(f"× {message}", file=sys.stderr)
    raise SystemExit(1)


def copy_plan(engine, *, source):
    """写入前核对两端结构，避免静默遗漏其他版本新增的表或字段。"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    unknown = tables - {model.__tablename__ for model in COPY_ORDER}
    if unknown:
        fail(f"发现当前版本未覆盖的表，请先核对迁移清单：{'、'.join(sorted(unknown))}")
    snapshot = snapshot_column(inspector)
    if not source and snapshot == "places":
        fail("请先用 scripts/migrate_message_places.py 核对目标库旧列")
    plan = {}
    for model in COPY_ORDER:
        table = model.__table__
        if table.name not in tables:
            if source and model not in OPTIONAL:
                fail(f"源库缺表：{table.name}")
            continue
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        query = select(table)
        if model is MessagePlaces and snapshot == "places":
            columns.remove("places")
            columns.add("payload")
            query = select(table.c.message_id, column("places", JSON).label("payload"))
        different = columns ^ set(table.columns.keys())
        if different:
            fail(f"表结构不匹配：{table.name}，请核对 {'、'.join(sorted(different))}")
        plan[table] = query
    return plan


def copy_database(source_engine, target_engine, *, truncate=False):
    plan = copy_plan(source_engine, source=True)
    copy_plan(target_engine, source=False)
    SQLModel.metadata.create_all(target_engine)
    tables = [model.__table__ for model in COPY_ORDER]
    if target_engine.dialect.name == "mysql":
        inspector = inspect(target_engine)
        for table in tables:
            options = inspector.get_table_options(table.name)
            if options.get("mysql_engine", "").lower() != "innodb":
                fail(f"无法确认目标表 {table.name} 支持事务，请先核对 InnoDB 配置")
    # MySQL TRUNCATE 会隐式提交。改用事务性 DELETE，复制或核对失败时一起回滚。
    with source_engine.connect() as source, target_engine.begin() as target:
        non_empty = [t.name for t in tables if target.scalar(select(1).select_from(t).limit(1))]
        if non_empty and not truncate:
            fail(f"目标库不是空的（{'、'.join(non_empty)}）。确认要覆盖就加 --truncate")
        if non_empty:
            for table in reversed(tables):
                target.execute(table.delete())

        total = 0
        for table in tables:
            expected = 0
            if table in plan:
                expected = source.scalar(select(func.count()).select_from(table))
                for batch in source.execute(plan[table]).mappings().partitions(BATCH):
                    if table is Memory.__table__ and any(
                        row["visibility"] not in ("private", "shared") for row in batch
                    ):
                        fail("存在未知记忆可见范围，请先核对授权")
                    if table is MessagePlaces.__table__:
                        for row in batch:
                            cards = row["payload"]
                            if not isinstance(cards, list) or not all(isinstance(c, dict) for c in cards):
                                fail("地点快照格式不兼容，需要由地点对象组成的 JSON 数组")
                    target.execute(table.insert(), [dict(row) for row in batch])
            actual = target.scalar(select(func.count()).select_from(table))
            if actual != expected:
                fail(f"{table.name} 行数不符，源 {expected}，目标 {actual}")
            print(f"  ✓ {table.name:<20} 源 {expected:>4}  目标 {actual:>4}")
            total += actual
    return total


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    source_path = Path(args.source)
    if not source_path.is_file():
        fail(f"源库不存在：{source_path}")

    target_url = (args.target or "").strip()
    if not target_url:
        fail("没有目标库：用 --to 指定，或先设置 DATABASE_URL")
    if make_url(target_url).get_backend_name() != "mysql":
        fail("这个脚本只往 MySQL 搬")

    source_engine = create_engine(URL.create("sqlite", database=str(source_path)))
    target_engine = create_engine(target_url)
    total = copy_database(source_engine, target_engine, truncate=args.truncate)
    print(f"· 搬完 {total} 行。下一步：重建向量索引")
    print("  .venv/bin/python scripts/reindex_memories.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
