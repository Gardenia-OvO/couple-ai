"""长期记忆接口：看、记、删。

修改和删除的授权比别的接口多一层，服务层已经做完，这里只翻译状态码：
  MemoryNotFound   → 404
  NotSpaceMember   → 403（不是这个空间的人）
  NotMemoryOwner   → 403（是成员，但这条不是你记的）
"""

from fastapi import APIRouter, Depends, Header, Response
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import (
    AcceptProposalOut,
    CreateMemoryRequest,
    MemoryOut,
    ProposalOut,
    UpdateMemoryRequest,
)
from app.services.memory_service import (
    accept_proposal,
    add_memory,
    delete_memory,
    describe_memory,
    dismiss_proposal,
    list_memories,
    list_open_proposals,
    proposal_payload,
    update_memory,
)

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
    return [MemoryOut.model_validate(describe_memory(session, row, viewer_id=user_id)) for row in rows]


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
        visibility=payload.visibility,
        subject=payload.subject if payload.subject is not None else "unspecified",
    )
    return MemoryOut.model_validate(describe_memory(session, memory, viewer_id=user_id))


@router.delete("/memories/{memory_id}", status_code=204, summary="删一条（只能删自己记的）")
def remove_memory(
    memory_id: int,
    if_match: str | None = Header(default=None),
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> Response:
    delete_memory(session, user_id=user_id, memory_id=memory_id, expected=if_match)
    return Response(status_code=204)


@router.patch("/memories/{memory_id}", response_model=MemoryOut, summary="改一条（仅记录者可改）")
def edit_memory(
    memory_id: int,
    payload: UpdateMemoryRequest,
    if_match: str | None = Header(default=None),
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> MemoryOut:
    memory = update_memory(
        session,
        user_id=user_id,
        memory_id=memory_id,
        expected=if_match,
        changes=payload.model_dump(exclude_unset=True),
    )
    return MemoryOut.model_validate(describe_memory(session, memory, viewer_id=user_id))


@router.get(
    "/spaces/{space_id}/memory-proposals",
    response_model=list[ProposalOut],
    summary="还没确认的记忆提议",
)
def open_proposals(
    space_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> list[ProposalOut]:
    rows = list_open_proposals(session, user_id=user_id, space_id=space_id)
    return [ProposalOut.model_validate(proposal_payload(session, row, viewer_id=user_id)) for row in rows]


@router.post(
    "/memory-proposals/{proposal_id}/accept",
    response_model=AcceptProposalOut,
    summary="确认后才写入记忆",
)
def accept(
    proposal_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> AcceptProposalOut:
    memory, action = accept_proposal(session, user_id=user_id, proposal_id=proposal_id)
    return AcceptProposalOut(
        memory=MemoryOut.model_validate(describe_memory(session, memory, viewer_id=user_id)),
        action=action,
    )


@router.post("/memory-proposals/{proposal_id}/dismiss", status_code=204, summary="不用记下")
def dismiss(
    proposal_id: int,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> Response:
    dismiss_proposal(session, user_id=user_id, proposal_id=proposal_id)
    return Response(status_code=204)
