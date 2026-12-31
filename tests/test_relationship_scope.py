"""关系归属要覆盖列表、编辑、提议、模型输入、餐饮补充与离线重建。"""

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlmodel import Session, select

from app.ai import vector_store
from app.models import Conversation, Memory, MemoryProposal, Message, SpaceMember
from app.services import chat_service, memory_service, space_service
from app.services.errors import MemoryNotFound, NotSpaceMember, ProposalNotFound
from scripts.migrate_conversation_owner import migrate
from scripts.reindex_memories import reindex
from tests.helpers import FakeModel


def test_legacy_reused_space_hides_untrusted_memories(session, demo, monkeypatch):
    sid, uid = demo["space_a"], demo["ming"]
    start = max(session.exec(select(SpaceMember.joined_at).where(SpaceMember.space_id == sid)))
    valid = Memory(visibility="shared", space_id=sid, created_by=uid, content="当前记录")
    invalid = [
        Memory(space_id=sid, created_by=uid, subject="both", content="旧记录忌口",
               created_at=start - timedelta(days=1)),
        Memory(space_id=sid, created_by=uid, content="旧记录同秒", created_at=start),
        Memory(space_id=sid, created_by=demo["gang"], subject="both", content="旧记录过敏"),
        Memory(space_id=sid, created_by=uid, subject="both", content="旧记录不吃鱼",
               subject_user_id=demo["gang"]),
        Memory(space_id=sid, content="旧记录无作者", subject_user_id=uid),
    ]
    session.add_all([valid, *invalid])
    session.flush()
    proposal = MemoryProposal(space_id=sid, proposed_by=uid, content="旧记录待确认",
                              supersedes_id=invalid[0].id)
    session.add(proposal)
    session.commit()
    monkeypatch.setattr(vector_store, "search", lambda *args: [row.id for row in invalid])
    assert reindex(session) == 1
    assert vector_store.ids_for_space(sid) == {valid.id}
    for viewer in (uid, demo["hong"]):
        assert memory_service.list_memories(session, space_id=sid, user_id=viewer) == [valid]
        for query in ("我们今晚吃什么", "早安", "约会去哪儿玩"):
            prompt = chat_service.build_system_prompt(session, space_id=sid, user_id=viewer, query=query)
            assert valid.content in prompt and "旧记录" not in prompt
    assert not memory_service.list_open_proposals(session, space_id=sid, user_id=uid)
    with pytest.raises(ProposalNotFound):
        memory_service.accept_proposal(session, user_id=uid, proposal_id=proposal.id)
    for row in invalid:
        assert memory_service.find_memory_match(
            session, space_id=sid, content=row.content, user_id=uid, subject="unspecified", category="其他"
        ) == ("new", None)
        with pytest.raises(MemoryNotFound):
            memory_service.update_memory(session, user_id=uid, memory_id=row.id, expected=row.etag, changes={"content": "改写"})
        with pytest.raises(MemoryNotFound):
            memory_service.delete_memory(session, user_id=uid, memory_id=row.id, expected=row.etag)
    sink = []
    memory_service.submit_proposal(session, user_id=uid, space_id=sid, conversation_id=None,
                                   args={"content": "新的内容", "subject": "self",
                                         "supersedes_id": invalid[0].id}, sink=sink)
    assert sink[0]["supersedes_id"] is None and not sink[0]["note"]


