"""测试夹具：每个测试一个全新数据库 + 一份最小数据。"""

import pytest
from sqlmodel import Session

from app import db as db_module
from app.models import CoupleSpace, SpaceMember, User

from tests.helpers import TEST_SECRET


@pytest.fixture()
def session(tmp_path, monkeypatch):
    """每个测试一个全新的临时 SQLite 文件。

    用临时文件而不是内存库：内存库在连接池下每条连接都是独立的空库，
    容易出现「建表连的是 A 连接、查询走的是 B 连接」这类诡异问题。
    """
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    db_module.reset_engine()
    db_module.init_db()

    with Session(db_module.get_engine()) as s:
        yield s

    db_module.reset_engine()


@pytest.fixture()
def demo(session):
    """造一份最小数据：两个互不相干的情侣空间。

    space_a：小明 + 小红
    space_b：小刚 + 小蓝
    """
    ming = User(username="ming", display_name="小明")
    hong = User(username="hong", display_name="小红")
    gang = User(username="gang", display_name="小刚")
    lan = User(username="lan", display_name="小蓝")
    session.add_all([ming, hong, gang, lan])
    session.commit()

    space_a = CoupleSpace(spacename="小明 & 小红", invite_code="AAA111", created_by=ming.id)
    space_b = CoupleSpace(spacename="小刚 & 小蓝", invite_code="BBB222", created_by=gang.id)
    session.add_all([space_a, space_b])
    session.commit()

    session.add_all(
        [
            SpaceMember(space_id=space_a.id, user_id=ming.id),
            SpaceMember(space_id=space_a.id, user_id=hong.id),
            SpaceMember(space_id=space_b.id, user_id=gang.id),
            SpaceMember(space_id=space_b.id, user_id=lan.id),
        ]
    )
    session.commit()

    # 趁会话还活着，把 id 取成普通整数（否则出了会话会 DetachedInstanceError）
    return {
        "ming": ming.id,
        "hong": hong.id,
        "gang": gang.id,
        "lan": lan.id,
        "space_a": space_a.id,
        "space_b": space_b.id,
    }


@pytest.fixture()
def client(session):
    """HTTP 测试用的客户端，和 session 共用同一个临时库。

    依赖 session 是为了保证：库已经建好表了，TestClient 才启动。
    TestClient 的 with 会触发 lifespan（里面又调一次 init_db，空操作，安全）。
    """
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    """每条测试都给一把确定的密钥。

    autouse=True：几乎每条测试都会间接签/验 token，
    改成逐个声明迟早会漏一条。
    """
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET.decode())