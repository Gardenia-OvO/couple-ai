"""全部配置的出生地。全项目只有这里读环境变量"""
import os

_secret: bytes | None = None


def load() -> None:
    """启动时调一次。读不到就炸，不提供默认值。"""
    global _secret
    raw = os.getenv("JWT_SECRET")
    if not raw:
        raise RuntimeError(
            "没有配置 JWT_SECRET：请在项目根目录的 .env 里写 "
            "JWT_SECRET=<32 位以上随机串>，或启动前 export"
        )
    _secret = raw.encode()


def get_secret() -> bytes:
    """取密钥。没 load 过说明启动流程被跳过了，同样是配置错误。"""
    if _secret is None:
        raise RuntimeError("配置尚未加载：应先调用 config.load()")
    return _secret