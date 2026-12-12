"""度量事件：一行一个 `metric`，给 `scripts/metrics_report.py` 汇总。

为什么不引 Prometheus / OpenTelemetry：这个项目只有一台机器、一个进程，
需要的只是「跑完一轮，p50 / p95 多少、花了多少 token」。往日志里写结构化
的一行就够了，加一整套采集栈只会多一个会坏的东西。

格式固定为：

    metric <事件名> {"字段": 值, ...}

字段只放数字、字符串、None。日志里不出现用户原话 —— 只留长度和计数。
"""

import json
import logging

log = logging.getLogger("couple.metrics")

PREFIX = "metric"


def log_event(event: str, **fields) -> None:
    """记一个事件。`event` 用短名字：api / llm / tool。"""
    payload = json.dumps(fields, ensure_ascii=False, sort_keys=True)
    log.info("%s %s %s", PREFIX, event, payload)
