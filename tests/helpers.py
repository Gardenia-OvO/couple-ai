"""测试用的公共小工具。"""

from app.ai.chat import Chunk


# 测试专用的签名密钥。必须是 bytes（hmac 不接受 str），
# 而环境变量只能是 str —— 两处形态不同，但来源是这一个常量。
TEST_SECRET = b"test-only-secret-0123456789abcdef"

def make_stream(pieces, fail_after=None):
    """造一个假的模型流。

    fail_after=None：正常吐完所有分片
    fail_after=2：吐完前 2 片之后抛错，模拟「流式请求中途失败」

    返回的 factory 上挂了 calls，记录每次调用收到的 messages，
    用于断言「我们到底把什么发给了模型」。
    """
    calls = []

    def factory(messages):
        calls.append(list(messages))

        def gen():
            for index, piece in enumerate(pieces):
                if fail_after is not None and index >= fail_after:
                    raise RuntimeError("模拟网络中断")
                yield Chunk(content=piece)

        return gen()

    factory.calls = calls
    return factory


def describe(messages):
    """把消息列表摊成一段文本，方便断言。"""
    return "\n".join(f"{type(m).__name__}: {m.content}" for m in messages)



def auth(token: str) -> dict:
    """Authorization 请求头。两个以上测试文件要用，就别各写一遍。"""
    return {"Authorization": f"Bearer {token}"}
