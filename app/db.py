"""数据库连接与会话。

用 SQLModel + SQLite：单文件、零配置，FastAPI 官方的搭档组合。
以后要换 MySQL / Postgres，只改 ``DATABASE_URL`` 和引擎参数，模型代码不用动。
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from app.core.config import get_settings

# 导入模型，让 SQLModel.metadata 拿到全部表定义
from app import models  # noqa: F401  (导入即注册表结构)

_engine = None


def get_engine():
    """惰性创建引擎。

    同样是为了避免「导入即连库」：测试里可以用内存库覆盖 DATABASE_URL，
    而不必先建好一个真实文件。
    """
    global _engine
    if _engine is None:
        settings = get_settings()
        connect_args = {}
        if settings.database_url.startswith("sqlite"):
            # SQLite 默认禁止跨线程使用连接，而 FastAPI 的同步依赖跑在线程池里
            connect_args["check_same_thread"] = False
        _engine = create_engine(settings.database_url, connect_args=connect_args)
    return _engine


def reset_engine() -> None:
    """丢开当前引擎，下次调用重新按配置建。测试里切换数据库用。"""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None


def init_db() -> None:
    """建表。表已存在时是空操作，可以放心反复调用。"""
    SQLModel.metadata.create_all(get_engine())


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每个请求一个会话，请求结束自动关闭。

    这里没有用「一个请求一个大事务」的写法，事务边界交给服务层显式控制，
    因为「请求失败时不能留下半条记录」这件事需要在服务层说清楚。
    """
    with Session(get_engine()) as session:
        yield session
