"""用百度地点检索查周边，用逆地理编码识别所在市区。

设备坐标采用 WGS84。只在有本轮定位时查询所在市区，资料里的城市仅用来检索。
服务端 AK 只从环境读取，日志和模型均不接收原始请求 URL。
"""

import json
import logging
import math
import os
from dataclasses import dataclass
from http.client import HTTPSConnection
from urllib.parse import urlencode

from app.ai.dining import Dining, contains_private_requirements, food_keyword

log = logging.getLogger(__name__)

BAIDU_HOST = "api.map.baidu.com"
PLACE_PATH = "/place/v2/search"
REVERSE_PATH = "/reverse_geocoding/v3/"
ENV_AK = "BAIDU_MAP_AK"

# 周边检索的半径单位是米，默认 3 公里，应用内最多允许 50 公里。
DEFAULT_RADIUS = 3000
MIN_RADIUS = 100
MAX_RADIUS = 50000
PAGE_SIZE = 8
KEYWORD_MAX = 40
TIMEOUT_SECONDS = 8.0

PLACE_SECTION_TITLE = "## 这一轮能用的位置"

_NO_PLACE = (
    "没有可用的位置，查不了周边。请告诉用户：允许手机定位，或在个人资料里"
    "填写「所在城市 / 区域」。不要编造附近的店和距离。"
)
_NO_KEY = (
    "没有配置百度地图密钥（环境变量 BAIDU_MAP_AK），这次查不了周边。"
    "请告诉用户暂时不能按实时地图推荐，不要编造店名和距离。"
)
_OFFLINE = (
    "地图服务暂时连不上，这次没有周边结果。不要编造附近的店，告诉用户稍后再试。"
)
_GARBLED = "地图返回了看不懂的内容，这次没有周边结果。不要编造附近的店。"
_EMPTY_KEYWORD = "要给一个关键词，例如「餐厅」「电影院」「公园」。不要编造附近的店。"
_LONG_KEYWORD = "关键词太长了。请缩成一个地点类型，例如「餐厅」「电影院」「公园」。"
_FOOTER = (
    "请只根据上面这些地点整理建议，不要补充列表里没有的店。"
    "如果系统提示里有这段关系记下的忌口、预算或忌讳，要一起考虑。"
)


