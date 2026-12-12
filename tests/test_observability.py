"""观测：每个请求一行、每次模型调用一行、每个工具一行；健康检查要真查库。

守的不是「日志有没有打」，而是**打出来的东西能不能回答三个问题**：
这个请求多慢？这轮模型花了多少 token？工具失败了几次？
"""

import json
import logging

from langchain_core.messages import HumanMessage

from app.ai.agent import run_tools, stream_tools
from scripts.metrics_report import format_report, parse_lines, percentile, summarize
from tests.helpers import ScriptedChat, FakeModel, text, tool_round


def _metric_records(caplog, event: str) -> list[dict]:
    payloads = []
    for record in caplog.records:
        message = record.getMessage()
        if record.name == "couple.metrics" and message.startswith(f"metric {event} "):
            payloads.append(json.loads(message.split(" ", 2)[2]))
    return payloads


# ── 中间件 ────────────────────────────────────────────────────

def test_request_line_has_method_path_status_and_id(client, caplog):
    caplog.set_level(logging.INFO)
    response = client.get("/health")

    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 8

    lines = [r.getMessage() for r in caplog.records if r.name == "app.middleware"]
    assert any(
        "api GET /health -> 200" in line and "ms" in line and request_id in line
        for line in lines
    )


def test_client_request_id_is_echoed(client):
    response = client.get("/health", headers={"X-Request-ID": "abc12345"})
    assert response.headers["X-Request-ID"] == "abc12345"


# ── 健康检查 ──────────────────────────────────────────────────

class _BrokenEngine:
    def connect(self):
        raise RuntimeError("数据库挂了")


def test_health_is_red_when_database_is_down(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "get_engine", lambda: _BrokenEngine())
    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "db": "down"}


# ── 模型 / 工具 ────────────────────────────────────────────────

def test_agent_logs_llm_time_and_tokens(caplog):
    caplog.set_level(logging.INFO)
    run_tools([HumanMessage(content="你好")], model=FakeModel(["好。"]))

    events = _metric_records(caplog, "llm")
    assert len(events) == 1
    assert events[0]["stream"] is False
    assert events[0]["round"] == 1
    assert isinstance(events[0]["ms"], (int, float))
    # 假模型没有 usage_metadata：字段仍在，值是 None，报表里按 0 处理
    assert events[0]["in_tokens"] is None


def test_streaming_logs_first_token_time(caplog):
    caplog.set_level(logging.INFO)
    model = FakeModel(["你", "好"])
    list(stream_tools([HumanMessage(content="你好")], model=model))

    events = _metric_records(caplog, "llm")
    assert len(events) == 1
    assert events[0]["stream"] is True
    assert events[0]["ttft_ms"] is not None


def test_failed_tool_is_marked(caplog):
    caplog.set_level(logging.INFO)
    model = ScriptedChat(tool_round("not_a_tool", "{}"), text("好。"))
    run_tools([HumanMessage(content="你好")], model=model)

    events = _metric_records(caplog, "tool")
    assert len(events) == 1
    assert events[0]["name"] == "not_a_tool"
    assert events[0]["ok"] is False


# ── 报表 ──────────────────────────────────────────────────────

SAMPLE = [
    "2026-12-12 10:00:00 INFO app.middleware api GET /health -> 200 4.0ms rid=aaaa0001",
    '2026-12-12 10:00:01 INFO couple.metrics metric llm {"ms": 1000.0, "stream": true, "ttft_ms": 400.0, "in_tokens": 100, "out_tokens": 50}',
    '2026-12-12 10:00:02 INFO couple.metrics metric llm {"ms": 2000.0, "stream": true, "ttft_ms": 600.0, "in_tokens": 200, "out_tokens": 80}',
    '2026-12-12 10:00:03 INFO couple.metrics metric tool {"name": "today", "ok": false, "ms": 10.0}',
    "2026-12-12 10:00:04 INFO uvicorn 一条无关的日志",
    '2026-12-12 10:00:05 INFO couple.metrics metric llm {坏掉的 json',
]


def test_parse_ignores_unrelated_and_broken_lines():
    events = parse_lines(SAMPLE)

    assert [event["event"] for event in events] == ["api", "llm", "llm", "tool"]
    assert events[0]["path"] == "/health"
    assert events[0]["status"] == 200


def test_summary_computes_percentiles_and_tokens():
    summary = summarize(parse_lines(SAMPLE))

    assert summary["api"]["count"] == 1
    assert summary["llm"]["count"] == 2
    assert summary["llm"]["in_tokens"] == 300
    assert summary["llm"]["out_tokens"] == 130
    assert summary["llm"]["ttft_p50"] == 500.0
    assert summary["tool"]["failed"] == 1


def test_percentile_edges():
    assert percentile([], 50) is None
    assert percentile([7], 95) == 7
    assert percentile([10, 20, 30, 40], 50) == 25
    assert abs(percentile([10, 20, 30, 40], 95) - 38.5) < 1e-9


def test_report_is_readable():
    report = format_report(summarize(parse_lines(SAMPLE)))

    assert "接口：1 次" in report
    assert "模型：2 次" in report
    assert "输入 300" in report
    assert "失败 1" in report
