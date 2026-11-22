"""流式的服务层：边吐边攒，成功才落库。

这一层要守四件事：
  ① 分片按顺序、按内容出去（不能攒到最后一次性给）
  ④ 事件是 (kind, payload) 二元组：路由层靠 kind 决定发哪种帧
  ② 吐到一半时库里还是空的（"攒成功才落库"不是"边吐边写"）
  ③ 授权不延迟：越权在 prepare_turn 就炸，不会拖到流里
"""

import pytest
from sqlmodel import select

from app.models import Message
from app.services.chat_service import prepare_turn, stream_reply
from app.services.errors import NotSpaceMember

from tests.helpers import make_stream


def turn(session, demo, content: str = "她最喜欢什么动物？") -> tuple:
    return prepare_turn(session, user_id=demo["ming"], space_id=demo["space_a"], content=content)


def test_pieces_come_out_one_by_one(session, demo):
    """模型吐三片，调用方就该收到三次 yield —— 顺序和内容都不能变。"""
    conversation, history = turn(session, demo)
    factory = make_stream(["根据", "你之前说的", "，应该是猫"])

    pieces = list(
        stream_reply(
            session,
            conversation=conversation,
            content="她最喜欢什么动物？",
            history=history,
            user_id=demo["ming"],
            model=factory,
        )
    )

    assert pieces == [("delta", "根据"), ("delta", "你之前说的"), ("delta", "，应该是猫")]


def test_nothing_is_saved_until_the_stream_ends(session, demo):
    """吐了第一片，库里必须还是空的 —— 否则就不是"成功才落库"。"""
    conversation, history = turn(session, demo)
    factory = make_stream(["猫", "。"])

    gen = stream_reply(
        session,
        conversation=conversation,
        content="她最喜欢什么动物？",
        history=history,
        user_id=demo["ming"],
        model=factory,
    )
    assert next(gen) == ("delta", "猫")
    assert session.exec(select(Message)).all() == [], "还没吐完就落库了"

    list(gen)  # 吐完
    rows = session.exec(select(Message)).all()
    assert [(r.role, r.content) for r in rows] == [
        ("user", "她最喜欢什么动物？"),
        ("assistant", "猫。"),
    ]


def test_midway_failure_writes_nothing(session, demo):
    """客户端已经收到半句，但数据库一条都不能留。"""
    conversation, history = turn(session, demo)
    factory = make_stream(["根据你之前说的，", "应该是猫"], fail_after=1)

    received = []
    with pytest.raises(RuntimeError):
        for piece in stream_reply(
            session,
            conversation=conversation,
            content="她最喜欢什么动物？",
            history=history,
            user_id=demo["ming"],
            model=factory,
        ):
            received.append(piece)

    assert received == [("delta", "根据你之前说的，")], "半句应该已经出去了（客户端要自己丢）"
    assert session.exec(select(Message)).all() == [], "失败的一轮不能留下任何消息"


def test_authorization_is_not_deferred(session, demo):
    """小刚不在 space_a：prepare_turn 当场抛，不会等第一次 next()。

    这条测试守的是「403 还发得出去」—— 检查要是被塞进生成器里，
    接口就只能回 200 然后断流了。
    """
    with pytest.raises(NotSpaceMember):
        prepare_turn(session, user_id=demo["gang"], space_id=demo["space_a"], content="偷偷看一眼")


def test_streaming_keeps_history_for_the_next_turn(session, demo):
    """流式写完的一轮，下一轮拼历史时要能读到。"""
    conversation, history = turn(session, demo, content="我女朋友最喜欢的动物是猫。")
    list(
        stream_reply(
            session,
            conversation=conversation,
            content="我女朋友最喜欢的动物是猫。",
            history=history,
            user_id=demo["ming"],
            model=make_stream(["好的，记住了。"]),
        )
    )

    _, next_history = turn(session, demo, content="她最喜欢什么动物？")
    assert [(type(m).__name__, m.content) for m in next_history[1:]] == [
        ("HumanMessage", "我女朋友最喜欢的动物是猫。"),
        ("AIMessage", "好的，记住了。"),
    ]
