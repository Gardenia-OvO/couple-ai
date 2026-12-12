from app.ai.places import Place, search_nearby_places


def lookup(results, **opts):
    cards = []
    search_nearby_places(
        "茶馆", place=Place(latitude=24.5, longitude=118.1),
        cards=cards, ak="test-secret", fetch=lambda _: {"status": 0, "results": results},
        **opts,
    )
    return cards


def test_cards_follow_map_order_without_origin_or_secret():
    far = {"name": "甲", "detail_info": {"distance": 800}}
    near = {"name": "乙", "location": {"lat": 24.51, "lng": 118.11},
            "address": "路口test-secret", "detail_info": {"price": "¥45", "distance": 90}}
    cards = lookup([far, None, near])
    assert cards[0] == dict(name="乙", address="路口***", distance="90 米", price="45",
                            lat=24.51, lng=118.11, coordType="gcj02")
    assert "lat" not in cards[1]
    city = lookup([near], region="厦门")[0]
    assert city["coordType"] == "bd09ll" and city["distance"] == ""


def test_unusable_coordinates_and_no_results():
    assert not lookup([])
    for lat in (None, 100, True, "nan"):
        card = lookup([{"name": "茶馆", "location": {"lat": lat, "lng": 118}}])[0]
        assert "lat" not in card and "lng" not in card


def test_places_stream_separate_from_text(monkeypatch):
    from langchain_core.messages import AIMessageChunk, HumanMessage, ToolMessage
    from app.ai import places
    from app.ai.agent import stream_tools

    monkeypatch.setattr(places, "map_ak", lambda: "test-secret")
    monkeypatch.setattr(places, "baidu_fetch", lambda params: {
        "status": 0, "results": [{"name": "样例茶馆"}]
    })

    class Model:
        def bind_tools(self, tools):
            return self

        def stream(self, messages):
            if isinstance(messages[-1], ToolMessage):
                yield AIMessageChunk(content="查到了")
            else:
                yield AIMessageChunk(content="", tool_calls=[
                    {"name": "search_nearby", "id": "p1", "args": {"keyword": "茶馆"}}
                ])

    events = list(stream_tools([HumanMessage(content="附近茶馆")],
                               place=Place(area="厦门"), model=Model()))
    assert [kind for kind, _ in events] == ["tool", "places", "delta"]
    assert events[1][1][0]["name"] == "样例茶馆"
