from app.models import Conversation, Message
from app.security import create_token

from tests.helpers import TEST_SECRET, auth


def headers_for(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def make_conversation(session, demo, space: str = "space_a", count: int = 5) -> int:
    """在指定空间里造一个会话，塞 count 条消息，返回会话 id。

    id 顺序 = 入库顺序，所以「先 add 的那条 == 第一页的第一条」。
    """
    creator = "ming" if space == "space_a" else "gang"
    conversation = Conversation(space_id=demo[space], created_by=demo[creator], title="分页")
    session.add(conversation)
    session.commit()
    session.refresh(conversation)      # ← 拿回数据库分配的 id

    # TODO 1：往这个会话里塞 count 条消息，内容依次是 m0, m1, ..., m{count-1}
    #   提示：Message(conversation_id=conversation.id, role="user", content=f"m{i}")
    #        role 没有默认值；循环跑完要 commit，不然 client 走另一个连接读不到。

    for i in range(count):
        session.add(Message(conversation_id=conversation.id, role="user", content=f"m{i}"))
    session.commit()

    return conversation.id


def page(client, conversation_id: int, headers: dict, offset: int, limit: int = 2) -> dict:
    """取一页，顺便断言这个请求本身是成功的（所以只能用在 happy path）。"""
    r = client.get(
        f"/api/conversations/{conversation_id}/messages",
        params={"limit": limit, "offset": offset},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


# ── 主角：翻页 ────────────────────────────────────────────────


def test_pages_cover_all_messages_once(client, session, demo):
    """5 条消息、limit=2 → 三页 2 + 2 + 1，拼起来不漏不重，最后一页 has_more=False。"""
    conversation_id = make_conversation(session, demo)
    headers = headers_for(demo, "ming")

    first = page(client, conversation_id, headers, offset=0)
    second = page(client, conversation_id, headers, offset=2)
    third = page(client, conversation_id, headers, offset=4)

    # has_more 说的是「后面还有没有」，不是「这一页满不满」：
    # 第 3 页只有 1 条（不满 2 条），但后面确实没有了 → False
    assert [first["has_more"], second["has_more"], third["has_more"]] == [True, True, False]

    items = first["items"] + second["items"] + third["items"]

    # 拼接后正文必须正好是 m0..m4，顺序也算 —— 这一条证明「不漏」且「不乱序」
    assert [m["content"] for m in items] == ["m0", "m1", "m2", "m3", "m4"]

    # 去重前后条数一致 —— 这一条证明「不重」
    ids = [m["id"] for m in items]
    assert len(set(ids)) == len(ids) == 5


# ── 下面三条是样板：请求怎么写、状态码怎么断言 ─────────────


def test_other_members_conversation(client, session, demo):
    """会话造在 space_b，ming（space_a 的人）来读。"""
    conversation_id = make_conversation(session, demo, space="space_b", count=1)
    r = client.get(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers_for(demo, "ming"),
    )
    assert r.status_code == 403


def test_missing_conversation(client, session, demo):
    r = client.get("/api/conversations/999999/messages", headers=headers_for(demo, "ming"))
    assert r.status_code == 404


def test_limit_out_of_range(client, session, demo):
    """limit 有上限：一个 limit=10**6 的请求不能变成一次慢查询。"""
    conversation_id = make_conversation(session, demo, count=1)
    headers = headers_for(demo, "ming")

    too_small = client.get(
        f"/api/conversations/{conversation_id}/messages",
        params={"limit": 0},
        headers=headers,
    )
    too_big = client.get(
        f"/api/conversations/{conversation_id}/messages",
        params={"limit": 101},
        headers=headers,
    )
    assert (too_small.status_code, too_big.status_code) == (422, 422)


def test_last_page_exactly_full_is_not_has_more(client, session, demo):
    """4 条消息、limit=2：第二页正好装满 2 条，但后面没有了 → has_more 必须是 False。

    为什么要单独造一个「4 条」的形状：5 条时最后一页只剩 1 条，
    `has_more = len(rows) >= limit` 这种写法和正确写法结果完全一样，抓不住。
    换成「最后一页刚好满」，两种写法才分家。
    """
    conversation_id = make_conversation(session, demo, count=4)
    headers = headers_for(demo, "ming")

    second = page(client, conversation_id, headers, offset=2)

    assert len(second["items"]) == 2
    assert second["has_more"] is False
