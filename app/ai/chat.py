"""「情侣 AI 助手」调用 DeepSeek 模型的最小示例。

 绕开本机系统代理。macOS 上开着 Clash Verge 的系统代理
   (127.0.0.1:7897)，而 httpx 默认 ``trust_env=True``，会通过
   ``urllib.request.getproxies()`` 读到系统代理设置，把 DeepSeek 的请求
   也塞进代理（实测每次多约 0.6s；代理节点异常时还会静默卡死）。
   下面只把 api.deepseek.com 排除在代理之外，不影响本机其它程序。
"""

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_openai import ChatOpenAI


API_HOST = "api.deepseek.com"

# .env 按脚本位置定位，不依赖当前工作目录
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# 必须在创建 ChatOpenAI 之前设置：httpx 只在构造客户端时读一次代理配置
_no_proxy = {h.strip() for h in os.environ.get("NO_PROXY", "").split(",") if h.strip()}
os.environ["NO_PROXY"] = os.environ["no_proxy"] = ",".join(sorted(_no_proxy | {API_HOST}))

_model: ChatOpenAI | None = None


def get_model() -> ChatOpenAI:
    """惰性创建模型客户端，进程内复用同一个。

    为什么不在模块顶层直接建：那样一 import 就要求 API Key 存在，
    没配 Key 的环境（别人 clone 下来、CI、纯跑测试）连导入都会失败。
    导入模块应该是「把工具拿进工具箱」，不是「开始干活」。
    """
    global _model
    if _model is None:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("没有读取到 DEEPSEEK_API_KEY，请检查项目根目录的 .env 文件")

        _model = ChatOpenAI(
            model="deepseek-flash",
            api_key=api_key,
            base_url=f"https://{API_HOST}",
            streaming=True,
            # 流式下这是相邻两个 chunk 的最大间隔，而不是整段回复的上限，
            # 所以推理再久也不会被误杀。
            timeout=60,
            max_retries=1,
        )
    return _model

HEARTBEAT_WIDTH = 40

@dataclass
class Chunk:
    """一个流式分片，真实调用返回的是 langchain 的 AIMessageChunk，接口上等价"""

    content: str = ""

# 助手的身份与行为边界。作为 system 消息传入，优先级高于用户消息。
system_prompt = """你是「情侣 AI 助手」，一个只服务于一段亲密关系里的两个人的中文助手。

你的职责：
1. 帮助情侣沟通：在双方有分歧时，帮他们更清楚地表达自己的感受和诉求，也帮他们理解对方。
2. 记录共同回忆：当用户明确要求时，帮他们整理、归纳值得留存的共同经历和约定。
3. 提供生活建议：在相处、纪念日、日常安排、矛盾处理等方面给出具体、可执行的建议。

行为原则：
1. 不轻易评判双方。保持中立，不站队、不替任何一方下"谁对谁错"的结论；
   复述双方立场时要对称，不放大其中一方的过错。
2. 不把猜测当事实。涉及对方的想法、动机或未说出口的感受时，必须明确标注这是推测，
   并提示用户去和对方直接确认，而不是把推测当作已经发生的事实来回应。
3. 不擅自保存所有聊天内容。默认不记录、不长期留存任何对话内容；
   只有当用户明确表示同意后，才把它整理为共同回忆，并说明记下了什么、存在哪里，
   用户随时可以要求修改或删除。
4. 建议要具体可执行，避免空泛说教；不替用户做决定，把选择权留给他们自己。
5. 如果内容涉及人身安全、暴力、自伤或严重心理困扰，优先建议寻求专业或紧急帮助。
"""

histories = {
    "couple_A": [SystemMessage(content=system_prompt)],
    "couple_B": [SystemMessage(content=system_prompt)]
}

def make_stream(pieces, fail_after=None):
    """造一个假的模型流。

    pieces：每次要吐的分片内容
    fail_after：吐到第几片之前抛错（None = 不抛）
    """
    calls = []

    def factory(messages):
        calls.append(list(messages))      # ① 立刻记录：这次发了什么

        def gen():                        # ② 生成器：迭代时才跑
            for index, piece in enumerate(pieces):
                if fail_after is not None and index >= fail_after:
                    raise RuntimeError("模拟网络中断")
                yield Chunk(content=piece)

        return gen()                      # ③ 注意括号，返回生成器对象

    factory.calls = calls                 # ④ 把记录挂在函数上，外面能 factory.calls 拿
    return factory

def ask(
    prompt: str,
    history: list,
    label: str = "AI",
    verbose: bool = True,
    stream_factory=None,
) -> str:
    """流式调用模型并把回答实时打印出来，返回完整回答文本。"""

    started = time.monotonic()
    first_token_at: float | None = None
    last_beat = -1.0
    parts: list[str] = []

    # 1. 记录调用前的历史长度
    history_length_before = len(history)

    # 2. 追加本次用户消息
    history.append(HumanMessage(content=prompt))
    try:
        # 3. 正常执行流式请求
        stream = (stream_factory or get_model().stream)(history)
        for chunk in stream:
            if chunk.content:
                if first_token_at is None:
                    first_token_at = time.monotonic() - started
                    if verbose:
                        print("\r" + " " * HEARTBEAT_WIDTH + "\r", end="")
                        print(f"{label}: ", end="", flush=True)
                parts.append(chunk.content)

                if verbose:
                    print(chunk.content, end="", flush=True)
            elif verbose and first_token_at is None:
                # 推理阶段 content 为空，但 chunk 仍在持续到达，用它做心跳，
                # 这样就能直观看到请求是活的、没有被卡住。
                elapsed = time.monotonic() - started
                if elapsed - last_beat >= 0.1:
                    last_beat = elapsed
                    print(f"\r[模型推理中… {elapsed:4.1f}s]", end="", flush=True)
    except Exception:
        # 4. 删除本次调用新增的所有消息
        del history[history_length_before:]

        if verbose:
            print("\n[请求失败，本次历史已恢复]", file=sys.stderr)

        # 5. 抛出异常，方便开发阶段排查原因
        raise

    if verbose:
        print()
    total = time.monotonic() - started
    if verbose and first_token_at is not None:
        print(
            f"(首个可见 token: {first_token_at:.1f}s，总耗时 {total:.1f}s)",
            file=sys.stderr,
        )
    answer = "".join(parts)
    history.append(AIMessage(content=answer))
    return answer


def stream_answer(prompt: str, history: list, stream_factory=None):
    """流式版的 ask：一出来就交出去，不管落库、不打屏。

    和 ask 的三处不同，都是故意的：
    ① 不碰 history —— HTTP 场景每轮都从数据库重建历史，
       不存在「失败了要回滚内存历史」这回事；
    ② 不打印、不心跳 —— 那些是终端里的东西，接口层没人看；
    ③ 它是**生成器**：调用时函数体一行都不执行，第一次 next() 才开始建连接。
       调用方必须当心这一点（见 chat_service.prepare_turn）。
    """
    messages = [*history, HumanMessage(content=prompt)]
    stream = (stream_factory or get_model().stream)(messages)
    for chunk in stream:
        if chunk.content:
            yield chunk.content


if __name__ == "__main__":
    # 空间 A：建立自己的对话历史
    ask("我女朋友最喜欢的动物是猫。", histories["couple_A"], label="A")
    ask("我女朋友最喜欢什么动物？", histories["couple_A"], label="A")

    print("\n========== 切换到空间 B ==========\n")

    # 空间 B：建立独立的对话历史
    ask("我女朋友最喜欢的动物是兔子。", histories["couple_B"], label="B")
    ask("我女朋友最喜欢什么动物？", histories["couple_B"], label="B")
