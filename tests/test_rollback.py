"""异常回滚测试。

第一天只测了「请求一开始就失败」。第二天要补的是更要紧的一种：
**流式请求走到一半失败**——这时部分文本已经输出给用户了，
但它绝不能变成一条 AI 回复存进历史。

三种情况都要覆盖：一开始就失败、中途失败、正常成功。
"""

from __future__ import annotations

import pytest
from langchain_core.messages import SystemMessage
from sqlmodel import Session, select

from app.ai.chat import ChatRequestError, ask
from app.ai.prompts import SYSTEM_PROMPT
from app.models import Conversation, Message

from tests.helpers import headers, make_stream


def _rows(engine, model) -> list:
    with Session(engine) as session:
        return list(session.exec(select(model)).all())


def _setup(client) -> tuple[dict, dict]:
    ming = client.post("/api/users", json={"username": "ming", "display_name": "小明"}).json()
    hong = client.post("/api/users", json={"username": "hong", "display_name": "小红"}).json()
    space = client.post("/api/spaces", json={"name": "小明 & 小红"}, headers=headers(ming)).json()
    client.post(
        "/api/spaces/join", json={"invite_code": space["invite_code"]}, headers=headers(hong)
    )
    return space, ming


# ---------- 第一层：ask() 的内存历史 ----------


def test_ask_rolls_back_when_stream_fails_midway():
    """中途失败：历史回到调用前的长度，半截回答不会被当成回复。"""
    history = [SystemMessage(content=SYSTEM_PROMPT)]
    factory = make_stream(["今天", "天气", "不错"], fail_after=2)

    with pytest.raises(ChatRequestError) as excinfo:
        ask("在吗？", history, verbose=False, stream_factory=factory)

    error = excinfo.value
    assert error.failed_mid_stream is True
    assert error.partial_text == "今天天气", "已经吐出来的两个字应该被记下来，用于定位问题"
    assert len(history) == 1, "历史必须回到调用前的长度"


def test_ask_rolls_back_when_stream_fails_immediately():
    """一开始就失败：历史同样回到调用前的长度。"""
    history = [SystemMessage(content=SYSTEM_PROMPT)]
    factory = make_stream(["你好"], fail_after=0)

    with pytest.raises(ChatRequestError) as excinfo:
        ask("在吗？", history, verbose=False, stream_factory=factory)

    assert excinfo.value.failed_mid_stream is False
    assert excinfo.value.partial_text == ""
    assert len(history) == 1


def test_ask_appends_two_messages_on_success():
    """成功：历史正好 +2 条，顺序是「用户消息、AI 回复」。"""
    history = [SystemMessage(content=SYSTEM_PROMPT)]
    factory = make_stream(["记", "下了。"])

    answer = ask("第一次见面在图书馆。", history, verbose=False, stream_factory=factory)

    assert answer == "记下了。"
    assert len(history) == 3
    assert type(history[-2]).__name__ == "HumanMessage"
    assert type(history[-1]).__name__ == "AIMessage"
    assert history[-1].content == "记下了。"


# ---------- 第二层：接口 + 数据库 ----------


def test_failed_request_saves_nothing(client, engine, use_stream):
    """模型调用一开始就失败：数据库里一条消息都不该有。"""
    space, ming = _setup(client)
    use_stream(make_stream(["你好"], fail_after=0))

    response = client.post(
        f"/api/spaces/{space['id']}/chat",
        json={"content": "我女朋友最喜欢的动物是猫。"},
        headers=headers(ming),
    )

    assert response.status_code == 502, "上游模型失败应该报 502，而不是 500"
    body = response.json()
    assert body["saved"] is False
    assert body["failed_mid_stream"] is False

    assert _rows(engine, Message) == [], "失败时不能留下任何消息"
    assert _rows(engine, Conversation) == [], "本次刚建的空会话也要一并清掉"


def test_mid_stream_failure_saves_nothing(client, engine, use_stream):
    """流式请求中途失败：用户已经看到半句话，但这半句不能被存成回答。"""
    space, ming = _setup(client)
    use_stream(make_stream(["根据你之前说的，", "你女朋友最喜欢", "猫"], fail_after=2))

    response = client.post(
        f"/api/spaces/{space['id']}/chat",
        json={"content": "我女朋友最喜欢什么动物？"},
        headers=headers(ming),
    )

    assert response.status_code == 502
    body = response.json()
    assert body["failed_mid_stream"] is True

    assert _rows(engine, Message) == [], "半截回答绝不能进历史"
    assert _rows(engine, Conversation) == []


