"""给模型用的工具：日期，外加一个周边地点搜索。

企划书 6.4 / 9.1 的口径是「日期计算由**确定性**的 Python 函数完成，模型负责
理解意图、选工具、组织结果」。所以这一层的两条铁律是：

1. **能算的不让模型算。** 模型不知道今天是几号（训练数据里没有），也不擅长
   跨月跨年的天数推算。让它「算」只能得到看起来很像的错答案。
2. **出口统一是文本。** 工具返回值最终会变成一条 `ToolMessage.content` 交给
   模型读，所以这里返回 `str`，而不是 `int` / `date`——省掉一层隐式转换，
   也让「模型看到的就是测试断言的那串字」。

第三个决定藏在 `handle_tool_error`：模型把 `"10月15日"` 传进来时，
`date.fromisoformat` 会抛 `ValueError`。**如果这个异常直接往外冒，整个请求
就 500 了**，而这本来只是模型猜错格式。所以每个工具都设成「把错误信息当作
工具结果返回」——模型读一句「看不懂这个日期，格式必须是 YYYY-MM-DD」，
下一步就能自己改对。
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from langchain_core.tools import ToolException, tool

from app.ai.places import search_nearby_places

# 情侣用的「今天」是本地日期的今天。用 UTC 会在凌晨 0:00–8:00 之间差一天：
# 那时候问「今天几号」，UTC 还停在昨天。
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

_WEEKDAYS = "一二三四五六日"

_FORMAT_HINT = "日期格式必须是 YYYY-MM-DD，例如 2026-11-22"


# ── 纯函数：不碰模型、不碰库，可以单独验证 ──────────────────────────


def local_today(now: datetime | None = None) -> date:
    """本地时区的今天。`now` 只为测试留的口子，正常调用不用传。"""
    return (now or datetime.now(LOCAL_TZ)).astimezone(LOCAL_TZ).date()


def next_annual(month: int, day: int, today: date) -> date:
    """下一次这个月-日，包含今天。

    2 月 29 日在平年不存在。这里跳到下一个真能写下这一天的年份，
    不把 2 月 28 日或 3 月 1 日算成「到了」。2100 不是闰年，所以最多看 12 年。
    """
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        raise ValueError(f"不是合法的月-日：{month}-{day}")
    year = today.year
    for _ in range(12):
        try:
            candidate = date(year, month, day)
        except ValueError:
            year += 1
            continue
        if candidate >= today:
            return candidate
        year += 1
    raise ValueError(f"找不到 {month:02d}-{day:02d} 的下一次日期")


def parse_date(text: str) -> date:
    """把 `YYYY-MM-DD` 解析成 date，失败时抛**模型能读懂**的错误。"""
    try:
        return date.fromisoformat(text.strip())
    except (ValueError, AttributeError) as exc:
        raise ToolException(f"看不懂这个日期：{text!r}。{_FORMAT_HINT}") from exc


def format_date(value: date) -> str:
    """给人也给模型看的日期：ISO 形式 + 星期，省掉模型自己推星期。"""
    return f"{value.isoformat()}（星期{_WEEKDAYS[value.weekday()]}）"


# ── 工具：函数体本身还是纯函数，@tool 只是加上「给模型看的说明书」 ──────────


@tool
def today() -> str:
    """查今天几号、星期几。

    任何涉及「今天 / 明天 / 这周 / 还有多少天」的问题，先调这个取基准日期。
    不要自己猜今天是什么日期。
    """
    return format_date(local_today())


@tool
def days_between(start: str, end: str) -> str:
    """计算两个日期相差多少天（end 减 start，end 更早时为负数）。

    Args:
        start: 起始日期，YYYY-MM-DD
        end: 结束日期，YYYY-MM-DD
    """
    return str((parse_date(end) - parse_date(start)).days)


@tool
def add_days(start: str, days: int) -> str:
    """从一个日期往后数 N 天，返回那一天的日期。days 为负数时往前数。

    用于「在一起 100 天是哪天」「三周后是哪天」这类问题。

    Args:
        start: 起始日期，YYYY-MM-DD
        days: 往后数的天数，可以是负数
    """
    return format_date(parse_date(start) + timedelta(days=int(days)))


@tool
def current_area() -> str:
    """用户明确问自己现在在哪、在哪个城市或区县时调用，无需参数。

    只用本轮设备定位。没有结果就说明无法确认，不用资料或历史位置猜测。
    查附近的店直接用 search_nearby，无需先调用本工具。
    """
    return "没有获得本次定位，请检查设备定位权限。"


@tool
def search_nearby(keyword: str, radius: int = 3000, region: str = "") -> str:
    """按用户这一轮的位置，搜索附近的餐厅、景点、电影院等地点。

    用户在问约会去哪、附近吃什么、看电影、找景点时调用。
    只传关键词和可选半径，不要传经纬度：位置由系统从手机定位或个人资料里的
    城市/区域带上。只有用户明确提到另一个城市/区域（例如「上海外滩」）时，
    才填 region；问当前附近时留空。没有位置或没有地图密钥时，你会收到一句说明，
    这时告诉用户原因，不要编造店名和距离。

    Args:
        keyword: 搜索词，例如「餐厅」「川菜」「电影院」「公园」「咖啡馆」
        radius: 搜索半径，单位米。不传则用 3000。只在有手机定位时生效。
        region: 目标城市或区域，例如「上海市」「杭州市西湖区」。问当前附近时留空。
    """
    # 模型真正的调用不走这里。agent 见到 search_nearby 时会把这一轮的位置
    # 注进 search_nearby_places。留下这个函数体，是为了直接 invoke（或者
    # 有人忘了注入位置）时按「没有位置」处理，而不是悄悄用一个过期坐标。
    return search_nearby_places(keyword, radius=radius, region=region, place=None)


@tool
def propose_memory(
    content: str,
    subject: str,
    category: str = "其他",
    supersedes_id: int = 0,
) -> str:
    """提议记下一条记忆，但不要写入。

    用户明确说「记住 / 记下」时要调用。用户只是随口说出稳定的喜好、忌口、习惯、约定或重要日子时，也要主动调用，然后用一句口语问，比如「这个我帮你记下来吧？」。
    闲聊、一次性的情绪、临时安排不要调用。已经记过的不要再提议。
    调用之后必须请用户确认。确认之前不能说已经记下了。
    这和人设里「默认不记录、须经用户同意」是同一件事：这个工具只负责提议。

    Args:
        content: 要记的那句话，用陈述句，不要带「请记住」。
        subject: self 表示关于当前说话人，partner 表示关于对方，both 表示关于我们俩。
        category: 饮食、纪念日、喜好、习惯、其他。拿不准就用其他。
        supersedes_id: 仅当用户明确更正自己记下的同一对象、同一类别的事实时，填原记录 id。
            仅有文字相似、不同人的相同偏好或不确定时填 0。
    """
    # 真正写入待确认记录的是聊天服务注入的回调。这里留一句兜底，
    # 避免有人直接 invoke 时假装已经记下。
    return "这一轮没有把提议送出去。不要说已经记下了。"


TOOLS = [today, days_between, add_days, current_area, search_nearby, propose_memory]

TOOLS_BY_NAME = {each.name: each for each in TOOLS}

# 交给模型的是 schema，不是函数。这里显式开关一次，是为了让「模型猜错格式
# 不该炸掉整个请求」这条成为代码里的既定行为，而不是靠调用方记得 try/except。
for _each in TOOLS:
    _each.handle_tool_error = True
