"""全部配置的出生地。启动时读一次，读不到就炸，不提供「悄悄用默认值」。

两种形态（完整清单见 `.env.example`）：

    APP_ENV=development   # 本机：SQLite + fastembed，缺几项也能跑
    APP_ENV=production    # 部署：MySQL + 真实域名，缺一项就**启动失败**

为什么生产要多一道检查：这些配置缺了不会崩在启动，而是崩在**第一个真实用户
发消息的时候**——那时看到的只是一个 500，日志里也未必看得出是配置问题。
宁可起不来。
"""

import os

_secret: bytes | None = None

PRODUCTION = {"prod", "production"}


def mode(env=None) -> str:
    """development / production。写错的值当 development，不猜。"""
    source = os.environ if env is None else env
    return (source.get("APP_ENV") or "development").strip().lower()


def is_production(env=None) -> bool:
    return mode(env) in PRODUCTION


def production_problems(env=None) -> list[str]:
    """生产环境下缺什么、错什么。空列表 = 可以启动。

    写成「只读一个字典的纯函数」，这样不用真的改环境变量就能测每一条。
    """
    source = os.environ if env is None else env
    if not is_production(source):
        return []

    problems: list[str] = []

    secret = source.get("JWT_SECRET") or ""
    if len(secret) < 32:
        problems.append(
            "JWT_SECRET 至少 32 个字符（换成内网可猜到的短串，等于谁都能签 token）"
        )

    url = (source.get("DATABASE_URL") or "").strip()
    if not url:
        problems.append("DATABASE_URL 没配：生产环境不提供 SQLite 默认值")
    elif url.startswith("sqlite"):
        problems.append(
            "DATABASE_URL 还是 SQLite：部署要用 MySQL（sqlite 只用于开发和测试）"
        )

    if not (source.get("CORS_ORIGINS") or "").strip():
        problems.append(
            "CORS_ORIGINS 没配：生产环境必须显式列出允许的前端来源，"
            "不能靠开发用的局域网正则"
        )

    if (source.get("EMBED_BACKEND") or "fastembed").strip() == "placeholder":
        problems.append(
            "EMBED_BACKEND=placeholder：那是给测试用的无语义占位后端，"
            "生产环境记忆检索会变成随机命中"
        )

    if not (source.get("DEEPSEEK_API_KEY") or "").strip():
        problems.append("DEEPSEEK_API_KEY 没配：第一个用户发消息时才会报错")

    if (source.get("CHAT_STUB") or "").strip() == "1":
        problems.append("CHAT_STUB=1：那是没有密钥时的本地演示替身，不能用于生产")

    return problems


def load() -> None:
    """启动时调一次。"""
    global _secret
    raw = os.getenv("JWT_SECRET")
    if not raw:
        raise RuntimeError(
            "没有配置 JWT_SECRET：请在项目根目录的 .env 里写 "
            "JWT_SECRET=<32 位以上随机串>，或启动前 export"
        )

    problems = production_problems(os.environ)
    if problems:
        listed = "\n".join(f"  · {one}" for one in problems)
        raise RuntimeError(f"生产配置不完整（APP_ENV={mode()}）：\n{listed}")

    _secret = raw.encode()


def get_secret() -> bytes:
    """取密钥。没 load 过说明启动流程被跳过了，同样是配置错误。"""
    if _secret is None:
        raise RuntimeError("配置尚未加载：应先调用 config.load()")
    return _secret
