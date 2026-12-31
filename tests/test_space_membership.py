"""单空间限制、并发加入和原关系封存。"""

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


def new_space(client, session, name: str) -> dict:
    response = client.post(
        "/api/spaces", json={"spacename": name}, headers=make_user(session, name)[1]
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


def test_user_in_a_full_space_cannot_join_another(client, demo, session):
    """gang 已经在满员的 space_b 里；不退出就不能加入别的空间。"""
    space = new_space(client, session, "还有一个位置")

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


def test_leave_archives_old_pair_and_resets_remaining_space(client, demo):
    """hong 退出后：她没有空间，ming 得到空白空间，双方不能再读旧记录。"""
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
    fresh, = client.get("/api/spaces", headers=token_of(demo, "ming")).json()
    assert fresh["id"] != demo["space_a"]
    roster = client.get(
        f"/api/spaces/{fresh['id']}/members", headers=token_of(demo, "ming")
    ).json()
    assert [(row["username"], row["role"]) for row in roster] == [("ming", "owner")]
    messages = client.get(
        f"/api/conversations/{conversation['id']}/messages", headers=token_of(demo, "ming")
    )
    assert messages.status_code == 403
    assert client.get(f"/api/spaces/{fresh['id']}/memories", headers=token_of(demo, "ming")).json() == []


def test_last_member_leaving_retains_history_without_access(client, demo, session):
    user, headers = make_user(session, "lonely")
    space = client.post(
        "/api/spaces", json={"spacename": "一个人的空间"}, headers=headers
    ).json()
    conversation = client.post(
        f"/api/spaces/{space['id']}/conversations",
        json={"title": "保留历史"},
        headers=headers,
    ).json()
    client.post(
        f"/api/spaces/{space['id']}/memories",
        json={"content": "一同封存", "category": "其他"},
        headers=headers,
    )

    response = client.post(f"/api/spaces/{space['id']}/leave", headers=headers)

    assert response.status_code == 204
    assert session.get(CoupleSpace, space["id"]) is not None
    assert session.get(Conversation, conversation["id"]).created_by == user.id
    assert session.exec(select(Memory).where(Memory.space_id == space["id"])).one().content == "一同封存"
    assert join(client, headers, space["invite_code"]).status_code == 404
    assert client.get("/api/spaces", headers=headers).json() == []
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
    target = new_space(client, session, "目标空间")
    first = new_space(client, session, "先待的空间")

    _, headers = make_user(session, "switcher")
    assert join(client, headers, first["invite_code"]).status_code == 201

    blocked = join(client, headers, target["invite_code"])
    assert blocked.status_code == 409
    assert blocked.json()["error"] == "AlreadyInFullSpace"

    assert client.post(f"/api/spaces/{first['id']}/leave", headers=headers).status_code == 204

    joined = join(client, headers, target["invite_code"])
    assert joined.status_code == 201
    assert joined.json()["id"] == target["id"]


def test_single_member_also_occupies_account(client, session, demo):
    first = new_space(client, session, "first")
    mine = token_of(demo, "ming")
    assert client.post("/api/spaces", headers=mine, json={"spacename": "新空间"}).status_code == 409
    assert client.post(f"/api/spaces/{demo['space_a']}/leave", headers=token_of(demo, "hong")).status_code == 204
    assert join(client, mine, first["invite_code"]).status_code == 409
    assert client.post("/api/spaces", headers=mine, json={"spacename": "新空间"}).status_code == 409
    assert join(client, mine, "AAA111").status_code == 404
    fresh, = client.get("/api/spaces", headers=mine).json()
    assert join(client, mine, fresh["invite_code"]).status_code == 200


def test_legacy_multiple_spaces_cannot_pair_again(client, session, demo):
    other = CoupleSpace(spacename="旧空间", invite_code="EXTRA", created_by=demo["ming"])
    session.add(other)
    session.flush()
    session.add(SpaceMember(space_id=other.id, user_id=demo["ming"]))
    session.commit()
    _, headers = make_user(session, "newbie")
    assert join(client, headers, "EXTRA").status_code == 409
    assert len(client.get("/api/spaces", headers=token_of(demo, "ming")).json()) == 2
    assert client.get("/api/spaces", headers=headers).json() == []


def check_parallel_joins(session):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlmodel import Session
    from app.services import space_service

    engine = session.get_bind()
    users = [User(username=name) for name in ("first", "second", "new")]
    session.add_all(users)
    session.commit()
    first, second, new = [user.id for user in users]
    codes = [space_service.create_space(session, user_id=uid, spacename="测试").invite_code
             for uid in (first, second)]
    session.commit()
    start = Barrier(2, timeout=10)

    def join_once(code):
        with Session(engine) as db:
            start.wait()
            try:
                space_service.join_space(db, user_id=new, invite_code=code)
            except space_service.AlreadyInFullSpace:
                return False
            return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(join_once, codes)) == 1
    assert len(space_service.list_my_spaces(session, user_id=new)) == 1


def test_parallel_joins(session):
    check_parallel_joins(session)


def test_legacy_single_invitation_is_disabled_until_recreated(client, session, demo):
    """模拟旧版只移除退出者、遗留原码的单人空间。"""
    sid = demo["space_a"]
    former = session.exec(select(SpaceMember).where(
        SpaceMember.space_id == sid, SpaceMember.user_id == demo["hong"]
    )).one()
    session.delete(former)
    session.commit()
    remaining, departed = token_of(demo, "ming"), token_of(demo, "hong")
    assert client.get("/api/spaces", headers=remaining).json()[0]["invite_code"] == ""
    assert client.get(f"/api/spaces/{sid}", headers=remaining).json()["invite_code"] == ""
    assert join(client, departed, "AAA111").status_code == 404
    assert client.post(f"/api/spaces/{sid}/leave", headers=remaining).status_code == 204
    fresh = client.post("/api/spaces", headers=remaining, json={"spacename": "新空间"}).json()
    assert join(client, departed, fresh["invite_code"]).status_code == 201


def test_invite_collision_rolls_back_the_whole_archive(session, demo, monkeypatch):
    import pytest
    from sqlalchemy.exc import IntegrityError
    from app.models import SpaceLifecycle
    from app.services import space_service

    sid = demo["space_a"]
    monkeypatch.setattr(space_service, "_new_invite_code", lambda: "AAA111")
    with pytest.raises(IntegrityError):
        space_service.leave_space(session, user_id=demo["hong"], space_id=sid)
    assert session.get(SpaceLifecycle, sid) is None
    assert space_service.count_members(session, space_id=sid) == 2
    assert len(session.exec(select(CoupleSpace)).all()) == 2
