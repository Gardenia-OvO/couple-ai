"""调用 DeepSeek 的流式对话核心。

相比第一天，这一版改了三处，都是为了让「对话核心」能被 FastAPI 和测试复用：

1. **不再在导入时构造客户端。** 第一天 ``model`` 是模块级变量，导入即校验 API Key；
   现在换成 ``get_model()`` 惰性创建，没配 Key 的环境也能导入本模块（否则测试没法跑）。
2. **``ask()`` 增加 ``label`` 参数。** 第一天终端里恒定打印 ``A:``，切换到 B 空间时
   仍然显示 ``A:``——这是第一天日志里记下的问题 1，现在按调用方传入的空间名显示。
3. **``stream_factory`` 可注入。** 「流式请求中途失败」这件事没法靠真实网络稳定复现，
   把「从哪拿 chunk」抽成可替换的参数，测试就能造出一个「吐三个 chunk 然后抛错」的
   假流，从而严格验证失败时不会把残句写进历史。

流式内核写成了生成器 ``iter_reply``：SSE 接口要「一边收一边推给浏览器」，
生成器天生就是这个形状；如果只写成回调式，SSE 那边就得再套一个线程加队列把
「推」转成「拉」。``ask()`` 只是它的一个薄包装。
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_openai import ChatOpenAI

from app.core.config import get_settings

HEARTBEAT_WIDTH = 40

_model: ChatOpenAI | None = None


def get_model() -> ChatOpenAI:
    """惰性创建模型客户端，进程内复用同一个。"""
    global _model
    if _model is None:
        settings = get_settings()
        _model = ChatOpenAI(
            model=settings.chat_model,
            api_key=settings.require_api_key(),
            base_url=f"https://{settings.api_host}",
            streaming=True,
            # 流式下这是相邻两个 chunk 的最大间隔，而不是整段回复的上限，
            # 所以推理再久也不会被误杀。
            timeout=settings.request_timeout,
            max_retries=1,
        )
    return _model


@dataclass
class Chunk:
    """一个流式分片。真实调用返回的是 langchain 的 AIMessageChunk，接口上等价。"""

    content: str = ""


@dataclass
class StreamStats:
    """一次流式调用的过程统计。

    由调用方持有并传进来，因为生成器没法通过 ``return`` 把结果交给 ``for`` 循环
    （``return`` 的值会被塞进 ``StopIteration``）。让调用方拿着这个对象，
    流结束后直接读，比去接 ``StopIteration`` 清楚得多。
    """

    parts: list[str] = field(default_factory=list)
    first_token_seconds: float | None = None
    total_seconds: float = 0.0
    chunk_count: int = 0

    @property
    def text(self) -> str:
        return "".join(self.parts)


class ChatRequestError(RuntimeError):
    """模型请求失败。

    带上 ``partial_text``：失败可能发生在中途，此时终端上已经显示了半句话，
    但**这半句不能算作回答**。服务层据此决定不落库，日志里也能看出失败得有多深。
    """

    def __init__(
        self,
        message: str,
        *,
        partial_text: str = "",
        first_token_seconds: float | None = None,
    ):
        super().__init__(message)
        self.partial_text = partial_text
        self.first_token_seconds = first_token_seconds

    @property
    def failed_mid_stream(self) -> bool:
        return bool(self.partial_text)


# 流来源：给一串消息，返回一个可迭代的 chunk 序列
StreamFactory = Callable[[list[BaseMessage]], Iterable[object]]


def iter_reply(
    messages: list[BaseMessage],
    stats: StreamStats,
    *,
    label: str = "AI",
    verbose: bool = True,
    stream_factory: StreamFactory | None = None,
) -> Iterator[str]:
    """逐段产出回复文本，同时把过程写进 ``stats``。

    这一层**不碰任何历史列表**，只负责「把流读干净」。历史怎么加、失败怎么回滚，
    由 ``ask()`` / 服务层决定——把两件事分开，回滚逻辑才有唯一的入口。
    """
    started = time.monotonic()
    last_beat = -1.0

    stream = (stream_factory or get_model().stream)(messages)

    try:
        for chunk in stream:
            stats.chunk_count += 1
            text = getattr(chunk, "content", "") or ""
            if text:
                if stats.first_token_seconds is None:
                    stats.first_token_seconds = time.monotonic() - started
                    if verbose:
                        print("\r" + " " * HEARTBEAT_WIDTH + "\r", end="")
                        print(f"{label}: ", end="", flush=True)
                stats.parts.append(text)
                if verbose:
                    print(text, end="", flush=True)
                yield text
            elif verbose and stats.first_token_seconds is None:
                # 推理阶段 content 为空，但 chunk 仍在持续到达，用它做心跳，
                # 这样就能直观看到请求是活的、没有被卡住。
                elapsed = time.monotonic() - started
                if elapsed - last_beat >= 0.1:
                    last_beat = elapsed
                    print(f"\r[模型推理中… {elapsed:4.1f}s]", end="", flush=True)
    except Exception as exc:
        # 中途失败：终端上那半句已经被打印出去了，收不回来，
        # 但它不会被当成回答——partial_text 只用于定位问题。
        stats.total_seconds = time.monotonic() - started
        raise ChatRequestError(
            f"模型流式请求失败：{exc}",
            partial_text=stats.text,
            first_token_seconds=stats.first_token_seconds,
        ) from exc
    finally:
        if verbose:
            # 心跳提示是用 \r 覆盖在同一行的，收尾时清掉，避免和后续输出粘在一起
            print("\r" + " " * HEARTBEAT_WIDTH + "\r", end="", flush=True)

    stats.total_seconds = time.monotonic() - started
    if verbose:
        print()


def ask(
    prompt: str,
    history: list[BaseMessage],
    *,
    label: str = "AI",
    verbose: bool = True,
    stream_factory: StreamFactory | None = None,
) -> str:
    """追加用户消息 → 流式取回回答 → 成功写历史，失败回滚。

    回滚边界与第一天完全一致：**成功时历史 +2 条**（用户消息 + 完整 AI 回复），
    **失败时截断回调用前的长度**。区别只在于现在连「中途失败」也被这条边界覆盖了。
    """
    # 1. 记录调用前的历史长度
    history_length_before = len(history)

    # 2. 追加本次用户消息
    history.append(HumanMessage(content=prompt))

    stats = StreamStats()
    try:
        # 3. 正常执行流式请求（生成器要被读干净，回调里的工作才会全部发生）
        for _ in iter_reply(
            history,
            stats,
            label=label,
            verbose=verbose,
            stream_factory=stream_factory,
        ):
            pass
    except ChatRequestError as exc:
        # 4. 删除本次调用新增的所有消息（用户消息，以及可能存在的半截回复）
        del history[history_length_before:]
        if verbose:
            stage = "流式中途失败" if exc.failed_mid_stream else "请求失败"
            print(f"\n[{stage}，本次历史已恢复] {label}", file=sys.stderr)
        # 5. 抛出异常，方便调用方决定怎么对外汇报
        raise

    if verbose and stats.first_token_seconds is not None:
        print(
            f"(首个可见 token: {stats.first_token_seconds:.1f}s，"
            f"总耗时 {stats.total_seconds:.1f}s)",
            file=sys.stderr,
        )

    # 只有流正常读完了才写入正式历史：半截回答永远不进历史
    history.append(AIMessage(content=stats.text))
    return stats.text


if __name__ == "__main__":
    from langchain_core.messages import SystemMessage

    from app.ai.prompts import SYSTEM_PROMPT

    histories: dict[str, list[BaseMessage]] = {
        "couple_A": [SystemMessage(content=SYSTEM_PROMPT)],
        "couple_B": [SystemMessage(content=SYSTEM_PROMPT)],
    }

    # 空间 A：建立自己的对话历史
    ask("我女朋友最喜欢的动物是猫。", histories["couple_A"], label="A")
    ask("我女朋友最喜欢什么动物？", histories["couple_A"], label="A")

    print("\n========== 切换到空间 B ==========\n")

    # 空间 B：建立独立的对话历史
    ask("我女朋友最喜欢的动物是兔子。", histories["couple_B"], label="B")
    ask("我女朋友最喜欢什么动物？", histories["couple_B"], label="B")
