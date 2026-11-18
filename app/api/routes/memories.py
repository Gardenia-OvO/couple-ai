"""长期记忆接口：看、记、删。

删除的授权比别的接口多一层，服务层已经做完，这里只翻译状态码：
  MemoryNotFound   → 404
  NotSpaceMember   → 403（不是这个空间的人）
  NotMemoryOwner   → 403（是成员，但这条不是你记的）
"""

from fastapi import APIRouter, Depends, Response
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import CreateMemoryRequest, MemoryOut
from app.services.memory_service import add_memory, delete_memory, list_memories

router = APIRouter(tags=["长期记忆"])


@router.get(
    "/spaces/{space_id}/memories",
    response_model=list[MemoryOut],
    summary="这个空间记住了什么",
)
def space_memories(
    space_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> list[MemoryOut]:
    rows = list_memories(session, user_id=user_id, space_id=space_id)
    return [MemoryOut.model_validate(row) for row in rows]


@router.post(
    "/spaces/{space_id}/memories",
    response_model=MemoryOut,
    status_code=201,
    summary="记一条",
)
def new_memory(
    space_id: int,
    payload: CreateMemoryRequest,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> MemoryOut:
    memory = add_memory(
        session,
        user_id=user_id,
        space_id=space_id,
        content=payload.content,
        category=payload.category,
    )
    return MemoryOut.model_validate(memory)


@router.delete("/memories/{memory_id}", status_code=204, summary="删一条（只能删自己记的）")
def remove_memory(
    memory_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> Response:
    delete_memory(session, user_id=user_id, memory_id=memory_id)
    return Response(status_code=204)
