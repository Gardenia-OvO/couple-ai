"""用户、情侣空间、会话的读写。

这里最要紧的是 ``require_membership``：第一天「历史隔离」靠的是字典 key 不一样，
第二天换成真实接口之后，隔离必须由**每次请求都校验成员关系**来保证。
所有涉及某个空间数据的函数，第一件事都是调它。
"""

from __future__ import annotations

import secrets

from sqlmodel import Session, select

from app.models import Conversation, CoupleSpace, Message, SpaceMember, User, utcnow
from app.services.errors import (
    Conflict,
    ConversationNotFound,
    NotSpaceMember,
    SpaceNotFound,
    UserNotFound,
)

# 情侣空间就是两个人的空间，第三个人不该被放进来
MAX_SPACE_MEMBERS = 2

# 邀请码字符表：去掉了 0/O、1/I/L 这些看打印或抄写时容易认错的字符
_INVITE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_INVITE_LENGTH = 6


# ---------- 用户 ----------


def create_user(session: Session, *, username: str, display_name: str = "") -> User:
    exists = session.exec(select(User).where(User.username == username)).first()
    if exists is not None:
        raise Conflict(f"用户名 {username} 已被占用")

    user = User(username=username, display_name=display_name or username)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise UserNotFound(f"用户 {user_id} 不存在")
    return user


# ---------- 情侣空间 ----------


def _generate_invite_code(session: Session) -> str:
    """随机邀请码，撞了就重来（6 位 31 进制，重试概率极低，但仍然要判重）。"""
    for _ in range(10):
        code = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(_INVITE_LENGTH))
        if session.exec(select(CoupleSpace).where(CoupleSpace.invite_code == code)).first() is None:
            return code
    raise RuntimeError("邀请码连续 10 次重复，请检查随机源")


def create_space(session: Session, *, owner_id: int, name: str) -> tuple[CoupleSpace, SpaceMember]:
    """建空间，创建者自动成为 owner。"""
    get_user(session, owner_id)

    space = CoupleSpace(name=name, invite_code=_generate_invite_code(session))
    session.add(space)
    session.commit()
    session.refresh(space)

    member = SpaceMember(space_id=space.id, user_id=owner_id, role="owner")
    session.add(member)
    session.commit()
    session.refresh(member)
    return space, member


def join_space(session: Session, *, user_id: int, invite_code: str) -> tuple[CoupleSpace, SpaceMember]:
    """凭邀请码加入空间。"""
    get_user(session, user_id)

    space = session.exec(
        select(CoupleSpace).where(CoupleSpace.invite_code == invite_code.strip().upper())
    ).first()
    if space is None:
        raise SpaceNotFound("邀请码无效")

    already = session.exec(
        select(SpaceMember).where(
            SpaceMember.space_id == space.id, SpaceMember.user_id == user_id
        )
    ).first()
    if already is not None:
        return space, already  # 重复加入不报错，直接返回原成员关系

    count = len(session.exec(select(SpaceMember).where(SpaceMember.space_id == space.id)).all())
    if count >= MAX_SPACE_MEMBERS:
        raise Conflict("这个情侣空间已经有两个成员了")

    member = SpaceMember(space_id=space.id, user_id=user_id, role="partner")
    session.add(member)
    session.commit()
    session.refresh(member)
    return space, member


def list_spaces(session: Session, user_id: int) -> list[tuple[CoupleSpace, SpaceMember]]:
    """当前用户参与的全部空间，连成员关系一起返回（接口要显示自己是 owner 还是 partner）。"""
    rows = session.exec(
        select(CoupleSpace, SpaceMember)
        .join(SpaceMember, SpaceMember.space_id == CoupleSpace.id)
        .where(SpaceMember.user_id == user_id)
    ).all()
    return [(space, member) for space, member in rows]


def require_membership(session: Session, *, user_id: int, space_id: int) -> SpaceMember:
    """校验用户是不是这个空间的成员，不是就抛 NotSpaceMember（接口层翻成 403）。"""
    space = session.get(CoupleSpace, space_id)
    if space is None:
        raise SpaceNotFound(f"情侣空间 {space_id} 不存在")

    member = session.exec(
        select(SpaceMember).where(
            SpaceMember.space_id == space_id, SpaceMember.user_id == user_id
        )
    ).first()
    if member is None:
        raise NotSpaceMember(f"用户 {user_id} 不属于情侣空间 {space_id}")
    return member


# ---------- 会话 ----------


def create_conversation(
    session: Session, *, space_id: int, user_id: int, title: str = "新的对话"
) -> Conversation:
    require_membership(session, user_id=user_id, space_id=space_id)

    conversation = Conversation(space_id=space_id, created_by=user_id, title=title[:50] or "新的对话")
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def list_conversations(session: Session, *, space_id: int, user_id: int) -> list[Conversation]:
    require_membership(session, user_id=user_id, space_id=space_id)
    return list(
        session.exec(
            select(Conversation)
            .where(Conversation.space_id == space_id)
            .order_by(Conversation.updated_at.desc())
        ).all()
    )


def latest_conversation(session: Session, *, space_id: int) -> Conversation | None:
    """这个空间最近在聊的那个会话，没有就返回 None。

    不传 conversation_id 时用它来「接着上次聊」。第一天的语义是
    「一个情侣空间一条连续的历史」，如果每次开口都新建会话，
    第二句话就看不到第一句话了——上下文会莫名其妙地断掉。
    """
    return session.exec(
        select(Conversation)
        .where(Conversation.space_id == space_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    ).first()


def get_conversation(session: Session, *, conversation_id: int, space_id: int) -> Conversation:
    """按「会话 + 空间」一起查。

    只按 conversation_id 查、再单独判断它属于哪个空间，是很容易漏掉一步的写法；
    条件写在一起，就拿不到「不属于这个空间」的会话，天然不会串。
    """
    conversation = session.exec(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.space_id == space_id
        )
    ).first()
    if conversation is None:
        raise ConversationNotFound(f"会话 {conversation_id} 不在情侣空间 {space_id} 中")
    return conversation


def list_messages(session: Session, conversation_id: int) -> list[Message]:
    return list(
        session.exec(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id)
        ).all()
    )


def touch_conversation(session: Session, conversation: Conversation) -> None:
    conversation.updated_at = utcnow()
    session.add(conversation)
