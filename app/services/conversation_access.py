"""会话、模型历史和记忆提议共用的私聊归属检查。"""

from sqlalchemy import LargeBinary, and_, cast, or_
from sqlalchemy.orm import aliased
from sqlmodel import select

from app.models import Conversation, ConversationQuarantine, MemoryProposal, Message, User


def owned_conversation(user_id, *, allow_empty: bool = True):
    """按整个会话核实归属，user_id 可传账号 ID 或外层查询的提议发起人列。

    旧脚本可能已写入首位发言者。必须在分页、历史截断前检查所有用户消息，
    包括作者为空的行。新私聊可以还没消息，仅有助手回复的旧会话则不可用。
    """
    messages = select(Message.id).where(
        Message.conversation_id == Conversation.id
    ).correlate(Conversation)
    # 旧库的 MySQL 排序规则可能忽略大小写或末尾空格，角色须与迁移脚本严格一致。
    role = cast(Message.role, LargeBinary)
    authors = messages.where(role == b"user")
    wrong_author = or_(Message.user_id.is_(None), Message.user_id != Conversation.created_by)
    conflict = messages.where(
        or_(
            Message.role.is_(None),
            role.not_in((b"user", b"assistant")),
            and_(role == b"user", wrong_author),
            and_(role == b"assistant", Message.user_id.is_not(None)),
        )
    ).exists()

    proposal = aliased(MemoryProposal)
    bad_proposal = select(proposal.id).where(
        proposal.conversation_id == Conversation.id,
        or_(
            proposal.proposed_by.is_(None),
            proposal.proposed_by != Conversation.created_by,
            proposal.space_id.is_(None),
            proposal.space_id != Conversation.space_id,
        ),
    ).correlate(Conversation).exists()

    quarantined = select(ConversationQuarantine.conversation_id).where(
        ConversationQuarantine.conversation_id == Conversation.id
    ).correlate(Conversation).exists()
    # 旧 SQLite 可能未启用外键。找不到账号时，即使作者编号相同也不能认领。
    known_owner = select(User.id).where(
        User.id == Conversation.created_by, User.id > 0
    ).correlate(Conversation).exists()

    return and_(
        known_owner,
        Conversation.created_by == user_id,
        ~quarantined,
        ~conflict,
        ~bad_proposal,
        or_(authors.exists(), ~messages.exists()) if allow_empty else authors.exists(),
    )
