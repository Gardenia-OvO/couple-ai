"""注册 / 登录服务的临时验收脚本。跑：.venv/bin/python -m scripts.check_auth

用临时数据库，不碰 couple_ai.db。
重点是 ⑥：两种登录失败必须「无法区分」。
"""

import os
import tempfile

from sqlmodel import Session

from app import db as db_module
from app.security import verify_password
from app.services.auth_service import authenticate, register_user
from app.services.errors import InvalidCredentials, UsernameAlreadyExist

# 用一个临时库，别把脏数据写进开发库
tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{tmpdir}/auth_check.db"
db_module.reset_engine()
db_module.init_db()

with Session(db_module.get_engine()) as session:
    # ① 注册成功
    user = register_user(session, username="xiaoming", password="couple2026")
    print("注册的 user:", user.id, user.username, user.password_hash[:24] + "…")
    assert user.id is not None, "refresh 漏了 → id 是 None"
    assert user.password_hash != "couple2026", "库里存的是明文密码！"
    assert verify_password("couple2026", user.password_hash), "存进去的哈希验不过"
    print("① 注册 ✓")

    # ② 重名注册被拒
    try:
        register_user(session, username="xiaoming", password="other")
        raise AssertionError("重名居然注册成功了")
    except UsernameAlreadyExist:
        pass
    print("② 重名被拒 ✓")

    # ③ 登录成功，拿到的是同一个人
    same = authenticate(session, username="xiaoming", password="couple2026")
    assert same.id == user.id, f"登录拿到的不是同一个人: {same.id} vs {user.id}"
    print("③ 登录成功 ✓")

    # ④ 密码错 → InvalidCredentials
    try:
        authenticate(session, username="xiaoming", password="wrong")
        raise AssertionError("错误密码居然登录成功")
    except InvalidCredentials as e:
        wrong_pwd_error = e
    print("④ 密码错被拒 ✓")

    # ⑤ 用户不存在 → InvalidCredentials
    try:
        authenticate(session, username="nobody", password="whatever")
        raise AssertionError("不存在的用户居然登录成功")
    except InvalidCredentials as e:
        no_user_error = e
    print("⑤ 用户不存在被拒 ✓")

    # ⑥ 关键：两种失败的异常「完全一样」，攻击者无法区分
    assert type(wrong_pwd_error) is type(no_user_error), (
        f"两种失败用了不同异常，会泄露用户名是否存在: "
        f"{type(wrong_pwd_error).__name__} vs {type(no_user_error).__name__}"
    )
    assert str(wrong_pwd_error) == str(no_user_error), (
        f"两种失败文案不同，同样会泄露: {wrong_pwd_error!r} vs {no_user_error!r}"
    )
    print("⑥ 两种失败无法区分 ✓")

db_module.reset_engine()
print("\n全部通过")
