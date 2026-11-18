"""空间接口的 HTTP 契约（第五天 A 块）。

补的是哪块洞：scripts/check_spaces.py 直接 import 服务层函数调，于是
「状态码」「不带 token 401」「不存在的空间 404 还是 403」这些**只存在于
路由层和异常处理器里**的东西，一条都没被守到。

token 仍然用 create_token 直接签、不走登录：这里要证明的是「谁能访问什么」，
不是「密码对不对」——那是 test_auth_http.py 的事。
"""

from datetime import timedelta

import pytest

from app.models import Conversation, utcnow
from app.security import create_token

from tests.helpers import TEST_SECRET, auth


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


# ── GET /api/spaces ────────────────────────────────────────────


def test_my_spaces_requires_token(client, demo):
    """没有 Authorization 头 → 401，而不是空列表。

    「返回空列表」是这里最坏的一种失败：客户端以为登录成功了，只是还没有空间。
    """
    r = client.get("/api/spaces")
    assert r.status_code == 401


@pytest.mark.parametrize(
    "who,expected",
    [("ming", "space_a"), ("hong", "space_a"), ("gang", "space_b"), ("lan", "space_b")],
)
def test_my_spaces_returns_only_my_spaces(client, demo, who, expected):
    """每个人只看到自己那一间。

    弄坏方式：把 list_my_spaces 里的 .where(SpaceMember.user_id == user_id) 删掉。
    不会报错，只会让 ming 看见 space_b——而且因为 join 会一行变多行，
    space_a 还会重复出现两次。所以断言的是**完整列表**，不是「包含」。
    """
    r = client.get("/api/spaces", headers=token_of(demo, who))
    assert r.status_code == 200
    assert [space["id"] for space in r.json()] == [demo[expected]]


# ── GET /api/spaces/{id}/conversations ────────────────────────


def test_space_conversations_403_for_outsider(client, demo):
    """小刚的 token 是真的、space_a 是真的，唯一的问题是「他不在这间」→ 403。"""
    r = client.get(f"/api/spaces/{demo['space_a']}/conversations", headers=token_of(demo, "gang"))
    assert r.status_code == 403


def test_space_conversations_404_for_missing_space(client, demo):
    """空间不存在 → 404。和 403 分开，是因为「查不到」和「不给你看」是两件事。"""
    r = client.get("/api/spaces/999999/conversations", headers=token_of(demo, "ming"))
    assert r.status_code == 404


def test_space_conversations_sorted_and_isolated(client, demo, session):
    """最近活跃在前；别的空间的会话一条都不出现。

    排序这一条不是在挑刺：它必须和 get_or_create_conversation 里那句
    order_by 一致，否则「列表里第一个」和「真正会被续写的那个」是两个东西。
    """
    older = Conversation(
        space_id=demo["space_a"],
        created_by=demo["ming"],
        title="昨天聊的",
        updated_at=utcnow() - timedelta(hours=5),
    )
    newer = Conversation(
        space_id=demo["space_a"],
        created_by=demo["hong"],
        title="刚刚聊的",
        updated_at=utcnow(),
    )
    other = Conversation(space_id=demo["space_b"], created_by=demo["gang"], title="别人家的")
    session.add_all([older, newer, other])
    session.commit()

    r = client.get(f"/api/spaces/{demo['space_a']}/conversations", headers=token_of(demo, "ming"))

    assert r.status_code == 200
    assert [conversation["title"] for conversation in r.json()] == ["刚刚聊的", "昨天聊的"]


# ── POST /api/spaces ──────────────────────────────────────────


def test_create_space_makes_creator_owner(client, demo):
    """建空间的返回值要能直接用：8 位邀请码 + 花名册里自己是 owner。

    「建完空间查不到自己」是这条要挡的事故：空间和成员写在两个事务里时，
    中间那个状态一旦被读到，用户就看到一间空屋子。
    """
    r = client.post(
        "/api/spaces",
        json={"spacename": "明明的新家"},
        headers=token_of(demo, "ming"),
    )
    assert r.status_code == 201
    body = r.json()
    assert len(body["invite_code"]) == 8

    roster = client.get(f"/api/spaces/{body['id']}/members", headers=token_of(demo, "ming"))
    assert roster.status_code == 200
    assert [(m["username"], m["role"]) for m in roster.json()] == [("ming", "owner")]


# ── POST /api/spaces/join ─────────────────────────────────────


def test_join_is_idempotent(client, demo):
    """第一次 201，第二次 200，成员表里不会多出一条。

    这个「201 / 200」的判断只在路由层（服务层返回的是 bool），
    所以脚本永远看不到它——它在 HTTP 场景里才会被触发：用户点了两下「加入」。
    """
    headers = token_of(demo, "gang")
    first = client.post("/api/spaces/join", json={"invite_code": "AAA111"}, headers=headers)
    second = client.post("/api/spaces/join", json={"invite_code": "AAA111"}, headers=headers)

    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"] == demo["space_a"]

    roster = client.get(f"/api/spaces/{demo['space_a']}/members", headers=headers).json()
    assert [m["username"] for m in roster] == ["ming", "hong", "gang"]


def test_join_with_invalid_code_404(client, demo):
    """码不对 → 404（InvalidInviteCode）。这条守的是「异常 → 状态码」的映射。"""
    r = client.post("/api/spaces/join", json={"invite_code": "ZZZZZZZZ"}, headers=token_of(demo, "gang"))
    assert r.status_code == 404
