"""迁移执行前，旧会话的归属异常也不能泄漏标题、消息、地点或模型输入。"""

import pytest
from sqlmodel import select

from app.models import (
    Conversation, ConversationQuarantine, MemoryProposal, Message, MessagePlaces, SpaceMember, User,
)
from app.security import create_token
from app.services.chat_service import MAX_HISTORY_MESSAGES, prepare_turn, stream_reply
from app.services.errors import ConversationNotFound, NotSpaceMember
from app.services.space_service import list_messages
from tests.helpers import TEST_SECRET, FakeModel, auth, describe


def _history(session, demo, authors, *, owner="ming", marker="仅限旧会话"):
    chat = Conversation(
        space_id=demo["space_a"], created_by=demo.get(owner), title=f"{marker}标题"
    )
    session.add(chat)
    session.flush()
    for author in authors:
        session.add(Message(
            conversation_id=chat.id, role="user", content=f"{marker}正文", user_id=demo.get(author)
        ))
    reply = Message(conversation_id=chat.id, role="assistant", content=f"{marker}回答")
    session.add(reply)
    session.flush()
    session.add(MessagePlaces(message_id=reply.id, payload=[{"name": f"{marker}地点"}]))
    session.commit()
    return chat.id


@pytest.mark.parametrize(("owner", "authors"), [
    ("ming", ["ming", "hong"]),
    ("ming", ["ming", None]),
    ("ming", [None]),
    ("ming", ["hong"]),
    ("ming", []),  # 仅助手回复，没有任何可核实的用户发言
    (None, ["ming"]),
])
def test_untrusted_history_never_reaches_either_member(
    client, demo, session, monkeypatch, caplog, owner, authors
):
    cid = _history(session, demo, authors, owner=owner)
    model = FakeModel(["不应被调用"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    path = f"/api/spaces/{demo['space_a']}"
    for who in ("ming", "hong"):
        headers = auth(create_token(demo[who], TEST_SECRET))
        listing = client.get(f"{path}/conversations", headers=headers)
        assert listing.status_code == 200 and listing.json() == []
        page = client.get(f"/api/conversations/{cid}/messages?latest=true", headers=headers)
        assert page.status_code == 404 and "仅限旧会话" not in page.text
        for endpoint in ("chat", "chat/stream"):
            result = client.post(
                f"{path}/{endpoint}", headers=headers,
                json={"conversation_id": cid, "content": "接着说"},
            )
            assert result.status_code == 404
            assert result.json()["error"] == "ConversationNotFound"
            assert "仅限旧会话" not in result.text
    assert not model.calls
    assert "仅限旧会话" not in caplog.text


@pytest.mark.parametrize("endpoint", ["chat", "chat/stream"])
@pytest.mark.parametrize("has_older", [False, True])
def test_implicit_resume_checks_authors_outside_history_window(
    client, demo, session, monkeypatch, endpoint, has_older
):
    older = _history(session, demo, ["ming"], marker="可见记录") if has_older else None
    cid = _history(session, demo, ["hong"] + ["ming"] * (MAX_HISTORY_MESSAGES + 1))
    model = FakeModel(["继续"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    result = client.post(
        f"/api/spaces/{demo['space_a']}/{endpoint}",
        headers=auth(create_token(demo["ming"], TEST_SECRET)),
        json={"content": "接着说"},
    )
    assert result.status_code == 200
    assert "仅限旧会话" not in describe(model.calls[0])
    assert ("可见记录" in describe(model.calls[0])) is has_older
    resumed = session.exec(select(Message.conversation_id).where(Message.content == "接着说")).one()
    assert resumed != cid
    if has_older:
        assert resumed == older
    assert list_messages(session, cid, user_id=demo["ming"], limit=1) == []


def test_history_requires_the_owner_in_the_matching_space(session, demo):
    cid = _history(session, demo, ["ming"])
    assert list_messages(session, cid) == []
    assert list_messages(session, cid, user_id=demo["hong"]) == []
    assert list_messages(session, cid, user_id=demo["ming"], space_id=demo["space_b"]) == []
    assert len(list_messages(session, cid, user_id=demo["ming"], space_id=demo["space_a"])) == 2


def test_placeholder_account_id_is_not_a_known_author(session, demo):
    session.add(User(id=-1, username="legacy"))
    session.flush()
    session.add(SpaceMember(user_id=-1, space_id=demo["space_a"]))
    cid = _history(session, {**demo, "legacy": -1}, ["legacy"], owner="legacy")
    assert list_messages(session, cid, user_id=-1) == []


def test_mismatched_proposal_blocks_the_conversation(client, session, demo):
    cid = _history(session, demo, ["ming"])
    session.add(MemoryProposal(
        conversation_id=cid, proposed_by=demo["hong"], space_id=demo["space_a"], content="旧提议"
    ))
    session.commit()
    result = client.get(
        f"/api/conversations/{cid}/messages", headers=auth(create_token(demo["ming"], TEST_SECRET)),
    )
    assert result.status_code == 404


@pytest.mark.parametrize("role,author", [
    ("assistant", "hong"), ("unknown", None), ("USER", "ming"), ("user ", "ming"),
])
def test_unexpected_message_shape_blocks_the_whole_history(session, demo, role, author):
    cid = _history(session, demo, ["ming"])
    session.add(Message(
        conversation_id=cid, role=role, user_id=demo.get(author), content="异常发言"
    ))
    session.commit()
    assert list_messages(session, cid, user_id=demo["ming"]) == []


def test_quarantine_cannot_be_undone_by_reassigning_the_owner(client, session, demo):
    cid = _history(session, demo, ["ming"])
    # 模拟回填了主表全部明文和作者，却未解除隔离标记的不完整恢复。
    session.add(ConversationQuarantine(conversation_id=cid, reason="unknown", ciphertext="stub"))
    session.commit()
    headers = auth(create_token(demo["ming"], TEST_SECRET))
    result = client.get(f"/api/conversations/{cid}/messages", headers=headers)
    assert result.status_code == 404
    assert list_messages(session, cid, user_id=demo["ming"]) == []


@pytest.mark.parametrize("error", [ConversationNotFound, NotSpaceMember])
def test_stream_rechecks_access_after_preparation(session, demo, error):
    uid, sid = demo["ming"], demo["space_a"]
    cid = _history(session, demo, ["ming"])
    chat, history = prepare_turn(
        session, user_id=uid, space_id=sid, content="接着说", conversation_id=cid
    )
    assert "仅限旧会话" in describe(history)
    # 在请求线程准备完历史、流式工作线程真正启动之前，模拟成员退出或归属冲突。
    if error is NotSpaceMember:
        session.delete(session.exec(select(SpaceMember).where(
            SpaceMember.space_id == sid, SpaceMember.user_id == uid
        )).one())
    else:
        session.add(Message(
            conversation_id=cid, user_id=demo["hong"], role="user", content="其他作者"
        ))
    session.commit()
    model = FakeModel(["不应被调用"])
    with pytest.raises(error):
        list(stream_reply(
            conversation=chat, user_id=uid, history=history, content="接着说", model=model
        ))
    assert not model.calls
    assert list_messages(session, cid, user_id=uid, space_id=sid) == []
