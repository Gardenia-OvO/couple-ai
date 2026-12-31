"""
FastAPI 应用入口。

本机开发（只在自己电脑上访问）：

    .venv/bin/uvicorn app.main:app --reload

手机测试（手机和电脑同一个 WiFi，手机浏览器访问 http://<电脑局域网 IP>:8000）：

    .venv/bin/uvicorn app.main:app --host 0.0.0.0 --reload

`--host 0.0.0.0` 不是可选项：默认只监听 127.0.0.1，手机上访问不到。
"""

import logging
import os
import time
from contextlib import asynccontextmanager

from app import config

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from pathlib import Path

from dotenv import dotenv_values, load_dotenv

# 必须在导入 app.* 之前执行 —
_env_path = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(_env_path)
# 本机调试器可能注入空变量。生产环境尊重显式禁用。
if not config.is_production() and not os.getenv("BAIDU_MAP_AK", "").strip():
    _local_ak = (dotenv_values(_env_path).get("BAIDU_MAP_AK") or "").strip()
    if _local_ak:
        os.environ["BAIDU_MAP_AK"] = _local_ak


from app.ai.embedding import warm_up
from app.api.routes.activities import router as activities_router
from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.memories import router as memories_router
from app.api.routes.reminders import router as reminders_router
from app.api.routes.schedules import router as schedules_router
from app.api.routes.spaces import router as spaces_router
from app.db import get_engine, init_db
from app.logging_setup import setup_logging
from app.middleware import RequestMetrics
from app.schema_check import schema_problems
from app.services.errors import (
    AlreadyInFullSpace,
    ConversationNotFound,
    MemoryConflict,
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

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.load()
    init_db()          # 应用启动时建表（只建不改：缺列由下面这一步拦）

    # 老库少一列时，应用照样能起来、能登录，直到某条查询真的用到它才 500。
    # 宁可在启动时带着清单拒绝启动，也不要把这件事留到用户面前。
    problems = schema_problems(get_engine())
    if problems:
        detail = "\n".join(f"  · {one}" for one in problems)
        raise RuntimeError(
            "数据库表结构落后于模型（create_all 只建表、不改旧表）：\n"
            f"{detail}\n"
            "先跑 .venv/bin/python scripts/doctor.py 看清单，"
            "再按 docs/开发路线图.md 跑对应的 migrate_*.py。"
        )

    # 嵌入模型也在这里加载：缓存命中 0.3–0.7s，首次下载 95MB 约 22s。
    # 这笔账放在启动时是「启动慢一次」，放在第一句聊天上就是「卡死半天」——
    # 而且那段时间连心跳都还没开始（心跳在流里面，提示词在流之前拼）。
    started = time.perf_counter()
    try:
        warmed = warm_up()
    except Exception as exc:
        if config.is_production():
            # 生产环境记忆检索是核心功能：带着一个加载不了的模型启动，等于
            # 把 500 留给第一个用户。宁可现在失败。
            raise RuntimeError(f"嵌入模型加载失败，记忆检索不可用：{exc}") from exc
        log.warning(
            "嵌入模型预热失败：第一句聊天会现场再试一次，仍然失败就换 "
            "EMBED_BACKEND=placeholder 做界面演示",
            exc_info=True,
        )
    else:
        if warmed:
            log.info("嵌入模型已就绪（%.1fs）", time.perf_counter() - started)

    log.info("启动完成：数据库表结构与模型一致")
    yield


# ① 先创建 app
setup_logging()      # 必须在第一条业务日志之前，否则 INFO 会被默认级别吞掉
log.info("百度地图 AK %s", "已加载" if os.getenv("BAIDU_MAP_AK", "").strip() else "未配置")
app = FastAPI(title="InSync", version="0.2.0", lifespan=lifespan)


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
    # 让浏览器里的前端也能读到这个头，出问题时可以把 id 报给后端
    expose_headers=["X-Request-ID"],
)

# 计时放在最外层（最后 add 的在外面）：连 CORS 和异常那一层也算进去
app.add_middleware(RequestMetrics)


# ③ 挂路由
app.include_router(chat_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(activities_router, prefix="/api")
app.include_router(spaces_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
# 旧端仍走受同一授权约束的接口。新版端只用 v2，避免旧服务忽略 visibility 后默认共享。
app.include_router(memories_router, prefix="/api", include_in_schema=False)
app.include_router(memories_router, prefix="/api/v2")
app.include_router(reminders_router, prefix="/api")
app.include_router(schedules_router, prefix="/api")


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


@app.exception_handler(MemoryConflict)
async def memory_conflict(request, exc):
    return JSONResponse(status_code=412, content={"error": "MemoryConflict", "detail": str(exc)})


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
def health():
    """活着 = 进程在**且**数据库能查。

    只回 {"status": "ok"} 的健康检查，在数据库挂掉时照样是绿的：
    编排器不会重启、你也不会收到告警，直到第一批用户发消息才发现。
    """
    try:
        with get_engine().connect() as connection:
            connection.exec_driver_sql("SELECT 1")
    except Exception:
        log.exception("健康检查失败：数据库不可用")
        return JSONResponse(status_code=503, content={"status": "error", "db": "down"})
    return {"status": "ok", "db": "ok"}
