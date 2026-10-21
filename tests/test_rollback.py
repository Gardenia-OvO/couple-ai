"""异常回滚测试。

流式请求中途失败时，已经吐出来的半句话绝不能变成一条 AI 回复存进数据库。
"""

import pytest
from sqlmodel import select

from app.models import Message
from app.services.chat_service import send_message
from tests.helpers import make_stream


def test_midway_failure_saves_nothing(session, demo):
    """吐了两片才失败：数据库里一条都不能留。"""
    factory = make_stream(["根据你之前说的，", "应该是猫"], fail_after=1)

    with pytest.raises(RuntimeError):
        send_message(
            session,
            user_id=demo["ming"],
            space_id=demo["space_a"],
            content="她最喜欢什么动物？",
            stream_factory=factory,
        )

    rows = session.exec(select(Message)).all()
    assert rows == [], "失败的一轮不能留下任何消息"


def test_failed_turn_keeps_earlier_history(session, demo):
    """一次失败不该破坏之前已经成功的对话。"""
    # 第一轮：成功
    ok_factory = make_stream(["好的，我记住了。"])
    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我女朋友最喜欢的动物是猫。",
        stream_factory=ok_factory,
    )

    # 第二轮：中途失败
    bad_factory = make_stream(["嗯……", "这个"], fail_after=1)
    with pytest.raises(RuntimeError):
        send_message(
            session,
            user_id=demo["ming"],
            space_id=demo["space_a"],
            content="她最喜欢什么动物？",
            stream_factory=bad_factory,
        )

    # 库里只剩第一轮那一问一答
    rows = session.exec(select(Message)).all()
    assert [(r.role, r.content) for r in rows] == [
        ("user", "我女朋友最喜欢的动物是猫。"),
        ("assistant", "好的，我记住了。"),
    ]

def test_outsider_cannot_send(session, demo):
    """不在这个空间里的人，一条消息都发不出去。"""
    from app.services.errors import NotSpaceMember

    with pytest.raises(NotSpaceMember):
        send_message(
            session,
            user_id=demo["gang"],        # 小刚在 space_b，不在 space_a
            space_id=demo["space_a"],
            content="偷偷看一眼",
            stream_factory=make_stream(["不该出现的内容"]),
        )

    rows = session.exec(select(Message)).all()
    assert rows == [], "越权的请求连一条消息都不该写进去"