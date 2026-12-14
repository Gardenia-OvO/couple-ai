"""日期工具的行为约束。

这一层守的不是「模型会不会用工具」（那是 C 块、要靠真模型跑出来的），
而是**工具本身给不出错答案**：

1. 天数不是数出来的，是日期库算出来的——跨年、闰年必须对；
2. 「今天」必须是本地的今天，不是 UTC 的今天；
3. 模型猜错格式时，出来的是一条**能读的文本**，不是一个 500。

第 3 条最容易被写成「工具内部 try/except 返回字符串」，那样做也能过测试，
但会和 `handle_tool_error` 这条既定行为重复——错误在哪一层被吃掉，
必须只有一个答案。
"""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.ai.tools import (
    LOCAL_TZ,
    TOOLS,
    TOOLS_BY_NAME,
    add_days,
    days_between,
    format_date,
    local_today,
    parse_date,
    today,
)


# ── 纯函数 ───────────────────────────────────────────────────────────


def test_local_today_uses_local_clock_not_utc():
    """北京时间凌晨 0:30，UTC 还停在昨天。

    这个时刻是唯一能区分「本地日期」和「UTC 日期」的样本：
    早上 10 点问，两种写法答案一样，测试也就抓不到错。
    """
    beijing_early = datetime(2026, 11, 22, 0, 30, tzinfo=ZoneInfo("Asia/Shanghai"))

    assert beijing_early.astimezone(ZoneInfo("UTC")).date().isoformat() == "2026-11-21"
    assert local_today(beijing_early).isoformat() == "2026-11-22"


@pytest.mark.parametrize(
    "iso, expected",
    [
        ("2026-10-15", "2026-10-15（星期四）"),
        ("2026-11-22", "2026-11-22（星期日）"),
        ("2026-12-31", "2026-12-31（星期四）"),
    ],
)
def test_format_date_carries_weekday(iso, expected):
    """星期一起给出去：模型自己推星期是又一处会错的地方。"""
    assert format_date(parse_date(iso)) == expected


def test_parse_date_strips_spaces():
    """模型很爱在参数里多带空格。"""
    assert parse_date(" 2026-10-15 ").isoformat() == "2026-10-15"


# ── days_between ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "start, end, expected",
    [
        ("2026-10-15", "2026-10-15", "0"),    # 同一天
        ("2026-10-15", "2026-11-22", "38"),   # 跨月
        ("2026-12-31", "2027-01-01", "1"),    # 跨年
        ("2027-01-01", "2026-12-31", "-1"),   # 反向为负
        ("2027-02-28", "2027-03-01", "1"),    # 平年二月
        ("2028-02-28", "2028-03-01", "2"),    # 闰年二月：29 号存在
    ],
)
def test_days_between(start, end, expected):
    """闰年那两条是唯一能抓住「自己按月算天数」的样本。

    手写「每月 30 天」在这张表上会在跨年（-6）和闰年（多 1）两处同时崩。
    """
    assert days_between.invoke({"start": start, "end": end}) == expected


# ── add_days ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "start, days, expected",
    [
        ("2026-11-22", 1, "2026-11-23（星期一）"),
        ("2026-11-22", 100, "2027-03-02（星期二）"),   # 跨年 + 平年二月
        ("2026-01-01", -1, "2025-12-31（星期三）"),   # 往前数
        ("2026-01-01", 0, "2026-01-01（星期四）"),
    ],
)
def test_add_days(start, days, expected):
    assert add_days.invoke({"start": start, "days": days}) == expected


def test_add_days_accepts_numeric_string():
    """模型偶尔把数字参数写成 "30"。int() 收得住，就没必要让它重试一次。"""
    assert add_days.invoke({"start": "2026-11-22", "days": "10"}) == "2026-12-02（星期三）"


# ── 错误路径 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["10月15日", "2026/10/15", "", "tomorrow"])
def test_bad_date_returns_readable_text_not_exception(bad):
    """模型猜错格式时，错误要回到模型手里，而不是变成 500。

    断言三件事：不抛、返回 str、里面带正确格式的提示——只断言「不抛」
    不够，返回空字符串也能过。
    """
    result = days_between.invoke({"start": bad, "end": "2026-11-22"})

    assert isinstance(result, str)
    assert "YYYY-MM-DD" in result


# ── 给模型看的说明书 ─────────────────────────────────────────────────


def test_tool_names_are_what_the_model_will_call():
    assert TOOLS_BY_NAME == {each.name: each for each in TOOLS}
    assert set(TOOLS_BY_NAME) == {
        "today",
        "days_between",
        "add_days",
        "current_area",
        "search_nearby",
        "propose_memory",
    }


def test_every_tool_declares_usage_and_arguments():
    """模型是靠 description 和 schema 决定「要不要调、传什么」的。

    description 为空 = 一个永远不会被选中的工具；required 丢了 = 模型可能
    少传参数。这两样不写进测试，删掉也不会有人发现。
    """
    for each in TOOLS:
        assert each.description.strip(), f"{each.name} 没有 description"

    assert set(days_between.tool_call_schema.model_json_schema()["required"]) == {
        "start",
        "end",
    }
    assert set(today.tool_call_schema.model_json_schema().get("properties", {})) == set()

    nearby = TOOLS_BY_NAME["search_nearby"].tool_call_schema.model_json_schema()
    assert nearby["required"] == ["keyword"]
    assert "radius" in nearby["properties"]
    assert "约会" in TOOLS_BY_NAME["search_nearby"].description

    propose = TOOLS_BY_NAME["propose_memory"].tool_call_schema.model_json_schema()
    assert set(propose["required"]) == {"content", "subject"}
    assert "默认不记录" in TOOLS_BY_NAME["propose_memory"].description or "确认" in TOOLS_BY_NAME["propose_memory"].description


def test_today_is_a_string_with_a_parseable_date():
    """today 有不确定性，所以只守形状：能解析、是本地日期。"""
    text = today.invoke({})

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}（星期[一二三四五六日]）", text)
    assert text.startswith(local_today().isoformat())
