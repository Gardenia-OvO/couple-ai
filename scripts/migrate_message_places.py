"""统一旧版地点快照列名。默认只检查，备份并停止写入后才可显式指定 --apply。"""

import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import database_url  # noqa: E402


def snapshot_column(inspector) -> str | None:
    if not inspector.has_table("message_places"):
        return None
    names = {c["name"] for c in inspector.get_columns("message_places")}
    candidates = names & {"places", "payload"}
    if len(candidates) != 1 or "message_id" not in names:
        raise SystemExit("message_places 结构不明确，请人工核对 message_id、places 和 payload")
    return candidates.pop()


def migrate(engine, *, apply=False):
    with engine.begin() as connection:
        if snapshot_column(inspect(connection)) != "places":
            print("无需变更地点快照列")
            return
        if not apply:
            print("发现 message_places.places，备份并停写后加 --apply 改名为 payload")
            return
        connection.execute(text("ALTER TABLE message_places RENAME COLUMN places TO payload"))
        print("已将 message_places.places 改名为 payload")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    url = make_url(database_url())
    args = parser.parse_args()
    if url.get_backend_name() == "sqlite" and not Path(url.database or "").is_file():
        parser.error("找不到 SQLite 文件，请检查 DATABASE_URL")
    migrate(create_engine(url), apply=args.apply)
