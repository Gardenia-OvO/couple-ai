"""仅在临时 SQLite 上演练 1.3.1 的表结构和历史成员关系。"""

import sqlite3
from pathlib import Path

import pytest
from sqlmodel import select

from app import db
from app.models import (
    Conversation, ConversationQuarantine, CoupleSpace, LegacySpaceProfile, MemoryReplacement, Message, MessagePlaces, Reminder,
    SpaceLifecycle, SpaceMember, PersonalSchedule, ScheduleDraft, ScheduleException,
)
from scripts.check_upgrade import main


def run_check(*options):
    return main([db.get_engine().url.database, *options])


def test_upgrade_preserves_old_messages_and_creates_only_empty_snapshot_table(
    session, demo, capsys
):
    chat = Conversation(space_id=demo["space_a"], created_by=demo["ming"])
    session.add(chat)
    session.flush()
    msg = Message(conversation_id=chat.id, role="assistant", content="private-marker")
    session.add(msg)
    session.commit()
    msg_id = msg.id
    session.close()
    engine = db.get_engine()
    ScheduleException.__table__.drop(engine)
    PersonalSchedule.__table__.drop(engine)
    ScheduleDraft.__table__.drop(engine)
    MessagePlaces.__table__.drop(engine)
    Reminder.__table__.drop(engine)
    ConversationQuarantine.__table__.drop(engine)
    SpaceLifecycle.__table__.drop(engine)
    LegacySpaceProfile.__table__.drop(engine)
    MemoryReplacement.__table__.drop(engine)
    path = Path(engine.url.database)
    before = path.read_bytes()
    assert run_check() == 0
    assert run_check("--after") == 1
    assert path.read_bytes() == before
    db.init_db()
    db.init_db()
    assert run_check("--after") == 0
    assert session.get(Message, msg_id).content == "private-marker"
    assert session.exec(select(MessagePlaces)).all() == []
    out = capsys.readouterr().out
    for name in ("personal_schedules", "schedule_exceptions", "schedule_drafts"):
        assert f"缺表 {name}" in out and f"{name} 共 0 条" in out
    assert "缺表 message_places" in out
    assert "缺表 reminders" in out
    assert "缺表 space_lifecycle" in out
    assert "缺表 legacy_space_profiles" in out
    assert "缺表 memory_replacements" in out
    assert "缺表 conversation_quarantine" in out
    assert out.count("messages 共 1 条") == 2
    assert "message_places 共 0 条" in out
    assert "private-marker" not in out and "AAA111" not in out


@pytest.mark.parametrize("overcrowded", [False, True])
def test_reports_conflicts_without_removing_members(session, demo, capsys, overcrowded):
    if overcrowded:
        target = demo["space_b"]
    else:
        space = CoupleSpace(spacename="private-name", invite_code="private-code")
        session.add(space)
        session.flush()
        target = space.id
    session.add(SpaceMember(space_id=target, user_id=demo["ming"]))
    session.commit()
    assert run_check() == 2
    out = capsys.readouterr().out
    assert f"多空间账号 1 个，超过两人的空间 {int(overcrowded)} 个" in out
    assert "private-" not in out and "ming" not in out
    assert len(session.exec(select(SpaceMember)).all()) == 5


@pytest.mark.parametrize(("sql", "problem"), [
    ("DROP TABLE space_members", "缺表 space_members"),
    ("ALTER TABLE users DROP COLUMN gender", "缺列 users.gender"),
])
def test_incomplete_schema_is_blocked(session, sql, problem, capsys):
    with db.get_engine().begin() as conn:
        conn.exec_driver_sql(sql)
    assert run_check() == 1
    assert problem in capsys.readouterr().out


def test_orphaned_snapshot_is_blocked(session, capsys):
    with sqlite3.connect(db.get_engine().url.database) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("INSERT INTO message_places VALUES (123, 'private-payload')")
    conn.close()
    assert run_check("--after") == 1
    out = capsys.readouterr().out
    assert "外键检查失败" in out
    assert "private-payload" not in out


def test_missing_or_invalid_input_never_creates_or_falls_back(tmp_path, session, capsys):
    path = tmp_path / "私有 #1.db"
    assert main([str(path)]) == 1
    assert not path.exists()
    path.write_bytes(b"private-marker")
    assert main([str(path)]) == 1
    assert path.read_bytes() == b"private-marker"
    out = capsys.readouterr().out
    assert "private-marker" not in out and path.name not in out


def test_archived_space_with_active_members_is_blocked(client, session, demo, capsys):
    from app.models import utcnow
    from tests.test_space_membership import token_of

    session.add(SpaceLifecycle(space_id=demo["space_a"], archived_at=utcnow()))
    session.commit()
    assert run_check("--after") == 2
    assert "已封存但仍有活跃成员" in capsys.readouterr().out
    headers = token_of(demo, "ming")
    assert client.get("/api/spaces", headers=headers).json() == []
    assert client.get(f"/api/spaces/{demo['space_a']}", headers=headers).status_code == 403


def test_memory_revision_upgrade(tmp_path):
    from sqlalchemy import create_engine, inspect
    from scripts.migrate_memory_revision import migrate
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.sqlite'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT)")
        conn.exec_driver_sql("INSERT INTO memories VALUES (1,'a'), (2,'b')")
    migrate(engine)
    assert len(inspect(engine).get_columns("memories")) == 2
    migrate(engine, apply=True)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE memories SET revision=3 WHERE id=1")
        rows = conn.exec_driver_sql("SELECT * FROM memories ORDER BY id").all()
        assert [r.visibility for r in rows] == ["private", "private"]
        assert [(r.content, r.revision) for r in rows] == [("a", 3), ("b", 1)]
        assert len({r.instance_id for r in rows if len(r.instance_id) == 32}) == 2
    migrate(engine, apply=True)
    with engine.connect() as conn:
        assert rows == conn.exec_driver_sql("SELECT * FROM memories ORDER BY id").all()
