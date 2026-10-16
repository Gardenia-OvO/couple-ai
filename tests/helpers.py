"""测试用的公共小工具。"""

from __future__ import annotations

from app.ai.chat import Chunk


def make_stream(pieces: list[str], *, fail_after: int | None = None):
    """造一个假的模型流。

    ``fail_after=None``：正常吐完所有分片。
    ``fail_after=2``：吐完前 2 片之后抛错，用来模拟「流式请求中途失败」——
    这种情况靠真实网络很难稳定复现，但恰恰是最容易出问题的一种：
    用户已经看到半句话了，可是这半句不能算回答。

    返回的 ``factory`` 上挂了 ``calls``，记录每次调用时**实际发给模型的消息列表**，
    交叉隔离测试就靠它来断言。
    """
    calls: list[list] = []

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


def headers(user: dict) -> dict:
    """当前用户靠请求头传递（开发阶段的临时身份方案）。"""
    return {"X-User-Id": str(user["id"])}
