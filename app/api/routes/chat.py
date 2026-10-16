"""对话接口：一个阻塞版，一个流式版（SSE）。

两个接口共用服务层的同一份 ``prepare`` + ``stream_reply``，区别只是
「要不要边生成边往外送」。
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from app.ai.chat import ChatRequestError
from app.api.deps import CurrentUser, SessionDep, StreamFactoryDep, current_user_id
from app.db import get_engine
from app.schemas import ChatReply, ChatRequest
from app.services import chat_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/spaces", tags=["对话"])


def _label(space_id: int) -> str:
    """终端标签。第一天日志里的问题 1（A、B 空间都显示 ``A:``）在这里定案。"""
    return f"空间{space_id}"


@router.post("/{space_id}/chat", response_model=ChatReply, summary="发一条消息（等回答生成完返回）")
def chat(
    space_id: int,
    payload: ChatRequest,
    user: CurrentUser,
    session: SessionDep,
    stream_factory: StreamFactoryDep,
) -> ChatReply:
    result = chat_service.send_message(
        session,
        user_id=user.id,
        space_id=space_id,
        content=payload.content,
        conversation_id=payload.conversation_id,
        stream_factory=stream_factory,
        label=_label(space_id),
    )
    return ChatReply(
        conversation_id=result.conversation_id,
        answer=result.answer,
        first_token_ms=result.first_token_ms,
        total_ms=result.total_ms,
    )


def _sse(event: str, data: dict) -> str:
    """拼一个 SSE 帧。事件名和 JSON 数据分两行，中间空行表示这一帧结束。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/{space_id}/chat/stream", summary="发一条消息（SSE 流式返回）")
def chat_stream(
    space_id: int,
    payload: ChatRequest,
    user_id: int = Depends(current_user_id),
    stream_factory: StreamFactoryDep = None,
) -> StreamingResponse:
    """边生成边推送。

    这里**不用** ``Depends(get_session)``：依赖注入注入的会话会在响应开始发送之前
    就被关掉，而流式响应要在生成过程中一直写数据库。所以改成在生成器内部自己开一个
    会话，用 ``with`` 把它和生成器的生命周期绑在一起。

    生成器是同步的，FastAPI 会把它放到线程池里跑，因此不会卡住事件循环。
    """

    def event_stream() -> Iterator[str]:
        with Session(get_engine()) as session:
            try:
                chat = chat_service.prepare(
                    session,
                    user_id=user_id,
                    space_id=space_id,
                    content=payload.content,
                    conversation_id=payload.conversation_id,
                )
            except ServiceError as exc:
                # 授权失败之类的问题发生在任何 token 之前，用一帧 error 说清楚
                yield _sse("error", {"type": type(exc).__name__, "message": str(exc)})
                return

            # 先把会话号告诉前端：新会话的 id 是这一步才产生的，
            # 等流结束再给，前端就没法提前把消息挂到正确的会话上了
            yield _sse("meta", {"conversation_id": chat.conversation.id})

            try:
                for piece in chat_service.stream_reply(
                    session,
                    chat,
                    stream_factory=stream_factory,
                    label=_label(space_id),
                ):
                    yield _sse("token", {"text": piece})
            except ChatRequestError as exc:
                yield _sse(
                    "error",
                    {
                        "type": "ChatRequestError",
                        "message": "模型请求失败，本次提问未保存",
                        # 已经推给前端的那些字是收不回来的，明确告诉它「作废」，
                        # 而不是让它以为这是一条正常回答
                        "partial_chars": len(exc.partial_text),
                    },
                )
                return

            stats = chat.stats
            yield _sse(
                "done",
                {
                    "conversation_id": chat.conversation.id,
                    "answer": stats.text,
                    "first_token_ms": (
                        int(stats.first_token_seconds * 1000)
                        if stats.first_token_seconds is not None
                        else None
                    ),
                    "total_ms": int(stats.total_seconds * 1000),
                },
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # 万一以后前面挂了 nginx，这行能阻止它把流缓冲成一坨再发
            "X-Accel-Buffering": "no",
        },
    )
