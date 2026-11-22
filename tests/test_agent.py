"""工具循环的行为约束（不联网、不碰真模型）。

这个文件用一个「照剧本回答」的假模型，守的是循环的几条性质：

1. 模型不带工具时，**不能多问一次**（多一次 = 多一次延迟和钱）；
2. 模型带工具时，结果必须以 ToolMessage 回到它手上，且 `tool_call_id` 对得上
   ——一次要两个工具时，对错了就会「把日期算错的那条当成天数」；
3. 工具不存在、工具自己炸了，都变成给模型看的文本，而不是异常；
4. 额度用完时必须摘掉工具收口，否则模型可以无限要工具。

真模型会不会用工具，这个文件回答不了，那是 `scripts/demo_tools.py` 的事。
"""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

import app.ai.agent as agent
from app.ai.tools import TOOLS_BY_NAME, today


class _BoundModel:
    """`bind_tools` 之后拿到的东西：只负责「这次调用是带工具的」。"""

    def __init__(self, llm):
        self.llm = llm

    def invoke(self, messages):
        return self.llm.next_reply(messages, with_tools=True)


class FakeModel:
    """照剧本回答的假模型。剧本用完了还来要，就直接失败。

    那条「剧本用完」的断言是故意的：循环最容易犯的错是**多调一次**，
    而多调一次在没有这道闸门时只会表现为「结果正确、但慢了一倍」。
    """

    def __init__(self, *replies):
        self._replies = list(replies)
        self.seen: list[tuple[bool, list]] = []
        self.bound_tool_names: list[str] | None = None

    def bind_tools(self, tools):
        self.bound_tool_names = [each.name for each in tools]
        return _BoundModel(self)

    def invoke(self, messages):
        return self.next_reply(messages, with_tools=False)

    def next_reply(self, messages, *, with_tools):
        self.seen.append((with_tools, list(messages)))
        assert self._replies, "假模型的剧本用完了：真实代码多调了一次"
        return self._replies.pop(0)


def tool_call(name, args=None, call_id="call_1"):
    return {"name": name, "args": args or {}, "id": call_id}


def asks_for(*calls):
    return AIMessage(content="", tool_calls=list(calls))


def messages():
    return [SystemMessage(content="人设"), HumanMessage(content="今天几号？")]


# ── 不带工具的直路 ───────────────────────────────────────────────────


def test_no_tool_call_makes_exactly_one_model_call():
    model = FakeModel(AIMessage(content="今天不用查。"))

    answer, transcript = agent.run_tools(messages(), model=model)

    assert answer == "今天不用查。"
    assert len(model.seen) == 1
    assert len(transcript) == len(messages()) + 1


def test_all_tools_are_offered_to_the_model():
    model = FakeModel(AIMessage(content="好"))

    agent.run_tools(messages(), model=model)

    assert model.bound_tool_names == list(TOOLS_BY_NAME)


def test_input_messages_are_not_mutated():
    """transcript 是复印一份再往里加：调用方传进来的 history 不该被改。

    这条容易漏：`transcript = messages` 也能跑通全部功能，但调用方
    下一轮会发现自己手里的 history 里多了 ToolMessage。
    """
    original = messages()
    snapshot = list(original)

    agent.run_tools(original, model=FakeModel(AIMessage(content="好")))

    assert original == snapshot


# ── 一次工具往返 ─────────────────────────────────────────────────────


def test_tool_result_is_fed_back_as_tool_message():
    model = FakeModel(
        asks_for(tool_call("today")),
        AIMessage(content="今天是 11 月 22 日。"),
    )

    answer, transcript = agent.run_tools(messages(), model=model)

    assert answer == "今天是 11 月 22 日。"
    assert len(model.seen) == 2

    with_tools, second_call = model.seen[1]
    assert with_tools is True
    tool_messages = [m for m in second_call if isinstance(m, ToolMessage)]
    assert len(tool_messages) == 1
    assert tool_messages[0].tool_call_id == "call_1"
    assert tool_messages[0].content == today.invoke({})


def test_two_calls_in_one_reply_keep_their_ids():
    """模型一次要两个工具：两条结果必须各回各家。

    `tool_call_id` 对错是这类代码最隐蔽的 bug——两个日期工具都返回字符串，
    对调了输出依然是「合法答案」，只有拿固定参数算过的测试能看出来。
    """
    model = FakeModel(
        asks_for(
            tool_call("days_between", {"start": "2026-10-15", "end": "2026-11-22"}, "c1"),
            tool_call("add_days", {"start": "2026-11-22", "days": 100}, "c2"),
        ),
        AIMessage(content="38 天。"),
    )

    _, transcript = agent.run_tools(messages(), model=model)

    results = {m.tool_call_id: m.content for m in transcript if isinstance(m, ToolMessage)}
    assert results == {"c1": "38", "c2": "2027-03-02（星期二）"}


# ── 失败路径：错误回到模型，不炸请求 ──────────────────────────────────


def test_unknown_tool_name_is_reported_not_raised():
    model = FakeModel(
        asks_for(tool_call("get_weather")),
        AIMessage(content="这个我查不了。"),
    )

    _, transcript = agent.run_tools(messages(), model=model)

    tool_message = next(m for m in transcript if isinstance(m, ToolMessage))
    assert "没有叫" in tool_message.content
    assert "days_between" in tool_message.content


def test_crashing_tool_becomes_text(monkeypatch):
    class Boom:
        def invoke(self, args):
            raise RuntimeError("数据库挂了")

    monkeypatch.setattr(agent, "TOOLS_BY_NAME", {"boom": Boom()})
    model = FakeModel(asks_for(tool_call("boom")), AIMessage(content="算不出来。"))

    _, transcript = agent.run_tools(messages(), model=model)

    tool_message = next(m for m in transcript if isinstance(m, ToolMessage))
    assert "执行失败" in tool_message.content
    assert "数据库挂了" in tool_message.content


# ── 额度上限 ─────────────────────────────────────────────────────────


def test_exhausted_rounds_fall_back_to_a_plain_answer():
    """三次都要工具的模型，第四次要不到：最后一次调用必须不带工具。

    不带工具的那次调用是唯一能保证「一定给出一句话」的手段；
    若还带着工具，它完全可以继续要。
    """
    model = FakeModel(
        asks_for(tool_call("today", call_id="c1")),
        AIMessage(content="今天就到这儿。"),
    )

    answer, _ = agent.run_tools(messages(), model=model, max_rounds=1)

    assert answer == "今天就到这儿。"
    assert [with_tools for with_tools, _ in model.seen] == [True, False]


def test_tool_call_with_missing_args_does_not_crash():
    """模型漏传参数时，langchain 的校验错误也得被兜成文本。"""
    model = FakeModel(
        asks_for(tool_call("days_between", {"start": "2026-10-15"})),
        AIMessage(content="我需要两个日期。"),
    )

    answer, transcript = agent.run_tools(messages(), model=model)

    assert answer == "我需要两个日期。"
    assert any(isinstance(m, ToolMessage) for m in transcript)
