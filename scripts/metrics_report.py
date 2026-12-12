"""把后端日志里的耗时 / token 汇总成一张表。

    .venv/bin/python scripts/metrics_report.py /tmp/uvicorn.log
    cat /tmp/uvicorn.log | .venv/bin/python scripts/metrics_report.py

只认两种行：

    ... metric llm {"ms": 1234.5, "in_tokens": 800, ...}      ← agent.py 写
    ... api POST /api/spaces/1/chat/stream -> 200 12.3ms ...  ← middleware.py 写

其余日志一律忽略，所以直接喂整份 uvicorn 日志就行。
不统计用户内容：日志里没有原话，只有数字和路径。
"""

import json
import sys

# SSE 那条请求的 api 行只代表「响应头就绪」，所以模型那段的耗时看 llm 行。


def parse_lines(lines):
    """把日志行解析成事件列表。坏行跳过，不因为一行坏了整份报表。"""
    events = []

    for line in lines:
        if " metric " in line:
            _, _, rest = line.partition(" metric ")
            name, _, payload = rest.partition(" ")
            try:
                fields = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if isinstance(fields, dict):
                events.append({"event": name, **fields})
            continue

        # 接口那一行是给人看的纯文本，这里按固定格式拆
        # 在 "api " 之后、以 " -> " 和 "ms rid=" 分段
        marker = " api "
        if marker not in line:
            continue
        _, _, rest = line.partition(marker)
        method, _, rest = rest.partition(" ")
        path, _, rest = rest.partition(" -> ")
        status, _, rest = rest.partition(" ")
        took, _, rest = rest.partition("ms rid=")
        try:
            events.append(
                {
                    "event": "api",
                    "method": method,
                    "path": path,
                    "status": int(status),
                    "ms": float(took),
                    "rid": rest.strip(),
                }
            )
        except ValueError:
            continue

    return events


def percentile(values, p: float):
    """线性插值分位数。空列表返回 None。"""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * (p / 100)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def _numbers(rows, key):
    return [row[key] for row in rows if isinstance(row.get(key), (int, float))]


def summarize(events):
    api = [event for event in events if event["event"] == "api"]
    llm = [event for event in events if event["event"] == "llm"]
    tool = [event for event in events if event["event"] == "tool"]

    api_ms = _numbers(api, "ms")
    llm_ms = _numbers(llm, "ms")
    ttft = _numbers([event for event in llm if event.get("stream")], "ttft_ms")
    tool_ms = _numbers(tool, "ms")

    return {
        "api": {
            "count": len(api),
            "p50": percentile(api_ms, 50),
            "p95": percentile(api_ms, 95),
        },
        "llm": {
            "count": len(llm),
            "p50": percentile(llm_ms, 50),
            "p95": percentile(llm_ms, 95),
            "ttft_p50": percentile(ttft, 50),
            "ttft_p95": percentile(ttft, 95),
            "in_tokens": sum(event.get("in_tokens") or 0 for event in llm),
            "out_tokens": sum(event.get("out_tokens") or 0 for event in llm),
        },
        "tool": {
            "count": len(tool),
            "failed": sum(1 for event in tool if event.get("ok") is False),
            "p95": percentile(tool_ms, 95),
        },
    }


def _ms(value) -> str:
    return "—" if value is None else f"{value:.1f}ms"


def format_report(summary) -> str:
    api, llm, tool = summary["api"], summary["llm"], summary["tool"]
    lines = [
        f"接口：{api['count']} 次    p50 {_ms(api['p50'])}    p95 {_ms(api['p95'])}",
        f"模型：{llm['count']} 次    整轮 p50 {_ms(llm['p50'])}    p95 {_ms(llm['p95'])}",
        f"      首字 p50 {_ms(llm['ttft_p50'])}    p95 {_ms(llm['ttft_p95'])}",
        f"      token 输入 {llm['in_tokens']:,} / 输出 {llm['out_tokens']:,}",
        f"工具：{tool['count']} 次    失败 {tool['failed']}    p95 {_ms(tool['p95'])}",
    ]
    if api["count"] == 0 and llm["count"] == 0:
        lines.append("（没有样本：确认日志级别是 INFO，且请求真的打到这个进程）")
    return "\n".join(lines)


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else "-"
    if source == "-":
        lines = sys.stdin
        events = parse_lines(lines)
    else:
        with open(source, encoding="utf-8", errors="replace") as handle:
            events = parse_lines(handle)

    print(f"事件 {len(events)} 条")
    print(format_report(summarize(events)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
