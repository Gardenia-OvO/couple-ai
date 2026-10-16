"""数据库模型。

第一天的「情侣空间历史隔离」是进程内的一个字典：``histories = {"couple_A": [...], ...}``。
它能证明「不同空间的上下文不会串」，但一旦重启就全没了，也没有任何访问控制——
任何人只要能拿到进程里的那个 key，就能读到别人的对话。

第二天把它落成表，核心是把这一天的新概念定清楚：

    User（人） —— SpaceMember —— CoupleSpace（情侣空间） —— Conversation（会话） —— Message（消息）

- 一个用户可以属于多个情侣空间（现实里会有分手、会有测试账号）；
- 一个情侣空间下可以有多个会话（不同话题分开放）；
- 消息只挂在会话上，**不直接挂在空间上**，这样以后想按话题清理或归档都很自然；
- ``SpaceMember`` 是第三张关联表，它既是「谁在这个空间里」，也是**访问控制的唯一依据**：
  任何读写接口都先查这张表，查不到就 403。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """统一用带时区的 UTC 时间，避免以后跨时区部署时对不上。"""
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    """一个真人用户。第二天先不做密码，身份靠请求头里的 X-User-Id 传递。"""

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True, description="登录名，唯一")
    display_name: str = Field(default="", description="显示名，比如「小明」")
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class CoupleSpace(SQLModel, table=True):
    """情侣空间：两个人的共同数据边界。"""

    __tablename__ = "couple_spaces"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(description="空间名，比如「小明 & 小红」")
    invite_code: str = Field(index=True, unique=True, description="邀请码，对方凭它加入")
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class SpaceMember(SQLModel, table=True):
    """用户与情侣空间的关联，同时是访问控制的依据。"""

    __tablename__ = "space_members"
    __table_args__ = (UniqueConstraint("space_id", "user_id", name="uq_space_member"),)

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    role: str = Field(default="partner", description="owner 或 partner")
    joined_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Conversation(SQLModel, table=True):
    """一个话题下的一串对话。消息挂在会话上，不直接挂在空间上。"""

    __tablename__ = "conversations"

    id: int | None = Field(default=None, primary_key=True)
    space_id: int = Field(foreign_key="couple_spaces.id", index=True)
    title: str = Field(default="新的对话")
    # created_by 只是留个痕迹，权限判断一律走 SpaceMember
    created_by: int | None = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Message(SQLModel, table=True):
    """一条消息。

    ``role`` 只存 user / assistant 两种。system 提示词属于代码里的常量，
    不落库——否则用户改了提示词，历史记录就对不上当时到底用了哪一版。
    """

    __tablename__ = "messages"

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(foreign_key="conversations.id", index=True)
    role: str = Field(description="user 或 assistant")
    content: str

    # 第一天的耗时统计只在终端打印，刷新一下就没了，这里顺手存下来：
    # 后面做「响应速度」之类的分析就不用再补数据。
    first_token_ms: int | None = Field(default=None, description="首个可见 token 耗时，毫秒")
    total_ms: int | None = Field(default=None, description="整次请求耗时，毫秒")

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
