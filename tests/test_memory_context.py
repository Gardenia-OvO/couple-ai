"""记忆到底有没有进 prompt —— B 块的验收就这一件事。

不看模型答得漂不漂亮（那要真调 API、还不确定），
而是看**我们递进去的消息里有没有那条记忆**。这是确定性证据。

用的是 tests/helpers.make_stream 那个假模型：它把每次收到的 messages
记在 factory.calls 里，回答内容本身无关紧要。
"""

from app.models import Memory
from app.services.memory_service import MEMORY_CONTEXT_LIMIT
from app.services.chat_service import send_message

from tests.helpers import make_stream


def remember(session, demo, *, space: str = "space_a", content: str = "我不吃香菜", category: str = "饮食"):
    memory = Memory(space_id=demo[space], content=content, category=category, created_by=demo["hong"])
    session.add(memory)
    session.commit()
    return memory


def ask(session, demo, question: str = "今晚吃什么"):
    factory = make_stream(["好", "的。"])
    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content=question,
        stream_factory=factory,
    )
    # factory.calls[0] 是第一次调用收到的整串消息，第 0 条就是 SystemMessage
    return factory.calls[0][0].content


def test_memory_reaches_the_model(session, demo):
    """存一条记忆 → 问一句 → 递给模型的 system 里必须有它。"""
    remember(session, demo, content="我不吃香菜")

    system = ask(session, demo, "今晚吃什么")

    assert "我不吃香菜" in system
    assert "饮食" in system


def test_no_memory_keeps_prompt_untouched(session, demo):
    """没有记忆时，prompt 一个字都不该变 —— 不然「已经记下的事」会是个空标题。"""
    from app.ai.chat import system_prompt

    system = ask(session, demo)

    assert system == system_prompt


def test_other_spaces_memory_does_not_leak(session, demo):
    """space_b 的记忆不能出现在 space_a 的 prompt 里。"""
    remember(session, demo, space="space_b", content="小刚的秘密")
    remember(session, demo, space="space_a", content="我不吃香菜")

    system = ask(session, demo)

    assert "我不吃香菜" in system
    assert "小刚的秘密" not in system


def test_prompt_carries_at_most_limit(session, demo):
    """第一层没有检索，全靠上限兜住成本：25 条只带最近 20 条。"""
    for index in range(25):
        remember(session, demo, content=f"第 {index} 条")

    system = ask(session, demo)

    carried = [line for line in system.splitlines() if line.startswith("- [")]
    assert len(carried) == MEMORY_CONTEXT_LIMIT
