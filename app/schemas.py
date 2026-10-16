"""接口的请求体与响应体。

刻意和 ``app/models.py`` 分开：数据库表结构是内部实现，接口契约是对外的承诺。
两者混用的话，以后给表加一个内部字段（比如软删除标记）会直接泄漏到接口上，
而改接口字段又会牵动建表语句。
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import SQLModel


# ---------- 用户 ----------


class UserCreate(SQLModel):
    username: str
    display_name: str = ""


class UserRead(SQLModel):
    id: int
    username: str
    display_name: str
    created_at: datetime


# ---------- 情侣空间 ----------


class SpaceCreate(SQLModel):
    name: str


class SpaceJoin(SQLModel):
    invite_code: str


class SpaceRead(SQLModel):
    id: int
    name: str
    invite_code: str
    role: str
    created_at: datetime


# ---------- 会话 ----------


class ConversationCreate(SQLModel):
    title: str = "新的对话"


class ConversationRead(SQLModel):
    id: int
    space_id: int
    title: str
    created_at: datetime
    updated_at: datetime


class MessageRead(SQLModel):
    id: int
    conversation_id: int
    role: str
    content: str
    first_token_ms: int | None = None
    total_ms: int | None = None
    created_at: datetime


# ---------- 对话 ----------


class ChatRequest(SQLModel):
    content: str
    # 不传就自动新建一个会话，传了就接着这个会话聊
    conversation_id: int | None = None


class ChatReply(SQLModel):
    conversation_id: int
    answer: str
    first_token_ms: int | None = None
    total_ms: int | None = None
