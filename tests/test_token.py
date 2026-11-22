"""JWT 签发与验签的行为约束。

从 scripts/check_token.py 搬来。和脚本相比只有一处实质变化：
密钥来自 conftest 里统一的 TEST_SECRET，不再引用实现内部的常量，
所以这个文件和 .env、环境变量完全无关。
"""

import base64
import json
import time

import pytest

from app.security import ACCESS_TOKEN_TTL, create_token, decode_token
from tests.helpers import TEST_SECRET

# 攻击者猜的密钥：和 TEST_SECRET 无关，用来验证「换一把密钥就该被拒」。
OTHER_KEY = b"attacker-guess"

TOKEN_TTL = ACCESS_TOKEN_TTL


def _segment(token: str, index: int) -> dict:
    """取出 JWT 的第 index 段并解成 dict（index: 0=header, 1=payload）。"""
    raw = token.split(".")[index]
    padded = raw + "=" * (-len(raw) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


@pytest.fixture()
def token() -> str:
    """一个正常签出来的 token，给几条测试共用。"""
    return create_token(1, TEST_SECRET)


def test_token_header_is_hs256(token):
    """头部声明 O、算法：算法名和类型都是约定死的。"""
    header = _segment(token, 0)
    assert header["alg"] == "HS256", f"算法不对: {header}"
    assert header["typ"] == "JWT", f"类型不对: {header}"


def test_token_payload_shape(token):
    """payload 里应该只有 sub 和 exp，且 exp 在 access token 的寿命之内。

    sub 是字符串 —— JWT 规范里 sub 是 string，而 user_id 是整数，
    create_token 里已经 str() 过了，这里把这条约定固定在测试里。
    """
    payload = _segment(token, 1)

    assert payload["sub"] == "1", f"sub 应该是字符串 '1': {payload['sub']!r}"

    exp = payload["exp"]
    now = time.time()
    assert isinstance(exp, int), f"exp 应该是整数时间戳: {exp!r}"
    assert now < exp <= now + TOKEN_TTL + 60, f"exp 超出寿命: exp={exp}, now={now}"


def test_token_has_three_segments(token):
    """三段都非空，且没有残留 bytes 的 repr（b'...'）。"""
    parts = token.split(".")
    assert len(parts) == 3, f"应该是三段，实际 {len(parts)} 段 → {parts}"

    for name, seg in zip(("header", "payload", "signature"), parts):
        assert seg, f"{name} 段是空的"
        assert not seg.startswith("b'"), f"{name} 段没 decode: {seg!r}"


def test_expired_token_is_rejected():
    """ttl 给负数 = 一个签出来就已经过期的 token。用它验「过期这条分支真的在」。"""
    assert decode_token(create_token(1, TEST_SECRET, ttl_seconds=-1), TEST_SECRET) is None


def test_token_roundtrip():
    """自己签的能原样解回来。"""
    assert decode_token(create_token(7, TEST_SECRET), TEST_SECRET) == 7


def test_tampered_token_rejected(token):
    """改签名、改 payload，都必须被拒。

    两条断言放一条测试，因为它们是同一个性质（「内容被改过，签名就对不上」），
    失败时要改的也是同一处：验签那一行。
    """
    head_b64, _, sig_b64 = token.split(".")

    # ① 改签名：最后两个字符换掉
    sig_tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    assert decode_token(sig_tampered, TEST_SECRET) is None, "签名被改还能通过"

    # ② 改 payload 但保留原签名
    fake_payload = base64.urlsafe_b64encode(
        json.dumps(
            {"sub": "999", "exp": int(time.time()) + 3600}, separators=(",", ":")
        ).encode()
    ).rstrip(b"=").decode()
    assert (
        decode_token(f"{head_b64}.{fake_payload}.{sig_b64}", TEST_SECRET) is None
    ), "payload 被改还能通过"


def test_token_signed_with_other_key_rejected():
    """用别的密钥签的 token —— 最关键的一条。

    以前脚本里是「用同一个 SECRET 手工算签名」，那其实没测到「换一把密钥」；
    现在是两把真的不同的密钥对撞。
    """
    forged = create_token(1, OTHER_KEY)
    assert decode_token(forged, TEST_SECRET) is None, "别的密钥签的 token 居然通过了"


def test_expired_token_rejected():
    """用负的 ttl 签一个已经过期的 token。

    刻意用 -10 而不是 0：ttl=0 时 exp == now，
    `exp < time.time()` 的边界取决于毫秒，会时红时绿。
    """
    expired = create_token(1, TEST_SECRET, ttl_seconds=-10)
    assert decode_token(expired, TEST_SECRET) is None, "过期 token 还能通过"


@pytest.mark.parametrize(
    "bad",
    ["", "abc", "a.b", "a.b.c.d", "a.b.c"],
    ids=["空串", "没有点", "两段", "四段", "三段但非法"],
)
def test_dirty_token_rejected(bad):
    """脏数据一律返回 None，绝不能抛异常。

    decode_token 的签名是 `-> int | None`：调用方（deps.py）靠 None 判断
    「凭证无效」。这里抛异常就会变成 500，而不是 401。
    """
    assert decode_token(bad, TEST_SECRET) is None, f"脏数据没返回 None: {bad!r}"
