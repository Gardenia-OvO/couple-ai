"""流式的服务层：边吐边攒，跑完落库。

这一层要守五件事：
  ① 分片按顺序、按内容出去（不能攒到最后一次性给）
  ④ 事件是 (kind, payload) 二元组：路由层靠 kind 决定发哪种帧
  ② 吐到一半时库里还是空的（"攒成功才落库"不是"边吐边写"）
  ③ 授权不延迟：越权在 prepare_turn 就炸，不会拖到流里
  ⑤ 客户端断开（close）之后，后台仍然把这一轮跑完并落库
"""

import time
from threading import Event

import pytest
from sqlmodel import select

from app.models import Message
from app.services.chat_service import prepare_turn, stream_reply
from app.services.errors import NotSpaceMember

from tests.helpers import make_stream


def turn(session, demo, content: str = "她最喜欢什么动物？") -> tuple:
    return prepare_turn(session, user_id=demo["ming"], space_id=demo["space_a"], content=content)


def wait_for_messages(session, count: int, timeout: float = 5.0) -> list[Message]:
    """等后台线程把消息写进来。

    「断线也存」的写入发生在另一个线程里，断言之前必须等它——但**不能**
    用固定 sleep：慢机器上会假红，快机器上会白等。这里每 20ms 查一次，
    到了条数就返回，超时就把最后看到的结果交出去（让断言自己报错）。
    """
    deadline = time.time() + timeout
    rows: list[Message] = []
    while time.time() < deadline:
        session.expire_all()
        rows = list(session.exec(select(Message).order_by(Message.id)).all())
        if len(rows) >= count:
            return rows
        time.sleep(0.02)
    return rows


def test_pieces_come_out_one_by_one(session, demo):
    """模型吐三片，调用方就该收到三次 yield —— 顺序和内容都不能变。"""
    conversation, history = turn(session, demo)
    factory = make_stream(["根据", "你之前说的", "，应该是猫"])

    pieces = list(
        stream_reply(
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
    # 消费者收到第一片时，后台有可能已经生成完。显式暂停模型再检查数据库。
    resume = Event()

    class PausedModel:
        def bind_tools(self, tools):
            return self

        def stream(self, messages):
            from langchain_core.messages import AIMessageChunk

            yield AIMessageChunk(content="猫")
            assert resume.wait(timeout=10), "等待中途落库检查超时"
            yield AIMessageChunk(content="。")

    factory = PausedModel()

    gen = stream_reply(
        conversation=conversation,
        content="她最喜欢什么动物？",
        history=history,
        user_id=demo["ming"],
        model=factory,
    )
    try:
        assert next(gen) == ("delta", "猫")
        assert session.exec(select(Message)).all() == [], "还没吐完就落库了"
    finally:
        resume.set()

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
            conversation=conversation,
            content="她最喜欢什么动物？",
            history=history,
            user_id=demo["ming"],
            model=factory,
        ):
            received.append(piece)

    assert received == [("delta", "根据你之前说的，")], "半句应该已经出去了（客户端要自己丢）"
    assert session.exec(select(Message)).all() == [], "失败的一轮不能留下任何消息"


def test_client_disconnect_still_saves_the_turn(session, demo):
    """客户端中途断开：后台照样跑完、照样落库（「断线也存」）。

    `gen.close()` 模拟客户端掉线——Starlette 在连接断开时对同步生成器做的
    就是这件事。close() 之后请求线程里的代码一行都不会再执行，所以这条
    能过，只可能是因为攒字和落库被搬进了后台线程。
    """
    conversation, history = turn(session, demo)
    factory = make_stream(["第一片", "第二片", "第三片"], delay=0.05)

    gen = stream_reply(
        conversation=conversation,
        content="她最喜欢什么动物？",
        history=history,
        user_id=demo["ming"],
        model=factory,
    )
    assert next(gen) == ("delta", "第一片")
    gen.close()          # ← 客户端断开

    rows = wait_for_messages(session, 2)
    assert [(row.role, row.content) for row in rows] == [
        ("user", "她最喜欢什么动物？"),
        ("assistant", "第一片第二片第三片"),
    ], "断开之后这一轮要么没跑完、要么没落库"


def test_disconnect_does_not_block_the_request_thread(session, demo):
    """close() 必须立刻返回：不能为了等后台跑完而把请求线程挂住。"""
    conversation, history = turn(session, demo)
    factory = make_stream(["甲", "乙", "丙"], delay=0.2)

    gen = stream_reply(
        conversation=conversation,
        content="她最喜欢什么动物？",
        history=history,
        user_id=demo["ming"],
        model=factory,
    )
    next(gen)

    started = time.time()
    gen.close()
    elapsed = time.time() - started

    assert elapsed < 0.1, f"close() 等了 {elapsed:.2f}s —— 请求线程被后台任务拖住了"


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
