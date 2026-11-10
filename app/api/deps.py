"""接口层依赖"""

from fastapi import Depends, Header, HTTPException

from app.security import decode_token
from app import config

def get_secret() -> bytes:
    return config.get_secret()

def current_user_id(
        authorization: str | None = Header(default=None),
        secret:bytes = Depends(get_secret)
) -> int:
    """从 Authorization: Bearer <token> 里解出当前用户。

    三条路都指向同一个结果：401。
    - 没带这个头
    - 不是 "Bearer xxx" 的形状
    - token 验签不过 / 过期 / 是乱码
    """
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少有效的 Authorization 头")

    token = authorization.removeprefix("Bearer ")
    user_id = decode_token(token,secret)
    if user_id is None:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")

    return user_id

