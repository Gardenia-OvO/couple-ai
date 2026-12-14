"""本轮设备位置和资料中的常用城市是两件事。用假百度响应覆盖两条入口。"""

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.ai import places
from tests.test_nearby import AK, LAT, LNG, gps
from tests.test_nearby_http import ScriptedModel, post_chat, token_of, use_model

URL = "/api/auth/me/location"
COORDS = {"latitude": LAT, "longitude": LNG}


@pytest.fixture
def reverse(monkeypatch):
    calls = []

    def fetch(path, params):
        calls.append((path, params))
        return {"status": 0, "result": {
            "formatted_address": "不公开的门牌号",
            "addressComponent": {"city": "杭州市", "district": "西湖区", "street": "某条路"},
        }}

    monkeypatch.setenv("BAIDU_MAP_AK", AK)
    monkeypatch.setattr(places, "_baidu_get", fetch)
    return calls


def test_preview_does_not_save_or_expose_details(client, demo, reverse, caplog):
    auth = token_of(demo, "ming")
    original = client.get("/api/auth/me", headers=auth).json()
    with caplog.at_level("INFO"):
        response = client.post(URL, headers=auth, json=COORDS)
    assert response.status_code == 200
    assert response.json() == {"area": "杭州市西湖区"}
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/auth/me", headers=auth).json() == original
    assert reverse == [("/reverse_geocoding/v3/", {
        "location": f"{LAT:.6f},{LNG:.6f}", "coordtype": "wgs84ll",
        "extensions_poi": "0", "output": "json", "ak": AK,
    })]
    assert all(value not in caplog.text for value in (AK, str(LAT), str(LNG)))


def test_preview_requires_login_and_valid_coords(client, demo, reverse):
    assert client.post(URL, json=COORDS).status_code == 401
    for lat, lng in [(0, 0), (False, LNG), (LAT, 181), (91, LNG), (None, None)]:
        response = client.post(URL, headers=token_of(demo, "ming"),
                               json={"latitude": lat, "longitude": lng})
        assert response.status_code == 422
    assert not reverse


def test_area_tool_ignores_invented_coords(client, demo, reverse, monkeypatch):
    model = ScriptedModel(
        AIMessage(content="", tool_calls=[{"name": "current_area", "args": {"latitude": 1}, "id": "a"}]),
        AIMessage(content="你大约在杭州市西湖区。"),
    )
    use_model(monkeypatch, model)
    response = post_chat(client, demo, content="我现在在哪？", **COORDS)
    assert response.status_code == 200
    assert reverse[0][1]["location"] == f"{LAT:.6f},{LNG:.6f}"
    tool = next(m.content for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "杭州市西湖区" in tool
    for value in (AK, str(LAT), str(LNG), "门牌号", "某条路"):
        assert value not in tool


def test_no_location_does_not_pass_off_profile_as_current(reverse):
    with pytest.raises(places.AreaUnavailable, match="没有获得"):
        places.current_area_for(places.Place(area="上海市"))
    assert not reverse


def test_missing_key_does_not_call_map(reverse, monkeypatch):
    monkeypatch.delenv("BAIDU_MAP_AK")
    with pytest.raises(places.AreaUnavailable, match="配置"):
        places.current_area_for(gps())
    assert not reverse


@pytest.mark.parametrize("payload", [
    None, {"status": 0, "result": None}, {"status": 0, "result": {"addressComponent": {}}},
    {"status": 210, "message": f"{AK} {LAT}"},
    TimeoutError(f"https://example.org/?ak={AK}&location={LAT}"),
])
def test_failure_is_sanitized(client, demo, reverse, monkeypatch, payload, caplog):
    def fetch(*args):
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(places, "_baidu_get", fetch)
    response = client.post(URL, headers=token_of(demo, "ming"), json=COORDS)
    assert response.status_code == 503
    for value in (AK, str(LAT)):
        assert value not in response.text + caplog.text


def test_streaming_demo_reports_area_or_missing_location(client, demo, reverse, monkeypatch):
    from app.ai.stub_model import StubModel
    from tests.test_chat_stream_http import parse_frames

    use_model(monkeypatch, StubModel())
    for coords, expected in [(COORDS, "杭州市西湖区"), ({}, "没有获得本次定位")]:
        response = client.post(
            f"/api/spaces/{demo['space_a']}/chat/stream", headers=token_of(demo, "ming"),
            json={"content": "我现在在哪？", **coords},
        )
        frames = parse_frames(response.text)
        assert frames[0] == {"tool": "current_area"}
        assert expected in "".join(event.get("delta", "") for event in frames)
        assert frames[-1] == {"done": True}
        assert str(LAT) not in response.text and AK not in response.text
    assert len(reverse) == 1
