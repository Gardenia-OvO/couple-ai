"""长期记忆接口的 HTTP 契约（第五天 · B 块）。

三条边界比三条快乐路径更值得守：
  ① 不是空间成员 → 403（读和写都要）
  ② 是成员，但删别人记的 → 403（产品决策：记忆属于关系，但删的责任属于记录者）
  ③ 记忆不存在 → 404
"""

from app.security import create_token

from tests.helpers import TEST_SECRET, auth


def headers_for(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def add(client, demo, who: str, space: str = "space_a", content: str = "我不吃香菜", category: str = "饮食"):
    return client.post(
        f"/api/spaces/{demo[space]}/memories",
        json={"content": content, "category": category, "visibility": "shared"},
        headers=headers_for(demo, who),
    )


def memories(client, demo, who: str, space: str = "space_a"):
    return client.get(f"/api/spaces/{demo[space]}/memories", headers=headers_for(demo, who))


# ── 记 ────────────────────────────────────────────────────────


def test_add_returns_201_and_shape(client, demo):
    r = add(client, demo, "hong")

    assert r.status_code == 201
    body = r.json()
    assert set(body) == {
        "etag",
        "visibility",
        "id",
        "content",
        "category",
        "created_by",
        "created_at",
        "subject",
        "subject_user_id",
        "about",
    }
    assert body["subject"] == "unspecified"
    assert body["about"] == "未指定是关于谁"
    assert body["content"] == "我不吃香菜"
    assert body["created_by"] == demo["hong"]


def test_category_has_default(client, demo):
    r = client.post(
        f"/api/spaces/{demo['space_a']}/memories",
        json={"content": "纪念日是 3 月 2 日"},
        headers=headers_for(demo, "hong"),
    )
    assert r.status_code == 201
    assert r.json()["category"] == "其他"


def test_non_member_cannot_write(client, demo):
    """小刚不在 space_a，但 space_a 是真实存在的 → 403，不是 404。"""
    assert add(client, demo, "gang").status_code == 403


# ── 看 ────────────────────────────────────────────────────────


def test_list_is_newest_first(client, demo):
    add(client, demo, "hong", content="第一条")
    add(client, demo, "ming", content="第二条")

    body = memories(client, demo, "ming").json()

    assert [m["content"] for m in body] == ["第二条", "第一条"]


def test_list_is_space_scoped(client, demo):
    add(client, demo, "hong", space="space_a", content="A 的记忆")
    add(client, demo, "gang", space="space_b", content="B 的记忆")

    body = memories(client, demo, "ming", space="space_a").json()

    assert [m["content"] for m in body] == ["A 的记忆"]


def test_non_member_cannot_read(client, demo):
    assert memories(client, demo, "gang").status_code == 403


# ── 删 ────────────────────────────────────────────────────────


def test_delete_own_memory(client, demo):
    row = add(client, demo, "hong").json()
    memory_id = row["id"]

    r = client.delete(f"/api/memories/{memory_id}", headers={**headers_for(demo, "hong"), "If-Match": row["etag"]})

    assert r.status_code == 204
    assert memories(client, demo, "hong").json() == []


def test_cannot_delete_partner_memory(client, demo):
    """小红记的忌口，小明删不掉 —— 这是产品决策，不是技术默认。"""
    memory_id = add(client, demo, "hong", content="我不吃香菜").json()["id"]

    r = client.delete(f"/api/memories/{memory_id}", headers=headers_for(demo, "ming"))

    assert r.status_code == 403
    assert [m["content"] for m in memories(client, demo, "ming").json()] == ["我不吃香菜"]


def test_non_member_cannot_delete(client, demo):
    memory_id = add(client, demo, "hong").json()["id"]

    r = client.delete(f"/api/memories/{memory_id}", headers=headers_for(demo, "gang"))

    assert r.status_code == 403


def test_delete_missing_memory_404(client, demo):
    r = client.delete("/api/memories/999999", headers=headers_for(demo, "ming"))
    assert r.status_code == 404


def test_subject_is_relative_to_the_reader(client, demo):
    """小明记下「关于我」，小红打开同一条时要看到「关于对方」。"""
    created = client.post(
        f"/api/spaces/{demo['space_a']}/memories",
        json={"content": "不吃香菜", "category": "饮食", "subject": "self", "visibility": "shared"},
        headers=headers_for(demo, "ming"),
    )
    assert created.status_code == 201
    assert created.json()["about"] == "关于你（小明）"

    listed = memories(client, demo, "hong").json()
    assert listed[0]["about"] == "关于对方（小明）"
    assert listed[0]["content"] == "不吃香菜"


def test_only_author_can_update_memory(client, demo):
    row = add(client, demo, "ming", content="我不吃香菜").json()
    memory_id = row["id"]

    denied = client.patch(
        f"/api/memories/{memory_id}",
        json={"content": "我现在吃香菜了"},
        headers=headers_for(demo, "gang"),
    )
    assert denied.status_code == 403

    updated = client.patch(
        f"/api/memories/{memory_id}",
        json={"content": "我现在吃香菜了", "subject": "self"},
        headers=headers_for(demo, "hong"),
    )
    assert updated.status_code == 403
    assert updated.json()["error"] == "NotMemoryOwner"
    assert memories(client, demo, "ming").json()[0]["content"] == "我不吃香菜"
    saved = client.patch(
        f"/api/memories/{memory_id}", json={"content": "我现在吃香菜了", "subject": "self"},
        headers={**headers_for(demo, "ming"), "If-Match": row["etag"]},
    )
    assert saved.status_code == 200
    assert saved.json()["content"] == "我现在吃香菜了"
    assert saved.json()["about"] == "关于你（小明）"


def test_repairing_never_reuses_previous_relationship(client, demo, session, monkeypatch, caplog):
    """双方都有记录，换人或原人重新配对都不能继承旧空间。"""
    from sqlmodel import select

    from app.ai import vector_store
    from app.models import Memory, SpaceLifecycle, User
    from app.services.memory_service import retrieve_memories, submit_proposal
    from tests.helpers import FakeModel, describe

    newcomer = User(username="new_partner")
    session.add(newcomer)
    session.commit()
    a, b = headers_for(demo, "ming"), headers_for(demo, "hong")
    c = auth(create_token(newcomer.id, TEST_SECRET))
    sid = demo["space_a"]
    base = f"/api/spaces/{sid}"
    old_code = "AAA111"  # 旧库原码不再出现在响应里
    assert client.get(f"{base}/memories", headers=c).status_code == 403
    assert client.patch(base, headers=a, json={
        "spacename": "旧关系资料", "description": "旧关系简介", "anniversary": "2022-02-03",
    }).status_code == 200
    ids = []
    for i, (actor, subject) in enumerate(((b, "self"), (b, "both"), (a, "both"), (a, "partner"))):
        r = client.post(f"{base}/memories", headers=actor, json={
            "visibility": "shared", "content": f"旧关系{i}不吃芒果", "subject": subject, "category": "饮食",
        })
        assert r.status_code == 201
        ids.append(r.json()["id"])
    box = []
    submit_proposal(session, space_id=sid, user_id=demo["ming"], conversation_id=None,
                    args={"content": "旧关系待确认", "subject": "both"}, sink=box)
    assert len(retrieve_memories(session, space_id=sid, viewer_id=demo["ming"], query="芒果")) == 4
    assert client.post(f"{base}/leave", headers=b).status_code == 204
    assert client.get("/api/spaces", headers=b).json() == []
    for actor in (a, b, c):
        assert client.get(f"{base}/memories", headers=actor).status_code == 403
        assert client.post("/api/spaces/join", headers=actor,
                           json={"invite_code": old_code}).status_code == 404
    assert not vector_store.ids_for_space(sid)
    fresh, = client.get("/api/spaces", headers=a).json()
    assert fresh["id"] != sid and fresh["invite_code"] != old_code
    assert "旧关系" not in str(fresh) and not fresh["anniversary"]
    joined = client.post("/api/spaces/join", headers=c, json={"invite_code": fresh["invite_code"]})
    assert joined.status_code == 201
    assert joined.json()["id"] == fresh["id"]
    path = f"/api/spaces/{fresh['id']}"
    assert not retrieve_memories(session, space_id=sid, viewer_id=demo["ming"], query="芒果")
    assert not vector_store.ids_for_space(sid)
    for actor in (a, c):
        for suffix in ("memories", "memory-proposals", "conversations"):
            assert client.get(f"{path}/{suffix}", headers=actor).json() == []
        assert client.patch(f"/api/memories/{ids[0]}", headers=actor,
                            json={"content": "改写"}).status_code in (403, 404)
        assert client.delete(f"/api/memories/{ids[2]}", headers=actor).status_code in (403, 404)
        assert client.post(f"/api/memory-proposals/{box[0]['id']}/accept",
                           headers=actor).status_code in (403, 404)

    current = client.post(f"{path}/memories", headers=a,
                          json={"visibility": "shared", "content": "新关系不吃山药", "subject": "both"}).json()
    model = FakeModel(["好的"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    monkeypatch.setattr(vector_store, "search", lambda *args: ids)  # 索引仍返回归档 ID
    monkeypatch.setattr("app.ai.places.map_ak", lambda: "")
    for actor in (c, a):
        for endpoint, question in (("chat", "记得什么"), ("chat/stream", "我们今晚吃什么")):
            response = client.post(f"{path}/{endpoint}", headers=actor, json={"content": question})
            assert response.status_code == 200 and "error" not in response.text
            sent = describe(model.calls[-1])
            assert "旧关系" not in sent and "2022-02-03" not in sent
            assert current["content"] in sent
    assert "旧关系" not in caplog.text
    assert len(session.exec(select(Memory).where(Memory.space_id == sid)).all()) == 4
    archive = session.get(SpaceLifecycle, sid)
    assert {m["user_id"] for m in archive.archived_members} == {demo["ming"], demo["hong"]}
    assert archive.archived_at is not None
    assert client.post(f"{path}/leave", headers=c).status_code == 204
    newest, = client.get("/api/spaces", headers=a).json()
    assert client.post("/api/spaces/join", headers=b,
                       json={"invite_code": newest["invite_code"]}).status_code == 201
    assert client.get(f"/api/spaces/{newest['id']}/memories", headers=b).json() == []


def test_stale_edit_and_delete_after_update_or_id_reuse(client, demo):
    auth = headers_for(demo, "ming")
    original = add(client, demo, "ming").json()
    url = f"/api/memories/{original['id']}"
    stale = {**auth, "If-Match": original["etag"]}
    latest = client.patch(url, headers=stale, json={"content": "更新后"}).json()
    assert latest["etag"] != original["etag"]
    for reused in (False, True):
        if reused:
            assert client.delete(url, headers={**auth, "If-Match": latest["etag"]}).status_code == 204
            latest = add(client, demo, "ming").json()
            assert latest["id"] == original["id"]
            assert latest["etag"] != original["etag"]
        for headers in (stale, auth, {**auth, "If-Match": "*"}):
            for response in (client.patch(url, headers=headers, json={"content": "旧页面"}),
                             client.delete(url, headers=headers)):
                assert response.status_code == 412
                assert response.json()["error"] == "MemoryConflict"
            assert memories(client, demo, "ming").json() == [latest]
