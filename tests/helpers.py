"""测试用的公共小工具。"""

from langchain_core.messages import AIMessage

from app.ai.chat import Chunk


# 测试专用的签名密钥。必须是 bytes（hmac 不接受 str），
# 而环境变量只能是 str —— 两处形态不同，但来源是这一个常量。
TEST_SECRET = b"test-only-secret-0123456789abcdef"


class FakeModel:
    """一个假模型，**同时**长着两张脸。

    为什么一张脸不够：项目里有两条调用路径，对「模型」的要求不一样——

      · 流式路径（`stream_answer`）要 `factory(messages)` 返回一个生成器，
        好让「边生成边返回」成立；
      · 工具路径（`run_tools`）要 `bind_tools(...)` + `invoke(messages)`
        返回一整条 `AIMessage`，因为 `tool_calls` 要和执行结果对上。

    所以这个类既能当函数调用（`__call__`），也有 `bind_tools` / `invoke`。
    两种用法共用同一份 `calls` 记录和同一套 `fail_after` 注入，测试不必
    为「我传的是哪种假模型」而分叉。

    `fail_after=None`：正常吐完所有分片
    `fail_after=1`：吐完第 1 片之后抛错，模拟「请求中途失败」
    """

    def __init__(self, pieces, fail_after=None):
        self.pieces = list(pieces)
        self.fail_after = fail_after
        self.calls: list[list] = []
        self.bound_tools: list[str] | None = None

    def __call__(self, messages):
        """老用法：当 stream_factory 传，返回生成器。"""
        self.calls.append(list(messages))
        return self._stream()

    def _stream(self):
        for index, piece in enumerate(self.pieces):
            if self.fail_after is not None and index >= self.fail_after:
                raise RuntimeError("模拟网络中断")
            yield Chunk(content=piece)

    def bind_tools(self, tools):
        """新用法：当 model 传。记下被问到的工具，返回自己即可。"""
        self.bound_tools = [each.name for each in tools]
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        # 拼的是 chunk 里的文本，不是 Chunk 对象：流式路径要的是带 .content
        # 的分片，一次性返回要的是一整条字符串，两者只在出口处不同。
        return AIMessage(content="".join(chunk.content for chunk in self._stream()))


def make_stream(pieces, fail_after=None):
    """造一个假模型（两张脸都能用）。名字保留，调用点不用改。"""
    return FakeModel(pieces, fail_after=fail_after)


def describe(messages):
    """把消息列表摊成一段文本，方便断言。"""
    return "\n".join(f"{type(m).__name__}: {m.content}" for m in messages)



def auth(token: str) -> dict:
    """Authorization 请求头。两个以上测试文件要用，就别各写一遍。"""
    return {"Authorization": f"Bearer {token}"}
