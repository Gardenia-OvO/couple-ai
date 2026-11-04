"""密码哈希与令牌签名（只用标准库，不引第三方依赖）。

存进数据库的不是密码，是一段能自证的字符串：

    scrypt$16384$8$1$<base64 salt>$<base64 digest>
      │      │   │ │      │              │
      │      │   │ │      │              └─ 真正的哈希结果
      │      │   │ │      └──────────────── 随机盐，每个用户都不一样
      │      │   │ └─────────────────────── p（并行度）
      │      │   └───────────────────────── r（块大小）
      │      └───────────────────────────── n（CPU/内存代价，2 的幂）
      └──────────────────────────────────── 算法名

为什么把 n/r/p/salt 都存进去：以后觉得算得太快了，就把默认值调高，
老用户的旧密码照样能验；如果把参数写死在代码常量里，一调价全员登不上。
"""

import base64
import hashlib
import hmac
import os
import json
import time

SECRET = os.getenv("JWT_SECRET", "dev-only-insecure-secret").encode()

# 代价参数：n 越大越慢越安全。2**14 在本机约 40ms/次，够用且不明显卡顿。
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
DK_LEN = 32          # digest 字节数
SALT_LEN = 16        # salt 字节数

def _b64url(data: bytes) -> str:
    """base64url 编码，并去掉末尾的 = （JWT 规定签名部分不带填充）"""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _b64url_decode(segment: str) -> bytes:
    """base64url 解码，先把 JWT 省掉的 = 填充补回来。"""
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))

def hash_password(password: str) -> str:
    """把明文密码变成上面那种字符串。每次调用结果都不同（salt 随机）。"""
    # 步骤：1) os.urandom(SALT_LEN) 拿盐
    salt = os.urandom(SALT_LEN)
    #      2) hashlib.scrypt(...) 算 digest
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DK_LEN)
    #      3) base64.urlsafe_b64encode 两段，拼成约定格式返回
    salt_b64 = base64.urlsafe_b64encode(salt).decode()
    digest_b64 = base64.urlsafe_b64encode(digest).decode()
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${digest_b64}"


def verify_password(password: str, stored: str) -> bool:
    """拿明文和库里存的字符串比。对得上 True，对不上 False（不要抛异常）。"""
    try:
        # 步骤：1) stored.split("$") 拆出算法名 / n / r / p / salt / digest
        algorithm, n, r, p, salt_b64, digest_b64 = stored.split("$")
        #      2) 用拆出来的 n/r/p/salt 重算 digest（不要用模块常量！）
        salt = base64.urlsafe_b64decode(salt_b64)
        expected = base64.urlsafe_b64decode(digest_b64)
        actual = hashlib.scrypt(password.encode(), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected))
        #      3) hmac.compare_digest 比较，返回 True / False
        return hmac.compare_digest(actual, expected)
    except Exception:
        # 注意：stored 是脏数据（空串、少一段、不是 base64）时必须返回 False，
        return False

def create_token(user_id: int, ttl_seconds: int = 24*3600) -> str:
    """签发 JWT：sub 放 user_id，exp 是过期时间"""
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": str(user_id), "exp": int(time.time()) + ttl_seconds}
    # ① 两段 dict 各自 json.dumps → _b64url，得到 h 和 p
    h = _b64url(json.dumps(header, separators=(",", ":")).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    # ② signing_input = h + "." + p
    signing_input = h + "." + p
    sig = _b64url(hmac.new(SECRET, signing_input.encode(), hashlib.sha256).digest())
    return signing_input + "." + sig

def decode_token(token: str) -> int | None:
    """验签并把 sub 解成 user_id。任何不对劲都返回 None。"""
    try:
        # ① 拆三段（段数不对会 ValueError，被 except 接住）
        head_b64, payload_b64, sig_b64 = token.split(".")
        # ② 用 SECRET 对 "h.p" 重算签名，和收到的第三段 hmac.compare_digest
        expected = _b64url(hmac.new(SECRET, f"{head_b64}.{payload_b64}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, sig_b64):
            return None
        # ③ 对不上 → return None
        # ④ 对上了才解 payload，检查 exp 没过期
        payload = json.loads(_b64url_decode(payload_b64))
        if payload.get("exp", 0) < time.time():
            return None
        return int(payload["sub"])
    except Exception:
        return None