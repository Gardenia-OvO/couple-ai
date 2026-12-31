"""仅使用临时 SQLite 文件，覆盖旧字段、缺表和中途失败。"""

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, select

from app.models import (
    PersonalSchedule, ScheduleException, ScheduleDraft,
    ConversationQuarantine, LegacySpaceProfile, Memory, MemoryReplacement, MemoryProposal, MessagePlaces, Reminder, SpaceLifecycle, SpaceMember, User,
)
from app.services import space_service
from app.services.chat_service import save_reply
from scripts.migrate_message_places import migrate, snapshot_column
from scripts.sqlite_to_mysql import copy_database

CARDS = [{"name": "模拟餐厅", "price": 80}]


@pytest.fixture
def source(session, demo):
    conversation = space_service.create_conversation(
        session, user_id=demo["ming"], space_id=demo["space_a"]
    )
    save_reply(session, conversation=conversation, user_content="推荐餐厅",
               answer="候选", user_id=demo["ming"], places=CARDS)
    member = session.exec(select(SpaceMember).where(
        SpaceMember.user_id == demo["ming"], SpaceMember.space_id == demo["space_a"]
    )).one()
    session.add(Reminder(
        member_id=member.id, request_id="11111111-1111-4111-8111-111111111111",
        body="模拟出发", trigger_at="2030-01-01T18:00:00+08:00", status="scheduled",
    ))
    for scope in ("private", "shared"):
        session.add(Memory(space_id=demo["space_a"], created_by=demo["ming"],
                           content="模拟偏好", visibility=scope))
    session.add(MemoryProposal(
        space_id=demo["space_a"], conversation_id=conversation.id,
        proposed_by=demo["ming"], content="模拟偏好",
    ))
    session.commit()
    return session.get_bind()


@pytest.fixture
def target():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(username="original"))
        session.commit()
    return engine


def execute(engine, sql):
    with engine.begin() as conn:
        conn.execute(text(sql))


def test_rename_is_explicit_and_repeatable(source):
    execute(source, "ALTER TABLE message_places RENAME COLUMN payload TO places")
    migrate(source)
    assert snapshot_column(inspect(source)) == "places"
    migrate(source, apply=True)
    migrate(source, apply=True)
    with Session(source) as session:
        assert session.exec(select(MessagePlaces.payload)).one() == CARDS


@pytest.mark.parametrize("version", ["missing", "places", "payload"])
def test_copy_versions(source, target, version):
    if version == "missing":
        ScheduleException.__table__.drop(source)
        PersonalSchedule.__table__.drop(source)
        ScheduleDraft.__table__.drop(source)
        MessagePlaces.__table__.drop(source)
        MemoryReplacement.__table__.drop(source)
        LegacySpaceProfile.__table__.drop(source)
        MemoryProposal.__table__.drop(source)
        Reminder.__table__.drop(source)
        SpaceLifecycle.__table__.drop(source)
        ConversationQuarantine.__table__.drop(source)
    elif version == "places":
        execute(source, "ALTER TABLE message_places RENAME COLUMN payload TO places")
    with pytest.raises(SystemExit):
        copy_database(source, target)
    copy_database(source, target, truncate=True)
    assert snapshot_column(inspect(source)) == (None if version == "missing" else version)
    with Session(target) as session:
        assert sorted(session.exec(select(Memory.visibility))) == ["private", "shared"]
        cards = session.exec(select(MessagePlaces.payload)).all()
        proposals = session.exec(select(MemoryProposal.content)).all()
        reminders = session.exec(select(Reminder)).all()
        assert [(r.body, r.trigger_at, r.status) for r in reminders] == (
            [] if version == "missing" else [("模拟出发", "2030-01-01T18:00:00+08:00", "scheduled")]
        )
        assert cards == ([] if version == "missing" else [CARDS])
        assert proposals == ([] if version == "missing" else ["模拟偏好"])


@pytest.mark.parametrize("sql", [
    "ALTER TABLE message_places ADD COLUMN places JSON",
    "ALTER TABLE reminders DROP COLUMN trigger_at",
    "CREATE TABLE unknown_events (id INTEGER PRIMARY KEY)",
    "ALTER TABLE messages DROP COLUMN content",
])
def test_unknown_schema_stops_before_overwrite(source, target, sql):
    execute(source, sql)
    with pytest.raises(SystemExit):
        copy_database(source, target, truncate=True)
    with Session(target) as session:
        assert session.exec(select(User.username)).all() == ["original"]


def test_unrecognized_payload_stops_copy(source, target):
    execute(source, "UPDATE message_places SET payload = '{}'")
    with pytest.raises(SystemExit):
        copy_database(source, target, truncate=True)
    with Session(target) as session:
        assert session.exec(select(User.username)).all() == ["original"]


def test_copy_failure_rolls_back_existing_data(source, target):
    execute(target, """CREATE TRIGGER reject_insert BEFORE INSERT ON memory_proposals
                       BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
    with pytest.raises(IntegrityError):
        copy_database(source, target, truncate=True)
    with Session(target) as session:
        assert session.exec(select(User.username)).all() == ["original"]
        assert session.exec(select(MessagePlaces)).all() == []


def test_unknown_visibility_rolls_back_copy(source, target):
    execute(source, "UPDATE memories SET visibility='unknown'")
    with pytest.raises(SystemExit):
        copy_database(source, target, truncate=True)
    with Session(target) as session:
        assert session.exec(select(User.username)).all() == ["original"]
        assert not session.exec(select(Memory)).all()
