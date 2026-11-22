"""认证接口。

三种凭证、四条路：

  注册 / 登录  → 发一对（短期 access token + 长期 refresh token）
  刷新         → 用 refresh 换一对新的，旧的立刻作废（轮换）
  退出         → 只作废 refresh；access 是 JWT，收不回来，等它自己过期

为什么 access token 要短（2 小时）而 refresh 要长（30 天）：access 每个请求
都带、被偷走能用整个 TTL；refresh 只在校验时读一次、能撤销。寿命和权限分开，
才是「不用天天重新登录」和「丢了能收回来」同时成立的办法。
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlmodel import Session
from app.api.deps import current_user_id, get_secret

from app.db import get_session
from app.models import User
from app.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
    UserOut,
)
from app.security import ACCESS_TOKEN_TTL, create_token
from app.services.auth_service import (
    authenticate,
    issue_refresh_token,
    register_user,
    revoke_refresh_token,
    rotate_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["认证"])


def _session_pair(session: Session, *, user: User, secret: bytes) -> TokenResponse:
    """发一对凭证。登录和刷新共用，免得两处各写一份、慢慢长歪。"""
    return TokenResponse(
        token=create_token(user.id, secret),
        refresh_token=issue_refresh_token(session, user_id=user.id),
        expires_in=ACCESS_TOKEN_TTL,
    )


@router.post("/register", response_model=RegisterResponse, status_code=201, summary="注册")
def register(payload: RegisterRequest, session: Session = Depends(get_session)) -> RegisterResponse:
    user = register_user(session, username=payload.username, password=payload.password)
    # 显式挑字段：不返回 User 对象，免得 password_hash 跟着漏出去
    return RegisterResponse(id=user.id, username=user.username)


@router.post("/login", response_model=TokenResponse, summary="登录")
def login(
    payload: LoginRequest,
    session: Session = Depends(get_session),
    secret: bytes = Depends(get_secret),
) -> TokenResponse:
    user = authenticate(session, username=payload.username, password=payload.password)
    return _session_pair(session, user=user, secret=secret)


@router.post("/refresh", response_model=TokenResponse, summary="换一对新凭证")
def refresh(
    payload: RefreshRequest,
    session: Session = Depends(get_session),
    secret: bytes = Depends(get_secret),
) -> TokenResponse:
    """拿 refresh token 换新的 access token。

    轮换：这次用掉的 refresh token 立刻作废，响应里给一条新的。客户端必须
    用响应里的那条替换本地存储——继续用旧的那条，下一次就会被 401 挡住。
    """
    user, new_refresh = rotate_refresh_token(session, raw_token=payload.refresh_token)
    return TokenResponse(
        token=create_token(user.id, secret),
        refresh_token=new_refresh,
        expires_in=ACCESS_TOKEN_TTL,
    )


@router.post("/logout", status_code=204, summary="退出登录")
def logout(payload: RefreshRequest, session: Session = Depends(get_session)) -> Response:
    """作废 refresh token。幂等：重复退出、token 不存在都回 204。

    不要求带 access token：它可能已经过期了，而用户仍然有权把自己登出去。
    """
    revoke_refresh_token(session, raw_token=payload.refresh_token)
    return Response(status_code=204)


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
