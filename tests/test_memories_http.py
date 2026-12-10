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
        json={"content": content, "category": category},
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
    memory_id = add(client, demo, "hong").json()["id"]

    r = client.delete(f"/api/memories/{memory_id}", headers=headers_for(demo, "hong"))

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
        json={"content": "不吃香菜", "category": "饮食", "subject": "self"},
        headers=headers_for(demo, "ming"),
    )
    assert created.status_code == 201
    assert created.json()["about"] == "关于你（小明）"

    listed = memories(client, demo, "hong").json()
    assert listed[0]["about"] == "关于对方（小明）"
    assert listed[0]["content"] == "不吃香菜"


def test_partner_can_update_memory_non_member_cannot(client, demo):
    memory_id = add(client, demo, "ming", content="我不吃香菜").json()["id"]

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
    assert updated.status_code == 200
    assert updated.json()["content"] == "我现在吃香菜了"
    assert updated.json()["about"] == "关于你（小红）"
