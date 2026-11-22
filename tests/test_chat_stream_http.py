"""流式接口的 HTTP 契约（第六天）。

和一次性接口相比，多出来的三件事要在这里验：
  ① 帧的格式：each event 以空行结束、正文是能 json.loads 的 "data: ..."
  ② 流的收尾：正常一次以 {"done": true} 结束，失败一次以 {"error": ...} 结束，不能两个都有
  ③ 拒绝仍然发生在流之前：非成员是 403 + JSON，不是 200 + 空流
"""

import json
from sqlmodel import select

from app.models import Message
from app.security import create_token

from tests.helpers import TEST_SECRET, ScriptedChat, auth, make_stream, text, tool_round


def headers_for(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def use_fake_model(monkeypatch, pieces, fail_after=None, delay=0.0):
    """把真实模型换掉。只换 `agent.get_model` 这一处，
    stream_tools / stream_reply / 心跳 / 路由四层的真代码都要跑到。"""
    factory = make_stream(pieces, fail_after=fail_after, delay=delay)
    monkeypatch.setattr("app.ai.agent.get_model", lambda: factory)
    return factory


def parse_frames(body: str) -> list[dict]:
    """按 SSE 的协议切帧：空行分隔，每帧一行 data:。"""
    events = []
    for block in body.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith(":"):
            # 心跳是 SSE 注释行（": ping"），规范要求客户端忽略，解析时也必须跳过
            continue
        assert block.startswith("data: "), f"帧格式不对：{block!r}"
        events.append(json.loads(block.removeprefix("data: ")))
    return events


def stream_chat(client, demo, who: str = "ming", content: str = "她最喜欢什么动物？"):
    with client.stream(
        "POST",
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": content},
        headers=headers_for(demo, who),
    ) as r:
        return r.status_code, r.headers.get("content-type", ""), "".join(r.iter_text())


# ── 快乐路径 ──────────────────────────────────────────────────


def test_frames_arrive_one_by_one(client, demo, monkeypatch):
    """三片就是三帧，拼起来等于完整回答，最后一帧是 done。"""
    use_fake_model(monkeypatch, ["根据", "你之前说的", "，应该是猫"])

    status, _, body = stream_chat(client, demo)
    events = parse_frames(body)

    assert status == 200
    assert [e["delta"] for e in events[:-1]] == ["根据", "你之前说的", "，应该是猫"]
    assert "".join(e["delta"] for e in events[:-1]) == "根据你之前说的，应该是猫"
    assert events[-1] == {"done": True}


def test_content_type_is_event_stream(client, demo, monkeypatch):
    use_fake_model(monkeypatch, ["好"])

    _, content_type, _ = stream_chat(client, demo)

    assert content_type.startswith("text/event-stream")


def test_successful_stream_saves_the_turn(client, demo, monkeypatch):
    """流完了，库里的这一轮必须和一次性接口写进去的长得一样。"""
    use_fake_model(monkeypatch, ["猫", "。"])

    stream_chat(client, demo)

    rows = session_rows(client, demo)
    assert [(r["role"], r["content"]) for r in rows] == [
        ("user", "她最喜欢什么动物？"),
        ("assistant", "猫。"),
    ]


def test_newline_in_answer_does_not_break_framing(client, demo, monkeypatch):
    """回答里有换行（模型经常给的列表），帧也不能被切断。"""
    use_fake_model(monkeypatch, ["第一行\n", "第二行"])

    _, _, body = stream_chat(client, demo)
    events = parse_frames(body)

    assert "".join(e["delta"] for e in events[:-1]) == "第一行\n第二行"
    assert events[-1] == {"done": True}


# ── 失败路径 ──────────────────────────────────────────────────


def test_midway_failure_ends_with_error_and_saves_nothing(client, demo, monkeypatch):
    """半句话已经发出去了，但要有一个 error 帧作废它，库里一条都不留。"""
    use_fake_model(monkeypatch, ["根据你之前说的，", "应该是猫"], fail_after=1)

    status, _, body = stream_chat(client, demo)
    events = parse_frames(body)

    assert status == 200          # 流已经开始，状态码无法再改
    assert "根据你之前说的，" in "".join(e.get("delta", "") for e in events)
    assert "error" in events[-1]
    assert {"done": True} not in events
    assert session_rows(client, demo) == [], "失败的一轮不能留下任何消息"


# ── 流开始之前就要拒绝 ────────────────────────────────────────


def test_non_member_gets_403_json_not_a_stream(client, demo, monkeypatch):
    """小刚不在 space_a：必须是 403 + JSON —— 说明检查跑在流之前。

    如果 prepare_turn 被塞进了生成器，这里会变成 200 + 一帧 error。
    """
    use_fake_model(monkeypatch, ["不该出现的内容"])

    r = client.post(
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": "偷偷看一眼"},
        headers=headers_for(demo, "gang"),
    )

    assert r.status_code == 403
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["error"] == "NotSpaceMember"


def test_missing_token_is_401(client, demo, monkeypatch):
    use_fake_model(monkeypatch, ["好"])

    r = client.post(
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": "你好"},
    )

    assert r.status_code == 401


def session_rows(client, demo) -> list[dict]:
    """用消息接口读回来，而不是直接查库 —— 验的是「接口看到的」和「写进去的」一致。"""
    headers = headers_for(demo, "ming")
    conversations = client.get(
        f"/api/spaces/{demo['space_a']}/conversations", headers=headers
    ).json()
    if not conversations:
        return []
    page = client.get(
        f"/api/conversations/{conversations[0]['id']}/messages", headers=headers
    )
    return page.json()["items"]


# ── 第六阶段：流式里的工具调用与心跳 ──────────────────────────


def use_scripted_model(monkeypatch, *rounds):
    """把真模型换成一个「按轮给剧本」的假模型（能分片吐 tool_calls）。"""
    model = ScriptedChat(*rounds)
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    return model


def test_tool_frame_arrives_before_the_answer(client, demo, monkeypatch):
    """模型要工具时，客户端先收到一帧 tool，再收到正文。

    这一帧的意义不是给用户看的日志，而是「还活着」：工具往返和随后的推理
    期间一个字节都没有，没有它，前端只能把连接当成卡死。
    """
    use_scripted_model(
        monkeypatch,
        tool_round("today"),
        text("今天是 2026-11-22。"),
    )

    _, _, body = stream_chat(client, demo, content="今天几号？")
    events = parse_frames(body)

    assert events[0] == {"tool": "today"}
    assert "".join(e.get("delta", "") for e in events) == "今天是 2026-11-22。"
    assert events[-1] == {"done": True}


def test_tool_round_trip_still_saves_only_two_messages(client, demo, monkeypatch):
    """工具往返不能污染历史：库里仍然只有一问一答。"""
    use_scripted_model(
        monkeypatch,
        tool_round("days_between", '{"start": "2026-10-15", "end": "2026-11-22"}'),
        text("38 天。"),
    )

    stream_chat(client, demo, content="从 10-15 到今天多少天？")

    assert [(r["role"], r["content"]) for r in session_rows(client, demo)] == [
        ("user", "从 10-15 到今天多少天？"),
        ("assistant", "38 天。"),
    ]


def test_idle_waiting_produces_ping_frames(client, demo, monkeypatch):
    """等模型的时候必须发 `: ping`，且它不能打断 data 帧的解析。"""
    monkeypatch.setattr("app.services.chat_service.HEARTBEAT_SECONDS", 0.02)
    use_fake_model(monkeypatch, ["好", "的。"], delay=0.15)

    _, _, body = stream_chat(client, demo)
    events = parse_frames(body)

    assert ": ping" in body
    assert "".join(e.get("delta", "") for e in events) == "好的。"
    assert events[-1] == {"done": True}
