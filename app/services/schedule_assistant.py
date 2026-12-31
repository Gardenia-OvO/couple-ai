"""窄范围、可复现的日程指令。缺日期、时间、标题或跨日意图时让本人补充。"""

import re
from datetime import datetime, time, timedelta

from app.models import utcnow
from app.services.schedule_service import Event, Slot, time_zone

_DAY = re.compile(r"\d{4}-\d\d-\d\d|今天|明天|后天|每天|(?:每|下|本)周[一二三四五六日天]")
_CLOCK = r"(上午|下午|晚上|凌晨|早上)?\s*(\d{1,2})(?:(?:[:：](\d{2}))|点(半|\d{1,2}分?)?)"
_RANGE = re.compile(r"(?<!\d)" + _CLOCK + r"\s*(?:到|至|[-~—])\s*(次日|翌日|第二天)?\s*" + _CLOCK + r"(?!\d)")


def _clock(period, hour, minutes, part):
    h = int(hour)
    m = int(minutes or ("30" if part == "半" else (part or "0").rstrip("分")))
    if period in ("下午", "晚上") and 13 <= h <= 23:
        return time(h, m)
    if period:
        if not 1 <= h <= 12 or (period == "晚上" and h == 12):
            raise ValueError
        h = h % 12 + (12 if period in ("下午", "晚上") else 0)
    elif not minutes and h <= 12:
        raise ValueError
    return time(h, m)


def parse_instruction(text, zone, *, dining=False):
    today = utcnow().astimezone(time_zone(zone)).date()
    text = text.replace("今晚", "今天晚上").replace("明晚", "明天晚上")
    days = _DAY.findall(text)
    ranges = list(_RANGE.finditer(text))
    if len(days) != 1 or len(ranges) != 1:
        return "是哪一天、几点到几点？请用 24 小时制，跨日请在结束时间前加“次日”。"
    day = days[0]
    frequency = "once"
    try:
        if "周" in day:
            weekday = "一二三四五六日".index(day[-1].replace("天", "日"))
            delta = weekday - today.weekday()
            if day.startswith("每"):
                frequency = "weekly"
                delta %= 7
            elif day.startswith("下"):
                delta += 7
            first = today + timedelta(days=delta)
        elif day == "每天":
            frequency, first = "daily", today
        elif day.endswith("天"):
            first = today + timedelta(days=["今天", "明天", "后天"].index(day))
        else:
            first = datetime.strptime(day, "%Y-%m-%d").date()
        if not 1900 <= first.year <= 9997:
            raise ValueError
        args = ranges[0].groups()
        start = datetime.combine(first, _clock(*args[:4]))
        period = args[5] or (args[0] if not args[4] and int(args[6]) < 12 else None)
        end = datetime.combine(first + timedelta(days=bool(args[4])), _clock(period, *args[6:]))
        if end.year > 9997:
            raise ValueError
    except ValueError:
        return "请核对日期和时间，建议填写 24 小时制的开始与结束时间。"
    if end <= start:
        return "结束时间在第二天吗？跨日请明确写“次日”，或在表单中选择结束日期。"
    rest = _RANGE.sub("", text).replace(day, "")
    if re.search(r"每|周[一二三四五六日天末]|[一二三四五六七八九十两\d][点時时]|\d[:：年月日号]|取消|删除|修改|不[要用]|改到|北京时间|当地时间|纽约时间|时区|截至|截止|UTC|GMT|[A-Za-z]+/", rest):
        return "还有其他时间或规则需要确认，请在表单中分别填写。"
    if dining:
        if frequency != "once":
            return "请选择这次约饭的具体日期。"
        return Slot(zone=zone, start=start, end=end)
    title = re.sub(r"^(?:请|帮我|给我|把|添加|新建|创建|安排|记下|记个|一个|私人日程|日程|[\s，,:：])+", "", rest.strip())
    title = re.sub(r"(?:加入|添加到|记入|记到)?(?:我的)?(?:私人)?日程[。！]?$", "", title).strip(" ，,。！")
    if not title or len(title) > 120:
        return "这项日程叫什么？请填写 1 至 120 个字的标题。"
    return Event(title=title, zone=zone, start=start, end=end, frequency=frequency)
