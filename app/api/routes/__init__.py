"""路由汇总。"""

from fastapi import APIRouter

from app.api.routes import chat, spaces, users

api_router = APIRouter(prefix="/api")
api_router.include_router(users.router)
api_router.include_router(spaces.router)
api_router.include_router(chat.router)
