import re
from datetime import datetime, timedelta, timezone

from app.models import RefreshToken, User, utcnow
from sqlmodel import select

from app.security import (
    REFRESH_TOKEN_TTL,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    verify_password,
)
from app.services.errors import (
    InvalidCredentials,
    InvalidPassword,
    InvalidPhone,
    InvalidRefreshToken,
    InvalidUsername,
    PhoneAlreadyBound,
    UsernameAlreadyExist,
)
from app.services.contact import PHONE_RULE, normalize_phone, phone_invalid


# 密码规则：下面四类字符里至少出现三类。
# 「英文字符」和大小写是重叠的（有字母自然就命中前两类之一），
# 所以 couple2026 算「英文 + 小写 + 数字」三类，合规；纯小写字母就不合规。
PASSWORD_RULE = "密码至少需要包含英文字符、大写英文字母、小写英文字母、数字中的三项"

# 用户名规则：2–20 个字符，中文 / 字母 / 数字 / 下划线 / 短横线。
#
# 为什么要有下限：1 个字符的用户名几乎无法用来区分人（「a」和「b」），
# 而且两个人都能注册「a」的变体，肉眼根本分不清。
# 为什么排除空格和其余符号：它们在聊天里会被当成分词/提及符，
# 也会让「用户名 + 邀请码」这种要人转述的东西变得没法口头说。
USERNAME_RULE = "用户名 2–20 个字符，只能包含中文、字母、数字、下划线和短横线"
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{2,20}$")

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


def normalize_username(raw: str) -> str:
    """去掉首尾空白。

    注册和登录都走这一步：不这么做的话，注册了「ming」，登录时手机输入法
    自动补的空格就会变成「查无此人」——同一个失败，用户完全看不出原因。
    """
    return (raw or "").strip()


def username_invalid(username: str) -> bool:
    """格式不合规。调用方要先 `normalize_username`，别把空白算进长度。"""
    return _USERNAME_RE.fullmatch(username) is None


def register_user(session, *, username: str, password: str, phone: str | None = None) -> User:
    """注册。密码太弱抛 InvalidPassword，用户名/手机号不合规或重复抛对应异常。

    `phone` 可选：正式环境里账号要和手机号绑定，测试阶段允许不填。
    注册就是这一次绑定；之后在个人资料里换绑（`profile_service.update_profile`）。
    """
    username = normalize_username(username)

    # 先做不用查库的两项检查：注定失败的请求不该先付一次 scrypt 的代价
    if username_invalid(username):
        raise InvalidUsername(USERNAME_RULE)
    if password_too_weak(password):
        raise InvalidPassword(PASSWORD_RULE)

    # 查这个 username 有没有人用
    user = session.exec(select(User).where(User.username == username)).first()
    if user is not None:
        raise UsernameAlreadyExist("该用户名已被使用")

    phone = normalize_phone(phone)
    if phone_invalid(phone):
        raise InvalidPhone(PHONE_RULE)
    if phone is not None:
        bound = session.exec(select(User).where(User.phone == phone)).first()
        if bound is not None:
            raise PhoneAlreadyBound("这个手机号已经绑定过其他账号")

    # 昵称先默认成用户名：没有昵称时界面上还能显示一个人能读的名字，
    # 用户之后可以在个人资料里改。
    user = User(
        username=username,
        display_name=username,
        phone=phone,
        password_hash=hash_password(password),
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user

def authenticate(session, *, username: str, password: str) -> User:
    """校验用户名 + 密码,成功返回 User，失败抛 InvalidCredentials.

    这里的「失败」包括用户名格式不合规——但**文案和异常类型不变**：
    格式错误也是「用户名或密码错误」，否则登录页又能用来探测规则。
    """
    user = session.exec(select(User).where(User.username == normalize_username(username))).first()

    # 不存在，抛异常
    if user is None:
        raise InvalidCredentials(INVALID_CREDENTIALS)

    # 校对密码
    if not verify_password(password, user.password_hash):
        raise InvalidCredentials(INVALID_CREDENTIALS)

    return user


# ── 长期登录：refresh token 的签发 / 轮换 / 撤销 ───────────────────

def _as_utc(value: datetime) -> datetime:
    """SQLite 读回来的时间是**没有时区**的，直接和 utcnow() 比会 TypeError。

    存的时候是 aware、读的时候是 naive —— 这是 SQLite + SQLModel 的既有行为，
    不是这张表特有的。缺时区就按 UTC 补上，因为写进去的本来就是 UTC。
    """
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def issue_refresh_token(session, *, user_id: int) -> str:
    """发一条新的 refresh token，返回**原文**（库里只存哈希）。"""
    raw = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_refresh_token(raw),
            expires_at=utcnow() + timedelta(seconds=REFRESH_TOKEN_TTL),
        )
    )
    session.commit()
    return raw


def rotate_refresh_token(session, *, raw_token: str) -> tuple[User, str]:
    """用旧 refresh token 换一个新的，返回 (用户, 新 token)。

    四道检查的顺序是有意的：
      ① 查不到 → 401（不是 404：不能让外人知道这个串「存在过」）
      ② 已撤销 → 401（轮换过的旧串再出现，要么是重放、要么是客户端存了两份）
      ③ 已过期 → 401
      ④ 用户没了 → 401

    旧的那条**先撤销再发新的**：两者之间如果进程崩了，用户需要重新登录一次；
    反过来（先发新的后撤销）崩了就会留下两个都能用的凭证。
    """
    row = session.exec(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    ).first()
    if row is None or row.revoked_at is not None:
        raise InvalidRefreshToken("登录已失效，请重新登录")

    if _as_utc(row.expires_at) <= utcnow():
        raise InvalidRefreshToken("登录已失效，请重新登录")

    user = session.get(User, row.user_id)
    if user is None:
        raise InvalidRefreshToken("登录已失效，请重新登录")

    row.revoked_at = utcnow()
    session.add(row)
    session.commit()

    return user, issue_refresh_token(session, user_id=user.id)


def revoke_refresh_token(session, *, raw_token: str) -> None:
    """退出登录：把这一条作废。

    找不到、已经撤销过，都当成功——退出登录是幂等的，
    「点了两次退出」不该第二次报错。
    """
    row = session.exec(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    ).first()
    if row is None or row.revoked_at is not None:
        return

    row.revoked_at = utcnow()
    session.add(row)
    session.commit()
