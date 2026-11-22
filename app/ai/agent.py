"""Agent 的最小工具循环：模型选工具 → 我们执行 → 结果回给模型再看一遍。

为什么是「循环」而不是「一次调用」：模型可能一句话都不带工具（直接回答），
也可能带一个甚至几个工具调用。带了工具的那次回复**本身不是答案**——
它只是「我要调 X」，必须把执行结果作为 ToolMessage 追加回去，再问一次，
模型才能把结果讲成话。所以一轮用户提问最多是 `MAX_TOOL_ROUNDS + 1` 次模型调用。

四个决定：

1. **上限是硬的。** 没有上限时，模型反复调同一个工具可以永远不返回，而且
   每次都真金白银。到上限就摘掉工具再问一次，逼它用现有信息作答。
2. **工具炸了不炸请求。** 工具内部的异常、模型编出来的不存在工具名，都转成
   一条文本 ToolMessage 回给模型——它读到「这个工具不存在」就能自己改。
   整个请求因为一次工具调用失败而 500，是这层最不该发生的事。
3. **只有模型的自然语言回答往上交。** 中间那些 tool 往返留在 transcript 里，
   不落库：用户想看的是「我们聊了什么」，不是模型的调用日志。
4. **暂时只走非流式。** 流式下 `tool_calls` 是分片拼出来的，和工具循环叠加
   是两个复杂度相乘；先把闭环收紧，再谈合并（见 docs/开发路线图.md）。
"""

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from app.ai.chat import get_model
from app.ai.tools import TOOLS, TOOLS_BY_NAME

# 一轮提问里最多允许几次「模型要工具 → 我们给结果」。三次足够覆盖
# 「先查今天、再算天数、再查一次」这种最长的真实链路。
MAX_TOOL_ROUNDS = 3


def _text_of(message: AIMessage) -> str:
    """把模型回复压成纯文本。

    正常情况下 content 就是 str；多模态模型会给 block 列表，
    这里只挑 text 块，其余（图片、思考过程）不往上交。
    """
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def _run_one(call: dict) -> str:
    """执行一个工具调用，**任何**失败都折成一句模型能读的文本。"""
    name = call.get("name")
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return f"没有叫 {name!r} 的工具。可用的是：{', '.join(TOOLS_BY_NAME)}"

    try:
        return str(tool.invoke(call.get("args") or {}))
    except Exception as exc:  # noqa: BLE001 —— 故意兜到底：工具的问题不该变成 500
        return f"工具 {name} 执行失败：{exc}"


def run_tools(
    messages: list[BaseMessage],
    *,
    model=None,
    max_rounds: int | None = None,
) -> tuple[str, list[BaseMessage]]:
    """跑完一整轮（可能含若干次工具往返），返回最终回答和完整 transcript。

    `model` 是可注入的：测试用假模型，脚本用真模型。默认惰性取 `get_model()`
    ——注意是**用到时才取**，不是 import 时就建客户端（否则没有 API Key 的
    环境连导入都会失败）。

    `max_rounds` 只为测试留口子：改成 1 就能在两次调用内验证「额度用完怎么收口」，
    不必等真模型磨三轮。
    """
    llm = model if model is not None else get_model()
    bound = llm.bind_tools(TOOLS)
    rounds = MAX_TOOL_ROUNDS if max_rounds is None else max_rounds

    transcript = list(messages)

    for _ in range(rounds):
        reply = bound.invoke(transcript)
        transcript.append(reply)

        calls = reply.tool_calls or []
        if not calls:
            return _text_of(reply), transcript

        for call in calls:
            transcript.append(
                ToolMessage(
                    content=_run_one(call),
                    # id 必须回填：模型一次要多个工具时，靠它把结果和请求对上。
                    tool_call_id=call.get("id") or call.get("name", "unknown"),
                )
            )

    # 额度用完还想要工具：摘掉工具再问一次，逼它拿现有信息作答。
    final = llm.invoke(transcript)
    transcript.append(final)
    return _text_of(final), transcript
