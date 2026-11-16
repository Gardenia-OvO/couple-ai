"""查询接口服务层的自检脚本。

跑：
    .venv/bin/python -m scripts.check_query

不碰开发库：自己切一个临时库，造两个空间、三个人、两条会话、五条消息，
然后逐项检查四个函数的契约。
"""

import tempfile
import os

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/check_query.db"

from sqlmodel import Session  # noqa: E402

from app import db as db_module  # noqa: E402
from app.models import Conversation, CoupleSpace, Message, SpaceMember, User  # noqa: E402
from app.services.space_service import (  # noqa: E402
    list_conversations,
    list_messages_page,
    list_my_spaces,
    require_conversation_member,
)

db_module.reset_engine()
db_module.init_db()

passed = failed = 0


def check(label, fn, want):
    global passed, failed
    try:
        got = fn()
    except Exception as e:                      # 异常也是一种「结果」，直接比类型名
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

    a = CoupleSpace(spacename="A", invite_code="aa")
    b = CoupleSpace(spacename="B", invite_code="bb")
    s.add_all([a, b])
    s.commit()
    for x in (a, b):
        s.refresh(x)

    s.add_all([
        SpaceMember(space_id=a.id, user_id=ming.id),
        SpaceMember(space_id=a.id, user_id=hong.id),
        SpaceMember(space_id=b.id, user_id=gang.id),
    ])
    s.commit()

    c_old = Conversation(space_id=a.id, title="旧")
    s.add(c_old)
    s.commit()
    s.refresh(c_old)

    c_new = Conversation(space_id=a.id, title="新")
    s.add(c_new)
    s.commit()
    s.refresh(c_new)

    c_b = Conversation(space_id=b.id, title="B的")
    s.add(c_b)
    s.commit()
    s.refresh(c_b)

    for i in range(5):
        s.add(Message(conversation_id=c_old.id, role="user", content=f"m{i}"))
    s.commit()

    print("== 数据 ==")
    print("   空间 A/B:", a.id, b.id, "| 会话 旧/新/B:", c_old.id, c_new.id, c_b.id)
    print("   ming 在 A；gang 在 B；hong 在 A\n")

    print("== require_conversation_member ==")
    check("① ming 读 A 的会话 → 通过",
          lambda: type(require_conversation_member(s, user_id=ming.id, conversation_id=c_old.id)).__name__,
          "Conversation")
    check("② ming 读 B 的会话 → NotSpaceMember",
          lambda: require_conversation_member(s, user_id=ming.id, conversation_id=c_b.id),
          "NotSpaceMember")
    check("③ 不存在的会话 → ConversationNotFound",
          lambda: require_conversation_member(s, user_id=ming.id, conversation_id=99999),
          "ConversationNotFound")

    print("\n== list_my_spaces ==")
    check("④ ming 的空间只有 A",
          lambda: [x.spacename for x in list_my_spaces(s, user_id=ming.id)], ["A"])
    check("⑤ gang 的空间只有 B",
          lambda: [x.spacename for x in list_my_spaces(s, user_id=gang.id)], ["B"])

    print("\n== list_conversations ==")
    check("⑥ A 的会话顺序（新的在前）",
          lambda: [x.title for x in list_conversations(s, user_id=ming.id, space_id=a.id)],
          ["新", "旧"])
    check("⑦ 非成员看 A → NotSpaceMember",
          lambda: list_conversations(s, user_id=gang.id, space_id=a.id), "NotSpaceMember")
    check("⑧ 不存在的空间 → SpaceNotFound",
          lambda: list_conversations(s, user_id=ming.id, space_id=99999), "SpaceNotFound")

    print("\n== list_messages_page ==")
    check("⑨ 第一页", 
          lambda: [m.content for m in list_messages_page(
              s, user_id=ming.id, conversation_id=c_old.id, limit=2, offset=0)[0]],
          ["m0", "m1"])
    check("⑩ 第一页 has_more", 
          lambda: list_messages_page(s, user_id=ming.id, conversation_id=c_old.id, limit=2, offset=0)[1],
          True)
    check("⑪ 最后一页",
          lambda: ([m.content for m in list_messages_page(
              s, user_id=ming.id, conversation_id=c_old.id, limit=2, offset=4)[0]],
                   list_messages_page(
              s, user_id=ming.id, conversation_id=c_old.id, limit=2, offset=4)[1]),
          (["m4"], False))
    check("⑫ 越权读 B 的消息 → NotSpaceMember",
          lambda: list_messages_page(s, user_id=ming.id, conversation_id=c_b.id, limit=2, offset=0),
          "NotSpaceMember")

db_module.reset_engine()

print(f"\n{passed} passed, {failed} failed")
