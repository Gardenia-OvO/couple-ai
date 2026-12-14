"""使用示例坐标分别验证百度逆地理编码和周边搜索。

不走模型：这一步只验证「密钥有效、坐标系没写反、返回的是店名而不是报错」。
要看模型会不会自己调用，在 App 里问「附近有什么适合约会的餐厅」。

    # .env 里写 BAIDU_MAP_AK=你的服务端 AK（应用类型选服务端，别开 SN 校验）
    env -u NO_PROXY -u no_proxy .venv/bin/python scripts/demo_nearby.py

默认用杭州西湖边的一个 GPS 点（WGS84）。想换地点：

    .venv/bin/python scripts/demo_nearby.py 31.230416 121.473701 餐厅
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.ai.places import (  # noqa: E402
    AreaUnavailable, current_area_for, map_ak, resolve_place, search_nearby_places,
)


def main() -> int:
    if not map_ak():
        print("没有 BAIDU_MAP_AK。在 .env 里写上百度服务端 AK 再跑。", file=sys.stderr)
        return 1

    lat = float(sys.argv[1]) if len(sys.argv) > 1 else 30.248
    lng = float(sys.argv[2]) if len(sys.argv) > 2 else 120.145
    keyword = sys.argv[3] if len(sys.argv) > 3 else "餐厅"
    place = resolve_place(latitude=lat, longitude=lng)
    if not place.has_gps:
        print("请传入有效的纬度和经度。", file=sys.stderr)
        return 1
    try:
        area = current_area_for(place)
        print("逆地理编码成功，所在区域为", area)
    except AreaUnavailable as exc:
        area = None
        print("逆地理编码失败。", exc)
    result = search_nearby_places(keyword, place=place)
    print(result)
    return 0 if area and "，找到 " in result else 1


if __name__ == "__main__":
    raise SystemExit(main())
