"""消息要记下「是谁说的」（2026-11-22 · 移动端收尾 A 块）。

两个人共用一个空间时，`messages` 表只有 role 的话，对方说的话在界面上
和「我说的」长得一模一样——这是移动端能真正给两个人用之前必须补的一列。

这篇守四件事：
  ① 用户那句带 user_id，AI 那句没有（AI 不是某个人说的）
  ② 一次性接口和流式接口**都**要写进去（两条路径各有一套落库代码）
  ③ 接口把 user_id 返回出去 —— 前端拿不到就还是分不清
  ④ 两个人轮流说，各自的行各归各

另外附一条 `/auth/me`：前端要知道「我是谁」才比得出来。
"""

from sqlmodel import select

from app.models import Conversation, Message
from app.security import create_token

from tests.helpers import TEST_SECRET, auth, delete_user_cascade, make_stream


def headers_for(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def use_fake_model(monkeypatch, pieces):
    """只换造模型客户端这一处，run_tools / save_reply / 路由全是真代码。"""
    factory = make_stream(pieces)
    monkeypatch.setattr("app.ai.agent.get_model", lambda: factory)
    return factory


def post_chat(client, demo, who: str, content: str, space: str = "space_a"):
    return client.post(
        f"/api/spaces/{demo[space]}/chat",
        json={"content": content},
        headers=headers_for(demo, who),
    )


def stream_chat(client, demo, who: str, content: str, space: str = "space_a"):
    with client.stream(
        "POST",
        f"/api/spaces/{demo[space]}/chat/stream",
        json={"content": content},
        headers=headers_for(demo, who),
    ) as response:
        return response.status_code, "".join(response.iter_text())


def saved(session):
    return session.exec(select(Message).order_by(Message.id)).all()


# ── 落库 ──────────────────────────────────────────────────────


def test_one_shot_saves_sender_for_the_user_line_only(client, demo, session, monkeypatch):
    use_fake_model(monkeypatch, ["好的"])

    post_chat(client, demo, "hong", "我不吃香菜")

    rows = saved(session)
    assert [(row.role, row.user_id) for row in rows] == [
        ("user", demo["hong"]),
        ("assistant", None),
    ]


def test_stream_saves_sender_too(client, demo, session, monkeypatch):
    """流式是另一条落库路径（stream_reply），漏掉 user_id 只有这里会红。"""
    use_fake_model(monkeypatch, ["记得", "了"])

    status, body = stream_chat(client, demo, "ming", "她不吃香菜")

    assert status == 200
    assert "done" in body
    rows = saved(session)
    assert [(row.role, row.user_id) for row in rows] == [
        ("user", demo["ming"]),
        ("assistant", None),
    ]


def test_two_members_are_told_apart(client, demo, session, monkeypatch):
    """小明说一句、小红说一句：两行的 user_id 必须是不同的人。

    这一条用「谁都说了一句」而不是「只有一个人写」，因为只写一句话时
    「两个字段都填同一个 id」这种错误写法也过得去。
    """
    use_fake_model(monkeypatch, ["嗯"])

    post_chat(client, demo, "ming", "今晚吃什么")
    post_chat(client, demo, "hong", "不吃香菜")

    user_rows = [row for row in saved(session) if row.role == "user"]
    assert [row.user_id for row in user_rows] == [demo["ming"], demo["hong"]]


# ── 接口 ──────────────────────────────────────────────────────


def test_history_exposes_user_id_only_to_the_owner(client, demo, session, monkeypatch):
    use_fake_model(monkeypatch, ["好"])
    post_chat(client, demo, "hong", "纪念日是 3 月 2 日")

    conversation = session.exec(select(Conversation)).first()
    own = client.get(
        f"/api/conversations/{conversation.id}/messages",
        headers=headers_for(demo, "hong"),
    )
    assert own.status_code == 200
    body = own.json()
    assert body["items"][0]["role"] == "user"
    assert body["items"][0]["user_id"] == demo["hong"]
    assert body["items"][1]["user_id"] is None, "AI 那条不该挂在某个人名下"

    hidden = client.get(
        f"/api/conversations/{conversation.id}/messages",
        headers=headers_for(demo, "ming"),
    )
    assert hidden.status_code == 404


# ── /auth/me ─────────────────────────────────────────────────


def test_me_returns_current_user(client, demo):
    body = client.get("/api/auth/me", headers=headers_for(demo, "ming")).json()

    assert body["id"] == demo["ming"]
    assert body["username"] == "ming"
    assert body["display_name"] == "小明"


def test_me_without_token_is_401(client):
    assert client.get("/api/auth/me").status_code == 401


def test_me_never_leaks_password_hash(client, demo):
    body = client.get("/api/auth/me", headers=headers_for(demo, "ming")).json()

    assert "password_hash" not in body
    assert set(body) == {
        "id",
        "username",
        "display_name",
        "phone",
        "avatar",
        "birthday",
        "hobbies",
        "gender",
        "area",
    }


def test_me_after_user_is_gone_is_401(client, demo, session):
    """token 还没过期、人已经没了：回 401 让客户端回登录页，
    而不是拿着一个指向空气的身份继续请求。"""
    token = create_token(demo["lan"], TEST_SECRET)
    delete_user_cascade(session, demo["lan"])

    assert client.get("/api/auth/me", headers=auth(token)).status_code == 401


def test_me_is_usable_by_the_client_to_label_messages(client, demo, monkeypatch):
    """端到端一遍：/me 拿到的 id 和消息里的 user_id 能对上。

    这条不测新代码，测的是「两边用的是同一个 id 口径」——前端就是靠
    `message.user_id === me.id` 决定气泡放左还是放右的。
    """
    use_fake_model(monkeypatch, ["好"])
    post_chat(client, demo, "ming", "早")

    me = client.get("/api/auth/me", headers=headers_for(demo, "ming")).json()
    conversation = client.get(
        f"/api/spaces/{demo['space_a']}/conversations", headers=headers_for(demo, "ming")
    ).json()[0]
    items = client.get(
        f"/api/conversations/{conversation['id']}/messages",
        headers=headers_for(demo, "ming"),
    ).json()["items"]

    assert [item["user_id"] == me["id"] for item in items] == [True, False]
