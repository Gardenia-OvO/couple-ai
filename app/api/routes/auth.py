"""认证接口。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session
from app.api.deps import current_user_id, get_secret

from app.db import get_session
from app.models import User
from app.schemas import LoginRequest, RegisterRequest, RegisterResponse, TokenResponse, UserOut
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


@router.get("/me", response_model=UserOut, summary="我是谁")
def me(
    session: Session = Depends(get_session),
    user_id: int = Depends(current_user_id),
) -> UserOut:
    """当前 token 对应的人。

    前端需要这个才分得清「我发的」和「Ta 发的」——token 里只有 user_id，
    而屏幕上该显示的是 username。用户被删了但 token 还没过期时给 401，
    让客户端回到登录页，而不是拿着一个指向空气的身份继续请求。
    """
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    return UserOut(id=user.id, username=user.username)
