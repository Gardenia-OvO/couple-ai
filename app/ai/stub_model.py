"""没有 DEEPSEEK_API_KEY 时的本地替身。只在 CHAT_STUB=1 时启用。

它按提示词里已经算好的数字，用口语回答被问到的那一件事。
不念规则，不把资料列成条目，也不把提议写成记忆。生产环境禁止打开这个开关。
"""

import json
import re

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
    if any(word in text for word in ("吃", "喝", "口味", "香菜", "辣", "忌口", "过敏")):
        return "饮食"
    if any(word in text for word in ("生日", "纪念日", "周年")):
        return "纪念日"
    if any(word in text for word in ("喜欢", "爱好", "迷上")):
        return "喜好"
    return "其他"


def _should_propose(text: str) -> bool:
    """稳定的喜好、忌口、习惯、约定才提议。问句、情绪和临时安排不提议。"""
    if any(word in text for word in ("记住", "记下", "帮我记")):
        return True
    if any(word in text for word in ("？", "?", "吗", "什么", "哪", "怎么", "为什么", "还有多久", "还有几天")):
        return False
    if any(word in text for word in ("今晚", "明天", "下周", "这周末", "周末想", "好累", "不开心", "有点烦", "哈哈", "在吗")):
        return False
    return any(
        word in text
        for word in ("不吃", "不能吃", "不太能吃", "吃不了", "忌口", "过敏", "喜欢", "迷上", "习惯", "约定", "说好")
    )


def _memory_text(text: str) -> str:
    content = text.strip()
    for prefix in ("请帮我记住", "帮我记住", "请记住", "记住", "请记下", "记下", "帮我记"):
        if content.startswith(prefix):
            content = content[len(prefix) :].lstrip("：: ，, ")
            break
    return content or text.strip()


def _profile_lines(system: str) -> tuple[str, str, str]:
    speaker = partner = anniversary = ""
    for raw in system.splitlines():
        line = raw.strip()
        if line.startswith("- ") and ("（你）" in line or "用「你」" in line):
            speaker = line
        elif line.startswith("- ") and "（另一半" in line:
            partner = line
        elif line.startswith("- 空间纪念日"):
            anniversary = line
    return speaker, partner, anniversary


def _who(line: str) -> str:
    if not line.startswith("- "):
        return ""
    return line[2:].split("（", 1)[0].strip()


def _month_day(line: str) -> str:
    matched = re.search(r"(\d{4})-(\d{2})-(\d{2})", line or "")
    if matched is None:
        return ""
    return f"{int(matched.group(2))} 月 {int(matched.group(3))} 日"


def _days(line: str) -> str:
    matched = re.search(r"还有 (\d+) 天", line or "")
    return matched.group(1) if matched else ""


def _elapsed(line: str) -> str:
    matched = re.search(r"相差 (\d+) 天", line or "")
    return matched.group(1) if matched else ""


def _hobby(line: str) -> str:
    matched = re.search(r"爱好：([^；。]+)", line or "")
    return matched.group(1).strip() if matched else ""


def _say_anniversary(line: str) -> str:
    if not line:
        return "你们还没把纪念日写在空间资料里。定了日子的话，我可以帮你们记着还剩几天。"
    when = _month_day(line)
    days = _days(line)
    elapsed = _elapsed(line)
    if "今天就是纪念日" in line:
        together = f"在一起已经 {elapsed} 天了。" if elapsed else ""
        return f"今天就是你们的纪念日。{together}想不想做一件很小的事？"
    if "还没到" in line:
        return f"这个日子还没到，是 {when}，还有 {days} 天。"
    sentence = f"你们的纪念日是 {when}"
    if days:
        sentence += f"，还有 {days} 天"
    sentence += "。"
    if elapsed and elapsed != "0":
        sentence += f"在一起已经 {elapsed} 天了。"
    sentence += "要不要早点想一件小事？"
    return sentence


def _address(line: str, *, is_self: bool) -> str:
    """本人说「你」。另一半用资料里写明的她/他；没写就用名字，不猜。"""
    if is_self:
        return "你"
    matched = re.search(r"用「(她|他)」", line or "")
    if matched:
        return matched.group(1)
    return _who(line) or "另一半"


def _say_birthday(line: str, *, is_self: bool) -> str:
    who = _address(line, is_self=is_self)
    if not line or "生日" not in line:
        return f"{who}的生日还没写在资料里。"
    if "今天就是" in line:
        return f"今天是{who}的生日。要不要问一句想怎么过？"
    when = _month_day(line)
    days = _days(line)
    sentence = f"{who}的生日是 {when}"
    if days:
        sentence += f"，还有 {days} 天"
    sentence += "。"
    return sentence


def _say_when(text: str, system: str) -> str:
    speaker, partner, anniversary = _profile_lines(system)
    about_partner = any(word in text for word in ("他", "她", "对方")) and "我的" not in text
    if "纪念日" in text and "生日" not in text:
        return _say_anniversary(anniversary)
    if "生日" in text or about_partner:
        line = partner if about_partner else speaker
        return _say_birthday(line, is_self=not about_partner)
    if anniversary:
        return _say_anniversary(anniversary)
    return "你们还没把生日或纪念日写在资料里。"


def _say_outing(system: str) -> str:
    speaker, partner, _ = _profile_lines(system)
    bits = []
    if speaker and _hobby(speaker):
        bits.append(f"你喜欢{_hobby(speaker)}")
    if partner and _hobby(partner):
        bits.append(f"{_address(partner, is_self=False)}喜欢{_hobby(partner)}")
    if bits:
        likes = "，".join(bits)
        return f"附近的店我这会儿查不了。{likes}。天气好的话，找个能慢慢走的地方就挺好，不必先订位子。"
    return "附近的店我这会儿查不了。想出门的话，找个能走走的地方就行，不必先订位子。"


def reply_to(messages) -> AIMessage:
    if messages and getattr(messages[-1], "type", "") == "tool":
        tool_text = messages[-1].content or ""
        if messages[-1].tool_call_id == "stub-area":
            return AIMessage(content=tool_text)
        # 工具说明里会写「不要说已经记下了」，不能靠这五个字判断是不是重复。
        if "这条已经记下了" in tool_text:
            return AIMessage(content="这件事先前就记过了，我不再重复记。")
        return AIMessage(content="这个我帮你记下来吧？点一下「记下」，就放进你们的共同记忆。")

    text = _last_human(messages)
    if re.fullmatch(r"我(?:们)?(?:现在|目前|当前)?在哪(?:里|儿|个城市|个市|个区|个县|个区县)?[呢呀啊？?。]*", text.strip()):
        return AIMessage(content="", tool_calls=[
            {"name": "current_area", "args": {}, "id": "stub-area"}
        ])
    if _should_propose(text):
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
        return AIMessage(content=_say_when(text, system))
    if "约会" in text:
        return AIMessage(content=_say_outing(system))
    return AIMessage(content="我在。想问纪念日或生日还剩几天，或者说一件想记住的小事，都可以。")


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
