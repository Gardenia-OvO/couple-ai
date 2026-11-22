import pytest

from app.services.auth_service import (
    register_user,
    verify_password,
    authenticate,
    password_too_weak,
)
from app.services.errors import UsernameAlreadyExist, InvalidCredentials, InvalidPassword


def test_register_assigns_id(session):
    user = register_user(session, username="xiaoming", password="couple2026")

    assert user.id is not None, "refresh 漏了 → id 是 None"

def test_stored_password_is_hashed(session):
    user = register_user(session, username="xiaoming", password="couple2026")

    assert user.password_hash != "couple2026", "库里存的是明文密码！"
    assert verify_password("couple2026", user.password_hash) is True

def test_duplicate_username_rejected(session):
    register_user(session, username="xiaoming", password="couple2026")  # setup，不断言

    with pytest.raises(UsernameAlreadyExist):
        register_user(session, username="xiaoming", password="couple2026")

def test_login_returns_same_user(session):
    user = register_user(session, username="xiaoming", password="couple2026")
    same = authenticate(session, username="xiaoming", password="couple2026")
    assert user.id == same.id

def test_failed_logins_are_indistinguishable(session):
    register_user(session, username="xiaoming", password="couple2026")

    with pytest.raises(InvalidCredentials) as wrong_pwd:
        authenticate(session, username="xiaoming", password="wrong")

    with pytest.raises(InvalidCredentials) as no_user:
        authenticate(session, username="nobody", password="whatever")

    assert type(wrong_pwd.value) is type(no_user.value), "两种失败用了不同异常"
    assert str(wrong_pwd.value) == str(no_user.value), "两种失败文案不同"


# 密码规则：「英文字符 / 大写 / 小写 / 数字」四类里至少三类
@pytest.mark.parametrize(
    "password",
    [
        "couple2026",   # 英文 + 小写 + 数字
        "COUPLE2026",   # 英文 + 大写 + 数字
        "Abcdefgh",     # 英文 + 大写 + 小写
        "Abc123",       # 四类全中
    ],
)
def test_password_rule_accepts_three_categories(password):
    assert password_too_weak(password) is False


@pytest.mark.parametrize(
    "password",
    [
        "abcdefgh",     # 英文 + 小写，只有两类
        "ABCDEFGH",     # 英文 + 大写，只有两类
        "12345678",     # 只有数字
        "",             # 空密码
    ],
)
def test_password_rule_rejects_fewer_than_three_categories(password):
    assert password_too_weak(password) is True


def test_register_rejects_weak_password(session):
    with pytest.raises(InvalidPassword):
        register_user(session, username="xiaoming", password="abcdefgh")

    # 关键：失败的注册不能留下半个用户
    with pytest.raises(InvalidCredentials):
        authenticate(session, username="xiaoming", password="abcdefgh")
