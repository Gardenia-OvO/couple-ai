"""定位怎么进聊天：HTTP 契约，地图用假的，不联网。

三件事只有走接口才看得见：

1. 请求体里的经纬度会变成百度的周边检索，而且**不写进消息表**；
2. 没有经纬度时，用这个人资料里的城市；两个都没有，工具说明原因，接口仍是 200；
3. 记忆和位置会同时出现在递给模型的提示词里，越权的人两者都碰不到。
"""

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from sqlmodel import select

from app.models import Message
from app.security import create_token

from tests.helpers import TEST_SECRET, ScriptedChat, auth, text, tool_round
from tests.test_chat_stream_http import parse_frames
from tests.test_nearby import AK, LAT, LNG, poi


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


class ScriptedModel:
    def __init__(self, *replies):
        self._replies = list(replies)
        self.calls: list[list] = []

    def bind_tools(self, tools):
        self.bound = [each.name for each in tools]
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        return self._replies.pop(0)


def use_model(monkeypatch, model) -> None:
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)


def install_map(monkeypatch, payload):
    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    seen = []

    def fetch(params):
        seen.append(dict(params))
        return payload

    monkeypatch.setattr("app.ai.places.baidu_fetch", fetch)
    return seen


def asks_for(args, call_id="call_1"):
    return AIMessage(content="", tool_calls=[{"name": "search_nearby", "args": args, "id": call_id}])


def post_chat(client, demo, content="周末去哪吃饭？", **extra):
    body = {"content": content, **extra}
    return client.post(
        f"/api/spaces/{demo['space_a']}/chat",
        json=body,
        headers=token_of(demo, "ming"),
    )


def saved(session):
    return [(row.role, row.content) for row in session.exec(select(Message)).all()]


def remember(client, demo, content="我不吃香菜"):
    response = client.post(
        f"/api/spaces/{demo['space_a']}/memories",
        json={"content": content, "category": "饮食"},
        headers=token_of(demo, "hong"),
    )
    assert response.status_code == 201, response.text


# ── 手机定位 ─────────────────────────────────────────────────


def test_coordinates_drive_the_search_and_are_not_stored(client, demo, session, monkeypatch):
    seen = install_map(monkeypatch, {"status": 0, "message": "ok", "results": [poi("知味观")]})
    model = ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="可以去知味观，走路过去就行。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo, latitude=LAT, longitude=LNG)

    assert response.status_code == 200, response.text
    assert response.json()["answer"] == "可以去知味观，走路过去就行。"
    assert seen[0]["location"] == f"{LAT:.6f},{LNG:.6f}"
    assert seen[0]["coord_type"] == "1"
    assert seen[0]["query"] == "餐厅"
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "知味观" in tool_message.content
    assert "420 米" in tool_message.content

    # 坐标不进库，也不出现在提示词里（模型用不上，写进去只会复述给用户）
    assert saved(session) == [
        ("user", "周末去哪吃饭？"),
        ("assistant", "可以去知味观，走路过去就行。"),
    ]
    assert str(LAT) not in model.calls[0][0].content
    assert "手机定位" in model.calls[0][0].content
    assert "search_nearby" in model.bound


def test_memory_and_place_both_reach_the_prompt(client, demo, monkeypatch):
    """忌口在记忆里，位置在这一节里。模型要同时看见，才谈得上「结合着推荐」。"""
    install_map(monkeypatch, {"status": 0, "message": "ok", "results": [poi("知味观")]})
    remember(client, demo)
    client.patch("/api/auth/me", headers=token_of(demo, "ming"), json={"area": "杭州市西湖区"})
    model = ScriptedModel(AIMessage(content="好。"))
    use_model(monkeypatch, model)

    post_chat(client, demo, latitude=LAT, longitude=LNG)

    system = model.calls[0][0].content
    assert "我不吃香菜" in system
    assert "杭州市西湖区" in system
    assert "忌口" in system


def test_invalid_coordinates_fall_back_to_the_profile_area(client, demo, monkeypatch):
    seen = install_map(monkeypatch, {"status": 0, "message": "ok", "results": [poi("知味观")]})
    client.patch("/api/auth/me", headers=token_of(demo, "ming"), json={"area": "杭州市西湖区"})
    model = ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="按西湖区查到了知味观。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo, latitude=999, longitude=LNG)

    assert response.status_code == 200, response.text
    assert seen[0]["region"] == "杭州市西湖区"
    assert "location" not in seen[0]
    assert "没有手机定位" in model.calls[0][0].content


