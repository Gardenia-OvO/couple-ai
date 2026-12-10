"""个人资料与账号安全。

这里只做三件事：
  ① 字段规则（手机号 / 昵称 / 生日 / 爱好 / 头像 / 所在城市）——前后端各有一份，后端是唯一把关的；
  ② 手机号换绑（唯一性检查）；
  ③ 改密码（验旧密码、强度检查、作废所有 refresh token）。

接口层只负责把异常翻译成状态码，不重复这些判断。
"""

import base64
import binascii
import re
from datetime import date

from sqlmodel import select

from app.models import RefreshToken, User, utcnow
from app.security import hash_password, verify_password
from app.services.auth_service import PASSWORD_RULE, password_too_weak
from app.services.contact import PHONE_RULE, normalize_phone, phone_invalid
from app.services.errors import (
    InvalidCurrentPassword,
    InvalidPassword,
    InvalidPhone,
    InvalidProfile,
    PhoneAlreadyBound,
    UserNotFound,
)

DISPLAY_NAME_RULE = "昵称 1–20 个字符"
BIRTHDAY_RULE = "生日格式应为 YYYY-MM-DD"
HOBBIES_MAX = 100
AREA_MAX = 40

_AVATAR_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)$")

# 头像走 JSON 正文里的 data URL，不引对象存储。给一个明确上限，避免有人
# 拿 10MB 的图把库和每个列表接口一起拖慢。前端会先压到 320×320。
AVATAR_MAX_BYTES = 256 * 1024


def _validate_area(value: str) -> str:
    """城市/区域是自由文本：空串表示清空，只限制长度和控制字符。

    不校验「是不是真的地名」。定位兜底用，写错了顶多搜不到，不该挡保存。
    """
    text = " ".join((value or "").split())
    if any(ord(ch) < 32 for ch in text):
        raise InvalidProfile("所在城市/区域里不能有控制字符")
    if len(text) > AREA_MAX:
        raise InvalidProfile(f"所在城市/区域最多 {AREA_MAX} 个字符")
    return text


_GENDERS = {
    "": "",
    "female": "female",
    "male": "male",
    "女": "female",
    "男": "male",
}


def _validate_gender(value: str) -> str:
    """空串表示没填。不接受别的写法，免得有人填一个名字就被当成性别。"""
    text = (value or "").strip()
    if text not in _GENDERS:
        raise InvalidProfile("性别可以留空，或填女 / 男")
    return _GENDERS[text]


def _validate_birthday(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidProfile(BIRTHDAY_RULE) from exc
    if parsed > date.today():
        raise InvalidProfile("生日不能是未来的日期")
    return value


def _validate_avatar(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    matched = _AVATAR_RE.fullmatch(value)
    if matched is None:
        raise InvalidProfile("头像只支持 PNG / JPEG / WebP")
    try:
        raw = base64.b64decode(matched.group(2), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidProfile("头像内容不是合法的 base64") from exc
    if len(raw) > AVATAR_MAX_BYTES:
        raise InvalidProfile("头像不能超过 256KB")
    return value


def _user_or_401(session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        # token 还没过期、人已经没了：让客户端回登录页，而不是继续用一个空身份
        raise UserNotFound("登录已失效，请重新登录")
    return user


def _phone_available(session, *, phone: str, user_id: int) -> None:
    row = session.exec(select(User).where(User.phone == phone)).first()
    if row is not None and row.id != user_id:
        raise PhoneAlreadyBound("这个手机号已经绑定过其他账号")


def update_profile(session, *, user_id: int, changes: dict) -> User:
    """按「提交了哪些字段」更新个人资料。

    `changes` 应该来自 `payload.model_dump(exclude_unset=True)`：只有用户
    真的提交过的字段才会出现，没提交的保持原样。空串表示清空（手机号清空
    就是解绑，测试期允许）。
    """
    user = _user_or_401(session, user_id)

    if "display_name" in changes:
        name = (changes["display_name"] or "").strip()
        if not name or len(name) > 20:
            raise InvalidProfile(DISPLAY_NAME_RULE)
        user.display_name = name

    if "phone" in changes:
        phone = normalize_phone(changes["phone"])
        if phone_invalid(phone):
            raise InvalidPhone(PHONE_RULE)
        if phone is not None:
            _phone_available(session, phone=phone, user_id=user_id)
        user.phone = phone

    if "avatar" in changes:
        user.avatar = _validate_avatar(changes["avatar"] or "")

    if "birthday" in changes:
        user.birthday = _validate_birthday(changes["birthday"] or "")

    if "hobbies" in changes:
        hobbies = (changes["hobbies"] or "").strip()
        if len(hobbies) > HOBBIES_MAX:
            raise InvalidProfile(f"爱好最多 {HOBBIES_MAX} 个字符")
        user.hobbies = hobbies

    if "gender" in changes:
        user.gender = _validate_gender(changes["gender"] or "")

    if "area" in changes:
        user.area = _validate_area(changes["area"] or "")

    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def change_password(session, *, user_id: int, old_password: str, new_password: str) -> User:
    """改密码。成功后这个账号所有旧 refresh token 都作废。

    改密码是「账号可能被别人用过」的信号，所以不只是换一个哈希：
    其他设备手里的 refresh token 必须一起失效。当前这次请求的 access token
    还在有效期内，路由层会顺手发一对新凭证，用户不用重新登录。
    """
    user = _user_or_401(session, user_id)

    if not verify_password(old_password, user.password_hash):
        # 和登录失败分开：这里是已登录用户，告诉他「旧密码不对」不泄露任何东西
        raise InvalidCurrentPassword("当前密码不对")

    if password_too_weak(new_password):
        raise InvalidPassword(PASSWORD_RULE)
    if new_password == old_password:
        raise InvalidPassword("新密码不能和当前密码相同")

    user.password_hash = hash_password(new_password)
    session.add(user)

    # 作废所有未撤销的 refresh token（包括发起这次修改的设备）。
    # 路由层随后会发一条新的，所以当前设备不会掉线。
    for row in session.exec(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
    ).all():
        row.revoked_at = utcnow()
        session.add(row)

    session.commit()
    session.refresh(user)
    return user
