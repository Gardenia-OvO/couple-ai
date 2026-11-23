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

from sqlalchemy import create_engine, func, insert, select, text
from sqlmodel import Session, SQLModel

# 允许 `python scripts/sqlite_to_mysql.py` 直接跑：那种跑法 sys.path[0] 是
# scripts/，`import app` 会找不到。用 `python -m scripts.xxx` 则不需要这行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import (  # noqa: E402
    Conversation,
    CoupleSpace,
    Memory,
    Message,
    RefreshToken,
    SpaceMember,
    User,
)

# 父表在前：复制顺序 = 插入顺序。子表的外键指向的父行必须已经在目标库里。
COPY_ORDER = [User, CoupleSpace, SpaceMember, Conversation, Message, Memory, RefreshToken]

# 清空时反过来：先删子表，再删父表（虽然下面关了外键检查，但顺序仍然讲道理）
TRUNCATE_ORDER = list(reversed(COPY_ORDER))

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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    source_path = Path(args.source)
    if not source_path.exists():
        fail(f"源库不存在：{source_path}")

    target_url = (args.target or "").strip()
    if not target_url:
        fail("没有目标库：用 --to 指定，或先设置 DATABASE_URL")
    if target_url.startswith("sqlite"):
        fail(f"目标是 SQLite（{target_url}）：这个脚本只往 MySQL 搬")

    # 目标：先建表（空库时是建全表；已有表则是空操作）
    target_engine = create_engine(target_url)
    SQLModel.metadata.create_all(target_engine)

    with Session(target_engine) as target:
        counts = {
            model.__tablename__: target.scalar(select(func.count()).select_from(model))
            for model in COPY_ORDER
        }
        non_empty = {table: n for table, n in counts.items() if n}
        if non_empty and not args.truncate:
            listed = "、".join(f"{t}={n}" for t, n in non_empty.items())
            fail(f"目标库不是空的（{listed}）。确认要覆盖就加 --truncate")

        if non_empty:
            target.exec(text("SET FOREIGN_KEY_CHECKS=0"))
            for model in TRUNCATE_ORDER:
                target.exec(text(f"TRUNCATE TABLE {model.__tablename__}"))
            target.exec(text("SET FOREIGN_KEY_CHECKS=1"))
            target.commit()
            print(f"· 已清空目标库：{'、'.join(non_empty)}")

    source_engine = create_engine(f"sqlite:///{source_path}")

    copied: dict[str, int] = {}
    with Session(source_engine) as source, Session(target_engine) as target:
        for model in COPY_ORDER:
            rows = source.execute(select(model)).scalars().all()
            if not rows:
                copied[model.__tablename__] = 0
                continue

            payloads = [row.model_dump() for row in rows]
            for start in range(0, len(payloads), BATCH):
                target.execute(insert(model), payloads[start : start + BATCH])
            target.commit()
            copied[model.__tablename__] = len(payloads)

    # 逐表对数：搬完之后各自 count 一次，而不是相信「循环跑完了」
    with Session(source_engine) as source, Session(target_engine) as target:
        mismatched = []
        for model in COPY_ORDER:
            table = model.__tablename__
            source_n = source.scalar(select(func.count()).select_from(model))
            target_n = target.scalar(select(func.count()).select_from(model))
            mark = "✓" if source_n == target_n else "×"
            print(f"  {mark} {table:<16} 源 {source_n:>4}  目标 {target_n:>4}")
            if source_n != target_n:
                mismatched.append(table)

    if mismatched:
        fail(f"行数对不上：{'、'.join(mismatched)}")

    print(f"· 搬完 {sum(copied.values())} 行。下一步：重建向量索引")
    print("  .venv/bin/python scripts/reindex_memories.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
