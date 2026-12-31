"""接口的请求体和响应体"""

from datetime import datetime
from typing import Literal

from pydantic import StrictFloat
from sqlmodel import Field, SQLModel

Visibility = Literal["private", "shared"]


class LocationRequest(SQLModel):
    """设备的 WGS84 坐标，仅用于本次所在区域查询。"""
    latitude: StrictFloat
    longitude: StrictFloat


class ChatRequest(SQLModel):
    """发一条消息的请求体

    `conversation_id` 不传就是「接着最近那个会话聊」——命令行和脚本一直
    是这么用的。前端有会话列表之后，会明确传它，避免「刚点开 A 会话，
    消息却写进 B 会话」这种由「最近」二字引起的错位。
    """
    content: str
    conversation_id: int | None = None
    # 这一轮的手机定位（WGS84）。不传就用资料里的城市/区域。
    # **不落库**：坐标只活在这一次工具调用里，历史消息里不该出现经纬度。
    latitude: float | None = None
    longitude: float | None = None


class ProposalOut(SQLModel):
    """一条还没写入的记忆提议。确认之前 memories 表里没有它。"""
    id: int
    content: str
    category: str
    subject: str
    visibility: Visibility
    about: str
    note: str
    supersedes_id: int | None = None
    status: str = "pending"


class ChatResponse(SQLModel):
    """回答。proposals 为空表示这一轮没有新的待确认记忆。"""
    answer: str
    proposals: list[ProposalOut] = []

class RegisterRequest(SQLModel):
    """注册。

    `phone` 可选：正式环境里账号要和手机号绑定，测试阶段允许不填。
    绑定动作就发生在这一次注册里；之后在个人资料里可以换绑。
    """
    username: str
    password: str
    phone: str | None = None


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
    # 空间资料是**两个人共享**的：谁打开空间资料页都看到同一份。
    anniversary: str = ""
    description: str = ""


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
    places: list[dict] = Field(default_factory=list)
    created_at: datetime


class MessagePage(SQLModel):
    """一页消息。has_more 让客户端知道「还要不要再请求」。"""
    items: list[MessageOut]
    has_more: bool

# ── 空间生命周期（第五天）─────────────────────────────────────

class CreateSpaceRequest(SQLModel):
    """建空间：只需要一个名字，邀请码由服务端生成。"""
    spacename: str


class UpdateSpaceRequest(SQLModel):
    """改空间资料。三个字段都可选：只改提交了的那几个。

    `anniversary` / `description` 传空串表示清空；不传表示不动。
    """
    spacename: str | None = None
    anniversary: str | None = None
    description: str | None = None


class JoinSpaceRequest(SQLModel):
    """凭邀请码加入。"""
    invite_code: str


class MemberOut(SQLModel):
    """花名册里的一条。

    除了 username，还带空间资料页要展示的公开资料（昵称/头像/生日/爱好）。
    **不带手机号，也不带所在城市**：手机号是账号凭证；城市是定位兜底，
    不该因为同处一个空间就互相可见。
    """
    user_id: int
    username: str
    display_name: str = ""
    avatar: str = ""
    birthday: str = ""
    hobbies: str = ""
    role: str
    joined_at: datetime


class CreateConversationRequest(SQLModel):
    """新开一个会话。标题可以不填——第一句话会补上。"""
    title: str = ""


class UserOut(SQLModel):
    """「我是谁」+ 个人资料。

    不返回 password_hash：这里显式挑字段，而不是把 User 表模型直接吐出去。
    手机号和所在城市只回给本人；花名册里没有它们。
    """
    id: int
    username: str
    display_name: str = ""
    phone: str | None = None
    avatar: str = ""
    birthday: str = ""
    hobbies: str = ""
    gender: str = ""
    area: str = ""


class UpdateProfileRequest(SQLModel):
    """改个人资料。

    每个字段都可选：只改提交了的那几个。`phone` 传空串会**解绑**（测试期
    允许；正式环境如果要求必绑，前端不会给解绑入口）。
    """
    display_name: str | None = None
    phone: str | None = None
    avatar: str | None = None
    birthday: str | None = None
    hobbies: str | None = None
    gender: str | None = None
    area: str | None = None


class ChangePasswordRequest(SQLModel):
    """改密码：要验证旧密码，否则拿到一台没锁屏的手机就能改掉。"""
    old_password: str
    new_password: str

# ── 长期记忆（第五天 · B 块）──────────────────────────────────

class CreateMemoryRequest(SQLModel):
    """记一条。类别给默认值，前端只填正文也能用。

    `subject` 不传就是未指定。self / partner / both 相对当前用户。
    """
    content: str
    category: str = "其他"
    subject: str | None = None
    visibility: Visibility = "private"


class UpdateMemoryRequest(SQLModel):
    """改一条。只动提交了的字段。"""
    content: str | None = None
    category: str | None = None
    subject: str | None = None
    visibility: Visibility | None = None


class MemoryOut(SQLModel):
    """一条记忆。带 created_by，前端才能标「谁记的」——它同时是删除权限的依据。

    `about` 是按当前请求的人换算过的主体，不是库里的原始枚举。
    """
    id: int
    visibility: Visibility
    etag: str
    content: str
    category: str
    created_by: int | None
    created_at: datetime
    subject: str = "unspecified"
    subject_user_id: int | None = None
    about: str = "未指定是关于谁"


class AcceptProposalOut(SQLModel):
    """确认提议的结果。action 是 created / updated / duplicate。"""
    memory: MemoryOut
    action: str
