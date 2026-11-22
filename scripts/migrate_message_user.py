"""给 messages 表加 user_id（2026-11-22）。

只有一件事：把「谁说的」这一列补进已经存在的库。

为什么是脚本而不是框架：项目从头到尾都是 `SQLModel.metadata.create_all`
（只建不迁），没有 Alembic。一条 ADD COLUMN 为它引整套迁移框架不划算，
但**手敲一遍 sqlite3 命令**也不行——换台机器、换个人就漏了，症状是
「注册能过、发消息 500」，报错还只有一个 OperationalError。

可重复执行：列已经在了就什么都不做。
"""

import os
import sqlite3
import sys
from pathlib import Path


def database_path() -> Path:
    """从和 app/db.py 相同的环境变量里取库路径。

    `sqlite:///couple_ai.db` 这种写法里，三个斜杠之后是相对路径
    （相对当前工作目录），不是绝对路径——所以这里不能 strip 成 `/couple_ai.db`。
    """
    url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
    if not url.startswith("sqlite:///"):
        raise SystemExit(f"这个脚本只处理 SQLite，收到的是：{url}")
    return Path(url.removeprefix("sqlite:///"))


def main() -> int:
    path = database_path()
    if not path.exists():
        print(f"库不存在：{path}（先启动一次应用，让它建表）")
        return 1

    conn = sqlite3.connect(path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(messages)")}
        if not columns:
            print("messages 表不存在：先启动一次应用，让它建表")
            return 1

        if "user_id" in columns:
            print(f"{path}：messages.user_id 已存在，跳过")
            return 0

        # SQLite 的 ADD COLUMN 允许带 REFERENCES（默认值是 NULL，不违反约束）。
        # 旧行留空 = 「不知道是谁说的」，前端不猜——这比回填成 conversation.created_by
        # 诚实：那个字段只说明谁开了这个会话，不说明每句话是谁说的。
        conn.execute("ALTER TABLE messages ADD COLUMN user_id INTEGER REFERENCES users(id)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_messages_user_id ON messages (user_id)")
        conn.commit()
        print(f"{path}：已加 messages.user_id（{len(columns) + 1} 列）")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
