"""MySQL 冒烟：只在给了 `MYSQL_TEST_URL` 时才跑。

    MYSQL_TEST_URL='mysql+pymysql://root@127.0.0.1:3307/couple_ai_test?charset=utf8mb4' \
      .venv/bin/python -m pytest tests/test_mysql.py -q

为什么要有这一份：SQLite 对下面四件事**全都不检查**，所以开发期怎么跑都是绿的，
换库那天才一起炸：

  ① 列长度：`content` 若是 `VARCHAR(255)`，超过 255 字的一条回答整条插入失败
     （MySQL 严格模式报 `Data too long`，不是截断）
  ② 外键：SQLite 默认关闭，MySQL 默认开启——脏数据在开发期写不进去才对
  ③ 删除顺序：没有 `relationship()` 时 SQLAlchemy 会先删父表（见 `leave_space`）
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


def test_leave_space_deletes_children_in_order(mysql_session):
    """最后一个人退出：空间、会话、消息、记忆一起删，且顺序对。

    这条在 SQLite 上曾经假绿：外键没开，即使 SQLAlchemy 先删了父表也不会报错。
    """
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
        user_id=ming.id,
    )
    mysql_session.add(Memory(space_id=space.id, content="不吃香菜", created_by=ming.id))
    mysql_session.commit()

    # 还有别人：只删自己的成员关系，数据留着
    assert space_service.leave_space(mysql_session, user_id=ming.id, space_id=space.id) is False
    assert mysql_session.get(CoupleSpace, space.id) is not None

    # 最后一个人：连同数据一起删
    assert space_service.leave_space(mysql_session, user_id=hong.id, space_id=space.id) is True
    assert mysql_session.get(CoupleSpace, space.id) is None
    assert mysql_session.exec(select(Conversation)).all() == []
    assert mysql_session.exec(select(Message)).all() == []
    assert mysql_session.exec(select(Memory)).all() == []
    assert mysql_session.exec(select(SpaceMember)).all() == []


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
