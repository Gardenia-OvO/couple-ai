"""一次性对话接口接上工具循环之后的 HTTP 契约（第八天）。

服务层的循环已经在 `test_agent.py` 里守过了，这里只验三件**只有走 HTTP 才看得见**的事：

① 模型要了工具，接口仍然只落两条消息（用户那句 + 最终那句）；
② 工具结果真的回到了模型手上（第二次调用里有 ToolMessage，内容与工具输出一致）；
③ 越权仍然是 403，而且**模型一次都没被调用**——拒绝点在循环外面。

第 ③ 条是这次改动最该守住的地方：把「调一次模型」换成「跑一个循环」时，
最容易发生的意外是授权被挪到循环里面，于是没资格的人也能让模型先跑一遍。
"""

from langchain_core.messages import AIMessage, ToolMessage
from sqlmodel import select

from app.ai.tools import TOOLS_BY_NAME
from app.models import Message
from app.security import create_token

from tests.helpers import TEST_SECRET, auth


class ScriptedModel:
    """照剧本回答的模型。比 `test_agent.py` 里那个简化：不需要分辨
    「这次调用带不带工具」——接口测试关心的是结果，不是调用方式。"""

    def __init__(self, *replies):
        self._replies = list(replies)
        self.calls: list[list] = []
        self.bound_tools: list[str] | None = None

    def bind_tools(self, tools):
        self.bound_tools = [each.name for each in tools]
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        assert self._replies, "模型被多调了一次：剧本里没有下一次回答"
        return self._replies.pop(0)


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def use_model(monkeypatch, model) -> None:
    """只换「造模型客户端」这一处：run_tools / chat_service / 路由全是真代码。"""
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)


def asks_for(name: str, args: dict | None = None, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args or {}, "id": call_id}])


def post_chat(client, demo, who: str, content: str):
    return client.post(
        f"/api/spaces/{demo['space_a']}/chat",
        json={"content": content},
        headers=token_of(demo, who),
    )


def saved_messages(session):
    return [(row.role, row.content) for row in session.exec(select(Message)).all()]


# ── 一轮工具往返 ─────────────────────────────────────────────────────


def test_tool_round_trip_saves_only_the_final_answer(client, demo, session, monkeypatch):
    model = ScriptedModel(
        asks_for("today"),
        AIMessage(content="今天是 2026 年 11 月 22 日，星期日。"),
    )
    use_model(monkeypatch, model)

    response = post_chat(client, demo, "ming", "今天几号？")

    assert response.status_code == 200
    assert response.json()["answer"] == "今天是 2026 年 11 月 22 日，星期日。"
    assert response.json()["proposals"] == []

    # ① 只落两条：tool 往返属于过程，不是对话内容
    assert saved_messages(session) == [
        ("user", "今天几号？"),
        ("assistant", "今天是 2026 年 11 月 22 日，星期日。"),
    ]


def test_tool_result_reaches_the_second_model_call(client, demo, monkeypatch):
    model = ScriptedModel(asks_for("days_between", {"start": "2026-10-15", "end": "2026-11-22"}), AIMessage(content="38 天。"))
    use_model(monkeypatch, model)

    post_chat(client, demo, "ming", "从 10-15 到今天多少天？")

    # ② 第二次调用里必须有一条 ToolMessage，内容就是工具自己的输出
    tool_messages = [m for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [m.content for m in tool_messages] == ["38"]
    assert tool_messages[0].tool_call_id == "call_1"


def test_all_tools_are_offered_over_http(client, demo, monkeypatch):
    model = ScriptedModel(AIMessage(content="好。"))
    use_model(monkeypatch, model)

    post_chat(client, demo, "ming", "在吗")

    assert model.bound_tools == list(TOOLS_BY_NAME)


def test_unknown_tool_still_returns_an_answer(client, demo, monkeypatch):
    """模型编了个没有的工具名：接口不能 500，要把「没有这个工具」告诉它再答。"""
    model = ScriptedModel(asks_for("get_weather"), AIMessage(content="我这边查不了天气。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo, "ming", "今天北京天气？")

    assert response.status_code == 200
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "没有叫" in tool_message.content


# ── 拒绝点在循环之外 ─────────────────────────────────────────────────


def test_outsider_gets_403_and_model_is_never_called(client, demo, session, monkeypatch):
    """小刚不在 space_a：状态码要 403，模型一次都不该被叫起来。

    没有这条，把授权写进循环里也能让其他测试全绿——只是越权的人
    会先烧掉一次模型调用，然后才被拒。
    """
    model = ScriptedModel()          # 一条剧本都不给：真被调用了会直接 AssertionError
    use_model(monkeypatch, model)

    response = post_chat(client, demo, "gang", "偷偷看一眼")

    assert response.status_code == 403
    assert model.calls == []
    assert saved_messages(session) == []
