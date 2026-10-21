from sqlmodel import select

from app.models import CoupleSpace, SpaceMember, Message, Conversation
from app.services.errors import NotSpaceMember, SpaceNotFound

def require_membership(session,*, user_id: int, space_id: int):
    """校验用户是不是这个空间的成员。不是就抛异常，是就返回那条成员记录。"""
    # 1. 检查空间存不存在
    if session.get(CoupleSpace, space_id) is None:
        raise SpaceNotFound(f"情侣空间 {space_id} 不存在")
    # 2. 检查用户是不是空间内的成员
    member = session.exec(
        select(SpaceMember).where(
            SpaceMember.space_id == space_id,
            SpaceMember.user_id == user_id,
        )
    ).first()
    if member is None:
        raise NotSpaceMember(f"用户 {user_id} 不属于情侣空间 {space_id}")
    # 3. 都过了 → return 那条 SpaceMember
    return member

def list_messages(session, conversation_id: int) -> list[Message]:
    """按 id 升序取这个会话的全部消息"""
    return session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    ).all()

def get_or_create_conversation(session, *, space_id: int, user_id: int, title_seed: str) -> Conversation:
    """拿到这个空间「最近在聊」的会话；没有就新建一个"""
    # 1. 查这个空间最近活跃的会话
    conversation = session.exec(
        select(Conversation)
        .where(Conversation.space_id == space_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    ).first()

    # 2. 有就返回
    if conversation is not None:
        return conversation

    # 3. 没有就新建（标题用第一句话的前 20 字）
    conversation = Conversation(
        space_id=space_id,
        created_by=user_id,
        title=title_seed[:20] or "新的对话",
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)    # ← 拿回数据库分配的 id
    return conversation