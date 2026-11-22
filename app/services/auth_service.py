import re

from app.models import User
from sqlmodel import select

from app.security import hash_password, verify_password
from app.services.errors import InvalidPassword, UsernameAlreadyExist, InvalidCredentials


# 密码规则：下面四类字符里至少出现三类。
# 「英文字符」和大小写是重叠的（有字母自然就命中前两类之一），
# 所以 couple2026 算「英文 + 小写 + 数字」三类，合规；纯小写字母就不合规。
PASSWORD_RULE = "密码至少需要包含英文字符、大写英文字母、小写英文字母、数字中的三项"

# 登录失败只有这一句话：查无此人和密码错误必须长得一模一样，
# 否则登录页就成了「用户名是否存在」的探测器。
INVALID_CREDENTIALS = "用户名或密码错误"

_PASSWORD_GROUPS = (
    re.compile(r"[A-Za-z]"),  # 英文字符
    re.compile(r"[A-Z]"),     # 大写英文字母
    re.compile(r"[a-z]"),     # 小写英文字母
    re.compile(r"[0-9]"),     # 数字
)


def password_too_weak(password: str) -> bool:
    """四类字符命中不到三类，就算太弱。"""
    return sum(1 for group in _PASSWORD_GROUPS if group.search(password)) < 3


def register_user(session, *, username: str, password: str) -> User:
    """注册。密码太弱抛 InvalidPassword，用户名重复抛 UsernameAlreadyExist。"""
    # 先看密码格式：不查库就能判断，没必要为一个注定失败的请求去读库
    if password_too_weak(password):
        raise InvalidPassword(PASSWORD_RULE)

    # 查这个 username 有没有人用
    user = session.exec(select(User).where(User.username == username)).first()
    if user is not None:
        raise UsernameAlreadyExist("该用户名已被使用")

    # 没有的话创建
    user = User(username=username, password_hash=hash_password(password))
    session.add(user)
    session.commit()
    session.refresh(user)
    return user

def authenticate(session, *, username: str, password: str) -> User:
    """校验用户名 + 密码,成功返回 User，失败抛 InvalidCredentials."""
    # 检查user存不存在
    user = session.exec(select(User).where(User.username == username)).first()

    # 不存在，抛异常
    if user is None:
        raise InvalidCredentials(INVALID_CREDENTIALS)

    # 校对密码
    if not verify_password(password, user.password_hash):
        raise InvalidCredentials(INVALID_CREDENTIALS)

    return user
