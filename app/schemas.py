"""接口的请求体和响应体"""

from datetime import datetime

from sqlmodel import SQLModel


class ChatRequest(SQLModel):
    """发一条消息的请求体

    `conversation_id` 不传就是「接着最近那个会话聊」——命令行和脚本一直
    是这么用的。前端有会话列表之后，会明确传它，避免「刚点开 A 会话，
    消息却写进 B 会话」这种由「最近」二字引起的错位。
    """
    content: str
    conversation_id: int | None = None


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
    """一次登录（或一次刷新）拿到的两种凭证。

    `token` 是短期 access token（JWT，每个请求都带）；`refresh_token` 是
    长期凭证，只在换 access 时用一次，换完就作废（轮换）。

    `expires_in` 是 access token 的剩余秒数：客户端可以据此提前刷新，
    而不是等一个 401 再补救。给 0 表示「服务端没说」，客户端就按 401 走。
    """
    token: str
    token_type: str = "bearer"
    refresh_token: str = ""
    expires_in: int = 0


class RefreshRequest(SQLModel):
    """刷新 / 退出登录的请求体。"""
    refresh_token: str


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
    """一条消息。

    `user_id` 是说话的人（AI 那条为 null）。前端靠它区分「我说的」和
    「Ta 说的」——没有这个字段时，两个人共享一个空间会把对方的话
    显示成自己发的。
    """
    id: int
    role: str
    content: str
    user_id: int | None = None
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


class CreateConversationRequest(SQLModel):
    """新开一个会话。标题可以不填——第一句话会补上。"""
    title: str = ""


class UserOut(SQLModel):
    """「我是谁」。前端要用它把消息分成「我说的」和「Ta 说的」。

    不返回 password_hash：这里显式挑字段，而不是把 User 表模型直接吐出去。
    """
    id: int
    username: str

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
