"""情侣空间与会话接口。

注意路径设计：会话和消息都挂在 ``/spaces/{space_id}/`` 之下。
这样「这个会话属于哪个空间」是写在 URL 里的，服务层能拿它和 user_id 一起做校验，
而不是先按 id 取到会话、再去猜它属于谁——后者最容易漏掉一步，
漏掉的那一步通常就是越权。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.schemas import ConversationCreate, ConversationRead, MessageRead, SpaceCreate, SpaceJoin, SpaceRead
from app.services import space_service

router = APIRouter(prefix="/spaces", tags=["情侣空间"])


def _to_space_read(space, member) -> SpaceRead:
    return SpaceRead(
        id=space.id,
        name=space.name,
        invite_code=space.invite_code,
        role=member.role,
        created_at=space.created_at,
    )


@router.post("", response_model=SpaceRead, summary="创建情侣空间")
def create_space(payload: SpaceCreate, user: CurrentUser, session: SessionDep) -> SpaceRead:
    space, member = space_service.create_space(session, owner_id=user.id, name=payload.name)
    return _to_space_read(space, member)


@router.post("/join", response_model=SpaceRead, summary="用邀请码加入情侣空间")
def join_space(payload: SpaceJoin, user: CurrentUser, session: SessionDep) -> SpaceRead:
    space, member = space_service.join_space(session, user_id=user.id, invite_code=payload.invite_code)
    return _to_space_read(space, member)


@router.get("", response_model=list[SpaceRead], summary="我参与的情侣空间")
def list_spaces(user: CurrentUser, session: SessionDep) -> list[SpaceRead]:
    return [_to_space_read(space, member) for space, member in space_service.list_spaces(session, user.id)]


@router.post(
    "/{space_id}/conversations",
    response_model=ConversationRead,
    summary="新建会话",
)
def create_conversation(
    space_id: int, payload: ConversationCreate, user: CurrentUser, session: SessionDep
) -> ConversationRead:
    conversation = space_service.create_conversation(
        session, space_id=space_id, user_id=user.id, title=payload.title
    )
    return ConversationRead.model_validate(conversation, from_attributes=True)


@router.get(
    "/{space_id}/conversations",
    response_model=list[ConversationRead],
    summary="会话列表",
)
def list_conversations(space_id: int, user: CurrentUser, session: SessionDep) -> list[ConversationRead]:
    rows = space_service.list_conversations(session, space_id=space_id, user_id=user.id)
    return [ConversationRead.model_validate(row, from_attributes=True) for row in rows]


@router.get(
    "/{space_id}/conversations/{conversation_id}/messages",
    response_model=list[MessageRead],
    summary="查看会话历史",
)
def list_messages(
    space_id: int, conversation_id: int, user: CurrentUser, session: SessionDep
) -> list[MessageRead]:
    # 先校验成员关系，再按「会话 + 空间」取出会话；两步都过不了就拿不到任何消息
    space_service.require_membership(session, user_id=user.id, space_id=space_id)
    space_service.get_conversation(session, conversation_id=conversation_id, space_id=space_id)
    rows = space_service.list_messages(session, conversation_id)
    return [MessageRead.model_validate(row, from_attributes=True) for row in rows]
