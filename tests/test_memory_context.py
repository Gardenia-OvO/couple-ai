"""记忆到底有没有进 prompt —— B 块的验收就这一件事。

不看模型答得漂不漂亮（那要真调 API、还不确定），
而是看**我们递进去的消息里有没有那条记忆**。这是确定性证据。

用的是 tests/helpers.make_stream 那个假模型：它把每次收到的 messages
记在 factory.calls 里，回答内容本身无关紧要。
"""

from app.models import Memory
from app.services.chat_service import MEMORY_SECTION_TITLE, MEMORY_USAGE_RULES, send_message
from app.services.memory_service import MEMORY_CONTEXT_LIMIT, MEMORY_TOP_K

from tests.helpers import make_stream


def remember(session, demo, *, space: str = "space_a", content: str = "我不吃香菜", category: str = "饮食"):
    memory = Memory(visibility="shared", space_id=demo[space], content=content, category=category, created_by=demo["hong"])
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
        model=factory,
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
    """没有记忆时，prompt 一个字都不该变 —— 不然「已经记下的事」会是个空标题。

    使用规则也一起不出现：它是「这一节怎么用」的说明，没有这一节就不该有它，
    否则 prompt 里会多出一条指向空列表的规则。
    """
    from app.ai.chat import system_prompt
    from app.ai.couple_prompt import PROFILE_SECTION_TITLE

    system = ask(session, demo)

    # 没有记忆时不出现记忆那一节。双方资料会在，因为已经知道是谁在说话。
    assert system.startswith(system_prompt)
    assert "默认不记录" in system
    assert MEMORY_SECTION_TITLE not in system
    assert MEMORY_USAGE_RULES not in system
    assert PROFILE_SECTION_TITLE in system


def test_memory_section_carries_usage_rules(session, demo):
    """有记忆时，必须附带「不要硬凑 / 没有记下就直说」的规则。

    企划书 9.2 的后两条验收靠这一段落地：检索出来的几条**不保证相关**，
    所以模型得被告知「宁可不答，也别拿猜测补成一条记忆」。
    """
    remember(session, demo, content="我不吃香菜")

    system = ask(session, demo, "今晚吃什么")

    assert MEMORY_USAGE_RULES in system
    assert "没有记下" in system  # 措辞可以改，这句意思不许丢


def test_other_spaces_memory_does_not_leak(session, demo):
    """space_b 的记忆不能出现在 space_a 的 prompt 里。"""
    remember(session, demo, space="space_b", content="小刚的秘密")
    remember(session, demo, space="space_a", content="我不吃香菜")

    system = ask(session, demo)

    assert "我不吃香菜" in system
    assert "小刚的秘密" not in system


def test_prompt_carries_at_most_limit(session, demo):
    """25 条记忆，进 prompt 的必须被上限兜住，且不少于 top-k。

    第一层时这里断言的是「正好 20」，因为那时是「全取最近的」。
    换成「相关 ∪ 最近」之后，实际带的是并集（≤ TOP_K + RECENT_N），
    所以断言变成区间 —— **改的是数字，不是守的性质**：
    上限依然必须在，检索依然必须真的取到东西。
    """
    for index in range(25):
        remember(session, demo, content=f"第 {index} 条")

    system = ask(session, demo)

    carried = [line for line in system.splitlines() if line.startswith("- [")]
    assert MEMORY_TOP_K <= len(carried) <= MEMORY_CONTEXT_LIMIT
