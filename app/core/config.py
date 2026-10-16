"""项目配置。

第一天把配置和模型客户端都写在 ``app/ai/chat.py`` 的模块顶层，导入即执行：
一旦导入这个模块就会读 .env、校验 API Key、构造 ChatOpenAI 客户端。
脚本跑起来没问题，但接入 FastAPI 之后会变成两个麻烦：

1. 测试环境没有 API Key 也会在 import 阶段直接报错，没法做单元测试；
2. 配置散在业务代码里，数据库地址、模型名这些没法集中改。

所以这里把配置抽出来，并且**只在真正被调用时才读取**（``get_settings`` 带缓存），
导入本模块本身不产生任何副作用。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# .env 按项目根目录定位，不依赖当前工作目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# DeepSeek 的接口域名
API_HOST = "api.deepseek.com"


def exclude_host_from_proxy(host: str = API_HOST) -> None:
    """把 DeepSeek 域名排除在系统代理之外。

    macOS 上开着 Clash Verge 的系统代理 (127.0.0.1:7897)，而 httpx 默认
    ``trust_env=True``，会通过 ``urllib.request.getproxies()`` 读到系统代理设置，
    把 DeepSeek 的请求也塞进代理（实测每次多约 0.6s；代理节点异常时还会静默卡死）。
    这里只把 api.deepseek.com 加进 NO_PROXY，不影响本机其它程序。

    注意：必须在构造 httpx 客户端**之前**调用，httpx 只在建连时读一次代理配置。
    """
    current = {item.strip() for item in os.environ.get("NO_PROXY", "").split(",") if item.strip()}
    merged = ",".join(sorted(current | {host}))
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = merged


@dataclass(frozen=True)
class Settings:
    """一次运行期间不变的配置快照。"""

    deepseek_api_key: str | None
    chat_model: str
    api_host: str
    database_url: str
    request_timeout: float

    def require_api_key(self) -> str:
        """真正要发请求时才校验 Key，导入阶段不校验。"""
        if not self.deepseek_api_key:
            raise RuntimeError(
                "没有读取到 DEEPSEEK_API_KEY，请检查项目根目录的 .env 文件"
            )
        return self.deepseek_api_key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """读取配置，进程内只读一次。"""
    load_dotenv(PROJECT_ROOT / ".env")
    exclude_host_from_proxy()

    return Settings(
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY"),
        chat_model=os.getenv("CHAT_MODEL", "deepseek-flash"),
        api_host=API_HOST,
        # 默认落在项目根目录的 couple_ai.db，一天之内零配置就能跑起来
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'couple_ai.db'}"),
        request_timeout=float(os.getenv("REQUEST_TIMEOUT", "60")),
    )
