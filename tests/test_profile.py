"""个人资料 / 手机号绑定 / 改密码 / 空间资料。

这一篇守的是「资料页上的每个判断都在后端成立」：

  · 手机号可绑、可换、可解绑；格式不对 400、被别人绑过 409
  · 昵称必填、生日格式、头像只收 PNG/JPEG/WebP
  · PATCH 只改提交了的字段（用户只改昵称不能顺手清空生日）
  · 改密码要旧密码，成功后其他设备的 refresh token 全部作废
  · 空间资料两个人看到同一份，谁都能改；非成员看不到也改不了
  · 花名册带公开资料，但**不带手机号**
"""

import pytest
from sqlmodel import select

from app.models import RefreshToken, User
from app.security import create_token

from tests.helpers import TEST_SECRET, auth

PASSWORD = "couple2026"

# 1×1 透明 PNG。不是「像」图片，是真的能被 base64 解出来。
PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def register(client, username="ming", password=PASSWORD, phone=None):
    body = {"username": username, "password": password}
    if phone is not None:
        body["phone"] = phone
    return client.post("/api/auth/register", json=body)


def login(client, username="ming", password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


# ── 注册时绑定手机号 ─────────────────────────────────────────


def test_register_with_phone_binds_it(client):
    assert register(client, phone="13800138000").status_code == 201

    token = login(client).json()["token"]
    body = client.get("/api/auth/me", headers=auth(token)).json()
    assert body["phone"] == "13800138000"


def test_register_without_phone_is_allowed_in_test_mode(client):
    assert register(client).status_code == 201

    token = login(client).json()["token"]
    assert client.get("/api/auth/me", headers=auth(token)).json()["phone"] is None


def test_register_normalizes_phone(client):
    assert register(client, phone="+86 138-0013-8000").status_code == 201

    token = login(client).json()["token"]
    assert client.get("/api/auth/me", headers=auth(token)).json()["phone"] == "13800138000"


@pytest.mark.parametrize("phone", ["12345", "12800138000", "1380013800a", "138001380001"])
def test_register_rejects_bad_phone(client, phone):
    response = register(client, phone=phone)

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidPhone"


def test_register_rejects_phone_bound_to_another_account(client):
    assert register(client, username="ming", phone="13800138000").status_code == 201
    response = register(client, username="hong", phone="13800138000")

    assert response.status_code == 409
    assert response.json()["error"] == "PhoneAlreadyBound"


# ── 个人资料 ─────────────────────────────────────────────────


def test_profile_defaults_to_username_as_display_name(client):
    register(client, username="ming")
    token = login(client).json()["token"]

    body = client.get("/api/auth/me", headers=auth(token)).json()
    assert body["display_name"] == "ming"
    assert body["avatar"] == ""
    assert body["birthday"] == ""
    assert body["hobbies"] == ""
    assert body["gender"] == ""
    assert body["area"] == ""


def test_patch_profile_updates_fields(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={
            "display_name": "明明",
            "avatar": PNG,
            "birthday": "2000-03-02",
            "hobbies": "摄影、散步",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["display_name"] == "明明"
    assert body["avatar"] == PNG
    assert body["birthday"] == "2000-03-02"
    assert body["hobbies"] == "摄影、散步"


def test_gender_is_optional_and_not_guessed(client):
    register(client)
    token = login(client).json()["token"]
    saved = client.patch("/api/auth/me", headers=auth(token), json={"gender": "女"})
    assert saved.status_code == 200
    assert saved.json()["gender"] == "female"
    cleared = client.patch("/api/auth/me", headers=auth(token), json={"gender": ""})
    assert cleared.json()["gender"] == ""
    rejected = client.patch("/api/auth/me", headers=auth(token), json={"gender": "小红"})
    assert rejected.status_code == 400


def test_patch_is_partial_and_does_not_clear_other_fields(client):
    register(client)
    token = login(client).json()["token"]
    client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={"birthday": "2000-03-02", "hobbies": "摄影"},
    )

    body = client.patch(
        "/api/auth/me", headers=auth(token), json={"display_name": "明明"}
    ).json()

    assert body["birthday"] == "2000-03-02"
    assert body["hobbies"] == "摄影"


@pytest.mark.parametrize("name", ["", "   ", "x" * 21])
def test_nickname_required_and_bounded(client, name):
    register(client)
    token = login(client).json()["token"]

    response = client.patch("/api/auth/me", headers=auth(token), json={"display_name": name})

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidProfile"


def test_birthday_must_be_iso_date(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me", headers=auth(token), json={"birthday": "2000/03/02"}
    )

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidProfile"


def test_birthday_cannot_be_in_the_future(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me", headers=auth(token), json={"birthday": "2999-01-01"}
    )
    assert response.status_code == 400


def test_avatar_rejects_svg(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={"avatar": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="},
    )

    assert response.status_code == 400
    assert "PNG" in response.json()["detail"]


def test_avatar_rejects_non_image(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me", headers=auth(token), json={"avatar": "https://example.com/a.png"}
    )
    assert response.status_code == 400


# ── 换绑手机号 ───────────────────────────────────────────────


def test_phone_can_be_rebound(client):
    register(client, phone="13800138000")
    token = login(client).json()["token"]

    body = client.patch(
        "/api/auth/me", headers=auth(token), json={"phone": "13900139000"}
    ).json()

    assert body["phone"] == "13900139000"


def test_phone_can_be_unbound_with_empty_string(client):
    register(client, phone="13800138000")
    token = login(client).json()["token"]

    body = client.patch("/api/auth/me", headers=auth(token), json={"phone": ""}).json()
    assert body["phone"] is None


def test_phone_rebind_rejects_another_users_number(client):
    register(client, username="ming", phone="13800138000")
    register(client, username="hong", phone="13900139000")
    hong_token = login(client, username="hong").json()["token"]

    response = client.patch(
        "/api/auth/me", headers=auth(hong_token), json={"phone": "13800138000"}
    )

    assert response.status_code == 409
    assert response.json()["error"] == "PhoneAlreadyBound"


def test_phone_can_be_bound_after_registration_in_test_mode(client):
    register(client)
    token = login(client).json()["token"]

    body = client.patch(
        "/api/auth/me", headers=auth(token), json={"phone": "13800138000"}
    ).json()
    assert body["phone"] == "13800138000"


# ── 改密码 ───────────────────────────────────────────────────


def test_change_password_requires_old_password(client):
    register(client)
    token = login(client).json()["token"]

    response = client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": "wrong-pass-1", "new_password": "Newpass2026"},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidCurrentPassword"


def test_change_password_rejects_weak_new_password(client):
    register(client)
    token = login(client).json()["token"]

    response = client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": PASSWORD, "new_password": "abcdefgh"},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidPassword"


def test_change_password_switches_the_password_and_returns_new_tokens(client):
    register(client)
    first = login(client).json()

    response = client.post(
        "/api/auth/password",
        headers=auth(first["token"]),
        json={"old_password": PASSWORD, "new_password": "Newpass2026"},
    )

    assert response.status_code == 200, response.text
    pair = response.json()
    assert pair["token"].count(".") == 2
    assert pair["refresh_token"] != first["refresh_token"]

    assert login(client, password=PASSWORD).status_code == 401
    assert login(client, password="Newpass2026").status_code == 200


def test_change_password_revokes_old_refresh_tokens(client):
    register(client)
    first = login(client).json()

    pair = client.post(
        "/api/auth/password",
        headers=auth(first["token"]),
        json={"old_password": PASSWORD, "new_password": "Newpass2026"},
    ).json()

    old = client.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})
    new = client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})

    assert old.status_code == 401, "改完密码，旧设备必须被踢下线"
    assert new.status_code == 200


