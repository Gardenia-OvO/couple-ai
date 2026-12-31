"""对话接口

两个版本并存，不是过渡期的临时状态：
  POST /spaces/{id}/chat         一次性返回完整回答 —— 命令行、脚本、测试好用；
  POST /spaces/{id}/chat/stream  边生成边返回（SSE）—— 前端要的"边想边答"。

两边的落库规则完全一样：**整轮成功才写**，失败一个字都不留。
两边的工具能力也一样（第六阶段起）：都会先问模型「要不要查日期、要不要
搜周边」，只是流式版把中间过程也发出来——多了两种帧，见 `stream_reply` 的说明。
"""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from app.api.deps import current_user_id
from app.db import get_chat_session
from app.schemas import ChatRequest, ChatResponse, ProposalOut
from app.services.chat_service import prepare_turn, send_message, stream_reply
from app.services.errors import ConversationNotFound, NotSpaceMember, ProposalNotFound, SpaceNotFound

router = APIRouter(prefix="/spaces", tags=["对话"])

log = logging.getLogger(__name__)


def sse(payload: dict) -> str:
    """一个 SSE 事件。

    SSE 是纯文本协议，靠**空行**分帧，所以正文里绝不能出现裸换行。
    json.dumps 会把换行转义成 \\n 两个字符（模型回答里常有多行），
    正好把这个问题解决掉 —— 这也是这里不手写 f"data: {piece}" 的原因。
    """
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/{space_id}/chat", response_model=ChatResponse, summary="发一条消息")
def chat(
    space_id: int,
    payload: ChatRequest,
    session: Session = Depends(get_chat_session),
    user_id: int = Depends(current_user_id),
) -> ChatResponse:
    proposals: list = []
    try:
        answer = send_message(
            session,
            user_id=user_id,
            space_id=space_id,
            content=payload.content,
            conversation_id=payload.conversation_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            proposals_out=proposals,
        )
    except (NotSpaceMember, SpaceNotFound, ConversationNotFound, ProposalNotFound):
        raise
    except Exception as exc:
        # 模型错误可能含有原始请求，避免由 ASGI 输出异常正文。
        log.warning("回答中断（%s）", type(exc).__name__)
        raise HTTPException(500, "生成中断，请稍后重试") from None
    return ChatResponse(answer=answer, proposals=[ProposalOut.model_validate(item) for item in proposals])


@router.post("/{space_id}/chat/stream", summary="发一条消息（流式）")
def chat_stream(
    space_id: int,
    payload: ChatRequest,
    session: Session = Depends(get_chat_session),
    user_id: int = Depends(current_user_id),
) -> StreamingResponse:
    # 拒绝点全部在这一行里做完：403 / 404 还能以正常状态码返回。
    # 一旦下面返回了 StreamingResponse，HTTP 就锁定 200 了。
    conversation, _ = prepare_turn(
        session,
        defer_history=True,
        user_id=user_id,
        space_id=space_id,
        content=payload.content,
        conversation_id=payload.conversation_id,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )

    def frames():
        try:
            for kind, value in stream_reply(
                conversation=conversation,
                content=payload.content,
                user_id=user_id,
                latitude=payload.latitude,
                longitude=payload.longitude,
            ):
                if kind == "delta":
                    yield sse({"delta": value})
                elif kind == "tool":
                    # 让客户端知道「在干活」，而不是看起来卡住了
                    yield sse({"tool": value})
                elif kind == "places":
                    yield sse({"places": value})
                elif kind == "proposal":
                    # 还没写入。客户端拿这帧画「要记下吗」。
                    yield sse({"proposal": value})
                elif kind == "ping":
                    # 心跳：SSE 里以冒号开头的行是注释，任何客户端都会忽略它，
                    # 但它在网络上是一个真实字节，足以让中间层知道连接活着。
                    yield ": ping\n\n"
        except Exception as exc:
            # 生成中断。此时库里没有任何东西（stream_reply 还没走到落库），
            # 但客户端手里已经有半句话了 —— 必须告诉它"作废"。
            log.warning("流式回答中断（%s）", type(exc).__name__)
            yield sse({"error": "生成中断，这条消息没有保存"})
            return

        yield sse({"done": True})

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",    # 别让任何一层缓存住一条流
            "X-Accel-Buffering": "no",      # nginx 默认会攒满缓冲区再转发，那样就白流了
        },
    )
