"""JWT 签发 + 验签的临时验收脚本。跑：.venv/bin/python -m scripts.check_token

⑤-⑨ 是验签部分，重点是「别人造的 token 必须被拒」。
"""

import base64
import hashlib
import hmac
import json
import time

from app.security import SECRET, _b64url, create_token, decode_token

token = create_token(1)
print("token:", token)

parts = token.split(".")
assert len(parts) == 3, f"应该是三段，实际 {len(parts)} 段 → {parts}"


def decode_segment(segment: str) -> dict:
    padding = "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(segment + padding))


header = decode_segment(parts[0])
payload = decode_segment(parts[1])
print("header :", header)
print("payload:", payload)

assert header.get("alg") == "HS256", f"算法不对: {header}"
assert header.get("typ") == "JWT", f"类型不对: {header}"
print("① header ✓")

assert payload.get("sub") == "1", f"sub 不对: {payload.get('sub')!r}"
print("② sub ✓")

now = int(time.time())
exp = payload.get("exp")
assert isinstance(exp, int), f"exp 应该是整数时间戳: {exp!r}"
assert now < exp < now + 24 * 3600 + 60, f"exp 不在 24 小时内: exp={exp}, now={now}"
print("③ exp ✓")

for name, seg in zip(("header", "payload", "signature"), parts):
    assert isinstance(seg, str) and seg, f"{name} 段不合法: {seg!r}"
    assert not seg.startswith("b'"), f"{name} 段没 decode: {seg!r}"
print("④ 三段格式 ✓")

# ── 以下是验签部分 ────────────────────────────────────────────

# ⑤ 自己签的能原样解回来
assert decode_token(create_token(7)) == 7, "自己签的 token 解不回来"
print("⑤ 往返 ✓")

# ⑥ 篡改：签名段和 payload 段各试一次，都必须拒绝
sig_tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
assert decode_token(sig_tampered) is None, "签名被改还能通过"

fake_payload = _b64url(json.dumps({"sub": "999", "exp": int(time.time()) + 3600},
                                 separators=(",", ":")).encode())
head_b64, _, sig_b64 = token.split(".")
assert decode_token(f"{head_b64}.{fake_payload}.{sig_b64}") is None, "payload 被改还能通过"
print("⑥ 篡改被拒 ✓")

# ⑦ 用别的密钥签的 token —— 最关键的一条
other_secret = b"attacker-guess"
h = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
p = _b64url(json.dumps({"sub": "1", "exp": int(time.time()) + 3600},
                       separators=(",", ":")).encode())
forged_sig = _b64url(hmac.new(other_secret, f"{h}.{p}".encode(), hashlib.sha256).digest())
assert decode_token(f"{h}.{p}.{forged_sig}") is None, "别的密钥签的 token 居然通过了"
print("⑦ 伪造签名被拒 ✓")

# ⑧ 过期
assert decode_token(create_token(1, ttl_seconds=-10)) is None, "过期 token 还能通过"
print("⑧ 过期被拒 ✓")

# ⑨ 脏数据
for bad in ("", "abc", "a.b", "a.b.c.d", "a.b.c"):
    assert decode_token(bad) is None, f"脏数据没返回 None: {bad!r}"
print("⑨ 脏数据不炸 ✓")

print("\n全部通过")
