"""给 memories 加上主体列，并确保 memory_proposals 表存在。

个人资料那个迁移脚本只处理 SQLite。这一份 SQLite 和 MySQL 都走：
先看列在不在，再 ALTER。可重复执行。老行的正文原样留下，主体记成 unspecified，
不猜成「我们俩」或某一个人。

    .venv/bin/python scripts/migrate_memory_subject.py

MySQL 把 DATABASE_URL 指到那套库再跑同一条命令。也可以手工执行：

    ALTER TABLE memories ADD COLUMN subject VARCHAR(32) NOT NULL DEFAULT 'unspecified';
    ALTER TABLE memories ADD COLUMN subject_user_id INTEGER NULL;
"""

import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlmodel import SQLModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models import MemoryProposal  # noqa: E402


def column_ddl(dialect: str, column: str) -> str:
    if column == "subject":
        if dialect == "mysql":
            return "VARCHAR(32) NOT NULL DEFAULT 'unspecified'"
        return "TEXT NOT NULL DEFAULT 'unspecified'"
    if column == "subject_user_id":
        return "INTEGER NULL"
    raise ValueError(column)


def migrate(engine) -> list[str]:
    """补列、建提议表。返回做了什么，方便测试和命令行打印。"""
    notes: list[str] = []
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "memories" not in tables:
        notes.append("memories 表不存在，先启动一次应用让它建表")
        return notes

    present = {column["name"] for column in inspector.get_columns("memories")}
    dialect = engine.dialect.name
    with engine.begin() as conn:
        for name in ("subject", "subject_user_id"):
            if name in present:
                notes.append(f"memories.{name} 已在，跳过")
                continue
            conn.execute(text(f"ALTER TABLE memories ADD COLUMN {name} {column_ddl(dialect, name)}"))
            notes.append(f"memories.{name} 已加")

    SQLModel.metadata.create_all(engine, tables=[MemoryProposal.__table__])
    notes.append("memory_proposals 表已确保存在")
    return notes


def main() -> int:
    url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
    if url.startswith("sqlite"):
        # 相对路径跟 app/db.py 一样，相对当前工作目录。
        engine = create_engine(url)
    elif url.startswith("mysql"):
        engine = create_engine(url)
    else:
        raise SystemExit(f"只处理 sqlite 和 mysql，收到的是：{url}")

    for note in migrate(engine):
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