def test_invalid_conversation_cannot_supply_proposals_or_memories(session, demo):
    sid, user = demo["space_a"], demo["ming"]
    conversation = Conversation(space_id=sid, created_by=user)
    memory = Memory(space_id=sid, created_by=user, content="隔离标记忌口")
    session.add_all([conversation, memory])
    session.flush()
    pending = MemoryProposal(space_id=sid, proposed_by=user, conversation_id=conversation.id,
                             content="隔离标记提议")
    session.add_all([
        pending,
        Message(conversation_id=conversation.id, role="user", user_id=demo["hong"], content="其他作者"),
        MemoryProposal(space_id=sid, proposed_by=user, conversation_id=conversation.id,
                       content="隔离标记旧提议", memory_id=memory.id, status="accepted"),
    ])
    session.commit()
    pid = pending.id
    for apply in (False, True):
        session.close()
        if apply:
            migrate(session.get_bind(), apply=True, key=Fernet.generate_key())
        assert not memory_service.list_open_proposals(session, user_id=user, space_id=sid)
        assert not memory_service.list_memories(session, user_id=user, space_id=sid)
        assert reindex(session) == 0
        assert "隔离标记" not in chat_service.build_system_prompt(
            session, space_id=sid, user_id=user, query="今晚吃什么"
        )
        for act in (memory_service.accept_proposal, memory_service.dismiss_proposal):
            with pytest.raises(ProposalNotFound):
                act(session, user_id=user, proposal_id=pid)


def test_first_invitation_requires_explicit_sharing_and_archive_revokes_it(session, demo):
    from app.models import User
    owner, partner = User(username="owner"), User(username="partner")
    session.add_all([owner, partner])
    session.commit()
    space = space_service.create_space(session, user_id=owner.id, spacename="共同空间")
    entry = memory_service.add_memory(session, user_id=owner.id, space_id=space.id, content="共享标记")
    space_service.join_space(session, user_id=partner.id, invite_code=space.invite_code)
    assert not memory_service.list_memories(session, user_id=partner.id, space_id=space.id)
    memory_service.update_memory(session, user_id=owner.id, memory_id=entry.id,
                                 expected=entry.etag, changes={"visibility": "shared"})
    assert memory_service.list_memories(session, user_id=partner.id, space_id=space.id) == [entry]
    space_service.leave_space(session, user_id=owner.id, space_id=space.id)
    vector_store.replace_space(space.id, [entry])
    assert reindex(session) == 0
    assert not vector_store.ids_for_space(space.id)


@pytest.mark.parametrize("stream", [False, True])
def test_response_finishing_after_unpair_cannot_modify_archive(session, demo, stream):
    sid, uid = demo["space_a"], demo["ming"]

    class SlowModel(FakeModel):
        def _text_pieces(self):
            with Session(session.get_bind()) as other:
                space_service.leave_space(other, user_id=demo["hong"], space_id=sid)
            yield "迟到的回答"

    args = dict(space_id=sid, user_id=uid, content="模拟消息")
    model = SlowModel([])
    with pytest.raises(NotSpaceMember):
        if stream:
            chat, history = chat_service.prepare_turn(session, **args)
            list(chat_service.stream_reply(conversation=chat, history=history, content=args["content"],
                                           user_id=uid, model=model))
        else:
            chat_service.send_message(session, **args, model=model)
    session.rollback()
    assert not session.exec(select(Message)).all()


@pytest.mark.parametrize("endpoint", ["chat", "chat/stream"])
def test_model_exception_never_logs_or_returns_private_content(
    client, demo, monkeypatch, caplog, endpoint
):
    from tests.test_space_membership import token_of

    class BrokenModel(FakeModel):
        def _text_pieces(self):
            raise RuntimeError("模拟模型错误携带的私聊标记")

    monkeypatch.setattr("app.ai.agent.get_model", lambda: BrokenModel([]))
    r = client.post(f"/api/spaces/{demo['space_a']}/{endpoint}", headers=token_of(demo, "ming"),
                    json={"content": "模拟提问"})
    assert r.status_code == (500 if endpoint == "chat" else 200)
    assert "生成中断" in r.text
    assert "私聊标记" not in r.text + caplog.text


def test_proposal_access_failure_stops_tool_loop_without_returning_details():
    from app.ai import agent

    def revoked(args):
        raise NotSpaceMember("空间失效")

    def unavailable(args):
        raise RuntimeError("数据库参数中的私聊标记")

    with pytest.raises(NotSpaceMember):
        agent._run_one({"name": "propose_memory"}, propose=revoked)
    result = agent._run_one({"name": "propose_memory"}, propose=unavailable)
    assert "提议失败" in result and "私聊标记" not in result
