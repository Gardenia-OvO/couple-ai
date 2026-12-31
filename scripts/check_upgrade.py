"""只读检查升级前后的 SQLite 备份，不加载项目配置。"""

import argparse
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.models import (
    ConversationQuarantine, LegacySpaceProfile, MemoryReplacement, MessagePlaces, Reminder, SpaceLifecycle,
    PersonalSchedule, ScheduleException, ScheduleDraft, SharedActivity,
)
from app.schema_check import missing_columns, missing_tables


def check(conn, *, after: bool) -> int:
    # 同一读事务内核对结构和数量，避免两次查询之间看到不同的提交。
    conn.exec_driver_sql("PRAGMA query_only=ON")
    conn.exec_driver_sql("BEGIN")
    if conn.exec_driver_sql("PRAGMA integrity_check").scalars().all() != ["ok"]:
        print("SQLite 完整性检查失败，请核实备份。")
        return 1

    tables = missing_tables(conn)
    columns = missing_columns(conn)
    additions = tuple(model.__tablename__ for model in (
        MessagePlaces, Reminder, SpaceLifecycle, ConversationQuarantine, LegacySpaceProfile, MemoryReplacement,
        PersonalSchedule, ScheduleException, ScheduleDraft, SharedActivity,
    ))
    pending = [name for name in additions if not after and name in tables]
    tables = [name for name in tables if name not in pending]
    if tables or columns:
        for name in tables:
            print(f"缺表 {name}")
        for name in columns:
            print(f"缺列 {name}")
        return 1

    if conn.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        print("外键检查失败，请核实关联数据。")
        return 1

    invalid_scope = conn.exec_driver_sql("""
        SELECT COUNT(*) FROM memories
        WHERE visibility IS NULL OR visibility NOT IN ('private', 'shared')
    """).scalar_one()
    if invalid_scope:
        print(f"存在 {invalid_scope} 条可见范围未知的记忆，请核对授权。")
        return 2

    for name in pending:
        print(f"升级前尚无 {name}，新版首次启动时将创建。")
    counts = ["users", "couple_spaces", "space_members", "conversations", "messages", "memories"]
    counts.extend(name for name in additions if name not in pending)
    for table in counts:
        total = conn.exec_driver_sql(f"SELECT COUNT(*) FROM {table}").scalar_one()
        print(f"{table} 共 {total} 条")

    # 单人空间也占名额。只返回分组数量，不输出账号、空间或聊天内容。
    multi = conn.exec_driver_sql("""
        SELECT COUNT(*) FROM (
            SELECT user_id FROM space_members
            GROUP BY user_id HAVING COUNT(DISTINCT space_id) > 1
        )
    """).scalar_one()
    over = conn.exec_driver_sql("""
        SELECT COUNT(*) FROM (
            SELECT space_id FROM space_members
            GROUP BY space_id HAVING COUNT(DISTINCT user_id) > 2
        )
    """).scalar_one()
    print(f"多空间账号 {multi} 个，超过两人的空间 {over} 个。")
    if multi or over:
        print("请人工复核历史成员关系，未改动数据。")
        return 2
    if SpaceLifecycle.__tablename__ not in pending:
        invalid = conn.exec_driver_sql("""
            SELECT COUNT(*) FROM space_lifecycle AS l
            WHERE l.archived_at IS NOT NULL AND EXISTS (
                SELECT 1 FROM space_members AS m WHERE m.space_id=l.space_id
            )
        """).scalar_one()
        if invalid:
            print(f"存在 {invalid} 个已封存但仍有活跃成员的空间，请停止升级并核对。")
            return 2
    print("结构与成员关系检查通过。请单独审计旧会话归属。")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="已有 SQLite 一致性备份文件")
    parser.add_argument("--after", action="store_true", help="升级后必须已创建全部新增表")
    args = parser.parse_args(argv)
    if not args.backup.is_file():
        print("找不到备份文件。")
        return 1
    uri = args.backup.resolve().as_uri() + "?mode=ro"
    engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True))
    try:
        with engine.connect() as conn:
            return check(conn, after=args.after)
    except SQLAlchemyError:
        print("数据库读取失败，请核实文件格式、访问权限和备份完整性。")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
