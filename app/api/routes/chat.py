"""对话接口"""

from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_session
from app.schemas import ChatRequest, ChatResponse
from app.services.chat_service import send_message

router = APIRouter(prefix="/spaces", tags=["对话"])


@router.post("/{space_id}/chat", response_model=ChatResponse, summary="发一条消息")
def chat(
    space_id: int,
    payload: ChatRequest,
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> ChatResponse:
    answer = send_message(
        session,
        user_id=user_id,
        space_id=space_id,
        content=payload.content,
    )
    return ChatResponse(answer=answer)