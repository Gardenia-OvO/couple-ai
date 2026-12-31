from datetime import UTC, datetime, timedelta

from tests.test_space_membership import token_of


def future(days):
    return (datetime.now(UTC) + timedelta(days=days)).replace(second=0, microsecond=0).isoformat()


def test_invite_and_double_confirmation(client, demo):
    path = f"/api/spaces/{demo['space_a']}/activities"
    a, b, c = [token_of(demo, who) for who in ("ming", "hong", "gang")]
    fields = dict(scene="cafe", place="咖啡馆", proposed_at=future(1), inviter_style="flower")
    assert client.post(path, headers=c, json=fields).status_code == 403
    assert client.get(path, headers=c).status_code == 403
    assert client.post(path, headers=b, json=dict(fields, inviter_id=7)).status_code == 422
    r = client.post(path, headers=b, json=fields)
    assert r.status_code == 201, r.text
    card = r.json()
    assert card["inviter_id"] == demo["hong"] and card["confirmed_by"] is None
    assert client.get(path, headers=a).json() == [card]
    target = path + "/" + card["id"]

    def act(who, rev, action="confirm", code=200, **extra):
        response = client.post(target, headers=who, json=dict(revision=rev, action=action, **extra))
        assert response.status_code == code, response.text
        return response.json()

    act(c, 1, code=403)
    act(a, 1, "withdraw", 409)
    assert act(a, 1)["agreed_at"] is None
    act(a, 2, code=409)
    act(b, 1, code=409)
    first = act(b, 2)
    assert first["status"] == "agreed"
    move = dict(place="新地点", proposed_at=future(2))
    changed = act(a, 3, "revise", proposal=move)
    assert changed["confirmed_by"] is None
    assert changed["inviter_id"] == demo["hong"] and changed["proposer_id"] == demo["ming"]
    assert act(b, 4)["agreed_at"] == first["agreed_at"]
    assert act(a, 5, "withdraw")["place"] == fields["place"]
    act(a, 6, "revise", proposal=move)
    act(b, 7)
    assert act(a, 8)["agreed_place"] == move["place"]
    act(b, 9, "cancel")
    assert not client.get(path, headers=a).json()
    act(a, 10, code=409)


def test_invites_require_current_pair_and_valid_time(client, demo):
    sid = demo["space_a"]
    path = f"/api/spaces/{sid}/activities"
    a, b = [token_of(demo, who) for who in ("ming", "hong")]
    fields = dict(scene="dining", place="餐厅", proposed_at=future(1), inviter_style="cap")
    for invalid in [dict(place="  "), dict(scene="invalid"), dict(proposed_at=future(-1)),
                    dict(proposed_at="2037-01-01T01:00"), dict(guest_id=demo["gang"])]:
        assert client.post(path, headers=a, json=fields | invalid).status_code == 422
    response = client.post(path, headers=a, json=fields)
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["guest_id"] == demo["hong"]
    assert client.post(f"/api/spaces/{sid}/leave", headers=b).status_code == 204
    for user in (a, b):
        assert client.get(path, headers=user).status_code == 403
        target = path + "/" + response.json()["id"]
        assert client.post(target, headers=user, json=dict(revision=1, action="confirm")).status_code == 403
    fresh, = client.get("/api/spaces", headers=a).json()
    target = f"/api/spaces/{fresh['id']}/activities"
    assert client.get(target, headers=a).json() == []
    assert client.post(target, headers=a, json=fields).status_code == 409
