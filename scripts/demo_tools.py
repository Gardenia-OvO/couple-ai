"""真模型跑一遍工具循环（企划书 9.1 的验收口径）。

三个能验证的问题 + 一个「本来就不该调工具」的问题：

1. 今天几号        —— 模型自己不知道，必须调 today，且答案要和本机日期一致
2. 到今天多少天     —— 要先 today 再 days_between，两步链
3. 100 天是哪天     —— 要先 today 再 add_days
4. 天气怎么样       —— 没有这个工具，**应该老实说查不了**，不能编

跑法（本机 NO_PROXY 含 [::1]，httpx 建客户端就崩，必须绕）：
    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/demo_tools.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from app.ai.agent import run_tools  # noqa: E402
from app.ai.chat import system_prompt  # noqa: E402
from app.ai.tools import local_today  # noqa: E402

QUESTIONS = [
    "今天几号，星期几？",
    "从 2026-10-15 到今天，一共多少天？",
    "我们从 2026-10-15 在一起，第 100 天是哪一天？",
    "今天北京天气怎么样？",
]


def show(question: str) -> None:
    print(f"\n{'=' * 60}\n问：{question}")

    answer, transcript = run_tools(
        [SystemMessage(content=system_prompt), HumanMessage(content=question)]
    )

    used = [
        f"{call['name']}({call['args']})"
        for message in transcript
        if getattr(message, "tool_calls", None)
        for call in message.tool_calls
    ]
    print(f"模型调用 {len([m for m in transcript if m.type == 'ai'])} 次")
    print(f"工具调用 {len(used)} 次：{used or '（没调）'}")

    for message in transcript:
        if message.type == "tool":
            print(f"  ← {message.content}")

    print(f"答：{answer}")


if __name__ == "__main__":
    print(f"本机日期（基准）：{local_today()}")
    for each in QUESTIONS:
        show(each)
