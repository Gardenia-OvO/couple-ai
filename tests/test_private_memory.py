"""三账号、两个空间。断言模型真实收到的上下文，不依赖生成答案。"""

import pytest

from app.ai import vector_store
from app.services import chat_service, memory_service as memory
from app.services.errors import ProposalNotFound
from tests.helpers import FakeModel, describe
from tests.test_memories_http import headers_for
from tests.test_profile_memory_scope import propose


@pytest.mark.parametrize("subject", ["self", "partner", "both", "unspecified"])
def test_subject_does_not_grant_access(client, demo, subject):
    a, b, c = [headers_for(demo, who) for who in ("ming", "hong", "gang")]
    path = f"/api/v2/spaces/{demo['space_a']}/memories"
    payload = {"content": "模拟私人偏好", "subject": subject}
    row = client.post(path, headers=a, json=payload).json()
    assert row["visibility"] == "private"
    assert client.get(path, headers=a).json() == [row]
    assert client.get(path, headers=b).json() == []
    assert client.get(path, headers=c).status_code == 403
    endpoint = f"/api/v2/memories/{row['id']}"
    for actor in (b, c):
        headers = {**actor, "If-Match": row["etag"]}
        assert client.patch(endpoint, headers=headers, json={"visibility": "shared"}).status_code in (403, 404)
        assert client.delete(endpoint, headers=headers).status_code in (403, 404)
    twin = client.post(path, headers=b, json=payload).json()
    assert twin["id"] != row["id"] and twin["created_by"] == demo["hong"]
    assert client.post(path, headers=a, json=dict(payload, visibility="public")).status_code == 422
    shared = client.patch(endpoint, headers={**a, "If-Match": row["etag"]},
                          json={"visibility": "shared"}).json()
    assert shared["etag"] != row["etag"] and shared["visibility"] == "shared"
    assert {r["id"] for r in client.get(path, headers=b).json()} == {row["id"], twin["id"]}
    assert client.patch(endpoint, headers={**a, "If-Match": row["etag"]},
                        json={"visibility": "private"}).status_code == 412
    assert client.patch(endpoint, headers={**a, "If-Match": shared["etag"]},
                        json={"visibility": "private"}).status_code == 200
    assert client.get(path, headers=b).json() == [twin]


def test_proposals_cannot_grant_or_restore_access(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    cards = []
    memory.submit_proposal(session, space_id=sid, user_id=a, conversation_id=None, sink=cards,
                           args=dict(content="私人忌口", category="饮食", subject="both", visibility="shared"))
    assert cards[0]["visibility"] == "private"
    assert not memory.list_memories(session, space_id=sid, user_id=a)
    row, action = memory.accept_proposal(session, user_id=a, proposal_id=cards[0]["id"])
    assert action == "created" and row.visibility == "private"
    forged = propose(session, sid, b, "私人忌口", "both", target=row.id)
    assert forged["supersedes_id"] is None and not forged["note"]
    shared = memory.update_memory(session, user_id=a, memory_id=row.id, expected=row.etag,
                                  changes={"visibility": "shared"})
    pending = propose(session, sid, a, "改变忌口", "both", target=row.id)
    assert pending["visibility"] == "shared" and pending["supersedes_id"] == row.id
    memory.update_memory(session, user_id=a, memory_id=row.id, expected=shared.etag,
                         changes={"visibility": "private"})
    with pytest.raises(ProposalNotFound):
        memory.accept_proposal(session, user_id=a, proposal_id=pending["id"])


@pytest.mark.parametrize("endpoint", ["chat", "chat/stream"])
@pytest.mark.parametrize("question", ["记得什么", "我们今晚吃什么"])
def test_authorized_context_and_stale_index(client, session, demo, monkeypatch, endpoint, question):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    marker = "样例甲不吃木瓜"
    row = memory.add_memory(session, user_id=a, space_id=sid, subject="both", content=marker)
    keep = memory.add_memory(session, user_id=b, space_id=sid, subject="both", content="样例乙喜欢米饭")
    mid, kid = row.id, keep.id
    model = FakeModel(["收到"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    monkeypatch.setattr("app.ai.places.map_ak", lambda: "")
    assert not memory.retrieve_memories(session, space_id=sid, query=question)
    assert not memory.retrieve_memories(session, space_id=sid, viewer_id=demo["gang"], query=question)
    seen = []
    def stale(space, query, k, allowed):
        seen.append(allowed)
        return [mid, mid, 999999]
    monkeypatch.setattr(vector_store, "search", stale)

    def check(who, expected):
        count = len(model.calls)
        response = client.post(f"/api/spaces/{sid}/{endpoint}", headers=headers_for(demo, who),
                               json={"content": question})
        assert response.status_code == 200 and len(model.calls) > count
        sent = describe(model.calls[-1])
        assert (marker in sent) == expected
        assert (mid in seen[-1]) == expected
        if who == "hong":
            assert "样例乙" in sent and kid in seen[-1]

    check("ming", True)
    check("hong", False)
    for scope in ("shared", "private", "shared"):
        row = memory.update_memory(session, user_id=a, memory_id=mid, expected=row.etag,
                                   changes={"visibility": scope})
        check("hong", scope == "shared")
    memory.delete_memory(session, user_id=a, memory_id=mid, expected=row.etag)
    check("hong", False)


def test_revoke_after_prepare_before_stream(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    row = memory.add_memory(session, user_id=a, space_id=sid, visibility="shared",
                            subject="both", content="模拟标记不吃海鲜")
    query = "我们今晚吃什么"
    chat, history = chat_service.prepare_turn(session, space_id=sid, user_id=b, content=query)
    assert "模拟标记" in describe(history)
    memory.update_memory(session, user_id=a, memory_id=row.id, expected=row.etag,
                         changes={"visibility": "private"})
    model = FakeModel(["好的"])
    list(chat_service.stream_reply(conversation=chat, history=history, content=query, user_id=b, model=model))
    assert "模拟标记" not in describe(model.calls[0])


def check_revoke_during_search(engine, sid, a, b, monkeypatch):
    from sqlmodel import Session
    from app.db import chat_engine

    with Session(engine) as writer, Session(chat_engine(engine)) as reader:
        record = memory.add_memory(writer, user_id=a, space_id=sid, subject="both",
                                   visibility="shared", content="检索中撤回不吃木瓜")
        mid, version = record.id, record.etag
        writer.rollback()
        def withdraw(space, query, k, allowed):
            assert mid in allowed
            memory.update_memory(writer, user_id=a, memory_id=mid, expected=version,
                                 changes={"visibility": "private"})
            return [mid]
        monkeypatch.setattr(vector_store, "search", withdraw)
        monkeypatch.setattr(vector_store, "ids_for_space", lambda space: {mid})
        prompt = chat_service.build_system_prompt(reader, space_id=sid, user_id=b, query="我们今晚吃什么")
        assert "检索中撤回" not in prompt
        assert record.visibility == "private"


def test_revoke_during_search(session, demo, monkeypatch):
    check_revoke_during_search(session.get_bind(), demo["space_a"], demo["ming"], demo["hong"], monkeypatch)
