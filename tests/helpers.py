"""测试用的公共小工具。"""

import time

from langchain_core.messages import AIMessage, AIMessageChunk


# 测试专用的签名密钥。必须是 bytes（hmac 不接受 str），
# 而环境变量只能是 str —— 两处形态不同，但来源是这一个常量。
TEST_SECRET = b"test-only-secret-0123456789abcdef"


class FakeModel:
    """一个假模型，**两条调用路径都能喂**。

    项目里有两条路，它们对「模型」的要求不一样：

      · 流式路径（`agent.stream_tools`）要 `bind_tools(...).stream(messages)`
        返回一堆 `AIMessageChunk`，好让「边生成边给」成立；
      · 一次性路径（`agent.run_tools`）要 `bind_tools(...).invoke(messages)`
        返回一整条 `AIMessage`，因为 `tool_calls` 要和执行结果对上。

    两条路共用同一份 `calls` 记录和同一套 `fail_after` 注入——测试不必为
    「我传的是哪种假模型」分叉。

    `fail_after=None`：正常吐完所有分片
    `fail_after=1`：吐完第 1 片之后抛错，模拟「请求中途失败」
    """

    def __init__(self, pieces, fail_after=None, delay=0.0):
        self.pieces = list(pieces)
        self.fail_after = fail_after
        # delay > 0 时每片之间睡一会儿：只为验证「等待期会发心跳」，
        # 平时是 0，测试不该因为等而变慢。
        self.delay = delay
        self.calls: list[list] = []
        self.bound_tools: list[str] | None = None

    def _text_pieces(self):
        for index, piece in enumerate(self.pieces):
            if self.fail_after is not None and index >= self.fail_after:
                raise RuntimeError("模拟网络中断")
            if self.delay and index:
                time.sleep(self.delay)
            yield piece

    def bind_tools(self, tools):
        self.bound_tools = [each.name for each in tools]
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        return AIMessage(content="".join(self._text_pieces()))

    def stream(self, messages):
        self.calls.append(list(messages))
        for piece in self._text_pieces():
            yield AIMessageChunk(content=piece)


def make_stream(pieces, fail_after=None, delay=0.0):
    """造一个假模型。名字保留，调用点不用改。"""
    return FakeModel(pieces, fail_after=fail_after, delay=delay)


class ScriptedChat:
    """按「轮」给剧本的假模型，专门伺候流式工具调用。

    为什么不复用 `FakeModel`：那个只会把 `pieces` 拼成一条文本。而真模型给
    的 `tool_calls` 是**分片**来的（名字一片、参数可能再切几片），用整条
    `AIMessage` 去测，恰好把最容易写错的那一段跳过去了。

    每一轮是一串 `AIMessageChunk`；`stream` 一轮一轮吐，`invoke` 把一轮拼成
    一整条（拼的方法和 `agent.stream_tools` 里完全一样：片片相加）。
    """

    def __init__(self, *rounds):
        self.rounds = [list(one) for one in rounds]
        self.calls: list[list] = []
        self.bound_tools: list[str] | None = None

    def bind_tools(self, tools):
        self.bound_tools = [each.name for each in tools]
        return self

    def stream(self, messages):
        self.calls.append(list(messages))
        assert self.rounds, "剧本用完了：模型被多问了一轮"
        yield from self.rounds.pop(0)

    def invoke(self, messages):
        self.calls.append(list(messages))
        assert self.rounds, "剧本用完了：模型被多问了一轮"
        merged = None
        for chunk in self.rounds.pop(0):
            merged = chunk if merged is None else merged + chunk
        return merged


def text(*pieces):
    """一轮「只说文本」的剧本。"""
    return [AIMessageChunk(content=piece) for piece in pieces]


def tool_round(name: str, args: str = "{}", call_id: str = "call_1", split: int | None = None):
    """一轮「要工具」的剧本，参数按真实流那样切成两片。

    为什么要切：模型不会把 `{"start": "2026-10-15"}` 一次性给出来，
    它先给名字和前半个参数、再给后半个。`split` 可以指定从哪里切开。
    """
    cut = len(args) // 2 if split is None else split
    return [
        AIMessageChunk(
            content="",
            tool_call_chunks=[
                {"name": name, "args": args[:cut], "id": call_id, "index": 0}
            ],
        ),
        AIMessageChunk(
            content="",
            tool_call_chunks=[
                {"name": None, "args": args[cut:], "id": None, "index": 0}
            ],
        ),
    ]


def describe(messages):
    """把消息列表摊成一段文本，方便断言。"""
    return "\n".join(f"{type(m).__name__}: {m.content}" for m in messages)



def auth(token: str) -> dict:
    """Authorization 请求头。两个以上测试文件要用，就别各写一遍。"""
    return {"Authorization": f"Bearer {token}"}
