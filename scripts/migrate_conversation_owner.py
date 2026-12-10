"""给还没有主人的会话补上 created_by。

对话改成每个人和助手的私聊之后，created_by 为空的老会话不能让两个人都看见。
能判断的，归给这个会话里第一条用户消息的 user_id。判断不了的留空，
列表和读取都会把它当成不存在。

SQLite 和 MySQL 同一条命令，可重复执行（只改 created_by 仍为空的行）：

    .venv/bin/python scripts/migrate_conversation_owner.py
"""

import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def migrate(engine) -> list[str]:
    notes: list[str] = []
    with engine.begin() as conn:
        pending = conn.execute(
            text("SELECT id FROM conversations WHERE created_by IS NULL")
        ).fetchall()
        if not pending:
            notes.append("没有需要补归属的会话")
            return notes

        claimed = 0
        unknown = 0
        for (conversation_id,) in pending:
            owner = conn.execute(
                text(
                    """
                    SELECT user_id FROM messages
                    WHERE conversation_id = :cid
                      AND role = 'user'
                      AND user_id IS NOT NULL
                    ORDER BY id
                    LIMIT 1
                    """
                ),
                {"cid": conversation_id},
            ).scalar()
            if owner is None:
                unknown += 1
                continue
            conn.execute(
                text(
                    """
                    UPDATE conversations
                    SET created_by = :owner
                    WHERE id = :cid AND created_by IS NULL
                    """
                ),
                {"owner": owner, "cid": conversation_id},
            )
            claimed += 1

        notes.append(f"已补归属 {claimed} 个会话")
        notes.append(f"仍无法判断 {unknown} 个，双方都看不到")
    return notes


def main() -> int:
    url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
    if not (url.startswith("sqlite") or url.startswith("mysql")):
        raise SystemExit(f"只处理 sqlite 和 mysql，收到的是：{url}")
    for note in migrate(create_engine(url)):
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
