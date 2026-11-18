"""
FastAPI 应用入口。

    .venv/bin/uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager

from app import config

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# 必须在导入 app.* 之前执行 —
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.memories import router as memories_router
from app.api.routes.spaces import router as spaces_router
from app.db import init_db
from app.services.errors import (
    ConversationNotFound,
    MemoryNotFound,
    NotMemoryOwner,
    InvalidInviteCode,
    InvalidCredentials,
    NotSpaceMember,
    SpaceNotFound,
    UsernameAlreadyExist,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    config.load()
    init_db()          # 应用启动时建表
    yield


# ① 先创建 app
app = FastAPI(title="Couple AI", version="0.2.0", lifespan=lifespan)


# ② 挂路由
app.include_router(chat_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(spaces_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
app.include_router(memories_router, prefix="/api")


# ③ 注册异常处理
@app.exception_handler(SpaceNotFound)
def _space_not_found(request, exc):
    return JSONResponse(status_code=404, content={"error": "SpaceNotFound", "detail": str(exc)})


@app.exception_handler(InvalidInviteCode)
def _invalid_invite_code(request, exc):
    return JSONResponse(
        status_code=404, content={"error": "InvalidInviteCode", "detail": str(exc)}
    )


@app.exception_handler(ConversationNotFound)
def _conversation_not_found(request, exc):
    return JSONResponse(
        status_code=404, content={"error": "ConversationNotFound", "detail": str(exc)}
    )


@app.exception_handler(NotSpaceMember)
def _not_space_member(request, exc):
    return JSONResponse(status_code=403, content={"error": "NotSpaceMember", "detail": str(exc)})


@app.exception_handler(MemoryNotFound)
def _memory_not_found(request, exc):
    return JSONResponse(status_code=404, content={"error": "MemoryNotFound", "detail": str(exc)})


@app.exception_handler(NotMemoryOwner)
def _not_memory_owner(request, exc):
    return JSONResponse(status_code=403, content={"error": "NotMemoryOwner", "detail": str(exc)})


@app.exception_handler(UsernameAlreadyExist)
def _username_taken(request, exc):
    return JSONResponse(status_code=409, content={"error": "UsernameAlreadyExist", "detail": str(exc)})


@app.exception_handler(InvalidCredentials)
def _invalid_credentials(request, exc):
    return JSONResponse(status_code=401, content={"error": "InvalidCredentials", "detail": str(exc)})


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}