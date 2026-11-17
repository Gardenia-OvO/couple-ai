"""空间生命周期的自检脚本。

跑：
    .venv/bin/python -m scripts.check_spaces

不碰开发库：临时库 + 两个用户，检查「建空间 → 凭码加入 → 花名册」这条真实路径。
"""

import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/check_spaces.db"

from sqlmodel import Session, select  # noqa: E402

from app import db as db_module  # noqa: E402
from app.models import SpaceMember, User  # noqa: E402
from app.services.errors import InvalidInviteCode, NotSpaceMember  # noqa: E402
from app.services.space_service import (  # noqa: E402
    INVITE_ALPHABET,
    INVITE_LEN,
    create_space,
    join_space,
    list_members,
)

db_module.reset_engine()
db_module.init_db()

passed = failed = 0


def check(label, fn, want):
    global passed, failed
    try:
        got = fn()
    except Exception as e:
        got = type(e).__name__
    ok = got == want
    passed += ok
    failed += not ok
    print(("✓" if ok else "✗"), label, "| 得到:", got, "| 期望:", want)


with Session(db_module.get_engine()) as s:
    ming, hong, gang = User(username="ming"), User(username="hong"), User(username="gang")
    s.add_all([ming, hong, gang])
    s.commit()
    for u in (ming, hong, gang):
        s.refresh(u)

    space = create_space(s, user_id=ming.id, spacename="小明 & 小红")

    print("== create_space ==")
    check("① 有 id", lambda: space.id is not None, True)
    check("② 名字对", lambda: space.spacename, "小明 & 小红")
    check("③ 邀请码长度", lambda: len(space.invite_code), INVITE_LEN)
    check("④ 邀请码只含可读字符",
          lambda: all(ch in INVITE_ALPHABET for ch in space.invite_code), True)
    check("⑤ 没有 0/O/1/I",
          lambda: any(ch in space.invite_code for ch in "0O1I"), False)
    check("⑥ 创建者是 owner",
          lambda: s.exec(
              select(SpaceMember).where(
                  SpaceMember.space_id == space.id, SpaceMember.user_id == ming.id
              )
          ).first().role,
          "owner")

    print("\n== join_space ==")
    joined, created = join_space(s, user_id=hong.id, invite_code=space.invite_code)
    check("⑦ 加入的是同一个空间", lambda: joined.id, space.id)
    check("⑧ 第一次是新加入", lambda: created, True)
    check("⑨ 加入者角色是 partner",
          lambda: s.exec(
              select(SpaceMember).where(
                  SpaceMember.space_id == space.id, SpaceMember.user_id == hong.id
              )
          ).first().role,
          "partner")

    again, created_again = join_space(s, user_id=hong.id, invite_code=space.invite_code)
    check("⑩ 重复加入不报错", lambda: again.id, space.id)
    check("⑪ 第二次 created=False", lambda: created_again, False)
    check("⑫ 没被插两条成员记录",
          lambda: len(s.exec(
              select(SpaceMember).where(
                  SpaceMember.space_id == space.id, SpaceMember.user_id == hong.id
              )
          ).all()),
          1)

    check("⑬ 坏码 → InvalidInviteCode",
          lambda: join_space(s, user_id=gang.id, invite_code="NOSUCHCD"), "InvalidInviteCode")
    check("⑭ 小写码也能进（大小写不敏感）",
          lambda: join_space(s, user_id=gang.id, invite_code=space.invite_code.lower())[0].id,
          space.id)

    print("\n== list_members ==")
    check("⑮ 花名册有 3 个人", lambda: len(list_members(s, user_id=ming.id, space_id=space.id)), 3)
    check("⑯ 带上了用户名",
          lambda: sorted(u.username for _, u in list_members(s, user_id=ming.id, space_id=space.id)),
          ["gang", "hong", "ming"])
    check("⑰ 非成员看花名册 → NotSpaceMember",
          lambda: list_members(s, user_id=99999, space_id=space.id), "NotSpaceMember")

db_module.reset_engine()
print(f"\n{passed} passed, {failed} failed")
