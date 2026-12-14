"""周边搜索本身：不联网、不碰真模型。

守的是工具交给模型的那一段文本，以及它组出来的请求：

1. 手机定位是 WGS84，传给百度时纬度在前，并用 coord_type=1 声明；
2. 没有定位就用资料里的城市，不再假装有步行距离；
3. 没密钥、服务拒绝、网络失败，都是一句模型能读的话，而且密钥不会出现在这句话里。
"""

import pytest

from langchain_core.messages import AIMessage

from app.ai.agent import run_tools
from app.ai.places import (
    Place,
    format_distance,
    place_section,
    resolve_place,
    search_nearby_places,
)
from app.ai.tools import search_nearby

from tests.test_agent import FakeModel, asks_for, tool_call

AK = "test-ak-should-not-leak"
# 杭州这组数故意不对称：经纬度写反会变成海里的另一个点，测试能看出来。
LAT = 30.274085
LNG = 120.155070


def gps(area: str = "") -> Place:
    return Place(latitude=LAT, longitude=LNG, area=area)


def poi(
    name,
    address="延安路 1 号",
    distance=420,
    rating="4.6",
    tag="中餐厅",
    price=None,
    shop_hours=None,
):
    detail = {
        "distance": distance,
        "overall_rating": rating,
        "tag": tag,
    }
    if price is not None:
        detail["price"] = price
    if shop_hours is not None:
        detail["shop_hours"] = shop_hours
    return {
        "name": name,
        "address": address,
        "detail_info": detail,
    }


class Record:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def __call__(self, params):
        self.calls.append(dict(params))
        return self.payload


def search(keyword="餐厅", *, place, radius=None, payload=None, ak=AK):
    record = Record(payload if payload is not None else {"status": 0, "message": "ok", "results": []})
    text = search_nearby_places(keyword, place=place, radius=radius, ak=ak, fetch=record)
    return text, record


# ── 请求长什么样 ─────────────────────────────────────────────


def test_gps_query_is_latitude_first_and_declares_wgs84():
    """百度要「纬度,经度」。写成经度在前，杭州会被搜到海里。"""
    text, record = search(place=gps("杭州市西湖区"), payload={
        "status": 0,
        "message": "ok",
        "results": [poi("知味观")],
    })

    params = record.calls[0]
    assert params["location"] == f"{LAT:.6f},{LNG:.6f}"
    assert params["coord_type"] == "1"
    assert params["radius"] == "3000"
    assert params["radius_limit"] == "true"
    assert params["query"] == "餐厅"
    assert params["ak"] == AK
    assert "region" not in params
    assert "知味观" in text
    assert "420 米" in text
    assert "4.6" in text
    assert AK not in text


def test_gps_wins_over_the_profile_area():
    """两者都有时以定位为准。城市名只是给回答用的称呼，不拿去当检索范围。"""
    _, record = search(place=gps("杭州市西湖区"))

    assert "location" in record.calls[0]
    assert "region" not in record.calls[0]


def test_area_search_has_no_walking_distance():
    text, record = search(place=Place(area="杭州市西湖区"), payload={
        "status": 0,
        "message": "ok",
        "results": [poi("知味观", distance=None)],
    })

    params = record.calls[0]
    assert params["region"] == "杭州市西湖区"
    assert params["city_limit"] == "true"
    assert "radius_limit" not in params
    assert "location" not in params
    assert "半径" not in text
    assert "没有手机定位" in text
    assert "知味观" in text
    assert "米" not in text.split("知味观", 1)[1]


def test_nearer_place_is_listed_first():
    payload = {
        "status": 0,
        "message": "ok",
        "results": [poi("远的店", distance=900, tag=""), poi("近的店", distance=80, tag="")],
    }

    text, _ = search(place=gps(), payload=payload)

    assert text.index("近的店") < text.index("远的店")


def test_results_are_capped_at_eight():
    payload = {
        "status": 0,
        "message": "ok",
        "results": [poi(f"店{i}", distance=100 + i, tag="") for i in range(10)],
    }

    text, _ = search(place=gps(), payload=payload)

    assert "找到 8 处" in text
    assert "店0" in text
    assert "店7" in text
    assert "店8" not in text


def test_missing_address_is_composed_and_empty_rating_is_explicit():
    payload = {
        "status": 0,
        "message": "ok",
        "results": [{
            "name": "无名路的店",
            "province": "浙江省",
            "city": "杭州市",
            "area": "西湖区",
            "detail_info": {"distance": 1500, "overall_rating": "0"},
        }],
    }

    text, _ = search(place=gps(), payload=payload)

    assert "浙江省杭州市西湖区" in text
    assert "1.5 公里" in text
    assert "暂无评分" in text


def test_empty_result_tells_the_model_not_to_invent():
    text, _ = search(place=gps(), payload={"status": 0, "message": "ok", "results": []})

    assert "没有找到地点" in text
    assert "不要编造" in text


def test_place_named_like_the_key_is_redacted():
    text, _ = search(place=gps(), payload={
        "status": 0,
        "message": "ok",
        "results": [poi(AK)],
    })

    assert AK not in text
    assert "***" in text


