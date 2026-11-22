"""手机号规则。

单独一个文件，是因为注册和「个人资料换绑」都要用：
auth_service 和 profile_service 互相 import 会成环，规则放这里两边都只往下依赖。
"""

import re

PHONE_RULE = "手机号需为 11 位中国大陆号码（1 开头）"

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


def normalize_phone(raw: str | None) -> str | None:
    """去掉空格、短横线和 +86，空串当成「没绑」。

    只做归一不做格式判断：`phone_invalid` 负责后者，两件事分开测试。
    """
    if raw is None:
        return None
    value = re.sub(r"[\s-]", "", str(raw))
    if value.startswith("+86"):
        value = value[3:]
    elif value.startswith("86") and len(value) == 13:
        value = value[2:]
    return value or None


def phone_invalid(phone: str | None) -> bool:
    """None 是合法的（测试期不绑）；有值就必须是 11 位大陆手机号。"""
    return phone is not None and _PHONE_RE.fullmatch(phone) is None
