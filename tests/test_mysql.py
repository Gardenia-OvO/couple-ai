"""MySQL 冒烟：只在给了 `MYSQL_TEST_URL` 时才跑。

    MYSQL_TEST_URL='mysql+pymysql://root@127.0.0.1:3307/couple_ai_test?charset=utf8mb4' \
      .venv/bin/python -m pytest tests/test_mysql.py -q

为什么要有这一份：SQLite 对下面四件事**全都不检查**，所以开发期怎么跑都是绿的，
换库那天才一起炸：

  ① 列长度：`content` 若是 `VARCHAR(255)`，超过 255 字的一条回答整条插入失败
     （MySQL 严格模式报 `Data too long`，不是截断）
  ② 外键：SQLite 默认关闭，MySQL 默认开启——脏数据在开发期写不进去才对
  ③ 关系封存：没有 `relationship()` 时 SQLAlchemy 会先删父表（见 `leave_space`）
  ④ 字符集：utf8mb4 才会中文、emoji 都能存

不连真库的测试（默认那 292 条）不可能覆盖这些，所以它们只在这里守。
"""

import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, select

from app.models import (
    Conversation,
    CoupleSpace,
    Memory,
    Message,
    MessagePlaces,
    SpaceLifecycle,
    SpaceMember,
    User,
)
from app.services import space_service
from app.services.auth_service import register_user
from app.services.chat_service import save_reply

MYSQL_URL = os.getenv("MYSQL_TEST_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not MYSQL_URL, reason="没有设置 MYSQL_TEST_URL，跳过 MySQL 冒烟"
)


@pytest.fixture()
def mysql_session():
    """一套全新的表 + 一个会话。整库 drop 是安全的：这是测试库。"""
    engine = create_engine(MYSQL_URL, pool_pre_ping=True)
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_long_message_content_survives(mysql_session):
    """2000 字的回答必须原样存回来 —— VARCHAR(255) 在这里会直接报错。"""
    user = register_user(mysql_session, username="longtext", password="couple2026")
    space = space_service.create_space(mysql_session, user_id=user.id, spacename="长文本")
    conversation = space_service.create_conversation(
        mysql_session, user_id=user.id, space_id=space.id
    )

    answer = "记下了。" * 500  # 2000 字
    save_reply(
        mysql_session,
        conversation=conversation,
        user_content="说点长的",
        answer=answer,
        user_id=user.id,
    )

    rows = mysql_session.exec(
        select(Message).where(Message.role == "assistant")
    ).all()
    assert len(rows) == 1
    assert rows[0].content == answer


def test_column_types_are_wide_enough(mysql_session):
    """直接把 DDL 里真实的类型读出来，而不是「相信模型改过了」。"""
    checker = inspect(mysql_session.get_bind())

    note_columns = {c["name"]: c["type"] for c in checker.get_columns("messages")}
    memory_columns = {c["name"]: c["type"] for c in checker.get_columns("memories")}
    user_columns = {c["name"]: c["type"] for c in checker.get_columns("users")}

    assert str(note_columns["content"]).upper() == "TEXT"
    assert str(memory_columns["content"]).upper() == "TEXT"
    # 头像的 data URL 上限 256KB，TEXT 的 64KB 装不下
    assert str(user_columns["avatar"]).upper() == "MEDIUMTEXT"


def test_foreign_key_is_enforced(mysql_session):
    """向不存在的会话写消息必须失败 —— 这是 MySQL 默认会做、SQLite 默认不做的。"""
    mysql_session.add(
        Message(conversation_id=999999, role="user", content="孤儿消息")
    )
    with pytest.raises(IntegrityError):
        mysql_session.commit()
    mysql_session.rollback()


