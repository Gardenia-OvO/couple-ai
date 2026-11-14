"""密码哈希的行为约束。

从 scripts/check_password.py 搬来。搬的时候做了三件事：
1. 一个「性质」拆成一条测试，失败能单独定位；
2. 共用的前置成本（一次 scrypt 约 40ms）放进 fixture，不在每条里重算；
3. 循环 + assert 的写法换成 parametrize，5 个脏数据 = 5 条独立用例。
"""

import pytest

from app.security import hash_password, verify_password


@pytest.fixture()
def hashed():
    """一份正常的哈希，给下面几条共用。"""
    return hash_password("couple2026")


def test_hash_format(hashed):
    """哈希串的形状：6 段、算法名、代价参数。

    这三条以前是三条 assert，合成一条是因为它们说的是同一件事——
    「这串东西的格式对不对」，坏了必然一起坏。
    """
    parts = hashed.split("$")
    assert len(parts) == 6, f"段数不对: {len(parts)} → {parts}"
    assert parts[0] == "scrypt", f"算法名不对: {parts[0]}"
    assert parts[1:4] == ["16384", "8", "1"], f"参数不对: {parts[1:4]}"


def test_salt_is_random():
    """同样的密码两次结果必须不同 —— 否则盐没随机，彩虹表就能用。"""
    assert hash_password("couple2026") != hash_password("couple2026")


def test_verify_accepts_correct_password(hashed):
    assert verify_password("couple2026", hashed) is True


def test_verify_rejects_wrong_password(hashed):
    """和上一条拆开：一个失败是「验不过对的」，另一个是「验过了错的」，
    这两件事的严重程度完全不同，混在一条里报错会看不出是哪种。
    """
    assert verify_password("couple2027", hashed) is False


@pytest.mark.parametrize(
    "bad",
    [
        "",                              # 空串
        "abc",                           # 段数不够
        "scrypt$1$8$1$bad$bad",          # base64 解不开
        "scrypt$abc$8$1$YWJj$YWJj",      # n 不是数字
        "scrypt$16384$…$…$YWJj$YWJj",    # 带省略号的脏数据
    ],
    ids=["空串", "段数不够", "base64坏", "n不是数字", "省略号"],
)
def test_reject_dirty_hash(bad):
    """脏数据一律返回 False，绝不能抛异常。

    数据库里的 password_hash 可能来自旧版本或被手工改过，
    这里抛异常就会变成 500，而不是「密码错误」的 401。
    """
    assert verify_password("couple2026", bad) is False
