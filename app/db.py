"""数据库引擎：一个 `DATABASE_URL` 同时管开发用的 SQLite 和部署用的 MySQL。

两边的差异全部收在这个文件里，别的地方不许出现 `if sqlite`：

| 差异 | SQLite | MySQL | 不处理的后果 |
| :--- | :--- | :--- | :--- |
| 连接参数 | `check_same_thread=False`（FastAPI 在线程池里跑同步依赖，连接会跨线程） | **不能带**这个参数 | `TypeError: unexpected keyword argument 'check_same_thread'`——建引擎那一步就崩，和账号密码、网络都无关 |
| 外键 | 默认**关闭**，每条连接都要 `PRAGMA` 打开 | 默认开启 | 开发期写进的脏数据，上线那天才炸 |
| 连接失效 | 不会 | 服务重启 / `wait_timeout` 都会掐断 | 第二天第一条请求 500（`MySQL server has gone away`） |
| 字符集 | 无 | 默认未必是 utf8mb4 | 中文和 emoji 变问号 |

`DATABASE_URL` 的两种形态（完整清单见 `.env.example`）：

    sqlite:///couple_ai.db                                              # 默认，开发 / 测试
    mysql+pymysql://user:pass@127.0.0.1:3306/couple_ai?charset=utf8mb4  # 部署
"""

import os

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app import models  # noqa: F401  ← 导入即注册表结构

DEFAULT_URL = "sqlite:///couple_ai.db"

_engine = None


def database_url() -> str:
    """当前要连的库。空值（包括只有空格）当成没配，退回默认的本地 SQLite。"""
    return (os.getenv("DATABASE_URL") or "").strip() or DEFAULT_URL


def is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def engine_kwargs(url: str) -> dict:
    """按库类型给 `create_engine` 的参数。

    单独抽出来是为了能测：这些参数写错的症状是「一创建引擎就 TypeError」，
    而不是走到某个业务分支才出错。
    """
    if is_sqlite(url):
        # FastAPI 的同步依赖跑在线程池里：连接是建在 A 线程、用在 B 线程的，
        # SQLite 默认不许这样（它自己的线程安全检查）。
        return {"connect_args": {"check_same_thread": False}}

    # MySQL：连接不是永久的。pre_ping 在借出连接前打一次「还活着吗」，
    # 死了就换一条——否则服务重启后第一条请求必然 500。
    # pool_recycle 主动在服务端掐断之前回收（MySQL 默认 wait_timeout 8 小时）。
    return {
        "pool_pre_ping": True,
        "pool_recycle": 3600,
        # 不靠 URL 里的 ?charset=：漏写一次就是「中文变问号」，
        # 这种错误在测试里看不出来（测试库也可能恰好是 utf8mb4）。
        "connect_args": {"charset": "utf8mb4"},
    }


def enable_sqlite_foreign_keys(engine) -> None:
    """SQLite 的外键约束是**每条连接**的开关，不是建表时的属性。

    所以挂在 engine 的 connect 事件上：连接池里每新建一条就打开一次。
    换 MySQL 就不需要——那边默认开。
    """
    if not is_sqlite(str(engine.url)):
        return

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def get_engine():
    """惰性创建引擎，进程内复用同一个。"""
    global _engine
    if _engine is None:
        url = database_url()
        # SQL 异常可能携带消息正文或记忆，禁止把绑定参数写到错误日志。
        _engine = create_engine(url, hide_parameters=True, **engine_kwargs(url))
        enable_sqlite_foreign_keys(_engine)
    return _engine


def init_db() -> None:
    """建表。表已存在时是空操作，反复调用安全。

    注意它**只建不迁**：已经存在的表不会因为模型改了类型而变化。
    老 SQLite 库补列用 `scripts/migrate_*.py`；换 MySQL 是新建库，一次建全。
    """
    if not SQLModel.metadata.tables:
        raise RuntimeError("没有任何表被注册 —— 检查 db.py 顶部有没有 import app.models")

    SQLModel.metadata.create_all(get_engine())


def chat_engine(engine):
    # 向量排序可能很慢。MySQL 默认可重复读会使排序后的复核仍看见已撤回的授权。
    if engine.dialect.name == "mysql":
        return engine.execution_options(isolation_level="READ COMMITTED")
    return engine


def get_chat_session():
    with Session(chat_engine(get_engine())) as session:
        yield session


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