# ── 降级：密钥、拒绝、断网 ───────────────────────────────────


def test_missing_key_does_not_call_the_map():
    def boom(params):
        raise AssertionError("没有密钥不该发出请求")

    text = search_nearby_places("餐厅", place=gps(), ak="  ", fetch=boom)

    assert "BAIDU_MAP_AK" in text
    assert "不要编造" in text


def test_no_place_does_not_call_the_map():
    def boom(params):
        raise AssertionError("没有位置不该发出请求")

    text = search_nearby_places("餐厅", place=Place(), ak=AK, fetch=boom)

    assert "没有可用的位置" in text
    assert "个人资料" in text


def test_map_rejection_is_readable_and_hides_the_key():
    text, _ = search(place=gps(), payload={
        "status": 5,
        "message": f"ak不存在或者非法 {AK}",
        "results": [],
    })

    assert "status=5" in text
    assert "不要编造" in text
    assert AK not in text


def test_network_failure_is_readable_and_not_an_exception():
    def boom(params):
        raise TimeoutError(f"timed out calling ...?ak={AK}")

    text = search_nearby_places("餐厅", place=gps(), ak=AK, fetch=boom)

    assert "暂时连不上" in text
    assert AK not in text


def test_garbled_payload_is_readable():
    text, _ = search(place=gps(), payload=["not", "an", "object"])

    assert "看不懂" in text


# ── 参数 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("keyword", ["", "   ", None])
def test_empty_keyword_asks_for_one(keyword):
    text, record = search(keyword, place=gps())

    assert "关键词" in text
    assert record.calls == []


def test_keyword_too_long_is_refused():
    text, record = search("餐" * 41, place=gps())

    assert "太长" in text
    assert record.calls == []


def test_unreadable_radius_falls_back_to_the_default():
    text, record = search(place=gps(), radius="三公里")

    assert record.calls[0]["radius"] == "3000"
    assert "看不懂" in text


def test_huge_radius_is_clamped():
    _, record = search(place=gps(), radius=999999)

    assert record.calls[0]["radius"] == "50000"


@pytest.mark.parametrize(
    "meters, expected",
    [(0, "0 米"), (420, "420 米"), (999, "999 米"), (1000, "1 公里"), (1500, "1.5 公里"), (2000, "2 公里")],
)
def test_format_distance(meters, expected):
    assert format_distance(meters) == expected


# ── 位置从哪来 ───────────────────────────────────────────────


def test_resolve_place_keeps_a_valid_pair_and_cleans_the_area():
    place = resolve_place(latitude="30.274085", longitude="120.155070", area="  杭州市   西湖区 ")

    assert place.has_gps
    assert place.latitude == pytest.approx(LAT)
    assert place.longitude == pytest.approx(LNG)
    assert place.area == "杭州市 西湖区"


@pytest.mark.parametrize(
    "latitude, longitude",
    [
        (None, LNG),
        (LAT, None),
        (0, 0),
        (0.0, 0.0),
        (91, LNG),
        (LAT, 181),
        (float("nan"), LNG),
        (True, LNG),
        ("北边", LNG),
    ],
)
def test_bad_coordinates_drop_the_pair_and_keep_the_area(latitude, longitude):
    place = resolve_place(latitude=latitude, longitude=longitude, area="杭州市西湖区")

    assert not place.has_gps
    assert place.usable
    assert place.area == "杭州市西湖区"


def test_explicit_region_overrides_gps_for_cross_city_search():
    """手机在杭州，但用户明确问「上海外滩附近吃什么」时，按指定城市检索而不是搜杭州。"""
    text, record = search(
        "外滩 餐厅",
        place=gps("杭州市西湖区"),
        payload={"status": 0, "message": "ok", "results": [poi("外滩餐厅", distance=None, price="180")]},
    )
    # 没传 region 仍走手机定位
    assert "location" in record.calls[0]

    record2 = Record({"status": 0, "message": "ok", "results": [poi("外滩餐厅", distance=None, price="180")]})
    text2 = search_nearby_places("外滩 餐厅", place=gps("杭州市西湖区"), region="上海市", ak=AK, fetch=record2)

    params = record2.calls[0]
    assert params["region"] == "上海市"
    assert params["city_limit"] == "true"
    assert "location" not in params
    assert "上海市" in text2
    assert "外滩餐厅" in text2
    assert "人均：¥180" in text2
    assert "米" not in text2.split("外滩餐厅", 1)[1]


def test_explicit_region_works_even_without_any_place():
    """没开定位也没填资料城市，但用户直接说了「北京三里屯有什么咖啡馆」，也能查。"""
    record = Record({"status": 0, "message": "ok", "results": [poi("三里屯咖啡", distance=None)]})
    text = search_nearby_places("三里屯 咖啡馆", place=Place(), region="北京市", ak=AK, fetch=record)

    assert record.calls[0]["region"] == "北京市"
    assert "三里屯咖啡" in text


