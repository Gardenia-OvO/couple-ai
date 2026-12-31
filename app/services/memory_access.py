"""所有记忆读取共用的关系范围，旧数据也必须满足当前成员和会话归属。"""

from sqlalchemy import false, func, or_
from sqlmodel import select

from app.models import Conversation, Memory, MemoryProposal, SpaceLifecycle, SpaceMember
from app.services.conversation_access import owned_conversation


def _current_members(space_id):
    return select(SpaceMember.user_id).where(SpaceMember.space_id == space_id)


def _current_relationship(space_id, created_at):
    # 新版一个空间只对应一段关系，首次邀请前的私人记录仍归作者。
    # 旧版可能复用空间，时间无法区分先后时不把记录共享给后加入的人。
    lifecycle = select(SpaceLifecycle.space_id).where(SpaceLifecycle.space_id == space_id)
    latest = select(func.max(SpaceMember.joined_at)).where(
        SpaceMember.space_id == space_id
    ).scalar_subquery()
    return or_(
        lifecycle.where(SpaceLifecycle.archived_at.is_(None)).exists(),
        ~lifecycle.exists() & (created_at > latest),
    )


def trusted_proposal_source():
    """没有关联会话的独立提议仍须由接口校验提议人和空间。"""
    return or_(
        MemoryProposal.conversation_id.is_(None),
        select(Conversation.id).where(
            Conversation.id == MemoryProposal.conversation_id,
            Conversation.space_id == MemoryProposal.space_id,
            owned_conversation(MemoryProposal.proposed_by),
        ).correlate(MemoryProposal).exists(),
    )


def _valid_subject(space_id, subject):
    paired = select(func.count(SpaceMember.id)).where(
        SpaceMember.space_id == space_id
    ).scalar_subquery() == 2
    return or_(subject.in_(("self", "both")), (subject == "partner") & paired)


def visible_proposals(*, space_id: int, user_id: int):
    return select(MemoryProposal).where(
        MemoryProposal.space_id == space_id,
        MemoryProposal.proposed_by == user_id,
        _current_relationship(space_id, MemoryProposal.created_at),
        MemoryProposal.status != "quarantined",
        _valid_subject(space_id, MemoryProposal.subject),
        trusted_proposal_source(),
        or_(
            MemoryProposal.supersedes_id.is_(None),
            MemoryProposal.supersedes_id.in_(visible_memories(space_id, user_id).with_only_columns(Memory.id)),
        ),
    )


def indexable_memories(space_id: int):
    """仅选取当前关系中能确认来源的记录。主体是描述对象，不能代替作者。"""
    members = _current_members(space_id)
    unsafe_source = select(MemoryProposal.id).where(
        MemoryProposal.memory_id == Memory.id,
        or_(
            MemoryProposal.space_id != Memory.space_id,
            MemoryProposal.status == "quarantined",
            MemoryProposal.proposed_by != Memory.created_by,
            ~_current_relationship(space_id, MemoryProposal.created_at),
            ~trusted_proposal_source(),
        ),
    ).correlate(Memory).exists()
    return select(Memory).where(
        Memory.space_id == space_id,
        Memory.created_by.in_(members),
        Memory.visibility.in_(("private", "shared")),
        # 旧版可由其他成员改写锚点。冲突的记录不推断归属，也不参与召回。
        or_(
            (Memory.subject == "unspecified") & Memory.subject_user_id.is_(None),
            (Memory.subject == "both") & Memory.subject_user_id.is_(None),
            _valid_subject(space_id, Memory.subject) & (Memory.subject_user_id == Memory.created_by),
        ),
        _current_relationship(space_id, Memory.created_at),
        ~unsafe_source,
    )


def visible_memories(space_id: int, viewer_id: int | None = None):
    """用户请求必须具备当前成员身份。无身份的调用不获得任何授权。"""
    base = indexable_memories(space_id)
    if viewer_id is None:
        return base.where(false())
    return base.where(
        _current_members(space_id).where(SpaceMember.user_id == viewer_id).exists(),
        or_(Memory.created_by == viewer_id, Memory.visibility == "shared"),
    ).execution_options(populate_existing=True)
