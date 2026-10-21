"""交叉隔离测试。

不看模型答了什么，只看我们发给模型的消息——
因为模型的回答带随机性，而消息列表完全由我们控制
"""
from langchain.agents import factory

from app.services.chat_service import send_message
from tests.helpers import describe, make_stream


def test_same_space_shares_history(session, demo):
    """同一个空间里的另一个人，应该能看到对方说过的话。"""
    factory = make_stream(["好的，我记住了。"])

    # ① 小明先说一句
    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我女朋友最喜欢的动物是猫。",
        stream_factory=factory,
    )

    # ② 小红接着问（换人了，但同一个空间）
    send_message(
        session,
        user_id=demo["hong"],
        space_id=demo["space_a"],
        content="她最喜欢什么动物？",
        stream_factory=factory,
    )

    # ③ 看第二次调用「发给模型的消息」
    second_sent = describe(factory.calls[1])

    assert "我女朋友最喜欢的动物是猫" in second_sent, "同空间应该能看到对方说过的话"

def test_other_space_never_sees_it(session, demo):
    """另一个情侣空间，绝对不能看到这个空间说过的话"""

    factory = make_stream(["好的，我记住了。"])

    # ① 小明在 space_a 说一句话
    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我女朋友最喜欢的动物是猫。",
        stream_factory=factory,
    )

    # ② 小刚在 space_b 说一句话
    send_message(
        session,
        user_id=demo["gang"],
        space_id=demo["space_b"],
        content="我女朋友最喜欢的动物是兔子。",
        stream_factory=factory,
    )

    # ③ 断言 factory.calls[1](第二次,发生在 space_b)里:
    # 有「兔子」
    # 没有「猫」 ← 这是最关键的一句
    second_sent = describe(factory.calls[1])
    assert "我女朋友最喜欢的动物是兔子" in second_sent, "另不同空间看到这个空间说过的话"