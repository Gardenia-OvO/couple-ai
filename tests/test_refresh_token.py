"""refresh token：登录能撑 30 天，但「退出」真的能退出。

这篇守的都是「凭证被偷走/被重放」时的行为：

  ① 登录发一对，access token 2 小时、refresh 30 天
  ② 刷新 = 轮换：旧的立刻作废，新的能用
  ③ 重放旧 refresh → 401（轮换的全部意义就在这一条）
  ④ 退出登录作废 refresh，且幂等
  ⑤ 过期 / 用户没了 → 401
  ⑥ 库里存的是哈希，原文不落库
"""

from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import RefreshToken, User, utcnow
from app.security import ACCESS_TOKEN_TTL, REFRESH_TOKEN_TTL, create_token

from tests.helpers import TEST_SECRET, auth, delete_user_cascade


PASSWORD = "couple2026"


def register(client, username: str = "ming", password: str = PASSWORD):
    return client.post("/api/auth/register", json={"username": username, "password": password})


def login(client, username: str = "ming", password: str = PASSWORD) -> dict:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def refresh(client, raw: str):
    return client.post("/api/auth/refresh", json={"refresh_token": raw})


def me(client, token: str):
    return client.get("/api/auth/me", headers=auth(token))


# ── 登录 ──────────────────────────────────────────────────────


def test_login_returns_both_tokens(client):
    register(client)
    body = login(client)

    assert body["token"].count(".") == 2, "access token 还是 JWT"
    assert len(body["refresh_token"]) >= 32, "refresh token 是不透明随机串，不是 JWT"
    assert body["refresh_token"].count(".") == 0
    assert body["expires_in"] == ACCESS_TOKEN_TTL


def test_tokens_have_different_lifetimes(client):
    """一个短、一个长：短的是被偷走会疼的那个，长的是能撤销的那个。"""
    assert ACCESS_TOKEN_TTL < REFRESH_TOKEN_TTL
    assert ACCESS_TOKEN_TTL <= 2 * 3600


def test_refresh_token_is_stored_hashed(client, session):
    register(client)
    body = login(client)

    rows = session.exec(select(RefreshToken)).all()
    assert len(rows) == 1
    assert rows[0].token_hash != body["refresh_token"], "原文进库了"
    assert body["refresh_token"] not in rows[0].token_hash


# ── 刷新与轮换 ────────────────────────────────────────────────


def test_refresh_returns_a_working_pair(client):
    register(client)
    first = login(client)

    response = refresh(client, first["refresh_token"])
    assert response.status_code == 200
    second = response.json()

    # access token 是 JWT：同一秒里给同一个用户签两次，字符串会完全一样
    # （payload 只有 sub 和 exp）。所以这里不断言「换了个新的」，
    # 只断言「新的能用、refresh 一定换了」——refresh 是随机串，必然不同。
    assert second["refresh_token"] != first["refresh_token"]
    assert me(client, second["token"]).status_code == 200


def test_old_refresh_token_is_revoked_after_rotation(client):
    """轮换的核心：旧串只能用一次。重放它必须是 401。"""
    register(client)
    first = login(client)
    assert refresh(client, first["refresh_token"]).status_code == 200

    replay = refresh(client, first["refresh_token"])

    assert replay.status_code == 401
    assert replay.json()["error"] == "InvalidRefreshToken"


def test_rotation_marks_the_old_row(client, session):
    register(client)
    first = login(client)
    refresh(client, first["refresh_token"])

    rows = session.exec(select(RefreshToken).order_by(RefreshToken.id)).all()
    assert len(rows) == 2
    assert rows[0].revoked_at is not None, "旧的没被标记撤销"
    assert rows[1].revoked_at is None


def test_refresh_with_garbage_is_401(client):
    register(client)
    register(client, "hong2")

    response = refresh(client, "not-a-real-token")

    assert response.status_code == 401
    assert response.json()["error"] == "InvalidRefreshToken"


def test_refresh_with_empty_string_is_401(client):
    assert refresh(client, "").status_code == 401


# ── 退出登录 ─────────────────────────────────────────────────


def test_logout_revokes_the_refresh_token(client):
    register(client)
    body = login(client)

    assert client.post("/api/auth/logout", json={"refresh_token": body["refresh_token"]}).status_code == 204
    assert refresh(client, body["refresh_token"]).status_code == 401


def test_logout_is_idempotent(client):
    register(client)
    body = login(client)

    first = client.post("/api/auth/logout", json={"refresh_token": body["refresh_token"]})
    second = client.post("/api/auth/logout", json={"refresh_token": body["refresh_token"]})

    assert (first.status_code, second.status_code) == (204, 204)


def test_logout_of_unknown_token_is_204(client):
    assert client.post("/api/auth/logout", json={"refresh_token": "nope"}).status_code == 204


def test_two_devices_are_independent(client):
    """两台设备各登录一次：退掉一台，另一台还活着。"""
    register(client)
    phone = login(client)
    tablet = login(client)

    client.post("/api/auth/logout", json={"refresh_token": phone["refresh_token"]})

    assert refresh(client, phone["refresh_token"]).status_code == 401
    assert refresh(client, tablet["refresh_token"]).status_code == 200


# ── 过期 / 用户没了 ───────────────────────────────────────────


def test_expired_refresh_token_is_401(client, session):
    register(client)
    body = login(client)

    row = session.exec(select(RefreshToken)).first()
    row.expires_at = utcnow() - timedelta(seconds=1)
    session.add(row)
    session.commit()

    response = refresh(client, body["refresh_token"])
    assert response.status_code == 401
    assert response.json()["error"] == "InvalidRefreshToken"


def test_refresh_after_user_is_deleted_is_401(client, session):
    register(client)
    body = login(client)

    user = session.exec(select(User).where(User.username == "ming")).first()
    delete_user_cascade(session, user.id)

    assert refresh(client, body["refresh_token"]).status_code == 401


def test_access_token_still_works_for_me(client):
    """刷新拿到的 access token 能继续用——不是「换完就只剩 refresh」。"""
    register(client)
    first = login(client)
    second = refresh(client, first["refresh_token"]).json()

    body = me(client, second["token"]).json()
    assert body["username"] == "ming"


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c"])
def test_access_token_garbage_is_401(client, bad):
    register(client)
    assert me(client, bad).status_code == 401


def test_manually_signed_expired_access_token_is_401(client, session):
    register(client)
    user = session.exec(select(User).where(User.username == "ming")).first()

    expired = create_token(user.id, TEST_SECRET, ttl_seconds=-1)

    assert me(client, expired).status_code == 401