def test_old_password_is_not_reusable_after_change(client, session):
    register(client)
    first = login(client).json()
    client.post(
        "/api/auth/password",
        headers=auth(first["token"]),
        json={"old_password": PASSWORD, "new_password": "Newpass2026"},
    )

    user = session.exec(select(User).where(User.username == "ming")).one()
    assert login(client, password=PASSWORD).status_code == 401
    assert len(session.exec(select(RefreshToken).where(RefreshToken.user_id == user.id)).all()) >= 1


# ── 空间资料（双方共享） ─────────────────────────────────────


def test_space_profile_is_visible_to_both_partners(client, demo):
    response = client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "ming"),
        json={
            "spacename": "小明 & 小红",
            "anniversary": "2024-03-02",
            "description": "一起把日子过成喜欢的样子。",
        },
    )
    assert response.status_code == 200, response.text

    as_hong = client.get(f"/api/spaces/{demo['space_a']}", headers=token_of(demo, "hong"))
    assert as_hong.json()["anniversary"] == "2024-03-02"
    assert as_hong.json()["description"] == "一起把日子过成喜欢的样子。"


def test_both_partners_can_edit_space_profile(client, demo):
    response = client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "hong"),
        json={"description": "小红改的"},
    )

    assert response.status_code == 200
    assert client.get(f"/api/spaces/{demo['space_a']}", headers=token_of(demo, "ming")).json()[
        "description"
    ] == "小红改的"


