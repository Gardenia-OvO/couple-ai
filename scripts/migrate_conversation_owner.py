"""审计旧会话归属，默认只读。显式设置 DATABASE_URL 指向停写的隔离副本。

确认有可恢复的备份后才加 --apply。存在或需要新增隔离记录时，通过
INSYNC_QUARANTINE_KEY 提供单独保管的 Fernet 密钥。不要复用登录密钥。
"""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import engine_kwargs  # noqa: E402
from app.models import ConversationQuarantine  # noqa: E402
from scripts.migrate_message_places import snapshot_column  # noqa: E402

ARCHIVE = ConversationQuarantine.__table__


def _read(conn, cid, places, proposals):
    """按会话读取原始列，包括旧库列名。标题、附卡和提议也可能暴露正文。"""
    def rows(sql):
        return [dict(r) for r in conn.execute(text(sql), {"cid": cid}).mappings()]

    return {
        "conversation": rows("SELECT * FROM conversations WHERE id=:cid")[0],
        "messages": rows("SELECT * FROM messages WHERE conversation_id=:cid ORDER BY id"),
        "message_places": rows(
            "SELECT p.* FROM message_places p JOIN messages m ON p.message_id=m.id "
            "WHERE m.conversation_id=:cid ORDER BY p.message_id"
        ) if places else [],
        "memory_proposals": rows(
            "SELECT * FROM memory_proposals WHERE conversation_id=:cid ORDER BY id"
        ) if proposals else [],
    }


def _resolve(data, users):
    conversation = data["conversation"]
    owner = conversation["created_by"]
    messages = data["messages"]
    authors = {m["user_id"] for m in messages if m["role"] == "user"}
    known = authors - {None}
    if len(known) > 1 or (owner is not None and known and owner not in known):
        return None, "conflict"
    if any(m["role"] not in ("user", "assistant")
           or (m["role"] == "assistant" and m["user_id"] is not None) for m in messages):
        return None, "unknown"
    # 有归属、还没发言的新会话可以继续用。仅助手发言不能证明归属。
    if messages and (not known or None in authors):
        return None, "unknown"
    if owner is None and known:
        owner = next(iter(known))
    if not isinstance(owner, int) or owner <= 0 or (users is not None and owner not in users):
        return None, "unknown"
    if any(p["proposed_by"] != owner or p["space_id"] != conversation["space_id"]
           for p in data["memory_proposals"]):
        return None, "conflict"
    return owner, None


def _encode(data):
    # MySQL 返回 datetime，SQLite 返回文本。保留原时间和精度。
    return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()


def _seal(conn, cid, reason, data, cipher, places):
    if cipher is None:
        raise ValueError("需要 INSYNC_QUARANTINE_KEY 才能加密隔离")
    original = _encode({"version": 1, "reason": reason, **data})
    conn.execute(ARCHIVE.insert(), {
        "conversation_id": cid, "reason": reason, "ciphertext": cipher.encrypt(original).decode(),
    })
    # 原关联和主键留在业务表。写入和清除明文在同一事务，提交前再回读校验。
    args = {"cid": cid}
    conn.execute(text("UPDATE conversations SET created_by=NULL, title='' WHERE id=:cid"), args)
    conn.execute(text("UPDATE messages SET content='', user_id=NULL WHERE conversation_id=:cid"), args)
    if data["message_places"]:
        # 列名只能由 snapshot_column 检查后返回 payload 或 places。
        conn.execute(text(
            f"UPDATE message_places SET {places}='[]' WHERE message_id IN "
            "(SELECT id FROM messages WHERE conversation_id=:cid)"
        ), args)
    if data["memory_proposals"]:
        conn.execute(text(
            "UPDATE memory_proposals SET content='', status='quarantined' WHERE conversation_id=:cid"
        ), args)
    return hashlib.sha256(original).digest()


def _check_seal(conn, cid, reason, data, cipher, places, expected):
    if cipher is None:
        raise ValueError("需要 INSYNC_QUARANTINE_KEY 才能校验现有隔离记录")
    row = conn.execute(select(ARCHIVE.c.reason, ARCHIVE.c.ciphertext)
                       .where(ARCHIVE.c.conversation_id == cid)).one()
    try:
        original = cipher.decrypt(row.ciphertext)
    except InvalidToken:
        raise ValueError("隔离记录校验失败，请核对密钥和备份") from None
    record = json.loads(original)
    if (row.reason != reason or record["version"] != 1 or record["reason"] != reason
            or record["conversation"]["id"] != cid
            or (expected is not None and hashlib.sha256(original).digest() != expected)):
        raise ValueError("隔离记录归属或内容不一致")
    if record["conversation"]["space_id"] != data["conversation"]["space_id"]:
        raise ValueError("隔离会话的原空间关联发生变化")
    for table, pk in (("messages", "id"), ("message_places", "message_id"), ("memory_proposals", "id")):
        if [r[pk] for r in record[table]] != [r[pk] for r in data[table]]:
            raise ValueError("隔离会话的消息、地点或提议关联发生变化")
    if (data["conversation"]["created_by"] is not None or data["conversation"]["title"]
            or any(m["content"] or m["user_id"] is not None for m in data["messages"])
            or any(json.loads(p[places]) != [] for p in data["message_places"])
            or any(p["content"] or p["status"] != "quarantined" for p in data["memory_proposals"])):
        raise ValueError("隔离记录仍有可见内容")