def test_leave_archives_history_and_rotates_space(mysql_session, session):
    """保留旧记录及原关联，测试索引由 session 夹具隔离。"""
    ming = register_user(mysql_session, username="ming2", password="couple2026")
    hong = register_user(mysql_session, username="hong2", password="couple2026")

    space = space_service.create_space(mysql_session, user_id=ming.id, spacename="两人空间")
    space_service.join_space(mysql_session, user_id=hong.id, invite_code=space.invite_code)
    conversation = space_service.create_conversation(
        mysql_session, user_id=ming.id, space_id=space.id
    )
    save_reply(
        mysql_session,
        conversation=conversation,
        user_content="今晚吃什么",
        answer="想吃什么？",
        places=[{"name": "样例店", "address": "测试区域"}],
        user_id=ming.id,
    )
    assert mysql_session.exec(select(MessagePlaces)).one().payload[0]["name"] == "样例店"
    mysql_session.add(Memory(space_id=space.id, content="不吃香菜", created_by=ming.id))
    mysql_session.commit()

    assert space_service.leave_space(mysql_session, user_id=ming.id, space_id=space.id) is False
    assert mysql_session.get(SpaceLifecycle, space.id).archived_at
    fresh, = space_service.list_my_spaces(mysql_session, user_id=hong.id)
    assert fresh.id != space.id
    assert space_service.leave_space(mysql_session, user_id=hong.id, space_id=fresh.id) is True
    assert mysql_session.exec(select(Conversation)).one().created_by == ming.id
    assert len(mysql_session.exec(select(Message)).all()) == 2
    assert mysql_session.exec(select(MessagePlaces)).one().payload[0]["name"] == "样例店"
    assert mysql_session.exec(select(Memory)).one().space_id == space.id
    assert mysql_session.exec(select(SpaceMember)).all() == []


def test_owner_migration_and_rollback(mysql_session):
    from tests.test_owner_migration import verify_owner_migration_mysql

    verify_owner_migration_mysql(mysql_session)


def test_utf8mb4_roundtrip(mysql_session):
    """中文 + emoji 原样往返。字符集若退化成 utf8mb3，emoji 会变问号或直接报错。"""
    user = register_user(mysql_session, username="utf8user", password="couple2026")
    space = space_service.create_space(mysql_session, user_id=user.id, spacename="我们 🐟")
    mysql_session.add(
        Memory(space_id=space.id, content="纪念日去看了烟花 🎆，她很喜欢", created_by=user.id)
    )
    mysql_session.commit()
    mysql_session.expire_all()

    memory = mysql_session.exec(select(Memory)).one()
    assert memory.content == "纪念日去看了烟花 🎆，她很喜欢"
    assert mysql_session.get(CoupleSpace, space.id).spacename == "我们 🐟"


def test_created_at_stays_utc(mysql_session):
    """MySQL 的 DATETIME 不带时区，写进去的是 UTC，读出来不能被当成北京时间。"""
    user = register_user(mysql_session, username="tzuser", password="couple2026")
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    mysql_session.add(user)
    mysql_session.commit()
    mysql_session.expire_all()

    stored = mysql_session.get(User, user.id).created_at
    naive = stored.replace(tzinfo=None) if stored.tzinfo else stored
    assert (naive - before).total_seconds() < 300


def test_parallel_join_only_one_space(mysql_session):
    from tests.test_space_membership import check_parallel_joins

    check_parallel_joins(mysql_session)


@pytest.mark.parametrize("with_places", [False, True])
def test_copy_history_from_old_and_new_sqlite(mysql_session, session, demo, with_places):
    from scripts.sqlite_to_mysql import main

    conversation = space_service.create_conversation(
        session, user_id=demo["ming"], space_id=demo["space_a"]
    )
    cards = [{"name": "模拟餐厅", "lat": 30, "lng": 120, "coordType": "gcj02"}]
    save_reply(session, conversation=conversation, user_content="推荐一家餐厅",
               answer="好的", user_id=demo["ming"], places=cards if with_places else [])
    for scope in ("shared", "private"):
        session.add(Memory(space_id=demo["space_a"], created_by=demo["ming"],
                           content="偏好", visibility=scope))
    session.commit()
    source = session.get_bind()
    if not with_places:
        MessagePlaces.__table__.drop(source)
    assert main(["--from", source.url.database, "--to", MYSQL_URL]) == 0
    assert sorted(mysql_session.exec(select(Memory.visibility))) == ["private", "shared"]
    assert len(mysql_session.exec(select(Message)).all()) == 2
    assert mysql_session.exec(select(MessagePlaces.payload)).all() == ([cards] if with_places else [])


