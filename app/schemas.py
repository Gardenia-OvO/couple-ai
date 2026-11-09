"""接口的请求体和响应体"""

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