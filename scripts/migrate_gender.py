"""给 users 加上可选的性别列。

空串表示没填。助手不会凭名字猜「她 / 他」；没填就用名字。
SQLite 和 MySQL 同一条命令，可重复执行：

    .venv/bin/python scripts/migrate_gender.py
"""

import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def column_ddl(dialect: str) -> str:
    if dialect == "mysql":
        return "VARCHAR(16) NOT NULL DEFAULT ''"
    return "TEXT NOT NULL DEFAULT ''"


def migrate(engine) -> list[str]:
    inspector = inspect(engine)
    if "users" not in set(inspector.get_table_names()):
        return ["users 表不存在，先启动一次应用让它建表"]
    present = {column["name"] for column in inspector.get_columns("users")}
    if "gender" in present:
        return ["users.gender 已在，跳过"]
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE users ADD COLUMN gender {column_ddl(engine.dialect.name)}"))
    return ["users.gender 已加，已有用户留空"]


def main() -> int:
    url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
    if not (url.startswith("sqlite") or url.startswith("mysql")):
        raise SystemExit(f"只处理 sqlite 和 mysql，收到的是：{url}")
    for note in migrate(create_engine(url)):
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
