"""
FastAPI 应用入口。

本机开发（只在自己电脑上访问）：

    .venv/bin/uvicorn app.main:app --reload

手机测试（手机和电脑同一个 WiFi，手机浏览器访问 http://<电脑局域网 IP>:8000）：

    .venv/bin/uvicorn app.main:app --host 0.0.0.0 --reload

`--host 0.0.0.0` 不是可选项：默认只监听 127.0.0.1，手机上访问不到。
"""

import os
from contextlib import asynccontextmanager

from app import config

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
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
    AlreadyInFullSpace,
    ConversationNotFound,
    MemoryNotFound,
    ProposalNotFound,
    NotMemoryOwner,
    InvalidCurrentPassword,
    InvalidInviteCode,
    InvalidCredentials,
    InvalidPassword,
    InvalidPhone,
    InvalidProfile,
    InvalidRefreshToken,
    InvalidUsername,
    NotSpaceMember,
    PhoneAlreadyBound,
    SpaceFull,
    SpaceNotFound,
    UserNotFound,
    UsernameAlreadyExist,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    config.load()
    init_db()          # 应用启动时建表
    yield


# ① 先创建 app
app = FastAPI(title="Couple AI", version="0.2.0", lifespan=lifespan)


# ② 跨源：前端和 API 不同源时的「准入」
#
# 开发期前端跑在 5173、后端在 8000，浏览器把这两个当成**两个源**：
# 它会先发一个 OPTIONS 预检问「允许吗」，没有 CORS 头就直接拦掉请求，
# 前端只会看到一句 "blocked by CORS policy"，和后端日志无关。
#
# 为什么用正则而不是穷举：手机要访问的是电脑的**局域网地址**（192.168.x.x），
# 这个地址随网络环境变（换 WiFi 就变），写死一个会在第二天失效。
# 部署时用 CORS_ORIGINS 环境变量把允许的来源收紧成真实域名。
# 允许三种来源：
#   · 浏览器开发（http://localhost:5173、http://192.168.x.x:5173）
#   · 打包后的 App：Android WebView 是 https://localhost，iOS 是 capacitor://localhost
#     它们的 Origin 既不是 http、也没有端口，漏掉就会「App 里请求全被拦」
_DEV_ORIGIN_REGEX = (
    r"(https?|capacitor)://"
    r"(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})"
    r"(:\d+)?"
)
_EXTRA_ORIGINS = [one.strip() for one in os.getenv("CORS_ORIGINS", "").split(",") if one.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_DEV_ORIGIN_REGEX,
    allow_origins=_EXTRA_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ③ 挂路由
app.include_router(chat_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(spaces_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
app.include_router(memories_router, prefix="/api")


# ④ 注册异常处理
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


@app.exception_handler(SpaceFull)
def _space_full(request, exc):
    # 409：目标空间已经两个人了，是「状态冲突」，不是格式错误
    return JSONResponse(status_code=409, content={"error": "SpaceFull", "detail": str(exc)})


@app.exception_handler(AlreadyInFullSpace)
def _already_in_full_space(request, exc):
    return JSONResponse(
        status_code=409, content={"error": "AlreadyInFullSpace", "detail": str(exc)}
    )


@app.exception_handler(MemoryNotFound)
def _memory_not_found(request, exc):
    return JSONResponse(status_code=404, content={"error": "MemoryNotFound", "detail": str(exc)})


@app.exception_handler(ProposalNotFound)
def _proposal_not_found(request, exc):
    return JSONResponse(status_code=404, content={"error": "ProposalNotFound", "detail": str(exc)})


@app.exception_handler(NotMemoryOwner)
def _not_memory_owner(request, exc):
    return JSONResponse(status_code=403, content={"error": "NotMemoryOwner", "detail": str(exc)})


@app.exception_handler(UsernameAlreadyExist)
def _username_taken(request, exc):
    return JSONResponse(status_code=409, content={"error": "UsernameAlreadyExist", "detail": str(exc)})


@app.exception_handler(InvalidPassword)
def _invalid_password(request, exc):
    return JSONResponse(status_code=400, content={"error": "InvalidPassword", "detail": str(exc)})


@app.exception_handler(InvalidUsername)
def _invalid_username(request, exc):
    return JSONResponse(status_code=400, content={"error": "InvalidUsername", "detail": str(exc)})


@app.exception_handler(InvalidPhone)
def _invalid_phone(request, exc):
    return JSONResponse(status_code=400, content={"error": "InvalidPhone", "detail": str(exc)})


@app.exception_handler(PhoneAlreadyBound)
def _phone_bound(request, exc):
    return JSONResponse(status_code=409, content={"error": "PhoneAlreadyBound", "detail": str(exc)})


@app.exception_handler(InvalidProfile)
def _invalid_profile(request, exc):
    return JSONResponse(status_code=400, content={"error": "InvalidProfile", "detail": str(exc)})


@app.exception_handler(InvalidCurrentPassword)
def _invalid_current_password(request, exc):
    # 400 而不是 401：token 是有效的，错的是表单里那个旧密码。
    # 回 401 会让前端以为登录失效，直接把人踢回登录页。
    return JSONResponse(
        status_code=400, content={"error": "InvalidCurrentPassword", "detail": str(exc)}
    )


@app.exception_handler(UserNotFound)
def _user_not_found(request, exc):
    return JSONResponse(status_code=401, content={"error": "UserNotFound", "detail": str(exc)})


@app.exception_handler(InvalidRefreshToken)
def _invalid_refresh_token(request, exc):
    # 401 而不是 403：这就是「你现在的登录状态无效了」，客户端该回登录页
    return JSONResponse(
        status_code=401, content={"error": "InvalidRefreshToken", "detail": str(exc)}
    )


@app.exception_handler(InvalidCredentials)
def _invalid_credentials(request, exc):
    return JSONResponse(status_code=401, content={"error": "InvalidCredentials", "detail": str(exc)})


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}