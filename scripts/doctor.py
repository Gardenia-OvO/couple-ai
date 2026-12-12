"""数据库体检：启动前先看「模型的表结构」和「库里的表结构」差多少。

    .venv/bin/python scripts/doctor.py

退出码：
    0  没有需要手工补的列（缺表不算：下次启动 create_all 会建）
    1  有缺列（应用启动时也会因此拒绝启动）

为什么要有它：`create_all` 只建表、不改旧表。老库少一列时，应用能启动、
能登录，直到某条查询真的用到那一列才 500 —— 而那时看到的只是一个
「服务器错误」，看不出是迁移没跑。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

# 和 uvicorn 一样先读 .env：否则 .env 里写着 MySQL，体检却去看本地 SQLite，
# 报一个「一致」出来，正好把要查的问题盖住。
load_dotenv(ROOT / ".env")

from app import db
from app.schema_check import missing_columns, missing_tables


def main() -> int:
    engine = db.get_engine()
    url = engine.url.render_as_string(hide_password=True)
    tables = missing_tables(engine)
    columns = missing_columns(engine)

    print(f"数据库：{url}")

    if not tables and not columns:
        print("表结构与模型一致。")
        return 0

    if tables:
        print("这些表还不存在（下次启动 create_all 会自动建，不用管）：")
        for name in tables:
            print(f"  · {name}")
        print()

    if columns:
        print(f"缺 {len(columns)} 个列 —— create_all 不会补，必须跑迁移：")
        for name in columns:
            print(f"  · {name}")
        print()
        print("怎么补：")
        print("  · SQLite：跑 docs/开发路线图.md 里对应那一步的 scripts/migrate_*.py")
        print("  · MySQL ：自己 ALTER TABLE（路线图每一节都写了要补哪一列）")
        print("补完再跑一次本脚本，0 才算干净。")
        return 1

    # 只剩缺表：可以启动，不算失败
    print("没有需要手工补的列，可以启动。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
