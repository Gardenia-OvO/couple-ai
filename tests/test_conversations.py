"""会话列表与「新对话」（2026-11-22 · 移动端收尾 B 块）。

移动端之前固定用「第一个空间 + 最近一个会话」，两个人想分话题聊（日常 / 旅行）
只能挤在一个会话里。补齐这块要三个动作：

  ① 新开一个会话            POST /spaces/{id}/conversations
  ② 发消息时点名会话        POST /spaces/{id}/chat 或 /chat/stream 带 conversation_id
  ③ 标题由第一句话补上      建的时候是「新的对话」，说过话之后变成那句话

第 ② 条的安全边界是最要紧的：会话 id 自增，猜起来毫不费力。传一个
**别的空间**的会话 id，必须回 404 —— 既不能写进去，也不能让人用它探测
「这个 id 存不存在」。
"""

from sqlmodel import select

from app.models import Conversation, Message
from app.security import create_token

from tests.helpers import TEST_SECRET, auth, make_stream


def headers_for(demo, who: str) -> dict:
    return auth(create_token(demo[who], TEST_SECRET))


def use_fake_model(monkeypatch, pieces=("好的",)):
    factory = make_stream(list(pieces))
    monkeypatch.setattr("app.ai.agent.get_model", lambda: factory)
    return factory


def new_conversation(client, demo, who: str = "ming", space: str = "space_a", title: str = ""):
    return client.post(
        f"/api/spaces/{demo[space]}/conversations",
        json={"title": title},
        headers=headers_for(demo, who),
    )


def post_chat(client, demo, who: str, content: str, space: str = "space_a", conversation_id=None):
    body = {"content": content}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return client.post(
        f"/api/spaces/{demo[space]}/chat",
        json=body,
        headers=headers_for(demo, who),
    )


def stream_chat(client, demo, who: str, content: str, conversation_id=None):
    body = {"content": content}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    with client.stream(
        "POST",
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json=body,
        headers=headers_for(demo, who),
    ) as response:
        return response.status_code, "".join(response.iter_text())


def conversations(client, demo, who: str = "ming", space: str = "space_a"):
    return client.get(
        f"/api/spaces/{demo[space]}/conversations", headers=headers_for(demo, who)
    )


# ── 建 ────────────────────────────────────────────────────────


def test_create_returns_201_with_placeholder_title(client, demo, session):
    r = new_conversation(client, demo)

    assert r.status_code == 201
    body = r.json()
    assert body["title"] == "新的对话"
    assert body["space_id"] == demo["space_a"]
    assert session.get(Conversation, body["id"]) is not None


def test_create_accepts_a_title(client, demo):
    r = new_conversation(client, demo, title="旅行计划")

    assert r.status_code == 201
    assert r.json()["title"] == "旅行计划"


def test_non_member_cannot_create(client, demo, session):
    """小刚不在 space_a：403，而且一条会话都不许留下。"""
    r = new_conversation(client, demo, who="gang")

    assert r.status_code == 403
    assert session.exec(select(Conversation)).all() == []


def test_create_in_missing_space_is_404(client, demo):
    r = client.post(
        "/api/spaces/9999/conversations",
        json={"title": ""},
        headers=headers_for(demo, "ming"),
    )
    assert r.status_code == 404


def test_empty_new_conversation_is_not_in_the_history(client, demo):
    """建了但没说话：列表里不该出现一条空会话（侧边栏会看到它）。"""
    new_conversation(client, demo, title="旅行计划")

    assert conversations(client, demo).json() == []


def test_new_conversation_appears_after_the_first_message(client, demo, monkeypatch):
    """说过第一句之后才进历史；显式给的标题保持不变。"""
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo, title="旅行计划").json()
    assert conversations(client, demo).json() == []

    post_chat(client, demo, "ming", "下周去青岛", conversation_id=created["id"])

    body = conversations(client, demo).json()
    assert [one["id"] for one in body] == [created["id"]]
    assert body[0]["title"] == "旅行计划"


# ── 点名会话发消息 ────────────────────────────────────────────


def test_chat_writes_into_the_named_conversation(client, demo, session, monkeypatch):
    """先有一个聊过的会话 B，再新开 A，点名写 A：B 一条都不能多。"""
    use_fake_model(monkeypatch)
    post_chat(client, demo, "ming", "旧话题")          # 自动建出「最近」会话 B
    old = session.exec(select(Conversation)).first()

    created = new_conversation(client, demo, title="新话题").json()
    post_chat(client, demo, "ming", "新话题第一句", conversation_id=created["id"])

    def contents(conversation_id: int) -> list[str]:
        return [
            row.content
            for row in session.exec(
                select(Message).where(Message.conversation_id == conversation_id)
            ).all()
        ]

    assert contents(old.id)[0] == "旧话题"
    assert "新话题第一句" not in contents(old.id)
    assert contents(created["id"]) == ["新话题第一句", "好的"]