def test_failed_turn_keeps_earlier_history_intact(client, engine, use_stream):
    """一次失败不应该破坏之前已经成功的对话。"""
    space, ming = _setup(client)

    # 第一轮成功
    use_stream(make_stream(["好的，我记住了。"]))
    first = client.post(
        f"/api/spaces/{space['id']}/chat",
        json={"content": "我女朋友最喜欢的动物是猫。"},
        headers=headers(ming),
    )
    assert first.status_code == 200
    conversation_id = first.json()["conversation_id"]

    # 第二轮失败
    use_stream(make_stream(["嗯……", "这个"], fail_after=1))
    second = client.post(
        f"/api/spaces/{space['id']}/chat",
        json={"content": "我女朋友最喜欢什么动物？", "conversation_id": conversation_id},
        headers=headers(ming),
    )
    assert second.status_code == 502

    # 库里只剩第一轮那一问一答，第二轮的提问没有被留下
    messages = _rows(engine, Message)
    assert [m.content for m in messages] == ["我女朋友最喜欢的动物是猫。", "好的，我记住了。"]
    assert [m.role for m in messages] == ["user", "assistant"]

    # 会话本身还在——它不是本次新建的
    conversations = _rows(engine, Conversation)
    assert [c.id for c in conversations] == [conversation_id]


def test_successful_turn_is_persisted_with_timing(client, engine, use_stream):
    """成功的一轮：库里有两条消息，并且带上了耗时统计。"""
    space, ming = _setup(client)
    use_stream(make_stream(["记", "下", "了。"]))

    response = client.post(
        f"/api/spaces/{space['id']}/chat",
        json={"content": "我们约定每个月看一次电影。"},
        headers=headers(ming),
    )
    assert response.status_code == 200

    messages = _rows(engine, Message)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "我们约定每个月看一次电影。"),
        ("assistant", "记下了。"),
    ]
    assistant = messages[1]
    assert assistant.first_token_ms is not None
    assert assistant.total_ms is not None
    assert assistant.total_ms >= assistant.first_token_ms

    body = response.json()
    assert body["answer"] == "记下了。"
    assert body["first_token_ms"] == assistant.first_token_ms


# ---------- 第三层：SSE ----------


def test_sse_streams_tokens_then_done(client, engine, use_stream):
    """流式接口：先给会话号，再逐块给 token，最后给 done。"""
    space, ming = _setup(client)
    use_stream(make_stream(["今天", "天气", "不错。"]))

    response = client.post(
        f"/api/spaces/{space['id']}/chat/stream",
        json={"content": "说点什么"},
        headers=headers(ming),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    body = response.text
    assert body.index("event: meta") < body.index("event: token")
    assert body.count("event: token") == 3
    assert "event: done" in body
    assert "今天" in body and "不错。" in body
    assert _rows(engine, Message), "流正常结束后应该落库"


def test_sse_mid_stream_failure_emits_error_and_saves_nothing(client, engine, use_stream):
    """流式接口中途失败：用一帧 error 明确告诉前端「本次作废」。"""
    space, ming = _setup(client)
    use_stream(make_stream(["根据你说过的，", "应该是猫"], fail_after=1))

    response = client.post(
        f"/api/spaces/{space['id']}/chat/stream",
        json={"content": "我女朋友最喜欢什么动物？"},
        headers=headers(ming),
    )

    body = response.text
    assert "event: error" in body
    assert "event: done" not in body, "失败时不能发 done，否则前端会以为这是一条正常回答"
    assert '"partial_chars": 7' in body  # 「根据你说过的，」共 7 个字
    assert _rows(engine, Message) == []


def test_sse_rejects_outsider_before_streaming(client, engine, use_stream):
    """越权请求在吐第一个 token 之前就被拦下。"""
    space, _ = _setup(client)
    outsider = client.post("/api/users", json={"username": "gang"}).json()
    use_stream(make_stream(["不该出现的内容"]))

    response = client.post(
        f"/api/spaces/{space['id']}/chat/stream",
        json={"content": "偷偷看一眼"},
        headers=headers(outsider),
    )

    body = response.text
    assert "event: error" in body
    assert "NotSpaceMember" in body
    assert "不该出现的内容" not in body
    assert _rows(engine, Message) == []