def test_solo_meal_recall_resolves_partner_entries(mysql_session):
    from app.services.date_plan import plan_memories

    db = mysql_session
    a, b = User(username="diner"), User(username="partner")
    db.add_all([a, b])
    db.commit()
    space = space_service.create_space(db, user_id=a.id, spacename="模拟空间")
    space_service.join_space(db, user_id=b.id, invite_code=space.invite_code)
    rows = [
        Memory(visibility="shared", space_id=space.id, created_by=b.id, content="不吃虾", subject="partner", subject_user_id=b.id),
        Memory(visibility="shared", space_id=space.id, created_by=b.id, content="不吃羊肉", subject="self", subject_user_id=b.id),
        Memory(space_id=space.id, created_by=a.id, content="不吃辣", subject="both"),
    ]
    db.add_all(rows)
    db.commit()
    saved = plan_memories(db, space_id=space.id, viewer_id=a.id, rows=rows, scope="self", limit=20)
    assert {m.content for m in saved} == {"不吃虾", "不吃辣"}


def test_relationship_authorization_in_mysql(mysql_session):
    from app.services import memory_service

    db = mysql_session
    a, b = User(username="owner"), User(username="partner")
    db.add_all([a, b])
    db.commit()
    sid = space_service.create_space(db, user_id=a.id, spacename="模拟空间").id
    space_service.join_space(db, user_id=b.id, invite_code=db.get(CoupleSpace, sid).invite_code)
    chat = space_service.create_conversation(db, space_id=sid, user_id=a.id)
    save_reply(db, conversation=chat, user_id=a.id, user_content="模拟请求", answer="模拟回答")
    sink = []
    memory_service.submit_proposal(db, space_id=sid, user_id=a.id, conversation_id=chat.id,
                                   args={"subject": "both", "content": "共同偏好"}, sink=sink)
    memory, _ = memory_service.accept_proposal(db, user_id=a.id, proposal_id=sink[0]["id"])
    assert not memory_service.list_memories(db, space_id=sid, user_id=b.id)
    memory_service.update_memory(db, user_id=a.id, memory_id=memory.id, expected=memory.etag,
                                 changes={"visibility": "shared"})
    assert memory_service.list_memories(db, space_id=sid, user_id=b.id) == [memory]
    assert space_service.list_conversations(db, space_id=sid, user_id=a.id) == [chat]
    db.add(Message(conversation_id=chat.id, role="user", user_id=b.id, content="冲突"))
    db.commit()
    assert not memory_service.list_memories(db, space_id=sid, user_id=b.id)
    assert not space_service.list_conversations(db, space_id=sid, user_id=a.id)


def test_copy_archive_and_quarantine_to_mysql(mysql_session, session, demo):
    from cryptography.fernet import Fernet
    from app.models import ConversationQuarantine
    from scripts.migrate_conversation_owner import migrate
    from scripts.sqlite_to_mysql import copy_database

    sid = demo["space_a"]
    chat = space_service.create_conversation(session, user_id=demo["ming"], space_id=sid)
    session.add(Message(conversation_id=chat.id, role="user", user_id=demo["hong"], content="冲突"))
    session.commit()
    key = Fernet.generate_key()
    migrate(session.get_bind(), apply=True, key=key)
    space_service.leave_space(session, user_id=demo["ming"], space_id=sid)
    copy_database(session.get_bind(), mysql_session.get_bind())
    assert mysql_session.get(SpaceLifecycle, sid).archived_members == session.get(
        SpaceLifecycle, sid
    ).archived_members
    assert mysql_session.get(ConversationQuarantine, chat.id).ciphertext == session.get(
        ConversationQuarantine, chat.id
    ).ciphertext
    mysql_session.commit()
    assert "已隔离 1" in migrate(mysql_session.get_bind(), apply=True, key=key)[0]