def test_space_profile_hidden_from_outsider(client, demo):
    assert (
        client.get(f"/api/spaces/{demo['space_a']}", headers=token_of(demo, "gang")).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/spaces/{demo['space_a']}",
            headers=token_of(demo, "gang"),
            json={"description": "不是成员也来改"},
        ).status_code
        == 403
    )


def test_space_profile_rejects_bad_anniversary(client, demo):
    response = client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "ming"),
        json={"anniversary": "2024/03/02"},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidProfile"


def test_space_name_is_required(client, demo):
    response = client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "ming"),
        json={"spacename": "   "},
    )

    assert response.status_code == 400


def test_space_profile_patch_is_partial(client, demo):
    client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "ming"),
        json={"anniversary": "2024-03-02", "description": "原来的简介"},
    )

    body = client.patch(
        f"/api/spaces/{demo['space_a']}",
        headers=token_of(demo, "ming"),
        json={"description": "新简介"},
    ).json()

    assert body["anniversary"] == "2024-03-02"


# ── 花名册里的公开资料 ───────────────────────────────────────


def test_members_include_public_profile_but_not_phone(client, demo):
    client.patch(
        "/api/auth/me",
        headers=token_of(demo, "hong"),
        json={"display_name": "小红红", "birthday": "2001-05-20", "hobbies": "画画"},
    )
    client.patch(
        "/api/auth/me",
        headers=token_of(demo, "hong"),
        json={"phone": "13800138000"},
    )

    roster = client.get(f"/api/spaces/{demo['space_a']}/members", headers=token_of(demo, "ming")).json()
    hong = next(one for one in roster if one["user_id"] == demo["hong"])

    assert hong["display_name"] == "小红红"
    assert hong["birthday"] == "2001-05-20"
    assert hong["hobbies"] == "画画"
    assert "phone" not in hong


# ── 所在城市：定位被拒绝时的兜底，不进花名册 ────────────────


def test_area_can_be_saved_and_cleared(client):
    register(client)
    token = login(client).json()["token"]

    saved = client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={"area": "  杭州市   西湖区 "},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["area"] == "杭州市 西湖区"

    cleared = client.patch("/api/auth/me", headers=auth(token), json={"area": "  "})
    assert cleared.json()["area"] == ""


def test_area_patch_does_not_clear_other_fields(client):
    register(client)
    token = login(client).json()["token"]
    client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={"area": "杭州市西湖区", "hobbies": "摄影"},
    )

    body = client.patch(
        "/api/auth/me", headers=auth(token), json={"display_name": "明明"}
    ).json()

    assert body["area"] == "杭州市西湖区"
    assert body["hobbies"] == "摄影"


def test_area_too_long_is_rejected(client):
    register(client)
    token = login(client).json()["token"]

    response = client.patch(
        "/api/auth/me",
        headers=auth(token),
        json={"area": "城" * 41},
    )

    assert response.status_code == 400
    assert response.json()["error"] == "InvalidProfile"


def test_area_is_not_on_the_member_roster(client, demo):
    client.patch(
        "/api/auth/me",
        headers=token_of(demo, "hong"),
        json={"area": "隐秘城区"},
    )

    roster = client.get(
        f"/api/spaces/{demo['space_a']}/members",
        headers=token_of(demo, "ming"),
    ).json()

    assert "隐秘城区" not in str(roster)
    assert "area" not in roster[0]