def test_profile_area_is_used_when_the_phone_sends_nothing(client, demo, monkeypatch):
    seen = install_map(monkeypatch, {"status": 0, "message": "ok", "results": []})
    client.patch("/api/auth/me", headers=token_of(demo, "ming"), json={"area": "  杭州市   西湖区 "})
    model = ScriptedModel(asks_for({"keyword": "电影院"}), AIMessage(content="这个范围里没找到。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo, content="附近有电影院吗？")

    assert response.status_code == 200, response.text
    assert seen[0]["region"] == "杭州市 西湖区"
    assert seen[0]["query"] == "电影院"


def test_no_location_at_all_still_returns_200(client, demo, monkeypatch):
    def boom(params):
        raise AssertionError("没有位置不该请求地图")

    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    monkeypatch.setattr("app.ai.places.baidu_fetch", boom)
    model = ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="我还不知道你在哪。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo)

    assert response.status_code == 200, response.text
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "没有可用的位置" in tool_message.content
    # 没有位置时不往人设上贴一节空的「位置」
    assert "这一轮能用的位置" not in model.calls[0][0].content


def test_missing_map_key_is_not_a_500(client, demo, monkeypatch):
    monkeypatch.delenv("BAIDU_MAP_AK", raising=False)

    def boom(params):
        raise AssertionError("没有密钥不该请求地图")

    monkeypatch.setattr("app.ai.places.baidu_fetch", boom)
    model = ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="地图没配，我没法查。"))
    use_model(monkeypatch, model)

    response = post_chat(client, demo, latitude=LAT, longitude=LNG)

    assert response.status_code == 200, response.text
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "BAIDU_MAP_AK" in tool_message.content
    assert AK not in tool_message.content


def test_outsider_never_reaches_the_model_or_the_map(client, demo, session, monkeypatch):
    def boom(params):
        raise AssertionError("越权不该请求地图")

    monkeypatch.setattr("app.ai.places.baidu_fetch", boom)
    model = ScriptedModel()
    use_model(monkeypatch, model)

    response = client.post(
        f"/api/spaces/{demo['space_a']}/chat",
        json={"content": "附近吃什么", "latitude": LAT, "longitude": LNG},
        headers=token_of(demo, "gang"),
    )

    assert response.status_code == 403
    assert model.calls == []
    assert saved(session) == []


# ── 流式：同一套位置，多一帧 tool ────────────────────────────


def test_stream_searches_before_the_answer(client, demo, monkeypatch):
    seen = install_map(monkeypatch, {"status": 0, "message": "ok", "results": [poi("万达影城", tag="电影院")]})
    model = ScriptedChat(
        tool_round("search_nearby", '{"keyword": "电影院"}'),
        text("附近有万达影城。"),
    )
    use_model(monkeypatch, model)

    with client.stream(
        "POST",
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": "想看电影", "latitude": LAT, "longitude": LNG},
        headers=token_of(demo, "ming"),
    ) as response:
        assert response.status_code == 200
        events = parse_frames("".join(response.iter_text()))

    assert events[0] == {"tool": "search_nearby"}
    assert "".join(event.get("delta", "") for event in events) == "附近有万达影城。"
    assert events[-1] == {"done": True}
    assert seen[0]["location"] == f"{LAT:.6f},{LNG:.6f}"
    tool_message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "万达影城" in tool_message.content


@pytest.mark.parametrize("question,keyword", [
    ("附近有什么好吃的？", "餐厅"),
    ("今晚吃什么？", "餐厅"),
    ("帮我推荐一家咖啡厅", "咖啡馆"),
])
def test_food_prefetch_stream_keeps_original_history(client, demo, session, monkeypatch, question, keyword):
    seen = install_map(monkeypatch, {"status": 0, "results": [poi("测试餐厅")]})
    model = ScriptedChat(text("收到地图结果"))
    use_model(monkeypatch, model)
    with client.stream(
        "POST", f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": question, "latitude": LAT, "longitude": LNG},
        headers=token_of(demo, "ming"),
    ) as response:
        assert response.status_code == 200
        events = parse_frames("".join(response.iter_text()))
    assert len(seen) == 1
    assert seen[0]["query"] == keyword
    assert events[0] == {"tool": "search_nearby"}
    assert events[1]["places"][0]["name"] == "测试餐厅"
    assert events[-1] == {"done": True}
    assert saved(session) == [("user", question), ("assistant", "收到地图结果")]
    assert AK not in model.calls[0][-1].content


def test_no_food_prefetch_for_explicit_city(client, demo, monkeypatch):
    seen = install_map(monkeypatch, {"status": 0, "results": []})
    use_model(monkeypatch, ScriptedModel(AIMessage(content="请确认区域")))
    assert post_chat(client, demo, "西湖附近有什么吃的？").status_code == 200
    assert not seen
