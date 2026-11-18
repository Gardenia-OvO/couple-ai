"""接口的请求体和响应体"""

from datetime import datetime

from sqlmodel import SQLModel


class ChatRequest(SQLModel):
    """发一条消息的请求体"""
    content: str


class ChatResponse(SQLModel):
    """回答"""
    answer: str

class RegisterRequest(SQLModel):
    username: str
    password: str


class LoginRequest(SQLModel):
    username: str
    password: str


class RegisterResponse(SQLModel):
    id: int
    username: str


class TokenResponse(SQLModel):
    token: str
    token_type: str = "bearer"


# ── 查询接口的响应体（第四天）─────────────────────────────────
#
# 刻意不直接返回 table=True 的模型：
#   ① table 模型会把所有列都吐出去（User 的 password_hash 就是这么漏的）；
#   ② 数据库里有什么 ≠ 接口该给什么，这两件事要分开写才能不同步地演进。

class SpaceOut(SQLModel):
    id: int
    spacename: str
    invite_code: str


class ConversationOut(SQLModel):
    id: int
    space_id: int
    title: str
    updated_at: datetime


class MessageOut(SQLModel):
    id: int
    role: str
    content: str
    created_at: datetime


class MessagePage(SQLModel):
    """一页消息。has_more 让客户端知道「还要不要再请求」。"""
    items: list[MessageOut]
    has_more: bool

# ── 空间生命周期（第五天）─────────────────────────────────────

class CreateSpaceRequest(SQLModel):
    """建空间：只需要一个名字，邀请码由服务端生成。"""
    spacename: str


class JoinSpaceRequest(SQLModel):
    """凭邀请码加入。"""
    invite_code: str


class MemberOut(SQLModel):
    """花名册里的一条。带 username 是因为 user_id 对人没有意义。"""
    user_id: int
    username: str
    role: str
    joined_at: datetime

# ── 长期记忆（第五天 · B 块）──────────────────────────────────

class CreateMemoryRequest(SQLModel):
    """记一条。类别给默认值，前端只填正文也能用。"""
    content: str
    category: str = "其他"


class MemoryOut(SQLModel):
    """一条记忆。带 created_by，前端才能标「谁记的」——它同时是删除权限的依据。"""
    id: int
    content: str
    category: str
    created_by: int | None
    created_at: datetime