def test_gps_search_requests_distance_sort_and_shows_price_and_hours():
    text, record = search(
        place=gps(),
        payload={
            "status": 0,
            "message": "ok",
            "results": [poi("知味观", price="88", shop_hours="10:30-21:30")],
        },
    )

    assert record.calls[0]["filter"] == "sort_name:distance|sort_rule:1"
    assert "人均：¥88" in text
    assert "营业：10:30-21:30" in text


def test_run_tools_passes_explicit_region_to_places(monkeypatch):
    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    seen = {}

    def fetch(params):
        seen["params"] = params
        return {"status": 0, "message": "ok", "results": [poi("外滩小馆", distance=None)]}

    monkeypatch.setattr("app.ai.places.baidu_fetch", fetch)
    model = FakeModel(
        asks_for(tool_call("search_nearby", {"keyword": "外滩 餐厅", "region": "上海市"})),
        AIMessage(content="上海外滩可以去外滩小馆。"),
    )

    answer, _ = run_tools([], model=model, place=gps("杭州市西湖区"))

    assert answer == "上海外滩可以去外滩小馆。"
    assert seen["params"]["region"] == "上海市"
    assert "location" not in seen["params"]


def test_place_section_mentions_gps_without_leaking_coordinates():
    text = place_section(gps("杭州市西湖区"))

    assert "手机定位" in text
    assert "杭州市西湖区" in text
    assert "search_nearby" in text
    assert "忌口" in text
    assert f"{LAT}" not in text
    assert f"{LNG}" not in text


def test_place_section_for_area_only_says_it_is_not_a_walking_radius():
    text = place_section(Place(area="杭州市西湖区"))

    assert "没有手机定位" in text
    assert "杭州市西湖区" in text
    assert "不要说成步行距离" in text


def test_direct_invoke_without_a_place_does_not_invent_one():
    """工具函数体自己不保存位置。忘了注入时，结果是「没有位置」，不是上次的坐标。"""
    assert "没有可用的位置" in search_nearby.invoke({"keyword": "餐厅"})


def test_run_tools_injects_the_place_and_ignores_extra_args(monkeypatch):
    """模型只该传关键词。就算它多塞了别的字段，搜索中心仍然是这一轮的位置。"""
    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    seen = {}

    def fetch(params):
        seen["params"] = params
        return {"status": 0, "message": "ok", "results": [poi("知味观")]}

    monkeypatch.setattr("app.ai.places.baidu_fetch", fetch)
    model = FakeModel(
        asks_for(tool_call("search_nearby", {"keyword": "川菜", "latitude": 0, "longitude": 0})),
        AIMessage(content="可以去知味观。"),
    )

    answer, transcript = run_tools([], model=model, place=gps())

    assert answer == "可以去知味观。"
    assert seen["params"]["location"] == f"{LAT:.6f},{LNG:.6f}"
    tool_message = next(m.content for m in transcript if m.type == "tool")
    assert "知味观" in tool_message
    assert "川菜" in tool_message


def test_crashing_search_becomes_text(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("地图崩了")

    monkeypatch.setattr("app.ai.agent.search_nearby_places", boom)
    model = FakeModel(
        asks_for(tool_call("search_nearby", {"keyword": "餐厅"})),
        AIMessage(content="查不了。"),
    )

    answer, transcript = run_tools([], model=model, place=gps())

    assert answer == "查不了。"
    tool_message = next(m.content for m in transcript if m.type == "tool")
    assert "执行失败" in tool_message
    assert "地图崩了" in tool_message

def test_radius_and_order_match_in_text_and_cards():
    record = Record({"status": 0, "results": [
        poi("范围外", distance=501), poi("边界", distance=500),
        {"name": "很近", "distance": 20}, poi("未知", distance="nan"),
    ]})
    cards = []
    text = search_nearby_places("茶", place=gps(), radius=500, fetch=record, ak=AK, cards=cards)
    assert record.calls[0]["radius_limit"] == "true"
    assert "范围外" not in text and "直线距离" in text
    assert text.index("很近") < text.index("边界")
    assert [card["name"] for card in cards] == ["很近", "边界", "未知"]
    assert cards[-1]["distance"] == ""


def test_food_lookup_before_model(monkeypatch, caplog):
    from langchain_core.messages import HumanMessage
    from app.ai.agent import stream_tools

    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    monkeypatch.setattr("app.ai.places.baidu_fetch", lambda params: {
        "status": 0, "results": [poi("测试餐厅")]
    })
    caplog.set_level("INFO")
    messages = [AIMessage(content="地图密钥没配"), HumanMessage(content="附近有什么吃的")]
    model = FakeModel(AIMessage(content="测试餐厅"))
    run_tools(messages, model=model, place=gps())
    result = model.seen[0][1][-1]
    assert isinstance(result, HumanMessage) and "测试餐厅" in result.content
    assert messages[-1].content == "附近有什么吃的"
    events = stream_tools(messages, model=model, place=gps())
    assert next(events) == ("tool", "search_nearby")
    kind, cards = next(events)
    assert kind == "places" and cards[0]["name"] == "测试餐厅"
    assert AK not in caplog.text and "测试餐厅" not in caplog.text
