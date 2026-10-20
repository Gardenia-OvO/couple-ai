import os

from sqlmodel import SQLModel, create_engine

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
_engine = None            # 模块级变量

def get_engine():
    """惰性创建引擎"""
    global _engine
    if _engine is None:
        url = os.getenv("DATABASE_URL", "sqlite:///couple_ai.db")
        _engine = create_engine(url, connect_args={"check_same_thread": False})
    return _engine


def init_db() -> None:
    """建表前先确认「真有表被注册」"""
    if not SQLModel.metadata.tables:
        raise RuntimeError("没有任何表被注册 —— 检查 db.py 顶部有没有 import app.models")
    SQLModel.metadata.create_all(get_engine())