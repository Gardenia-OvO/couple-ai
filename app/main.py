"""FastAPI 应用入口。

    .venv/bin/uvicorn app.main:app --reload

服务层抛的是业务异常（``NotFound`` / ``NotPermitted`` / ``Conflict``），
它们完全不认识 HTTP。翻译成状态码这件事只在这里做一次，
所以业务代码里不会有 ``HTTPException`` 到处乱飞。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.ai.chat import ChatRequestError
from app.api.routes import api_router
from app.db import init_db
from app.services.errors import Conflict, NotFound, NotPermitted, ServiceError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 建表放在启动时：表已存在就是空操作，反复启动也安全。
    # 真正的生产项目这里会换成 Alembic 迁移脚本（后续工作）。
    init_db()
    yield


app = FastAPI(
    title="Couple AI",
    description="基于大语言模型与 RAG 的情侣场景个性化智能助手",
    version="0.2.0",
    lifespan=lifespan,
)

# 业务异常 → HTTP 状态码，一一对应
_ERROR_STATUS: list[tuple[type[Exception], int]] = [
    (NotFound, 404),
    (NotPermitted, 403),
    (Conflict, 409),
    (ServiceError, 400),
]

for _exc_type, _status in _ERROR_STATUS:

    def _handler(request: Request, exc: Exception, _status: int = _status) -> JSONResponse:
        return JSONResponse(
            status_code=_status,
            content={"error": type(exc).__name__, "detail": str(exc)},
        )

    app.add_exception_handler(_exc_type, _handler)


@app.exception_handler(ChatRequestError)
def _chat_error_handler(request: Request, exc: ChatRequestError) -> JSONResponse:
    """模型请求失败 → 502。

    502（错误网关）而不是 500：问题出在上游模型服务，不是我们自己的代码崩了。
    同时明确告诉前端「这次提问没有保存」，避免它以为历史里已经有这条消息。
    """
    return JSONResponse(
        status_code=502,
        content={
            "error": "ChatRequestError",
            "detail": str(exc),
            "saved": False,
            "failed_mid_stream": exc.failed_mid_stream,
        },
    )


app.include_router(api_router)


@app.get("/health", tags=["运维"], summary="健康检查")
def health() -> dict:
    return {"status": "ok"}
