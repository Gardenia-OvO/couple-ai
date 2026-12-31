"""仅用临时库验证缺少关系登记的资料、记忆的实际对象和确认卡片。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlmodel import Session, select

from app.ai import vector_store
from app.models import CoupleSpace, Memory, MemoryProposal, SpaceLifecycle, SpaceMember, User
from app.services import chat_service, memory_service as memories, space_service
from app.services.errors import InvalidProfile, MemoryConflict, ProposalNotFound
from scripts.reindex_memories import reindex
from tests.helpers import FakeModel, describe
from tests.test_space_http import token_of


def propose(db, sid, uid, text, subject="self", category="饮食", target=0):
    cards = []
    memories.submit_proposal(
        db, space_id=sid, user_id=uid, conversation_id=None, sink=cards,
        args=dict(content=text, subject=subject, category=category, supersedes_id=target),
    )
    return cards[0] if cards else None


@pytest.mark.parametrize("solo", [False, True])
def test_legacy_profile_never_returns_old_fields(client, session, demo, monkeypatch, solo):
    sid = demo["space_a"]
    raw = session.get(CoupleSpace, sid)
    raw.spacename, raw.description, raw.anniversary = "旧资料名称", "旧资料简介", "2021-07-18"
    code = raw.invite_code
    if solo:
        session.delete(session.exec(select(SpaceMember).where(
            SpaceMember.space_id == sid, SpaceMember.user_id == demo["hong"]
        )).one())
    session.commit()
    url = f"/api/spaces/{sid}"
    expected = dict(id=sid, spacename="我的空间", anniversary="", description="", invite_code="")
    model = FakeModel(["好的"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    for who in (["ming"] if solo else ["ming", "hong"]):
        headers = token_of(demo, who)
        assert client.get("/api/spaces", headers=headers).json() == [expected]
        assert client.get(url, headers=headers).json() == expected
        assert client.post("/api/spaces/join", headers=headers, json={"invite_code": code}).json() == expected
        for endpoint in ("chat", "chat/stream"):
            response = client.post(f"{url}/{endpoint}", headers=headers, json={"content": "纪念日还有几天"})
            assert response.status_code == 200
            sent = describe(model.calls[-1])
            assert "旧资料" not in sent and "2021-07-18" not in sent
    a, b = token_of(demo, "ming"), token_of(demo, "hong")
    expected["description"] = "重新填写"
    assert client.patch(url, headers=a, json={"description": "重新填写"}).json() == expected
    expected["anniversary"] = "2025-03-04"
    assert client.patch(url, headers=a, json={"anniversary": "2025-03-04"}).json() == expected
    assert client.get(url, headers=a if solo else b).json() == expected
    assert "2025-03-04" in chat_service.build_system_prompt(
        session, user_id=demo["ming"], space_id=sid, query="纪念日"
    )
    session.expire_all()
    assert (raw.spacename, raw.description, raw.anniversary) == ("旧资料名称", "旧资料简介", "2021-07-18")
    assert session.get(SpaceLifecycle, sid) is None
    if solo:
        assert client.post("/api/spaces/join", headers=b, json={"invite_code": code}).status_code == 404


def test_legacy_profile_bound_to_current_roster(session, demo):
    sid, a = demo["space_a"], demo["ming"]
    space_service.update_space(session, user_id=a, space_id=sid, changes={
        "spacename": "旧资料", "anniversary": "2020-01-07", "description": "旧资料",
    })
    # 模拟从旧版恢复成员表，保留成员行主键。
    newcomer = User(username="new-member")
    session.add(newcomer)
    session.flush()
    member = session.exec(select(SpaceMember).where(SpaceMember.user_id == demo["hong"])).one()
    member.user_id = newcomer.id
    session.commit()
    for uid in [a, newcomer.id]:
        profile = space_service.get_space(session, user_id=uid, space_id=sid)
        assert profile.spacename == "我的空间" and not profile.description and not profile.anniversary
        assert not space_service.space_anniversary(session, sid)


def test_manual_and_proposed_duplicates_use_actual_subject_and_category(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    first = memories.add_memory(session, space_id=sid, user_id=a, subject="self", category="饮食", content="不吃辣")
    assert propose(session, sid, a, "不 吃 辣", "self") is None
    for who, subject, category in [(b, "self", "饮食"), (b, "both", "饮食"), (a, "self", "习惯")]:
        card = propose(session, sid, who, "不吃辣", subject, category)
        assert card["supersedes_id"] is None
        row, action = memories.accept_proposal(session, user_id=who, proposal_id=card["id"])
        assert action == "created" and row.id != first.id
        assert (row.created_by, row.subject_user_id, row.subject) == (who, who, subject)
    assert memories.add_memory(session, user_id=a, space_id=sid, category="饮食",
                               content="不 吃辣", subject="self").id == first.id
    assert len(memories.list_memories(session, user_id=b, space_id=sid)) == 2
    assert len(memories.list_memories(session, user_id=a, space_id=sid)) == 2


@pytest.mark.parametrize("who,subject,category", [
    ("hong", "partner", "饮食"), ("hong", "self", "饮食"), ("ming", "partner", "饮食"),
    ("ming", "both", "饮食"), ("ming", "self", "喜好"),
])
def test_explicit_target_does_not_bypass_author_subject_or_category(session, demo, who, subject, category):
    sid, a, actor = demo["space_a"], demo["ming"], demo[who]
    old = memories.add_memory(session, space_id=sid, user_id=a, subject="self", category="饮食", content="不吃花生")
    card = propose(session, sid, actor, "现在吃花生了", subject, category, old.id)
    assert card["supersedes_id"] is None and not card["note"]
    new, action = memories.accept_proposal(session, user_id=actor, proposal_id=card["id"])
    assert action == "created" and new.id != old.id
    assert (old.content, old.created_by, old.subject_user_id, old.subject) == ("不吃花生", a, a, "self")


def test_ambiguous_anchors_not_in_search_or_model(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    with pytest.raises(InvalidProfile):
        memories.add_memory(session, space_id=sid, user_id=a, content="错误", subject="self", subject_user_id=b)
    for subject, anchor in [("self", b), ("partner", None), ("partner", b), ("invalid", a)]:
        session.add(Memory(space_id=sid, created_by=a, subject=subject, subject_user_id=anchor, content="冲突忌口"))
    session.commit()
    assert reindex(session) == 0
    assert not vector_store.ids_for_space(sid)
    for user in [a, b]:
        assert not memories.list_memories(session, user_id=user, space_id=sid)
        assert "冲突忌口" not in chat_service.build_system_prompt(
            session, space_id=sid, user_id=user, query="我们今晚吃什么"
        )
    assert propose(session, sid, a, "冲突忌口", category="其他")


def test_missing_partner_cannot_be_bound_to_a_future_member(session):
    user = User(username="single")
    session.add(user)
    session.commit()
    sid = space_service.create_space(session, user_id=user.id, spacename="新空间").id
    assert not propose(session, sid, user.id, "不吃鱼", "partner")
    with pytest.raises(InvalidProfile):
        memories.add_memory(session, space_id=sid, user_id=user.id, subject="partner", content="不吃鱼")


@pytest.mark.parametrize("at_submit", [False, True])
def test_similar_text_never_becomes_an_unseen_update(session, demo, at_submit):
    sid, uid = demo["space_a"], demo["ming"]
    def write():
        return memories.add_memory(session, space_id=sid, user_id=uid, subject="self",
                                   category="饮食", content="喜欢周末喝咖啡")
    if at_submit:
        old = write()
    card = propose(session, sid, uid, "喜欢周末喝咖啡和茶")
    assert not card["note"] and card["supersedes_id"] is None
    if not at_submit:
        old = write()
    new, action = memories.accept_proposal(session, user_id=uid, proposal_id=card["id"])
    assert action == "created" and old.id != new.id and old.content == "喜欢周末喝咖啡"


@pytest.mark.parametrize("change", ["edit", "delete", "other_card", "tamper", "legacy"])
def test_stale_proposal_never_overwrites_or_recreates(session, demo, change):
    sid, uid = demo["space_a"], demo["ming"]
    row = memories.add_memory(session, space_id=sid, user_id=uid, content="喝咖啡", subject="self", category="饮食")
    if change == "legacy":
        proposal = MemoryProposal(space_id=sid, proposed_by=uid, content="改喝茶", category="饮食",
                                  subject="self", supersedes_id=row.id)
        session.add(proposal)
        session.commit()
        pid = proposal.id
    else:
        card = propose(session, sid, uid, "改喝茶", target=row.id)
        pid = card["id"]
        assert "喝咖啡" in card["note"]
        assert [p.id for p in memories.list_open_proposals(session, space_id=sid, user_id=uid)] == [pid]
    if change == "edit":
        memories.update_memory(session, user_id=uid, memory_id=row.id, expected=row.etag, changes={"content": "喝牛奶"})
    elif change == "delete":
        memories.delete_memory(session, user_id=uid, memory_id=row.id, expected=row.etag)
    elif change == "other_card":
        second = propose(session, sid, uid, "喝牛奶", target=row.id)
        memories.accept_proposal(session, user_id=uid, proposal_id=second["id"])
    elif change == "tamper":
        session.get(MemoryProposal, pid).subject = "partner"
        session.commit()
    assert not memories.list_open_proposals(session, space_id=sid, user_id=uid)
    with pytest.raises((ProposalNotFound, InvalidProfile)):
        memories.accept_proposal(session, user_id=uid, proposal_id=pid)
    assert session.exec(select(Memory.content)).all() == (
        [] if change == "delete" else ["喝牛奶"] if change in ("edit", "other_card") else ["喝咖啡"]
    )


def check_parallel_accept(session, sid, uid):
    card = propose(session, sid, uid, "喜欢清淡")
    engine = session.get_bind()
    start = Barrier(2, timeout=10)
    def accept(_):
        with Session(engine) as db:
            start.wait()
            row, action = memories.accept_proposal(db, user_id=uid, proposal_id=card["id"])
            return row.id, action
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(accept, range(2)))
    assert sorted(action for _, action in outcomes) == ["created", "duplicate"]
    assert len({mid for mid, _ in outcomes}) == 1
    session.expire_all()
    assert len(session.exec(select(Memory)).all()) == 1


def test_concurrent_accept_is_idempotent(session, demo):
    check_parallel_accept(session, demo["space_a"], demo["ming"])


def test_pending_duplicates_reuse_card_but_not_after_target_changed(session, demo):
    sid, a = demo["space_a"], demo["ming"]
    old = memories.add_memory(session, space_id=sid, user_id=a, content="喝茶", category="饮食", subject="self")
    card = propose(session, sid, a, "喝果汁", target=old.id)
    assert propose(session, sid, a, "喝 果汁", target=old.id) == card
    memories.update_memory(session, user_id=a, memory_id=old.id, expected=old.etag, changes={"content": "喝牛奶"})
    fresh = propose(session, sid, a, "喝果汁", target=old.id)
    assert fresh["id"] != card["id"] and "喝牛奶" in fresh["note"]
    assert [row.id for row in memories.list_open_proposals(session, space_id=sid, user_id=a)] == [fresh["id"]]


def test_duplicate_at_confirmation_cannot_claim_or_recreate_partner_record(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    card = propose(session, sid, a, "不吃葱", subject="partner")
    row = memories.add_memory(session, space_id=sid, user_id=b, content="不吃葱", category="饮食", subject="self")
    match, action = memories.accept_proposal(session, user_id=a, proposal_id=card["id"])
    assert match.id != row.id and match.created_by == a and action == "created"
    assert session.get(MemoryProposal, card["id"]).memory_id == match.id
    memories.delete_memory(session, user_id=b, memory_id=row.id, expected=row.etag)
    assert memories.accept_proposal(session, user_id=a, proposal_id=card["id"]) == (match, "duplicate")
    assert session.exec(select(Memory)).all() == [match]


def test_legacy_foreign_proposal_is_not_trusted_even_if_anchor_matches(session, demo):
    sid, a, b = demo["space_a"], demo["ming"], demo["hong"]
    old = memories.add_memory(session, space_id=sid, user_id=a, content="归属冲突", subject="self")
    session.add(MemoryProposal(space_id=sid, proposed_by=b, status="accepted", subject="partner",
                               content="归属冲突", memory_id=old.id, supersedes_id=old.id))
    session.commit()
    assert not memories.list_memories(session, user_id=a, space_id=sid)
    assert reindex(session) == 0


def test_concurrent_replacements_only_apply_one_reviewed_version(session, demo):
    sid, uid = demo["space_a"], demo["ming"]
    original = memories.add_memory(session, space_id=sid, user_id=uid, content="原方案",
                                   subject="self", category="饮食")
    mid = original.id
    cards = [propose(session, sid, uid, content, target=mid) for content in ("方案甲", "方案乙")]
    engine = session.get_bind()
    start = Barrier(2, timeout=10)

    def accept(card):
        with Session(engine) as db:
            start.wait()
            try:
                _, action = memories.accept_proposal(db, user_id=uid, proposal_id=card["id"])
            except ProposalNotFound:
                return "expired"
            return action

    with ThreadPoolExecutor(max_workers=2) as pool:
        actions = list(pool.map(accept, cards))
    assert sorted(actions) == ["expired", "updated"]
    session.expire_all()
    assert session.exec(select(Memory.id, Memory.content)).all() == [
        (mid, cards[actions.index("updated")]["content"])
    ]
    assert not memories.list_open_proposals(session, space_id=sid, user_id=uid)
    # 胜出后再通过另一张卡片改回原文，落败卡片仍然必须永久失效。
    loser = cards[actions.index("expired")]
    restore = propose(session, sid, uid, "原方案", target=mid)
    restored, action = memories.accept_proposal(session, user_id=uid, proposal_id=restore["id"])
    assert action == "updated" and restored.revision == 3
    assert not memories.list_open_proposals(session, space_id=sid, user_id=uid)
    with pytest.raises(ProposalNotFound):
        memories.accept_proposal(session, user_id=uid, proposal_id=loser["id"])
    assert restored.content == "原方案"


def test_parallel_edits_require_the_same_reviewed_version(session, demo):
    sid, uid = demo["space_a"], demo["ming"]
    row = memories.add_memory(session, space_id=sid, user_id=uid, content="原文")
    mid, expected = row.id, row.etag
    engine = session.get_bind()
    start = Barrier(2, timeout=10)

    def edit(content):
        with Session(engine) as db:
            start.wait()
            try:
                memories.update_memory(db, user_id=uid, memory_id=mid, expected=expected,
                                       changes={"content": content})
            except MemoryConflict:
                return None
            return content

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit, ["编辑甲", "编辑乙"]))
    session.refresh(row)
    assert results.count(None) == 1
    assert row.revision == 2 and row.content in results
