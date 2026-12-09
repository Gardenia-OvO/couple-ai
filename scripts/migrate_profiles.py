"""给 users / couple_spaces 加资料列（2026-11-22）。

个人资料和空间资料是后加的字段，`create_all` 只建新表、不会给旧表补列。
这个脚本只做 ADD COLUMN，可重复执行。

    .venv/bin/python scripts/migrate_profiles.py

加完的样子：
  users          + phone / avatar / birthday / hobbies / area
  couple_spaces  + anniversary / description
"""

import os
import sqlite3
import sys
from pathlib import Path


def database_path() -> Path:
    """和 app/db.py 用同一个环境变量、同一种相对路径口径。"""
    url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
    if not url.startswith("sqlite:///"):
        raise SystemExit(f"这个脚本只处理 SQLite，收到的是：{url}")
    return Path(url.removeprefix("sqlite:///"))


# 表名 → [(列名, 列定义)]
COLUMNS = {
    "users": [
        ("phone", "TEXT"),
        ("avatar", "TEXT NOT NULL DEFAULT ''"),
        ("birthday", "TEXT NOT NULL DEFAULT ''"),
        ("hobbies", "TEXT NOT NULL DEFAULT ''"),
        ("area", "TEXT NOT NULL DEFAULT ''"),
    ],
    "couple_spaces": [
        ("anniversary", "TEXT NOT NULL DEFAULT ''"),
        ("description", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def main() -> int:
    path = database_path()
    if not path.exists():
        print(f"库不存在：{path}（先启动一次应用，让它建表）")
        return 1

    conn = sqlite3.connect(path)
    try:
        for table, wanted in COLUMNS.items():
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not columns:
                print(f"{table} 表不存在：先启动一次应用，让它建表")
                return 1

            added = []
            for name, definition in wanted:
                if name in columns:
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                added.append(name)

            if not added:
                print(f"{path}：{table} 的资料列已齐全，跳过")
            else:
                print(f"{path}：{table} 已加 {', '.join(added)}")

        # 手机号唯一。SQLite 的唯一索引允许多个 NULL，所以「都没绑」不冲突。
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone ON users (phone)")

        # 老账号的昵称是空串。空昵称在个人资料里会被判成「必填没填」，
        # 但这些人从没机会填过——先用用户名补上，用户之后想改再改。
        updated = conn.execute(
            "UPDATE users SET display_name = username WHERE display_name = ''"
        ).rowcount
        if updated:
            print(f"已用用户名补全 {updated} 个老账号的昵称")

        conn.commit()
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