@dataclass(frozen=True)
class Place:
    """这一轮能用的位置。

    `latitude` / `longitude` 来自手机，有就优先用。
    `area` 是资料里手填的城市/区域，定位没有时才拿它去检索。
    两者都空，就是「这一轮没有位置」。
    """

    latitude: float | None = None
    longitude: float | None = None
    area: str = ""
    dining: Dining | None = None

    @property
    def has_gps(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def location(self) -> str:
        """两个百度接口都要纬度在前。仅在 has_gps 时调用。"""
        return f"{self.latitude:.6f},{self.longitude:.6f}"

    @property
    def usable(self) -> bool:
        return self.has_gps or bool(self.area)


def map_ak(env=None) -> str:
    """百度服务端 AK。没配就返回空串，调用方负责降级，不在这里抛。"""
    source = os.environ if env is None else env
    return (source.get(ENV_AK) or "").strip()


def resolve_place(*, latitude, longitude, area: str = "") -> Place:
    """把请求里的经纬度和资料里的城市收成一个 Place。

    经纬度缺一个、超出范围、不是有限数字，就整对丢掉，退回城市。
    不因此拒绝这次聊天：定位坏了，这句话本身还是该答的。
    """
    lat = _coordinate(latitude, -90, 90)
    lng = _coordinate(longitude, -180, 180)
    if lat is None or lng is None or (lat == 0.0 and lng == 0.0):
        lat = lng = None
    return Place(latitude=lat, longitude=lng, area=" ".join((area or "").split()))


def place_section(place: Place) -> str:
    """写进 system prompt 的那一节。只在真有位置时调用。

    经纬度**不写进提示词**：模型用不上它（搜索由工具带位置），写进去
    只会让它复述给用户。城市名可以写，回答里需要一个能说出口的地方。
    """
    if place.has_gps:
        lines = [
            PLACE_SECTION_TITLE,
            "来源：手机定位。坐标由系统保管，不要向用户复述经纬度。",
            "用户明确问自己在哪时调用 current_area，只回答本轮查到的城市和区县。",
        ]
        if place.area:
            lines.append(
                f"资料里填写的城市/区域是「{place.area}」，不能据此推断当前位置；"
                "搜索以手机定位为准。"
            )
    else:
        lines = [
            PLACE_SECTION_TITLE,
            f"没有手机定位。按资料里填写的「{place.area}」检索，"
            "这是城市/区域范围，不是离用户多少米，也不能当作用户当前所在位置。"
            "回答里要说明是按这个范围查的，不要说成步行距离。",
        ]
    lines.append(
        "约会、吃饭、看电影、找景点这类「附近有什么 / 去哪」的问题，"
        "调用 search_nearby，只传关键词和可选的半径（米），不要自己编经纬度。"
        "只有当用户明确问另一个城市或指定区域（如「去上海外滩吃什么」）时，"
        "才传 region；问当前附近时不要传 region。"
    )
    lines.append(
        "拿到地点列表后，如果上面有这段关系记下的偏好（忌口、预算、不喜欢的活动），"
        "要一起考虑；列表里没有的店不要编进来。没搜到就直说没搜到。"
    )
    return "\n".join(lines)


def search_nearby_places(
    keyword,
    *,
    place: Place | None,
    radius=None,
    region: str | None = None,
    ak: str | None = None,
    fetch=None,
    cards=None,
) -> str:
    """按这一轮的位置查周边，返回给模型读的纯文本。

    `ak` / `fetch` 只给测试留口子：不传就读环境变量、真的去请求百度。
    测试传一个假的 `fetch`，整条路径不联网。
    """
    text = " ".join(str(keyword or "").split())
    if not text:
        return _EMPTY_KEYWORD
    if len(text) > KEYWORD_MAX:
        return _LONG_KEYWORD

    explicit_region = " ".join(str(region or "").split())
    target_place = Place(area=explicit_region) if explicit_region else place
    if contains_private_requirements(text) or (target_place and not target_place.has_gps
                                               and contains_private_requirements(target_place.area)):
        return "仅可用公开类别、菜系和区域重试，不要向地图传递个人忌口或预算。"
    if target_place is None or not target_place.usable:
        log.info("周边搜索跳过，缺少定位和区域")
        return _NO_PLACE

    key = map_ak() if ak is None else ak.strip()
    if not key:
        log.warning("周边搜索跳过，未配置百度地图 AK")
        return _NO_KEY

    used_radius, radius_note = _parse_radius(radius)
    params = _build_params(text, target_place, used_radius)
    params["ak"] = key

    getter = baidu_fetch if fetch is None else fetch
    try:
        payload = getter(params)
    except Exception as exc:  # noqa: BLE001 —— 地图的问题不该变成 500；别把异常文本交出去，里面可能有带密钥的 URL
        log.warning("周边搜索没有完成（%s）", type(exc).__name__)
        return _OFFLINE

    if not isinstance(payload, dict):
        return _redact(_GARBLED, key)

    if str(payload.get("status")) != "0":
        # 不转发第三方错误原文，可能包含完整请求、IP 或定位。
        status = str(payload.get("status"))
        if not status.isdecimal() or len(status) > 5:
            return _GARBLED
        log.warning("百度地点检索失败，状态码=%s", status)
        return _redact(
            f"地图没有完成这次搜索（status={status}）。不要编造附近的店。",
            key,
        )

    results = payload.get("results")
    if not isinstance(results, list):
        return _redact(_GARBLED, key)

    lines = _format_results(
        text,
        target_place,
        used_radius,
        radius_note,
        results,
        explicit_region=bool(explicit_region),
        dining=place.dining if place and food_keyword(text) else None,
        cards=cards, ak=key,
    )
    return _redact(lines, key)


def _baidu_get(path: str, params: dict) -> dict:
    """固定域名、直连、禁止重定向。避免 httpx 的 INFO 日志输出带 AK 和位置的 URL。"""
    connection = HTTPSConnection(BAIDU_HOST, timeout=TIMEOUT_SECONDS)
    try:
        connection.request("GET", f"{path}?{urlencode(params)}")
        with connection.getresponse() as response:
            if response.status != 200:
                raise OSError(f"HTTP {response.status}")
            return json.loads(response.read())
    finally:
        connection.close()


def baidu_fetch(params: dict) -> dict:
    return _baidu_get(PLACE_PATH, params)


class AreaUnavailable(Exception):
    """只包含可以直接显示给用户的提示。"""


def current_area_for(place: Place | None) -> str:
    """按本次设备坐标查市、区县。资料城市不能证明人当前在哪。"""
    if not place or not place.has_gps:
        raise AreaUnavailable("没有获得本次定位，请检查设备定位权限。")
    key = map_ak()
    if not key:
        raise AreaUnavailable("服务器尚未配置百度地图服务。")
    try:
        payload = _baidu_get(REVERSE_PATH, {
            "ak": key, "output": "json", "location": place.location,
            "coordtype": "wgs84ll", "extensions_poi": "0",
        })
    except Exception as exc:
        log.warning("百度逆地理编码未完成（%s）", type(exc).__name__)
        raise AreaUnavailable("暂时连不上百度地图，请稍后再试。") from None

    status = str(payload.get("status")) if isinstance(payload, dict) else ""
    if status != "0":
        if status.isdecimal() and len(status) <= 5:
            log.warning("百度逆地理编码被拒绝（status=%s）", status)
        raise AreaUnavailable("百度地图暂时无法解析位置，请检查逆地理编码服务权限。")
    result = payload.get("result")
    address = result.get("addressComponent") if isinstance(result, dict) else None
    if isinstance(address, dict):
        parts = []
        for field in ("city", "district"):
            value = address.get(field)
            if isinstance(value, str) and value.strip() and value.strip() not in parts:
                parts.append(value.strip())
        area = "".join(parts)
        if 0 < len(area) <= 40 and key not in area and area.isprintable():
            return area
    raise AreaUnavailable("没有识别到所在市区，可以手动填写。")


# ── 纯函数：组请求、把响应收成文本 ────────────────────────────────


def _coordinate(value, low: float, high: float) -> float | None:
    """能用的坐标返回 float，否则 None。bool 是 int 的子类，单独挡掉。"""
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < low or number > high:
        return None
    return number


def _parse_radius(value) -> tuple[int, str]:
    """返回 (实际半径, 给模型看的改写说明)。说明为空表示按它传的用。"""
    if value is None or value == "":
        return DEFAULT_RADIUS, ""
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_RADIUS, f"半径 {value!r} 看不懂，已改用 {DEFAULT_RADIUS} 米"
    if number < MIN_RADIUS:
        return MIN_RADIUS, f"半径 {number} 太小，已改用 {MIN_RADIUS} 米"
    if number > MAX_RADIUS:
        return MAX_RADIUS, f"半径 {number} 超过上限，已改用 {MAX_RADIUS} 米"
    return number, ""


def _build_params(keyword: str, place: Place, radius: int) -> dict:
    """组查询参数，**不含密钥**。密钥在真正发出去之前再放进去。

    `location` 是「纬度,经度」，`coord_type=1` 声明这是 WGS84。
    """
    params = {
        "query": keyword,
        "output": "json",
        "scope": "2",
        "page_size": str(PAGE_SIZE),
        "page_num": "0",
    }
    if place.has_gps:
        params["location"] = place.location
        params["radius_limit"] = "true"
        params["radius"] = str(radius)
        params["coord_type"] = "1"
        params["ret_coordtype"] = "gcj02ll"
        params["filter"] = "sort_name:distance|sort_rule:1"
    else:
        params["region"] = place.area
        params["city_limit"] = "true"
    return params


def _redact(text: str, ak: str) -> str:
    if ak and ak in text:
        return text.replace(ak, "***")
    return text


def format_distance(meters) -> str:
    """米或公里。解析不了就给空串，调用方决定要不要写「未知」。"""
    if meters is None or meters == "":
        return ""
    try:
        value = int(float(meters))
    except (TypeError, ValueError, OverflowError):
        return ""
    if value < 0:
        return ""
    if value < 1000:
        return f"{value} 米"
    text = f"{value / 1000:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    return f"{text} 公里"


def _format_results(
    keyword,
    place,
    radius,
    radius_note,
    results,
    *,
    explicit_region: bool = False,
    dining=None,
    cards=None, ak="",
) -> str:
    with_distance = place.has_gps
    rows = []
    ordered = sorted(results, key=_distance_key) if with_distance else list(results)
    if dining:
        ranked = []
        for item in ordered:
            if isinstance(item, dict) and (rank := dining.rank(item)) is not None:
                ranked.append((rank, item))
        ordered = [item for _, item in sorted(ranked, key=lambda pair: pair[0])]
    for item in ordered:
        if not isinstance(item, dict):
            continue
        if with_distance and (distance := _meters(item)) is not None and distance > radius:
            continue
        line = _format_one(len(rows) + 1, item, with_distance=with_distance)
        if line:
            rows.append(line)
            if cards is not None:
                card = _place_card(item, with_distance, ak)
                if dining and dining.verify:
                    card["verifyIngredients"] = True
                cards.append(card)
        if len(rows) >= PAGE_SIZE:
            break

    if place.has_gps:
        where = f"按手机定位搜索「{keyword}」，半径 {radius} 米（距离为直线距离，不代表步行路程）"
        if radius_note:
            where += f"（{radius_note}）"
    elif explicit_region:
        where = (
            f"按指定城市/区域「{place.area}」搜索「{keyword}」"
            "（结果不含步行距离）"
        )
    else:
        where = (
            f"按资料里的城市/区域「{place.area}」搜索「{keyword}」"
            "（没有手机定位，结果不含步行距离）"
        )

    if dining:
        where += "。" + dining.note().rstrip("。")
        if not rows:
            return f"{where}。没有符合本轮筛选条件的地点，本次没有可推荐的候选，请询问是否调整预算或范围，不要编造店名。"
    if not rows:
        return f"{where}，没有找到地点。可以换个关键词，或把范围调大。不要编造店名。"
    return f"{where}，找到 {len(rows)} 处：\n" + "\n".join(rows) + f"\n{_FOOTER}"


def _meters(item) -> float | None:
    if not isinstance(item, dict):
        return None
    detail = item.get("detail_info")
    distance = detail.get("distance") if isinstance(detail, dict) else None
    return _coordinate(distance if distance is not None else item.get("distance"), 0, math.inf)


def _distance_key(item) -> float:
    distance = _meters(item)
    return distance if distance is not None else math.inf


def _plain(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "、".join(str(each).strip() for each in value if str(each).strip())
    return str(value).strip()


def _place_card(item, nearby, ak):
    """只传地图公开字段，不传搜索起点、密钥或第三方链接。"""
    detail = item.get("detail_info")
    detail = detail if isinstance(detail, dict) else {}
    loc = item.get("location")
    loc = loc if isinstance(loc, dict) else {}
    lat = _coordinate(loc.get("lat"), -90, 90)
    lng = _coordinate(loc.get("lng"), -180, 180)
    price = _plain(detail.get("price")).lstrip("¥￥").strip()
    address = _plain(item.get("address")) or "".join(
        _plain(item.get(k)) for k in ("province", "city", "area")
    )
    card = {
        "name": _redact(_plain(item.get("name")), ak)[:100],
        "address": _redact(address, ak)[:180],
        "price": price if _coordinate(price, 0.01, 1000000) else "",
        "distance": format_distance(_meters(item)) if nearby else "",
    }
    if lat is not None and lng is not None and (lat or lng):
        # 只有周边查询设置了 ret_coordtype=gcj02ll，区域查询沿用百度默认值。
        card.update(lat=lat, lng=lng, coordType="gcj02" if nearby else "bd09ll")
    return card


def _format_one(index: int, item: dict, *, with_distance: bool) -> str | None:
    name = _plain(item.get("name"))
    if not name:
        return None
    address = _plain(item.get("address"))
    if not address:
        address = "".join(_plain(item.get(key)) for key in ("province", "city", "area")) or "地址不详"
    detail = item.get("detail_info")
    if not isinstance(detail, dict):
        detail = {}
    rating = _plain(detail.get("overall_rating"))
    if rating in {"", "0", "0.0"}:
        rating = "暂无评分"
    parts = [f"{index}. {name}", f"地址：{address}"]
    if with_distance:
        distance = _meters(item)
        parts.append(f"距离：{format_distance(distance) or '未知'}")
    parts.append(f"评分：{rating}")
    price = _plain(detail.get("price")).lstrip("¥￥").strip()
    if _coordinate(price, 0.01, 1000000):
        parts.append(f"人均：¥{price}")
    hours = _plain(detail.get("shop_hours"))
    if hours:
        parts.append(f"营业：{hours}")
    tag = _plain(detail.get("tag"))
    if tag:
        parts.append(f"类型：{tag}")
    return "｜".join(parts)
