"""检索层的三条契约，对应 MEMORY_TOP_K / MEMORY_RECENT_N 两个参数。

这一层的输入已经换成真向量检索，但 `embed` 还是占位的字符 hash ——
所以这些用例**不测「检索准不准」**。它们测的是「取哪一批」，那是
与向量质量无关的结构问题，换真模型后这些断言必须依然成立。

想清楚这一点很重要：如果这些用例里写了「问香菜就该召回香菜那条」，
换真模型时它们可能因为分数变化而红，那时你会以为检索坏了，
其实只是把「依赖向量质量的判断」和「依赖结构的判断」混在一张纸上。
"""

from app.models import Memory
from app.services.chat_service import send_message
from app.services.memory_service import MEMORY_RECENT_N, MEMORY_TOP_K

from tests.helpers import make_stream


def remember(session, demo, content: str, category: str = "生活"):
    """往 space_a 记一条。插入越晚 = id 越大 = 越「新」。"""
    memory = Memory(visibility="shared",
        space_id=demo["space_a"], content=content, category=category, created_by=demo["hong"]
    )
    session.add(memory)
    session.commit()
    return memory


def ask(session, demo, question: str) -> str:
    """走完整的一轮，把真正递给模型的 system prompt 拿回来。"""
    factory = make_stream(["好", "的。"])
    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content=question,
        model=factory,
    )
    return factory.calls[0][0].content


def carried(system: str) -> list[str]:
    return [line for line in system.splitlines() if line.startswith("- [")]


def test_relevant_memory_beats_recency(session, demo):
    """相关的那条即使是最早记的，也必须挤进来。

    这是「只取最近 N 条」做不到的事：它排在第 9 位，早就被截没了。
    """
    remember(session, demo, "我不吃香菜，闻到味道就想吐")  # 最早的一条
    for index in range(8):
        remember(session, demo, f"无关的第 {index} 条记录")  # 全是更新的

    system = ask(session, demo, "晚饭想点香菜炒蛋，可以吗")

    assert "我不吃香菜" in system


def test_recent_memory_is_carried_even_when_it_has_no_overlap(session, demo):
    """最近记的那条即使和问题零交集，也要靠 MEMORY_RECENT_N 进来。

    「纪念日是 5 月 20 日」和「今晚吃什么」一个字都不重合，纯按相似度
    它排不进 top-k（前面有 6 条都跟「今晚」「吃什么」沾边）。这正是
    只做 top-k 会永久丢掉的那类记忆。
    """
    for content in [
        "今晚要加班到九点",
        "这周末想吃什么再定",
        "他今天吃了火锅",
        "晚上吃什么都可以",
        "今晚看电影",
        "吃什么由你决定",
    ]:
        remember(session, demo, content)

    remember(session, demo, "纪念日是 5 月 20 日")  # 最近，且零交集

    system = ask(session, demo, "今晚吃什么")

    assert "纪念日是 5 月 20 日" in system
    # 并集不会无限膨胀：相关 5 条 + 最近 5 条是上界。
    assert len(carried(system)) <= MEMORY_TOP_K + MEMORY_RECENT_N


def test_no_duplicate_when_a_memory_is_both_relevant_and_recent(session, demo):
    """既相关又最近的记忆只出现一次 —— 并集要去重。"""
    remember(session, demo, "我不吃香菜")

    system = ask(session, demo, "今晚想吃香菜")

    assert system.count("我不吃香菜") == 1


def test_empty_space_still_returns_no_memories(session, demo):
    """一条记忆都没有时，prompt 里不该出现「已经记下的事」这个标题。"""
    from app.ai.chat import system_prompt
    from app.services.chat_service import MEMORY_SECTION_TITLE

    system = ask(session, demo, "今晚吃什么")

    assert system.startswith(system_prompt)
    assert MEMORY_SECTION_TITLE not in system
