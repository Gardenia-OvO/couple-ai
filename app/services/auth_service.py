from app.models import User
from sqlmodel import select

from app.security import hash_password, verify_password
from app.services.errors import UsernameAlreadyExist, InvalidCredentials


def register_user(session, *, username: str, password: str) -> User:
    """注册。用户名重复时抛 UsernameAlreadyExist。"""
    # 查这个 username 有没有人用
    user = session.exec(select(User).where(User.username == username)).first()
    if user is not None:
        raise UsernameAlreadyExist(f"用户名 {username} 已被占用")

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
        raise InvalidCredentials

    # 校对密码
    if not verify_password(password, user.password_hash):
        raise InvalidCredentials

    return user