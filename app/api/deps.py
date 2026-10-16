"""接口层依赖。

FastAPI 的依赖默认**每个请求只算一次**（``use_cache=True``），所以下面
``current_user`` 里 ``Depends(get_session)`` 拿到的，和路由函数自己
``Depends(get_session)`` 拿到的是同一个 Session。这点很重要：如果它们各拿一个，
``current_user`` 查出来的对象就挂在另一个会话上，后面一改就报 detached。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlmodel import Session

from app.ai.chat import StreamFactory
from app.db import get_session
from app.models import User
from app.services import space_service
from app.services.errors import UserNotFound


def current_user_id(
    x_user_id: Annotated[int | None, Header(description="当前用户 ID（开发阶段临时身份）")] = None,
) -> int:
    """从请求头取当前用户。

    ⚠️ 这是**开发阶段的临时方案**，只用来先把「按用户隔离数据」这条链路打通。
    它没有任何安全性可言：把 ``X-User-Id`` 改成别人的 ID 就能冒充别人。
    真正的登录（密码哈希 + JWT 或会话 Cookie）属于后续工作，届时只需要把
    这个函数换成「验签并解出用户 ID」，其它代码不用动——这也是为什么身份
    统一从这里取，而不是在路由里各写各的。
    """
    if x_user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少 X-User-Id 请求头",
        )
    return x_user_id


def current_user(
    user_id: Annotated[int, Depends(current_user_id)],
    session: Annotated[Session, Depends(get_session)],
) -> User:
    try:
        return space_service.get_user(session, user_id)
    except UserNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在，请先注册",
        ) from exc


def get_stream_factory() -> StreamFactory | None:
    """模型流的来源。

    正常运行返回 ``None``，表示走 ``ChatOpenAI.stream`` 真实调用。
    测试里用 ``app.dependency_overrides`` 覆盖它，就能塞进一个假的流，
    从而在不联网、不花钱的前提下测出「中途失败」这类真实网络很难复现的情况。
    """
    return None


SessionDep = Annotated[Session, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]
StreamFactoryDep = Annotated[StreamFactory | None, Depends(get_stream_factory)]
