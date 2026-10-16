"""测试夹具。

三件事：每个测试用独立的临时数据库、给 FastAPI 的 TestClient、
以及一个可以「按剧本出牌」的假模型流。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    """每个测试一个全新的 SQLite 文件。

    用文件而不是 ``sqlite:///:memory:``，是因为内存库在 SQLAlchemy 连接池下
    每条连接都是一个独立的空库，很容易出现「建表连的是 A 连接、查询走的是 B 连接」
    这种诡异故障。临时文件既隔离又不会有这个坑。

    ``get_settings`` 带 lru_cache、``get_engine`` 是模块级变量，两个缓存都要清，
    否则第二个测试拿到的还是上一个测试的库。
    """
    from app import db
    from app.core.config import get_settings

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    get_settings.cache_clear()
    db.reset_engine()

    db.init_db()
    yield db.get_engine()

    db.reset_engine()
    get_settings.cache_clear()


@pytest.fixture()
def session(engine) -> Session:
    with Session(engine) as s:
        yield s


@pytest.fixture()
def client(engine) -> TestClient:
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def use_stream(engine):
    """把接口用的「模型流来源」换成假流。

    ``get_stream_factory`` 是接口层的一个依赖，正常返回 None（走真实 DeepSeek）。
    用 ``dependency_overrides`` 覆盖它，测试就能在不联网、不花钱、结果完全确定的
    前提下跑完整的 HTTP 链路。这正是把「流从哪来」做成依赖、而不是写死在业务代码里的原因。
    """
    from app.api.deps import get_stream_factory
    from app.main import app

    def _use(factory):
        app.dependency_overrides[get_stream_factory] = lambda: factory
        return factory

    yield _use
    app.dependency_overrides.clear()
