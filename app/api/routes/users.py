"""用户相关接口。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.schemas import UserCreate, UserRead
from app.services import space_service

router = APIRouter(prefix="/users", tags=["用户"])


@router.post("", response_model=UserRead, summary="注册用户（开发阶段无密码）")
def create_user(payload: UserCreate, session: SessionDep) -> UserRead:
    user = space_service.create_user(
        session, username=payload.username, display_name=payload.display_name
    )
    return UserRead.model_validate(user, from_attributes=True)


@router.get("/me", response_model=UserRead, summary="查看当前用户")
def read_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user, from_attributes=True)