def _checksum(data):
    return (len(data["messages"]), len(data["message_places"]), len(data["memory_proposals"]),
            hashlib.sha256(_encode(data)).digest())


def migrate(engine, *, apply=False, key=None) -> list[str]:
    """只给作者明确且一致的会话补归属。校验不通过时回滚整批数据。"""
    if engine.dialect.name not in ("sqlite", "mysql"):
        raise ValueError("只支持 SQLite 和 MySQL")
    cipher = Fernet(key) if key else None
    expected = defaultdict(list)
    new_seals = {}
    reasons = Counter()
    claimed = 0
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE" if apply else "BEGIN")
        inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        if not {"messages", "conversations"} <= tables:
            raise ValueError("缺少会话或消息表")
        if "user_id" not in {col["name"] for col in inspector.get_columns("messages")}:
            raise ValueError("请先核对 messages.user_id 列")
        places = snapshot_column(inspector)
        proposals = "memory_proposals" in tables
        if apply:
            # MySQL 建表会隐式提交，所有 DDL 必须在第一笔数据改动前完成。
            ARCHIVE.create(conn, checkfirst=True)
            tables.add(ARCHIVE.name)
            if engine.dialect.name == "mysql":
                changed = {"conversations", "messages", "message_places", "memory_proposals", ARCHIVE.name}
                for name in tables & changed:
                    if inspector.get_table_options(name).get("mysql_engine", "").lower() != "innodb":
                        raise ValueError("会话隔离要求相关表使用 InnoDB")
        lock = " FOR UPDATE" if apply and engine.dialect.name == "mysql" else ""
        ids = conn.scalars(text("SELECT id FROM conversations ORDER BY id" + lock)).all()
        users = set(conn.scalars(text("SELECT id FROM users"))) if "users" in tables else None
        sealed = dict(conn.execute(text(
            "SELECT conversation_id, reason FROM conversation_quarantine" + lock
        )).all()) if ARCHIVE.name in tables else {}
        if sealed.keys() - set(ids):
            raise ValueError("隔离记录缺少原会话")
        for cid in ids:
            if cid in sealed:
                continue
            data = _read(conn, cid, places, proposals)
            owner, reason = _resolve(data, users)
            if reason:
                reasons[reason] += 1
                if apply:
                    new_seals[cid] = _seal(conn, cid, reason, data, cipher, places)
                    sealed[cid] = reason
                continue
            if data["conversation"]["created_by"] is None:
                claimed += 1
                if apply:
                    conn.execute(text(
                        "UPDATE conversations SET created_by=:owner WHERE id=:cid AND created_by IS NULL"
                    ), {"owner": owner, "cid": cid})
                    data["conversation"]["created_by"] = owner
            expected[owner].append(_checksum(data))

        if apply:
            actual = defaultdict(list)
            if ids != conn.scalars(text("SELECT id FROM conversations ORDER BY id")).all():
                raise ValueError("会话清单发生变化")
            for cid in ids:
                data = _read(conn, cid, places, proposals)
                if cid in sealed:
                    _check_seal(conn, cid, sealed[cid], data, cipher, places, new_seals.get(cid))
                else:
                    actual[data["conversation"]["created_by"]].append(_checksum(data))
            if actual != expected:
                raise ValueError("按账号核对会话、消息、地点或提议失败")

    totals = Counter(sealed.values())
    return [
        f"{'已' if apply else '预计'}补归属 {claimed} 个，冲突 {reasons['conflict']} 个，"
        f"未知 {reasons['unknown']} 个，已隔离 {len(sealed)} 个"
        f"（其中冲突 {totals['conflict']} 个，未知 {totals['unknown']} 个）",
        f"已按 {len(expected)} 个账号核对记录数和内容校验值，隔离密文已回读校验"
        if apply else "只读预览，未修改数据或校验已有密文",
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="在备份、停写后执行迁移")
    args = parser.parse_args(argv)
    try:
        url = make_url(os.getenv("DATABASE_URL", "").strip())
        if url.get_backend_name() not in ("sqlite", "mysql"):
            parser.error("只支持 SQLite 和 MySQL")
        if url.get_backend_name() == "sqlite" and not Path(url.database or "").is_file():
            parser.error("找不到 SQLite 副本，请核对 DATABASE_URL")
        engine = create_engine(url, hide_parameters=True, **engine_kwargs(str(url)))
        notes = migrate(engine, apply=args.apply,
                        key=os.getenv("INSYNC_QUARANTINE_KEY") if args.apply else None)
    except SQLAlchemyError:
        parser.error("数据库检查或迁移失败，请核对 DATABASE_URL、表结构及备份")
    except ValueError as exc:
        parser.error(str(exc))
    for note in notes:
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
