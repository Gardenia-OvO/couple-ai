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
        json={"content": content, "category": "饮食", "visibility": "shared"},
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


@pytest.mark.parametrize("stream", [False, True])
def test_places_restored_only_on_owners_reply(client, demo, session, monkeypatch, stream):
    from app.models import MessagePlaces

    shop = {**poi("样例店"), "location": {"lat": 30.26, "lng": 120.18}}
    seen = install_map(monkeypatch, {"status": 0, "results": [shop]})
    if stream:
        use_model(monkeypatch, ScriptedChat(text("找到一家")))
        response = client.post(
            f"/api/spaces/{demo['space_a']}/chat/stream",
            json={"content": "今晚吃什么？", "latitude": LAT, "longitude": LNG},
            headers=token_of(demo, "ming"),
        )
        live = parse_frames(response.text)[1]["places"]
    else:
        use_model(monkeypatch, ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="找到一家")))
        response = post_chat(client, demo, latitude=LAT, longitude=LNG)
    assert response.status_code == 200
    conversation_id = session.exec(select(Message.conversation_id)).first()
    url = f"/api/conversations/{conversation_id}/messages?latest=true&limit=1"
    headers = token_of(demo, "ming")
    page = client.get(url, headers=headers).json()
    assert page["has_more"] and page["items"][0]["role"] == "assistant"
    cards = page["items"][0]["places"]
    if stream:
        assert cards == live
    assert cards[0]["name"] == "样例店" and cards[0]["lat"] == 30.26
    assert cards[0]["lng"] == 120.18 and cards[0]["coordType"] == "gcj02"
    assert all(value not in str(cards) for value in (str(LAT), str(LNG), AK))
    earlier = client.get(url + "&offset=1", headers=headers).json()
    assert not earlier["has_more"] and earlier["items"][0]["places"] == []
    for who, status in [("hong", 404), ("gang", 403)]:
        assert client.get(url, headers=token_of(demo, who)).status_code == status
    assert len(seen) == 1
    assert client.post(f"/api/spaces/{demo['space_a']}/leave", headers=token_of(demo, "hong")).status_code == 204
    fresh, = client.get("/api/spaces", headers=headers).json()
    assert client.post(f"/api/spaces/{fresh['id']}/leave", headers=headers).status_code == 204
    assert client.get(url, headers=headers).status_code == 403
    assert session.exec(select(MessagePlaces)).one().payload == cards


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("prefetch", [False, True])
def test_dining_filter_shared_by_model_cards_and_history(client, demo, session, monkeypatch, stream, prefetch):
    from app.models import Memory

    space = demo["space_a"]
    session.add_all([
        Memory(visibility="shared", space_id=space, created_by=demo["hong"], content="不吃海鲜", category="饮食", subject="self", subject_user_id=demo["hong"]),
        Memory(visibility="shared", space_id=space, created_by=demo["ming"], content="喜欢粤菜", category="饮食", subject="both"),
        Memory(visibility="shared", space_id=demo["space_b"], created_by=demo["gang"], content="不吃粤菜", category="饮食", subject="both"),
    ])
    session.commit()
    seen = install_map(monkeypatch, {"status": 0, "results": [
        poi("家常小馆", distance=50, price=60),
        poi("样例海鲜店", distance=100, price=50),
        poi("未标价小店", distance=120),
        poi("样例贵店", distance=140, price="80.01"),
        poi("样例茶楼", distance=300, tag="粤菜", price="￥80"),
        poi("远处餐厅", distance=3300, price=40),
    ]})
    question = "今晚吃什么" if prefetch else "两个人总预算160元，推荐一家餐厅"
    model = ScriptedChat(*([] if prefetch else [tool_round("search_nearby", '{"keyword":"餐厅"}')]), text("可以去茶楼"))
    use_model(monkeypatch, model)
    headers = token_of(demo, "ming")
    response = client.post(
        f"/api/spaces/{space}/chat" + ("/stream" if stream else ""),
        json={"content": question, "latitude": LAT, "longitude": LNG}, headers=headers,
    )
    assert response.status_code == 200
    assert len(seen) == 1 and seen[0]["query"] == "餐厅"
    assert "海鲜" not in str(seen) and "粤菜" not in str(seen)
    result = model.calls[-1][-1].content
    assert "样例海鲜店" not in result and "远处餐厅" not in result
    assert result.index("样例茶楼") < result.index("家常小馆")
    assert "核实食材" in result
    conversation = session.exec(select(Message.conversation_id)).first()
    history = client.get(f"/api/conversations/{conversation}/messages", headers=headers).json()["items"]
    cards = history[1]["places"]
    expected = ["样例茶楼", "家常小馆"] + (["未标价小店", "样例贵店"] if prefetch else [])
    assert [c["name"] for c in cards] == expected
    assert all((name in result) == prefetch for name in ("样例贵店", "未标价小店"))
    if stream:
        events = parse_frames(response.text)
        assert next(e["places"] for e in events if "places" in e) == cards


