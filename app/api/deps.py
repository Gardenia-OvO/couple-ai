"""接口层依赖"""

from fastapi import Depends, Header, HTTPException
from sqlmodel import Session

from app.db import get_session


def current_user_id(x_user_id: int | None = Header(default=None)) -> int:
    """从请求头 X-User-Id 取当前用户。

    ⚠️ 开发阶段的临时身份，没有安全性：改成别人的 id 就能冒充别人。
    真正的登录（JWT）属于后续工作，到时候只改这一个函数。
    """
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="缺少 X-User-Id 请求头")
    return x_user_id