def test_stream_also_honours_conversation_id(client, demo, session, monkeypatch):
    use_fake_model(monkeypatch, ["流", "式"])
    created = new_conversation(client, demo, title="流式话题").json()

    status, body = stream_chat(client, demo, "ming", "第一句", conversation_id=created["id"])

    assert status == 200
    assert "done" in body
    rows = session.exec(
        select(Message).where(Message.conversation_id == created["id"])
    ).all()
    assert [(row.role, row.content) for row in rows] == [
        ("user", "第一句"),
        ("assistant", "流式"),
    ]


def test_conversation_from_another_space_is_404(client, demo, session, monkeypatch):
    """拿 space_b 的会话 id 往 space_a 写：404，不能写进去。

    space_b 里先造一条真实会话（小刚说的），这样 id 一定存在——
    否则「404 因为不存在」和「404 因为不匹配」就分不开了。
    """
    use_fake_model(monkeypatch)
    post_chat(client, demo, "gang", "小刚的话", space="space_b")
    foreign = session.exec(select(Conversation).where(Conversation.space_id == demo["space_b"])).first()

    r = post_chat(client, demo, "ming", "想写进去", conversation_id=foreign.id)

    assert r.status_code == 404
    assert r.json()["error"] == "ConversationNotFound"
    assert [row.content for row in session.exec(select(Message)).all()] == ["小刚的话", "好的"]


def test_missing_conversation_is_404(client, demo, monkeypatch):
    use_fake_model(monkeypatch)
    r = post_chat(client, demo, "ming", "你好", conversation_id=99999)

    assert r.status_code == 404
    assert r.json()["error"] == "ConversationNotFound"


def test_stream_rejects_foreign_conversation_before_streaming(client, demo, session, monkeypatch):
    """拒绝必须发生在流开始之前：404 + JSON，不是 200 + 断流。"""
    use_fake_model(monkeypatch)
    post_chat(client, demo, "gang", "小刚的话", space="space_b")
    foreign = session.exec(select(Conversation).where(Conversation.space_id == demo["space_b"])).first()

    with client.stream(
        "POST",
        f"/api/spaces/{demo['space_a']}/chat/stream",
        json={"content": "你好", "conversation_id": foreign.id},
        headers=headers_for(demo, "ming"),
    ) as response:
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")


# ── 标题 ──────────────────────────────────────────────────────


def test_first_message_seeds_the_title(client, demo, monkeypatch):
    """建的时候叫「新的对话」，说过话之后列表里应该看到那句话。"""
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo).json()

    post_chat(client, demo, "ming", "下周去青岛玩吧", conversation_id=created["id"])

    body = conversations(client, demo).json()
    assert body[0]["id"] == created["id"]
    assert body[0]["title"] == "下周去青岛玩吧"


def test_title_is_capped_at_twenty_chars(client, demo, monkeypatch):
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo).json()
    long_line = "我们在一起的第一百天应该去吃点什么好呢"

    post_chat(client, demo, "ming", long_line, conversation_id=created["id"])

    assert conversations(client, demo).json()[0]["title"] == long_line[:20]


def test_explicit_title_is_not_overwritten(client, demo, monkeypatch):
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo, title="旅行计划").json()

    post_chat(client, demo, "ming", "第一句话", conversation_id=created["id"])

    assert conversations(client, demo).json()[0]["title"] == "旅行计划"


def test_second_message_does_not_change_the_title(client, demo, monkeypatch):
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo).json()
    post_chat(client, demo, "ming", "第一句", conversation_id=created["id"])
    post_chat(client, demo, "ming", "第二句", conversation_id=created["id"])

    assert conversations(client, demo).json()[0]["title"] == "第一句"


def test_partner_cannot_see_or_continue_a_private_chat(client, demo, monkeypatch):
    """小明的对话对小红按不存在处理：列表里没有，点名读写都是 404。"""
    use_fake_model(monkeypatch)
    created = new_conversation(client, demo, who="ming", title="只给小明").json()
    post_chat(client, demo, "ming", "这句只有我能看见", conversation_id=created["id"])

    listed = conversations(client, demo, who="hong").json()
    assert [item["title"] for item in listed] == []

    hidden = client.get(
        f"/api/conversations/{created['id']}/messages",
        headers=headers_for(demo, "hong"),
    )
    assert hidden.status_code == 404

    continued = post_chat(
        client, demo, "hong", "我想接着说", conversation_id=created["id"]
    )
    assert continued.status_code == 404
