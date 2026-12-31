"""会话查询接口。

入口是 conversation_id，比另外两个接口多一跳：
服务层的 require_conversation_member 会先反查它属于哪个空间，再校验成员。
"""

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import MessageOut, MessagePage
from app.services.space_service import list_messages_page

router = APIRouter(prefix="/conversations", tags=["会话"])


@router.get("/{conversation_id}/messages", response_model=MessagePage, summary="一页消息")
def conversation_messages(
    conversation_id: int,
    # le=100：没有上限的话，一个 limit=1000000 的请求就是一次慢查询，
    # 而这一行是「顺手给个默认值」和「挡住一次资源耗尽」的区别。
    limit: int = Query(default=20, ge=1, le=100, description="这一页要几条"),
    offset: int = Query(default=0, ge=0, description="跳过前面几条"),
    latest: bool = Query(False, description="从最新消息向前翻页"),
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> MessagePage:
    items, has_more = list_messages_page(
        session,
        user_id=user_id,
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
        latest=latest,
    )
    return MessagePage(
        items=[
            MessageOut.model_validate(message, update={"places": cards})
            for message, cards in items
        ],
        has_more=has_more,
    )