@pytest.mark.parametrize("query,expected", [
    ("我一个人找家餐厅，预算90元", ["海鲜馆"]),
    ("给她推荐一家餐厅，人均90元", ["羊肉馆"]),
    ("我和她吃什么，人均90元", []),
])
def test_meal_scope_controls_actual_candidates(client, session, demo, monkeypatch, query, expected):
    from app.models import Memory, MemoryProposal

    space = demo["space_a"]
    session.add_all([
        Memory(visibility="shared", space_id=space, created_by=demo["ming"], content="不吃海鲜", subject="partner", subject_user_id=demo["ming"]),
        Memory(visibility="shared", space_id=space, created_by=demo["hong"], content="不吃羊肉", subject="partner", subject_user_id=demo["hong"]),
        Memory(visibility="shared", space_id=space, created_by=demo["ming"], content="都不吃牛肉", subject="both"),
        MemoryProposal(space_id=space, content="不吃海鲜和羊肉", proposed_by=demo["ming"]),
    ])
    session.commit()
    install_map(monkeypatch, {"status": 0, "results": [
        poi("海鲜馆", price=85), poi("羊肉馆", price=90), poi("牛肉馆", price=40),
        poi("未标价茶楼"), poi("超预算小馆", price=99),
    ]})
    model = ScriptedChat(tool_round("search_nearby", '{"keyword":"餐厅","region":"模拟区"}'), text("收到"))
    use_model(monkeypatch, model)
    response = client.post(f"/api/spaces/{space}/chat/stream", json={"content": query},
                           headers=token_of(demo, "ming"))
    frames = parse_frames(response.text)
    assert frames[-1] == {"done": True}
    assert [card["name"] for event in frames for card in event.get("places", [])] == expected
    assert "不吃海鲜和羊肉" not in model.calls[0][0].content
    result = model.calls[1][-1].content
    assert ("没有符合本轮筛选条件" in result) == (not expected)
    assert "模拟区" in result and "牛肉馆" not in result


@pytest.mark.parametrize("stream", [False, True])
def test_dining_filters_before_answer_and_history(client, demo, session, monkeypatch, stream):
    from app.models import Memory

    for who, space, note in [
        ("ming", "space_a", "我喜欢粤菜"), ("hong", "space_a", "我不吃海鲜"),
        ("gang", "space_b", "我不吃粤菜"),
    ]:
        session.add(Memory(visibility="shared", space_id=demo[space], created_by=demo[who], subject_user_id=demo[who],
                           subject="self", category="饮食", content=note))
    session.commit()

    def restaurant(name, distance, price, tag):
        return {"name": name, "detail_info": {"distance": distance, "price": price, "tag": tag}}

    seen = install_map(monkeypatch, {"status": 0, "results": [
        restaurant("普通店", 200, 40, "餐厅"), restaurant("冲突店", 100, 30, "海鲜"),
        restaurant("偏好店", 600, 80, "粤菜"), restaurant("超支店", 50, 81, "粤菜"),
        restaurant("过远店", 3001, 50, "粤菜"), restaurant("无价店", 120, 0, "粤菜"),
    ]})
    model = (ScriptedChat(tool_round("search_nearby", '{"keyword":"餐厅"}'), text("已查"))
             if stream else ScriptedModel(asks_for({"keyword": "餐厅"}), AIMessage(content="已查")))
    use_model(monkeypatch, model)
    headers = token_of(demo, "ming")
    path = f"/api/spaces/{demo['space_a']}"
    result = client.post(path + ("/chat/stream" if stream else "/chat"), headers=headers,
                         json={"content": "找附近的餐厅，两人预算160元", "latitude": LAT, "longitude": LNG})
    assert result.status_code == 200
    assert len(seen) == 1 and seen[0]["query"] == "餐厅"
    assert "海鲜" not in str(seen) and "粤菜" not in str(seen)
    tool = next(m.content for m in model.calls[1] if isinstance(m, ToolMessage))
    assert tool.index("偏好店") < tool.index("普通店")
    assert all(name not in tool for name in ("冲突店", "超支店", "过远店", "无价店"))
    assert "核实" in tool and "80" in tool
    cid = client.get(path + "/conversations", headers=headers).json()[0]["id"]
    history = client.get(f"/api/conversations/{cid}/messages", headers=headers).json()["items"]
    cards = history[-1]["places"]
    assert [card["name"] for card in cards] == ["偏好店", "普通店"]
    assert all(card["verifyIngredients"] for card in cards)
    if stream:
        assert next(e["places"] for e in parse_frames(result.text) if "places" in e) == cards
