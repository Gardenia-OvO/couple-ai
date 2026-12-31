"""停服备份后为旧记忆补充版本及私人可见范围。默认只读，显式 --apply 才变更。"""

import argparse
import os
from uuid import uuid4

from sqlalchemy import create_engine, inspect, text


def migrate(engine, *, apply=False):
    with engine.begin() as conn:
        inspector = inspect(conn)
        present = {c["name"] for c in inspector.get_columns("memories")}
        additions = {
            "instance_id": "VARCHAR(32) NOT NULL DEFAULT ''",
            "revision": "INTEGER NOT NULL DEFAULT 1",
            "visibility": "VARCHAR(10) NOT NULL DEFAULT 'private'",
        }
        missing = [name for name in additions if name not in present]
        print("待补列", missing)
        if not apply:
            return
        # MySQL DDL 会隐式提交。中断后重跑只补缺列和未分配的标识。
        if "instance_id" in missing:
            conn.exec_driver_sql(f"ALTER TABLE memories ADD COLUMN instance_id {additions['instance_id']}")
        ids = conn.exec_driver_sql("SELECT id FROM memories WHERE instance_id = ''").scalars().all()
        if ids:
            conn.execute(text("UPDATE memories SET instance_id=:uid WHERE id=:mid AND instance_id=''"),
                         [{"uid": uuid4().hex, "mid": mid} for mid in ids])
        unique = inspector.get_unique_constraints("memories") + inspector.get_indexes("memories")
        if not any(key["column_names"] == ["instance_id"] and key.get("unique", True) for key in unique):
            conn.exec_driver_sql("CREATE UNIQUE INDEX uq_memory_instance ON memories(instance_id)")
        # 最后加版本列。回填中途失败时，启动检查仍会因缺列而停止。
        if "revision" in missing:
            conn.exec_driver_sql(f"ALTER TABLE memories ADD COLUMN revision {additions['revision']}")
        if "visibility" in missing:
            conn.exec_driver_sql(f"ALTER TABLE memories ADD COLUMN visibility {additions['visibility']}")
        print("已分配标识", len(ids))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not os.getenv("DATABASE_URL"):
        parser.error("请显式设置 DATABASE_URL 指向待检查的库")
    migrate(create_engine(os.environ["DATABASE_URL"], hide_parameters=True), apply=args.apply)
