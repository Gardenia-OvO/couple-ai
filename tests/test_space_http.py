"""空间接口的 HTTP 契约（第五天 A 块）。

补的是哪块洞：scripts/check_spaces.py 直接 import 服务层函数调，于是
「状态码」「不带 token 401」「不存在的空间 404 还是 403」这些**只存在于
路由层和异常处理器里**的东西，一条都没被守到。

token 仍然用 create_token 直接签、不走登录：这里要证明的是「谁能访问什么」，
不是「密码对不对」——那是 test_auth_http.py 的事。
"""

from datetime import timedelta

import pytest

from app.models import Conversation, Message, User, utcnow
from app.security import create_token

from tests.helpers import TEST_SECRET, auth


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def make_user(session, username: str) -> dict:
    """造一个「还没加入任何空间」的用户，返回它的认证头。

    空间满员规则上线后，demo 里的四个人都在满员空间里，
    再拿他们测「加入」只会撞上 AlreadyInFullSpace。
    """
    user = User(username=username, display_name=username)
    session.add(user)
    session.commit()
    session.refresh(user)
    return auth(create_token(user.id, TEST_SECRET))


def one_seat_space(client, session) -> dict:
    """建一个只有创建者的空间（还差一个人）。"""
    response = client.post(
        "/api/spaces", json={"spacename": "还有一个位置"}, headers=make_user(session, "ming_new")
    )
    assert response.status_code == 201, response.text
    return response.json()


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
        created_by=demo["ming"],
        title="刚刚聊的",
        updated_at=utcnow(),
    )
    partner = Conversation(
        space_id=demo["space_a"],
        created_by=demo["hong"],
        title="小红的私聊",
        updated_at=utcnow(),
    )
    other = Conversation(space_id=demo["space_b"], created_by=demo["gang"], title="别人家的")
    session.add_all([older, newer, partner, other])
    session.commit()

    # 列表只显示「有话的会话」：排序测试也得先把两边都聊上一句
    session.add_all(
        [
            Message(conversation_id=older.id, user_id=demo["ming"], role="user", content="昨天的"),
            Message(conversation_id=newer.id, user_id=demo["ming"], role="user", content="刚刚的"),
            Message(conversation_id=partner.id, user_id=demo["hong"], role="user", content="小红自己的"),
        ]
    )
    session.commit()

    r = client.get(f"/api/spaces/{demo['space_a']}/conversations", headers=token_of(demo, "ming"))

    assert r.status_code == 200
    assert [conversation["title"] for conversation in r.json()] == ["刚刚聊的", "昨天聊的"]
    assert "小红的私聊" not in r.text


# ── POST /api/spaces ──────────────────────────────────────────


def test_create_space_makes_creator_owner(client, session):
    """建空间的返回值要能直接用：8 位邀请码 + 花名册里自己是 owner。

    「建完空间查不到自己」是这条要挡的事故：空间和成员写在两个事务里时，
    中间那个状态一旦被读到，用户就看到一间空屋子。
    """
    headers = make_user(session, "ming")
    r = client.post(
        "/api/spaces",
        json={"spacename": "明明的新家"},
        headers=headers,
    )
    assert r.status_code == 201
    body = r.json()
    assert len(body["invite_code"]) == 8

    roster = client.get(f"/api/spaces/{body['id']}/members", headers=headers)
    assert roster.status_code == 200
    assert [(m["username"], m["role"]) for m in roster.json()] == [("ming", "owner")]


# ── POST /api/spaces/join ─────────────────────────────────────


def test_join_is_idempotent(client, demo, session):
    """第一次 201，第二次 200，成员表里不会多出一条。

    这个「201 / 200」的判断只在路由层（服务层返回的是 bool），
    所以脚本永远看不到它——它在 HTTP 场景里才会被触发：用户点了两下「加入」。
    """
    space = one_seat_space(client, session)
    headers = make_user(session, "newbie")
    first = client.post("/api/spaces/join", json={"invite_code": space["invite_code"]}, headers=headers)
    second = client.post("/api/spaces/join", json={"invite_code": space["invite_code"]}, headers=headers)

    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"] == space["id"]

    roster = client.get(f"/api/spaces/{space['id']}/members", headers=headers).json()
    assert [m["username"] for m in roster] == ["ming_new", "newbie"]


def test_join_with_invalid_code_404(client, demo):
    """码不对 → 404（InvalidInviteCode）。这条守的是「异常 → 状态码」的映射。"""
    r = client.post("/api/spaces/join", json={"invite_code": "ZZZZZZZZ"}, headers=token_of(demo, "gang"))
    assert r.status_code == 404


# ── 从 scripts/check_spaces.py 搬进来的最后 5 条 ─────────────


def test_invite_code_is_human_readable(client, session):
    """邀请码是给人转述的：8 位、只用字母表和数字、不含 0/O/1/I。

    这条守的是 INVITE_ALPHABET 被改坏——它是常量，改坏了不会有任何报错，
    只会让用户收到一串"看起来像 0 其实是 O"的码。
    """
    from app.services.space_service import INVITE_ALPHABET

    r = client.post("/api/spaces", json={"spacename": "可读码"}, headers=make_user(session, "ming"))
    code = r.json()["invite_code"]

    assert len(code) == 8
    assert all(ch in INVITE_ALPHABET for ch in code)
    assert not set(code) & set("0O1I")


def test_joiner_becomes_partner(client, demo, session):
    """新加入的人是 partner，不是 owner。

    注意 demo 夹具建成员时没传 role，默认是 owner —— 所以这里只断言
    "这次加入的那个人"的角色，不去断言整个花名册。
    """
    space = one_seat_space(client, session)
    headers = make_user(session, "newbie")
    client.post("/api/spaces/join", json={"invite_code": space["invite_code"]}, headers=headers)

    roster = client.get(f"/api/spaces/{space['id']}/members", headers=headers).json()
    roles = {m["username"]: m["role"] for m in roster}

    assert roles["newbie"] == "partner"


def test_join_code_is_case_insensitive(client, demo, session):
    """码是手输的，用户不会关心大小写：小写也能进，而且进的是同一个空间。"""
    space = one_seat_space(client, session)
    headers = make_user(session, "newbie")
    r = client.post(
        "/api/spaces/join", json={"invite_code": space["invite_code"].lower()}, headers=headers
    )

    assert r.status_code == 201
    assert r.json()["id"] == space["id"]


def test_members_403_for_outsider(client, demo):
    """花名册里有谁、谁叫什么名字，不该让空间外的人看见。"""
    r = client.get(f"/api/spaces/{demo['space_a']}/members", headers=token_of(demo, "gang"))
    assert r.status_code == 403


def test_create_space_echoes_spacename(client, session):
    """建完直接能用的前提：返回里得有你刚写的那个名字。"""
    r = client.post("/api/spaces", json={"spacename": "明明的新家"}, headers=make_user(session, "ming"))

    assert r.status_code == 201
    assert r.json()["spacename"] == "明明的新家"