def test_parallel_accept_in_mysql(mysql_session):
    from tests.test_profile_memory_scope import check_parallel_accept

    db = mysql_session
    a = User(username="memory-owner")
    db.add(a)
    db.commit()
    sid = space_service.create_space(db, user_id=a.id, spacename="新空间").id
    check_parallel_accept(db, sid, a.id)


def test_copy_legacy_profile_and_pending_replacement(mysql_session, session, demo):
    from app.services import memory_service
    from scripts.sqlite_to_mysql import copy_database
    from tests.test_profile_memory_scope import propose
    from datetime import timedelta
    from app.models import utcnow

    sid, uid = demo["space_a"], demo["ming"]
    # MySQL 的历史时间字段可能只有秒精度，明确分开成员加入与记录时间。
    for member in session.exec(select(SpaceMember).where(SpaceMember.space_id == sid)):
        member.joined_at = utcnow() - timedelta(days=1)
    session.commit()
    space_service.update_space(session, user_id=uid, space_id=sid, changes={"description": "新资料"})
    old = memory_service.add_memory(session, space_id=sid, user_id=uid, content="原文", subject="self", category="饮食")
    card = propose(session, sid, uid, "新内容", target=old.id)
    copy_database(session.get_bind(), mysql_session.get_bind())
    assert space_service.get_space(mysql_session, space_id=sid, user_id=uid).description == "新资料"
    result, action = memory_service.accept_proposal(mysql_session, user_id=uid, proposal_id=card["id"])
    assert action == "updated" and result.content == "新内容" and result.id == old.id


def test_mysql_memory_revision_upgrade(mysql_session):
    from scripts.migrate_memory_revision import migrate
    engine = mysql_session.get_bind()
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE memories DROP COLUMN instance_id, DROP COLUMN revision, DROP COLUMN visibility")
    migrate(engine, apply=True)
    migrate(engine, apply=True)
    user = register_user(mysql_session, username="revision", password="couple2026")
    space = space_service.create_space(mysql_session, user_id=user.id, spacename="测试")
    from app.services import memory_service
    from app.services.errors import MemoryConflict
    row = memory_service.add_memory(mysql_session, user_id=user.id, space_id=space.id, content="测试")
    assert row.revision == 1
    with pytest.raises(MemoryConflict):
        memory_service.delete_memory(mysql_session, user_id=user.id, memory_id=row.id, expected=None)
    memory_service.delete_memory(mysql_session, user_id=user.id, memory_id=row.id, expected=row.etag)


def test_mysql_revoke_during_search(mysql_session, monkeypatch):
    from tests.test_private_memory import check_revoke_during_search

    db = mysql_session
    a, b = User(username="owner"), User(username="partner")
    db.add_all([a, b])
    db.commit()
    space = space_service.create_space(db, user_id=a.id, spacename="模拟空间")
    space_service.join_space(db, user_id=b.id, invite_code=space.invite_code)
    check_revoke_during_search(db.get_bind(), space.id, a.id, b.id, monkeypatch)


def test_copy_private_schedule_and_confirm(mysql_session, session, demo, client):
    from app.services import schedule_service as calendar
    from app.models import ScheduleDraft, PersonalSchedule
    from tests.test_schedules import check_copy, EVENT
    from tests.test_space_membership import token_of

    def post(path, data, who="ming"):
        response = client.post("/api/schedules/" + path, headers=token_of(demo, who), json=data)
        assert response.status_code == 200, response.text
        return response.json()

    check_copy(post, session, demo, mysql_session.get_bind())
    ticket = mysql_session.exec(select(ScheduleDraft)).one()
    calendar.confirm(mysql_session, demo["ming"], ticket.id, calendar.Change(event=EVENT))
    assert len(mysql_session.exec(select(PersonalSchedule)).all()) == 2
