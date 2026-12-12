"""表结构体检：`create_all` 只建不改，缺列必须在启动前就拦住。

这里的「坏库」不是造出来的假对象，是真的把本地临时库的列删掉——
体检脚本看到的就是它上线第一天会看到的东西。
"""

import pytest
from fastapi.testclient import TestClient

from app import db
from app.schema_check import missing_columns, missing_tables, schema_problems


def _exec(engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def test_fresh_database_is_clean(session):
    engine = db.get_engine()

    assert missing_tables(engine) == []
    assert missing_columns(engine) == []
    assert schema_problems(engine) == []


def test_missing_column_is_reported(session):
    engine = db.get_engine()
    _exec(engine, "ALTER TABLE users DROP COLUMN gender")

    assert "users.gender" in missing_columns(engine)
    assert any("users.gender" in problem for problem in schema_problems(engine))


def test_missing_table_is_reported_separately(session):
    engine = db.get_engine()
    _exec(engine, "DROP TABLE memories")

    assert "memories" in missing_tables(engine)
    # 整张表都没了，就不再把它下面的每一列各报一遍
    assert not any(problem.startswith("memories.") for problem in missing_columns(engine))


def test_app_refuses_to_start_with_a_stale_schema(session):
    """缺列不是「跑到某个接口才 500」，是启动就带着清单失败。"""
    engine = db.get_engine()
    _exec(engine, "ALTER TABLE users DROP COLUMN gender")

    from app.main import app

    with pytest.raises(RuntimeError) as caught:
        with TestClient(app):
            pass

    assert "users.gender" in str(caught.value)
    assert "doctor.py" in str(caught.value)


def test_doctor_reports_the_column_and_exits_nonzero(session, capsys):
    engine = db.get_engine()
    _exec(engine, "ALTER TABLE users DROP COLUMN gender")

    from scripts.doctor import main

    assert main() == 1
    out = capsys.readouterr().out
    assert "users.gender" in out
    assert "migrate_" in out


def test_doctor_passes_on_a_good_database(session, capsys):
    from scripts.doctor import main

    assert main() == 0
    assert "一致" in capsys.readouterr().out
