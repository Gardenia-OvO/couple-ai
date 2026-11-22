"""情侣空间的「两个人」上限：满员不能加、退出才能换、最后一人退出删空间。

这是产品规则，不是权限规则：
  · 情侣空间只坐两个人，第三个人进不来（SpaceFull → 409）
  · 自己已经在一个满员空间里，先去「空间资料」退出，才能加入别的（AlreadyInFullSpace → 409）
  · 退出只删自己的成员关系，另一个人的对话和记忆都还在
  · 最后一个人退出时，空间和它的数据一起删掉，不留空壳
"""

from sqlmodel import select

from app.models import Conversation, CoupleSpace, Memory, SpaceMember, User
from app.security import create_token

from tests.helpers import TEST_SECRET, auth


def token_of(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def make_user(session, username: str) -> tuple[User, dict]:
    user = User(username=username, display_name=username)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user, auth(create_token(user.id, TEST_SECRET))


def new_space(client, demo, name: str) -> dict:
    response = client.post(
        "/api/spaces", json={"spacename": name}, headers=token_of(demo, "ming")
    )
    assert response.status_code == 201, response.text
    return response.json()


def join(client, headers, invite_code):
    return client.post("/api/spaces/join", json={"invite_code": invite_code}, headers=headers)


# ── 满员 ─────────────────────────────────────────────────────


def test_third_person_cannot_join_a_full_space(client, demo, session):
    """space_a 已经是 ming + hong；第三个人再进来 → 409。"""
    _, headers = make_user(session, "third")

    response = join(client, headers, "AAA111")

    assert response.status_code == 409
    assert response.json()["error"] == "SpaceFull"


def test_user_in_a_full_space_cannot_join_another(client, demo):
    """gang 已经在满员的 space_b 里；不退出就不能加入别的空间。"""
    space = new_space(client, demo, "还有一个位置")

    response = join(client, token_of(demo, "gang"), space["invite_code"])

    assert response.status_code == 409
    assert response.json()["error"] == "AlreadyInFullSpace"
    assert "退出" in response.json()["detail"]


def test_existing_member_rejoin_is_still_idempotent(client, demo):
    """已经在里面的人再点一次「加入」：200，不因为空间满了而报错。"""
    response = join(client, token_of(demo, "hong"), "AAA111")

    assert response.status_code == 200
    assert response.json()["id"] == demo["space_a"]


# ── 退出 ─────────────────────────────────────────────────────


def test_leave_removes_only_my_membership(client, demo):
    """hong 退出后：她看不到空间；ming 还在，对话和记忆都留着。"""
    conversation = client.post(
        f"/api/spaces/{demo['space_a']}/conversations",
        json={"title": "退不退"},
        headers=token_of(demo, "ming"),
    ).json()
    memory = client.post(
        f"/api/spaces/{demo['space_a']}/memories",
        json={"content": "留着这条", "category": "其他"},
        headers=token_of(demo, "ming"),
    )
    assert memory.status_code == 201

    response = client.post(
        f"/api/spaces/{demo['space_a']}/leave", headers=token_of(demo, "hong")
    )

    assert response.status_code == 204
    assert client.get("/api/spaces", headers=token_of(demo, "hong")).json() == []
    assert [one["id"] for one in client.get("/api/spaces", headers=token_of(demo, "ming")).json()] == [
        demo["space_a"]
    ]

    roster = client.get(
        f"/api/spaces/{demo['space_a']}/members", headers=token_of(demo, "ming")
    ).json()
    assert [one["username"] for one in roster] == ["ming"]

    # 留在空间里的那个人照样能读到旧对话和记忆
    messages = client.get(
        f"/api/conversations/{conversation['id']}/messages", headers=token_of(demo, "ming")
    )
    assert messages.status_code == 200
    rows = client.get(
        f"/api/spaces/{demo['space_a']}/memories", headers=token_of(demo, "ming")
    ).json()
    assert [row["content"] for row in rows] == ["留着这条"]


def test_last_member_leaving_deletes_space_and_data(client, demo, session):
    """最后一个人退出：空间、会话、消息、记忆都不能留成孤儿。"""
    user, headers = make_user(session, "lonely")
    space = client.post(
        "/api/spaces", json={"spacename": "一个人的空间"}, headers=headers
    ).json()
    conversation = client.post(
        f"/api/spaces/{space['id']}/conversations",
        json={"title": "会消失"},
        headers=headers,
    ).json()
    client.post(
        f"/api/spaces/{space['id']}/memories",
        json={"content": "也会消失", "category": "其他"},
        headers=headers,
    )

    response = client.post(f"/api/spaces/{space['id']}/leave", headers=headers)

    assert response.status_code == 204
    assert session.get(CoupleSpace, space["id"]) is None
    assert session.exec(select(Conversation).where(Conversation.id == conversation["id"])).first() is None
    assert session.exec(select(Memory).where(Memory.space_id == space["id"])).all() == []
    assert session.exec(select(SpaceMember).where(SpaceMember.space_id == space["id"])).all() == []


def test_leave_requires_membership(client, demo):
    response = client.post(
        f"/api/spaces/{demo['space_a']}/leave", headers=token_of(demo, "gang")
    )

    assert response.status_code == 403
    assert response.json()["error"] == "NotSpaceMember"


# ── 退出之后才能加入别的空间 ─────────────────────────────────


def test_leave_then_join_another_space(client, demo, session):
    """完整产品路径：加入 A → A 满员 → 加 B 被挡 → 退出 A → 加 B 成功。"""
    target = new_space(client, demo, "目标空间")
    first = new_space(client, demo, "先待的空间")

    _, headers = make_user(session, "switcher")
    assert join(client, headers, first["invite_code"]).status_code == 201

    blocked = join(client, headers, target["invite_code"])
    assert blocked.status_code == 409
    assert blocked.json()["error"] == "AlreadyInFullSpace"

    assert client.post(f"/api/spaces/{first['id']}/leave", headers=headers).status_code == 204

    joined = join(client, headers, target["invite_code"])
    assert joined.status_code == 201
    assert joined.json()["id"] == target["id"]
