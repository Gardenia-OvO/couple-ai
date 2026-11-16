"""空间查询接口。

这个文件只做翻译：把 HTTP 请求翻译成服务层调用，把返回值翻译成响应体。
授权逻辑一行都不在这里——它在 space_service 里。
"""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import ConversationOut, SpaceOut
from app.services.space_service import list_conversations, list_my_spaces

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
