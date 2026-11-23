"""引擎参数：SQLite 和 MySQL 的差异只允许出现在 `app/db.py` 里。

这里守的两种错法都很贵，而且都不是业务逻辑能兜住的：

  · 给 MySQL 传 `check_same_thread` → `create_engine` 当场 TypeError，
    报错长得像「驱动没装」
  · SQLite 忘了开外键 → 测试和开发期都绿，上线那天才 ForeignKeyViolation
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel

from app import db
from app.models import Message

MYSQL_URL = "mysql+pymysql://u:p@127.0.0.1:3306/couple_ai?charset=utf8mb4"


def test_sqlite_gets_its_own_connect_args():
    kwargs = db.engine_kwargs("sqlite:///couple_ai.db")

    assert kwargs["connect_args"] == {"check_same_thread": False}
    assert "pool_pre_ping" not in kwargs


def test_mysql_never_sees_sqlite_only_arguments():
    kwargs = db.engine_kwargs(MYSQL_URL)

    assert "check_same_thread" not in kwargs["connect_args"]
    assert kwargs["connect_args"] == {"charset": "utf8mb4"}
    # 服务重启 / wait_timeout 掐断连接后，第一条请求不该 500
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["pool_recycle"] == 3600


def test_mysql_engine_can_be_built():
    """真正建一次引擎，但不连接 —— 参数错了在这一步就会 TypeError。"""
    engine = create_engine(MYSQL_URL, **db.engine_kwargs(MYSQL_URL))

    assert engine.dialect.name == "mysql"
    assert engine.pool._pre_ping is True
    engine.dispose()


def test_database_url_defaults_to_local_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.database_url() == "sqlite:///couple_ai.db"

    monkeypatch.setenv("DATABASE_URL", "  ")
    assert db.database_url() == "sqlite:///couple_ai.db"


def test_sqlite_foreign_keys_are_actually_on(tmp_path):
    """写一条指向不存在会话的消息：必须被拒。"""
    engine = create_engine(f"sqlite:///{tmp_path / 'fk.db'}")
    db.enable_sqlite_foreign_keys(engine)
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        session.add(Message(conversation_id=999999, role="user", content="孤儿"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_mysql_engine_does_not_get_the_sqlite_pragma(monkeypatch):
    """给 MySQL 挂 PRAGMA 监听器会在每条连接上抛语法错误，必须提前跳过。"""
    registered = []
    monkeypatch.setattr(
        db.event, "listens_for", lambda *args, **kwargs: registered.append(args) or (lambda fn: fn)
    )

    engine = create_engine(MYSQL_URL, **db.engine_kwargs(MYSQL_URL))
    db.enable_sqlite_foreign_keys(engine)
    engine.dispose()

    assert registered == []
