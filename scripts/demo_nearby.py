"""真打一次百度周边搜索，看工具交回的文本长什么样。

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

from app.ai.places import Place, map_ak, search_nearby_places  # noqa: E402


def main() -> int:
    if not map_ak():
        print("没有 BAIDU_MAP_AK。在 .env 里写上百度服务端 AK 再跑。", file=sys.stderr)
        return 1

    lat = float(sys.argv[1]) if len(sys.argv) > 1 else 30.248
    lng = float(sys.argv[2]) if len(sys.argv) > 2 else 120.145
    keyword = sys.argv[3] if len(sys.argv) > 3 else "餐厅"
    result = search_nearby_places(keyword, place=Place(latitude=lat, longitude=lng))
    print(result)
    if "，找到 " not in result:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
