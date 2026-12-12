"""启动阶段：先把嵌入模型加载好，别让第一句聊天替全站等。

三种结局都要守住：
  ① 正常：预热跑过、日志里能看到耗时；
  ② 开发环境加载失败：应用仍然能起（可以换 placeholder 做界面演示），但要留下警告；
  ③ 生产环境加载失败：拒绝启动——记忆检索不可用的服务不该上线。
"""

import logging

import pytest
from fastapi.testclient import TestClient


def test_startup_warms_the_model(session, caplog, monkeypatch):
    import app.main as main

    caplog.set_level(logging.INFO)
    called = []

    def fake_warm_up():
        called.append(True)
        return True

    monkeypatch.setattr(main, "warm_up", fake_warm_up)

    with TestClient(main.app):
        pass

    assert called == [True]
    assert any("嵌入模型已就绪" in record.getMessage() for record in caplog.records)


def test_embedding_failure_does_not_block_development(session, caplog, monkeypatch):
    import app.main as main

    caplog.set_level(logging.INFO)

    def boom():
        raise RuntimeError("模型下不下来")

    monkeypatch.setattr(main, "warm_up", boom)

    with TestClient(main.app):
        pass

    assert any("嵌入模型预热失败" in record.getMessage() for record in caplog.records)


def test_embedding_failure_stops_production(session, monkeypatch):
    import app.main as main

    # 生产检查本身也要过：不然会先在 config.load() 上失败，测不到这一条
    monkeypatch.setattr(main.config, "load", lambda: None)
    monkeypatch.setattr(main.config, "is_production", lambda: True)

    def boom():
        raise RuntimeError("模型下不下来")

    monkeypatch.setattr(main, "warm_up", boom)

    with pytest.raises(RuntimeError, match="嵌入模型加载失败"):
        with TestClient(main.app):
            pass
