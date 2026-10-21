"""接口的请求体和响应体"""

from sqlmodel import SQLModel


class ChatRequest(SQLModel):
    """发一条消息的请求体"""
    content: str


class ChatResponse(SQLModel):
    """回答"""
    answer: str