"""空间查询接口。

这个文件只做翻译：把 HTTP 请求翻译成服务层调用，把返回值翻译成响应体。
授权逻辑一行都不在这里——它在 space_service 里。
"""

from fastapi import APIRouter, Depends, Response
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import (
    ConversationOut,
    CreateConversationRequest,
    CreateSpaceRequest,
    JoinSpaceRequest,
    MemberOut,
    SpaceOut,
)
from app.services.space_service import (
    create_conversation,
    create_space,
    join_space,
    list_conversations,
    list_members,
    list_my_spaces,
)

router = APIRouter(prefix="/spaces", tags=["空间"])


@router.get("", response_model=list[SpaceOut], summary="我加入的空间")
def my_spaces(
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> list[SpaceOut]:
    # 注意把 user_id 传下去：列表接口的危险在于「少一个 where」，
    # 那不会报错，只会把别人的数据一起返回。
    spaces = list_my_spaces(session, user_id=user_id)
    return [SpaceOut.model_validate(space) for space in spaces]


@router.get(
    "/{space_id}/conversations",
    response_model=list[ConversationOut],
    summary="某个空间的会话列表",
)
def space_conversations(
    space_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> list[ConversationOut]:
    # 空间不存在 → SpaceNotFound(404)；不是成员 → NotSpaceMember(403)
    conversations = list_conversations(session, user_id=user_id, space_id=space_id)
    return [ConversationOut.model_validate(conversation) for conversation in conversations]


@router.post(
    "/{space_id}/conversations",
    response_model=ConversationOut,
    status_code=201,
    summary="新开一个会话",
)
def new_conversation(
    space_id: int,
    payload: CreateConversationRequest,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> ConversationOut:
    # 前端点「新对话」时走这里。两件事都由服务层做：成员校验 + 标题占位，
    # 第一句话落库时标题会被替换掉（见 chat_service.save_reply）。
    conversation = create_conversation(
        session, user_id=user_id, space_id=space_id, title=payload.title
    )
    return ConversationOut.model_validate(conversation)


@router.post("", response_model=SpaceOut, status_code=201, summary="建一个情侣空间")
def new_space(
    payload: CreateSpaceRequest,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> SpaceOut:
    # 创建者会被服务层自动写成 owner
    space = create_space(session, user_id=user_id, spacename=payload.spacename)
    return SpaceOut.model_validate(space)


@router.post("/join", response_model=SpaceOut, summary="凭邀请码加入")
def join(
    payload: JoinSpaceRequest,
    response: Response,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> SpaceOut:
    space, created = join_space(session, user_id=user_id, invite_code=payload.invite_code)
    # 幂等：第一次加入 201，已经在里面了就 200 —— 点两下不该看到报错
    response.status_code = 201 if created else 200
    return SpaceOut.model_validate(space)


@router.get("/{space_id}/members", response_model=list[MemberOut], summary="空间成员")
def space_members(
    space_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> list[MemberOut]:
    rows = list_members(session, user_id=user_id, space_id=space_id)
    return [
        MemberOut(
            user_id=user.id,
            username=user.username,
            role=member.role,
            joined_at=member.joined_at,
        )
        for member, user in rows
    ]
