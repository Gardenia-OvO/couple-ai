import os

from sqlmodel import SQLModel, create_engine, Session

from app import models  # noqa: F401  ← 导入即注册表结构

_engine = None


def get_engine():
    """惰性创建引擎，进程内复用同一个。"""
    global _engine
    if _engine is None:
        url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
        _engine = create_engine(url, connect_args={"check_same_thread": False})
    return _engine


def init_db() -> None:
    """建表。表已存在时是空操作，反复调用安全。"""
    if not SQLModel.metadata.tables:
        raise RuntimeError("没有任何表被注册 —— 检查 db.py 顶部有没有 import app.models")

    SQLModel.metadata.create_all(get_engine())

def get_session():
    """给 FastAPI 用的依赖：每个请求一个会话，请求结束自动关闭"""
    with Session(get_engine()) as session:
        yield session

def reset_engine() -> None:
    """丢掉当前引擎，下次重新按配置建,测试里切换数据库用"""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None