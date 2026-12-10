"""没有 DEEPSEEK_API_KEY 时的本地替身。只在 CHAT_STUB=1 时启用。

它不装懂，也不会把提议写成记忆。能做的只有三件确定性的事：
把系统提示里已经算好的倒计时原样念出来、按用户那句「记住」调用 propose_memory、
问约会时说明自己不编造店名。生产环境禁止打开这个开关。
"""

import json

from langchain_core.messages import AIMessage, AIMessageChunk


def _plain(text: str) -> str:
    if text.startswith("【") and "】" in text[:40]:
        return text.split("】", 1)[1]
    return text


def _system_text(messages) -> str:
    for message in messages:
        if getattr(message, "type", "") == "system":
            return message.content or ""
    return ""


def _last_human(messages) -> str:
    for message in reversed(messages):
        if getattr(message, "type", "") == "human":
            return _plain(message.content or "")
    return ""


def _subject_of(text: str) -> str:
    if "我们" in text:
        return "both"
    if any(word in text for word in ("对方", "她", "他")):
        return "partner"
    return "self"


def _category_of(text: str) -> str:
    if any(word in text for word in ("吃", "喝", "口味", "香菜")):
        return "饮食"
    if any(word in text for word in ("生日", "纪念日", "周年")):
        return "纪念日"
    if any(word in text for word in ("喜欢", "爱好")):
        return "喜好"
    return "其他"


def _memory_text(text: str) -> str:
    content = text.strip()
    for prefix in ("请帮我记住", "帮我记住", "请记住", "记住", "请记下", "记下", "帮我记"):
        if content.startswith(prefix):
            content = content[len(prefix) :].lstrip("：: ，, ")
            break
    return content or text.strip()


def reply_to(messages) -> AIMessage:
    if messages and getattr(messages[-1], "type", "") == "tool":
        return AIMessage(
            content=(
                "这条还没写进记忆，需要你确认之后才会记下。\n"
                + (messages[-1].content or "")
            )
        )

    text = _last_human(messages)
    if any(word in text for word in ("记住", "记下", "帮我记")):
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "propose_memory",
                    "args": {
                        "content": _memory_text(text),
                        "subject": _subject_of(text),
                        "category": _category_of(text),
                        "supersedes_id": 0,
                    },
                    "id": "stub-propose",
                }
            ],
        )

    system = _system_text(messages)
    if any(word in text for word in ("纪念日", "生日", "还有多久", "还有几天")):
        picked = [
            line
            for line in system.splitlines()
            if "还有" in line or "今天就是" in line or line.startswith("- ")
        ]
        # 只要和日期、人有关的事实行，别把使用规则整段抄出来。
        picked = [line for line in picked if not line.startswith("使用规则") and "不要" not in line]
        body = "\n".join(picked[:8]) or "资料里没有写纪念日或生日。"
        return AIMessage(content="按北京时间已经算好了，我没有重算：\n" + body)

    if "约会" in text:
        return AIMessage(
            content=(
                "这次不查具体的店，也不编造店名和距离。"
                "可以按双方资料里的爱好、纪念日倒计时，以及已经记下的偏好来想去处。"
                "如果地图不可用，就只给不依赖店铺的建议。"
            )
        )

    return AIMessage(content="我在。你可以问纪念日或生日还有多久，或者说「记住：我不吃香菜」。")


def stream_chunks(message: AIMessage):
    calls = message.tool_calls or []
    if calls:
        call = calls[0]
        payload = json.dumps(call["args"], ensure_ascii=False)
        mid = max(len(payload) // 2, 1)
        yield AIMessageChunk(
            content="",
            tool_call_chunks=[
                {"name": call["name"], "args": payload[:mid], "id": call["id"], "index": 0}
            ],
        )
        yield AIMessageChunk(
            content="",
            tool_call_chunks=[{"name": None, "args": payload[mid:], "id": None, "index": 0}],
        )
        return
    yield AIMessageChunk(content=message.content or "")


class StubModel:
    """bind_tools / invoke / stream 都有，工具循环两条路都能跑。"""

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        return reply_to(messages)

    def stream(self, messages):
        yield from stream_chunks(reply_to(messages))
