"""认证接口。"""

from fastapi import APIRouter, Depends
from sqlmodel import Session
from app.api.deps import get_secret

from app.db import get_session
from app.schemas import LoginRequest, RegisterRequest, RegisterResponse, TokenResponse
from app.security import create_token
from app.services.auth_service import authenticate, register_user

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/register", response_model=RegisterResponse, status_code=201, summary="注册")
def register(payload: RegisterRequest, session: Session = Depends(get_session)) -> RegisterResponse:
    user = register_user(session, username=payload.username, password=payload.password)
    # 显式挑字段：不返回 User 对象，免得 password_hash 跟着漏出去
    return RegisterResponse(id=user.id, username=user.username)


@router.post("/login", response_model=TokenResponse, summary="登录")
def login(payload: LoginRequest, session: Session = Depends(get_session), secret: bytes = Depends(get_secret)) -> TokenResponse:
    user = authenticate(session, username=payload.username, password=payload.password)
    return TokenResponse(token=create_token(user.id, secret))
