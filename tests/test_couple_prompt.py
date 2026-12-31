"""双方资料进提示词、历史标说话人、倒计时、记忆主体、先提议再确认。

不看模型答得漂不漂亮。看的是我们递进去的文本，以及确认之前 memories 表是不是空的。
"""

import json
import sqlite3

import pytest
from datetime import date, datetime
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect
from sqlmodel import select

from app.ai.chat import system_prompt
from app.ai.couple_prompt import PROFILE_SECTION_TITLE
from app.ai.stub_model import reply_to
from app.ai.tools import local_today, next_annual
from app.models import Conversation, CoupleSpace, Memory, MemoryProposal, Message, SpaceLifecycle, User
from app.services.chat_service import (
    MEMORY_SECTION_TITLE,
    build_history,
    build_system_prompt,
    send_message,
    stream_reply,
)
from app.services.errors import ProposalNotFound
from app.services.memory_service import (
    accept_proposal,
    add_memory,
    dismiss_proposal,
    find_memory_match,
    list_open_proposals,
    submit_proposal,
)
from app.services.space_service import create_conversation, leave_space, list_my_spaces
from scripts.migrate_conversation_owner import migrate as migrate_owner
from scripts.migrate_gender import migrate as migrate_gender
from scripts.migrate_memory_subject import migrate
from tests.helpers import ScriptedChat, make_stream, text, tool_round

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage


NOW = datetime(2026, 12, 10, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
TODAY = date(2026, 12, 10)


def _prompt(session, demo, *, who="ming", query="纪念日还有多久"):
    return build_system_prompt(
        session,
        space_id=demo["space_a"],
        query=query,
        user_id=demo[who],
        now=NOW,
    )


def test_next_annual_crosses_year_and_skips_non_leap_feb_29():
    assert next_annual(1, 5, TODAY) == date(2027, 1, 5)
    assert (date(2027, 1, 5) - TODAY).days == 26
    assert next_annual(2, 29, TODAY) == date(2028, 2, 29)
    assert (date(2028, 2, 29) - TODAY).days == 446
    assert next_annual(2, 29, date(2028, 2, 29)) == date(2028, 2, 29)
    assert next_annual(2, 29, date(2028, 3, 1)) == date(2032, 2, 29)


def test_profiles_countdown_and_no_phone(session, demo):
    ming = session.get(User, demo["ming"])
    hong = session.get(User, demo["hong"])
    session.add(SpaceLifecycle(space_id=demo["space_a"]))
    space = session.get(CoupleSpace, demo["space_a"])
    ming.birthday = "1998-05-20"
    ming.hobbies = "摄影"
    ming.phone = "13900001111"
    ming.area = "独有城市西湖秘境"
    ming.avatar = "data:image/png;base64,SECRETAVATAR"
    hong.birthday = "2000-02-29"
    hong.hobbies = "画画"
    hong.phone = "13800138000"
    space.anniversary = "2024-02-14"
    session.add(ming)
    session.add(hong)
    session.add(space)
    session.commit()

    text_out = _prompt(session, demo)
    assert text_out.startswith(system_prompt)
    assert "默认不记录" in text_out
    assert PROFILE_SECTION_TITLE in text_out
    assert "你正在和「小明」单独说话" in text_out
    assert "另一半看不到这个对话" in text_out
    assert "小红（另一半，" in text_out
    assert "用名字「小红」" in text_out
    assert "不要猜她或他" in text_out
    assert "当前说话人" not in text_out
    assert "摄影" in text_out
    assert "画画" in text_out
    assert "1998-05-20" in text_out
    assert "2000-02-29" in text_out
    assert "2028-02-29" in text_out
    assert f"还有 {(date(2027, 5, 20) - TODAY).days} 天" in text_out
    assert f"还有 {(date(2028, 2, 29) - TODAY).days} 天" in text_out
    assert f"到今天相差 {(TODAY - date(2024, 2, 14)).days} 天" in text_out
    assert "13900001111" not in text_out
    assert "13800138000" not in text_out
    assert "西湖秘境" not in text_out
    assert "SECRETAVATAR" not in text_out


def test_known_gender_is_a_pronoun_unknown_gender_is_the_name(session, demo):
    hong = session.get(User, demo["hong"])
    hong.gender = "female"
    session.add(hong)
    session.commit()
    text_out = _prompt(session, demo)
    assert "用「她」称呼" in text_out
    assert "用名字「小红」" not in text_out


def test_empty_profile_fields_are_omitted(session, demo):
    """演示数据的生日、爱好、纪念日都是空的。不能写成空行，也不能编一个。"""
    text_out = _prompt(session, demo)
    facts = text_out.split(PROFILE_SECTION_TITLE, 1)[1].split("内部规则", 1)[0]
    assert "小明" in facts
    assert "小红" in facts
    assert "生日" not in facts
    assert "爱好" not in facts
    assert "空间纪念日" not in facts
    assert "：" not in facts.split("对方是", 1)[-1].split("\n", 1)[0]


def test_beijing_midnight_is_not_yesterday(session, demo):
    session.add(SpaceLifecycle(space_id=demo["space_a"]))
    space = session.get(CoupleSpace, demo["space_a"])
    space.anniversary = "2026-11-22"
    session.add(space)
    session.commit()
    now = datetime(2026, 11, 22, 0, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert local_today(now).isoformat() == "2026-11-22"
    assert now.astimezone(ZoneInfo("UTC")).date().isoformat() == "2026-11-21"

    text_out = build_system_prompt(
        session,
        space_id=demo["space_a"],
        query="今天是纪念日吗",
        user_id=demo["ming"],
        now=now,
    )
    assert "今天就是纪念日" in text_out
    assert "2026-11-21" not in text_out


def test_future_anniversary_is_not_a_negative_span(session, demo):
    session.add(SpaceLifecycle(space_id=demo["space_a"]))
    space = session.get(CoupleSpace, demo["space_a"])
    space.anniversary = "2027-06-01"
    session.add(space)
    session.commit()
    text_out = _prompt(session, demo)
    assert "这一天还没到" in text_out
    assert "相差 -" not in text_out


def test_invalid_anniversary_is_not_invented(session, demo):
    session.add(SpaceLifecycle(space_id=demo["space_a"]))
    space = session.get(CoupleSpace, demo["space_a"])
    space.anniversary = "明年春天"
    session.add(space)
    session.commit()
    text_out = _prompt(session, demo)
    assert "不要据此推算" in text_out
    assert "2027-" not in text_out


def test_history_is_not_labeled_with_speaker_names(session, demo):
    """对话是私聊，历史里不再标【名字】。助手的话也不标。"""
    conversation = create_conversation(session, user_id=demo["ming"], space_id=demo["space_a"])
    session.add(Message(conversation_id=conversation.id, role="user", content="今晚吃什么", user_id=demo["ming"]))
    session.add(Message(conversation_id=conversation.id, role="assistant", content="火锅可以吗"))
    session.commit()

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )
    body = [(type(message).__name__, message.content) for message in history[1:]]
    assert body == [
        ("HumanMessage", "今晚吃什么"),
        ("AIMessage", "火锅可以吗"),
    ]
    assert "【" not in history[0].content


def test_current_turn_is_not_labeled(session, demo):
    factory = make_stream(["好。"])
    send_message(
        session,
        user_id=demo["hong"],
        space_id=demo["space_a"],
        content="换我来说",
        model=factory,
        now=NOW,
    )
    assert factory.calls[0][-1].content == "换我来说"


def test_memory_subject_flips_with_the_speaker(session, demo):
    add_memory(
        session, visibility="shared",
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="不吃香菜",
        category="饮食",
        subject="self",
    )
    add_memory(
        session, visibility="shared",
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="喜欢画画",
        category="喜好",
        subject="partner",
    )
    add_memory(
        session, visibility="shared",
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="周末想一起散步",
        category="习惯",
        subject="both",
    )
    session.add(
        Memory(visibility="shared",
            space_id=demo["space_a"],
            content="旧记录没有主体",
            category="其他",
            created_by=demo["ming"],
        )
    )
    session.commit()

    as_ming = _prompt(session, demo, who="ming", query="今晚吃什么")
    as_hong = _prompt(session, demo, who="hong", query="今晚吃什么")

    assert "关于你（小明）" in as_ming
    assert "不吃香菜" in as_ming
    assert "关于对方（小红）" in as_ming
    assert "喜欢画画" in as_ming
    assert "关于你们俩" in as_ming
    assert "未指定是关于谁" in as_ming
    assert "旧记录没有主体" in as_ming

    assert "关于对方（小明）" in as_hong
    assert "关于你（小红）" in as_hong
    assert "不吃香菜" in as_hong.split("关于对方（小明）", 1)[1].split("\n", 1)[0]
    assert MEMORY_SECTION_TITLE in as_ming


def test_propose_does_not_write_until_accept(session, demo):
    model = ScriptedChat(
        tool_round(
            "propose_memory",
            json.dumps(
                {"content": "不吃香菜", "subject": "self", "category": "饮食", "supersedes_id": 0},
                ensure_ascii=False,
            ),
        ),
        text("要不要记下？我还没写进去。"),
    )
    box: list = []
    answer = send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="记住：我不吃香菜",
        model=model,
        proposals_out=box,
        now=NOW,
    )
    assert session.exec(select(Memory)).all() == []
    assert len(box) == 1
    assert box[0]["content"] == "不吃香菜"
    assert box[0]["about"].startswith("关于你（小明）")
    assert "已经记下" not in answer
    assert session.exec(select(MemoryProposal)).one().status == "pending"

    memory, action = accept_proposal(session, user_id=demo["ming"], proposal_id=box[0]["id"])
    assert action == "created"
    assert memory.content == "不吃香菜"
    assert memory.subject == "self"
    again, again_action = accept_proposal(session, user_id=demo["ming"], proposal_id=box[0]["id"])
    assert again_action == "duplicate"
    assert again.id == memory.id
    assert len(session.exec(select(Memory)).all()) == 1


def test_stream_also_proposes_without_writing(session, demo):
    conversation = create_conversation(session, user_id=demo["ming"], space_id=demo["space_a"])
    history = build_history(session, conversation.id, demo["space_a"], "记住", user_id=demo["ming"], now=NOW)
    model = ScriptedChat(
        tool_round(
            "propose_memory",
            json.dumps(
                {"content": "喜欢猫", "subject": "partner", "category": "喜好", "supersedes_id": 0},
                ensure_ascii=False,
            ),
        ),
        text("等你确认。"),
    )
    events = list(
        stream_reply(
            conversation=conversation,
            content="记住：她喜欢猫",
            history=history,
            user_id=demo["ming"],
            model=model,
        )
    )
    proposals = [payload for kind, payload in events if kind == "proposal"]
    assert len(proposals) == 1
    assert proposals[0]["subject"] == "partner"
    assert session.exec(select(Memory)).all() == []


def test_conflict_updates_the_old_memory_instead_of_inserting(session, demo):
    old = add_memory(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我不吃香菜",
        category="饮食",
        subject="self",
    )
    box: list = []
    note = submit_proposal(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        conversation_id=None,
        args={"content": "我现在吃香菜了", "subject": "self", "category": "饮食", "supersedes_id": old.id},
        sink=box,
    )
    assert "改成这条" in note
    assert "还没写入" not in note
    assert box[0]["supersedes_id"] == old.id
    memory, action = accept_proposal(session, user_id=demo["ming"], proposal_id=box[0]["id"])
    assert action == "updated"
    assert memory.id == old.id
    assert memory.content == "我现在吃香菜了"
    assert len(session.exec(select(Memory)).all()) == 1


def test_exact_duplicate_is_not_proposed_again(session, demo):
    add_memory(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="我不吃香菜",
        category="饮食",
        subject="self",
    )
    box: list = []
    note = submit_proposal(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        conversation_id=None,
        args={"content": "我不吃香菜", "subject": "self", "category": "饮食"},
        sink=box,
    )
    assert box == []
    assert "已经记下了" in note
    assert len(session.exec(select(MemoryProposal)).all()) == 0


def test_partner_cannot_see_a_pending_proposal(session, demo):
    box: list = []
    submit_proposal(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        conversation_id=None,
        args={"content": "不吃香菜", "subject": "self", "category": "饮食"},
        sink=box,
    )
    assert list_open_proposals(session, user_id=demo["hong"], space_id=demo["space_a"]) == []
    assert len(list_open_proposals(session, user_id=demo["ming"], space_id=demo["space_a"])) == 1
    with pytest.raises(ProposalNotFound):
        accept_proposal(session, user_id=demo["hong"], proposal_id=box[0]["id"])


def test_dismiss_does_not_create_a_memory(session, demo):
    box: list = []
    submit_proposal(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        conversation_id=None,
        args={"content": "喜欢雨天散步", "subject": "both", "category": "喜好"},
        sink=box,
    )
    dismiss_proposal(session, user_id=demo["ming"], proposal_id=box[0]["id"])
    assert session.exec(select(Memory)).all() == []
    assert session.get(MemoryProposal, box[0]["id"]).status == "dismissed"


def test_unrelated_tastes_do_not_collapse(session, demo):
    add_memory(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="喜欢猫",
        category="喜好",
        subject="self",
    )
    kind, _ = find_memory_match(session, space_id=demo["space_a"], content="喜欢狗",
                                user_id=demo["ming"], subject="self", category="喜好")
    assert kind == "new"


def test_stub_asks_before_claiming_it_saved():
    first = reply_to([HumanMessage(content="【小明】记住：我不吃香菜")])
    assert first.tool_calls[0]["name"] == "propose_memory"
    assert first.tool_calls[0]["args"]["subject"] == "self"
    second = reply_to([
        SystemMessage(content="人设"),
        HumanMessage(content="【小明】记住：我不吃香菜"),
        first,
        ToolMessage(content="已生成待确认的记忆", tool_call_id="stub-propose"),
    ])
    assert "记下" in second.content
    assert "不再重复" not in second.content
    assert "还没写入" not in second.content
    assert "没有重算" not in second.content

    caution = reply_to([
        HumanMessage(content="【小明】记住：我不吃香菜"),
        first,
        ToolMessage(content="内部：待确认 #1。不要说已经记下了。", tool_call_id="stub-propose"),
    ])
    assert "不再重复" not in caution.content
    assert "记下" in caution.content

    system = (
        "今天是 2026-12-10（星期四），按北京时间。\n"
        "- 小红（你）：生日 2000-02-29，下一次是 2028-02-29（星期二），还有 446 天；爱好：画画\n"
        "- 小明（另一半，用「他」称呼，不要叫「小明」）：生日 1998-05-20，下一次是 2027-05-20（星期四），还有 161 天；爱好：摄影\n"
        "- 空间纪念日：2024-02-14。到今天相差 1030 天（同一天为 0）。下一次是 2027-02-14（星期日），还有 66 天。\n"
        "内部规则：不要把这些念出来。"
    )
    countdown = reply_to([
        SystemMessage(content=system),
        HumanMessage(content="【小红】他生日还有多久"),
    ])
    assert "161" in countdown.content
    assert "他的生日" in countdown.content
    assert "小明的生日" not in countdown.content
    assert "446" not in countdown.content
    assert "66" not in countdown.content
    assert "没有重算" not in countdown.content
    assert "内部规则" not in countdown.content
    assert "\n- " not in countdown.content

    anniversary = reply_to([
        SystemMessage(content=system),
        HumanMessage(content="【小明】纪念日还有多久"),
    ])
    assert "66" in anniversary.content
    assert "161" not in anniversary.content
    assert "没有重算" not in anniversary.content

    outing = reply_to([
        SystemMessage(content=system),
        HumanMessage(content="【小明】周末想约会去哪"),
    ])
    assert "你喜欢画画" in outing.content
    assert "他喜欢摄影" in outing.content
    assert "小红喜欢" not in outing.content
    assert "小明喜欢" not in outing.content
    assert "不编造" not in outing.content
    assert "没有重算" not in outing.content

    spicy = reply_to([HumanMessage(content="我不太能吃辣")])
    assert spicy.tool_calls[0]["name"] == "propose_memory"
    assert spicy.tool_calls[0]["args"]["subject"] == "self"
    assert spicy.tool_calls[0]["args"]["category"] == "饮食"
    assert "记住" not in "我不太能吃辣"

    clay = reply_to([HumanMessage(content="她最近迷上了陶艺")])
    assert clay.tool_calls[0]["args"]["subject"] == "partner"
    assert clay.tool_calls[0]["args"]["category"] == "喜好"

    tired = reply_to([HumanMessage(content="今晚有点累，不想出门")])
    assert not tired.tool_calls


def test_migrate_keeps_old_rows_and_is_repeatable(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY,
            space_id INTEGER,
            content TEXT,
            category TEXT,
            created_by INTEGER,
            created_at TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO memories (space_id, content, category) VALUES (1, '我不吃香菜', '饮食')"
    )
    conn.commit()
    conn.close()

    engine = create_engine(f"sqlite:///{path}")
    first = migrate(engine)
    assert any("subject 已加" in note for note in first)
    second = migrate(engine)
    assert any("subject 已在" in note for note in second)

    conn = sqlite3.connect(path)
    row = conn.execute("SELECT content, subject, subject_user_id FROM memories").fetchone()
    tables = {item[0] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert row == ("我不吃香菜", "unspecified", None)
    assert "memory_proposals" in tables


def test_migrate_conversation_owner_requires_one_unambiguous_author(tmp_path):
    path = tmp_path / "old-chats.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE conversations (
            id INTEGER PRIMARY KEY,
            space_id INTEGER,
            title TEXT,
            created_by INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY,
            conversation_id INTEGER,
            role TEXT,
            content TEXT,
            user_id INTEGER
        )
        """
    )
    conn.execute("INSERT INTO conversations (id, title, created_by) VALUES (1, '多人', NULL)")
    conn.execute("INSERT INTO conversations (id, title, created_by) VALUES (2, '判断不了', NULL)")
    conn.execute("INSERT INTO conversations (id, title, created_by) VALUES (3, '单人', NULL)")
    conn.execute(
        "INSERT INTO messages (conversation_id, role, content, user_id) VALUES (1, 'user', '第一句', 7)"
    )
    conn.execute(
        "INSERT INTO messages (conversation_id, role, content, user_id) VALUES (1, 'user', '后来的', 8)"
    )
    conn.execute(
        "INSERT INTO messages (conversation_id, role, content, user_id) VALUES (2, 'assistant', '没人', NULL)"
    )
    conn.execute(
        "INSERT INTO messages (conversation_id, role, content, user_id) VALUES (3, 'user', '单人发言', 8)"
    )
    conn.commit()
    conn.close()

    engine = create_engine(f"sqlite:///{path}")
    preview = migrate_owner(engine)
    assert not inspect(engine).has_table("conversation_quarantine")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM conversations WHERE created_by IS NOT NULL").fetchone() == (0,)
    assert any("冲突 1" in note and "未知 1" in note for note in preview)

    key = Fernet.generate_key()
    notes = migrate_owner(engine, apply=True, key=key)
    assert any("已补归属 1" in note for note in notes)
    again = migrate_owner(engine, apply=True, key=key)
    assert any("已补归属 0" in note and "已隔离 2" in note for note in again)

    conn = sqlite3.connect(path)
    rows = dict(conn.execute("SELECT id, created_by FROM conversations"))
    conn.close()
    assert rows == {1: None, 2: None, 3: 8}


def test_migrate_gender_adds_an_empty_column_and_is_repeatable(tmp_path):
    path = tmp_path / "old-users.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    conn.execute("INSERT INTO users (username) VALUES ('小红')")
    conn.commit()
    conn.close()

    engine = create_engine(f"sqlite:///{path}")
    first = migrate_gender(engine)
    assert any("gender 已加" in note for note in first)
    second = migrate_gender(engine)
    assert any("gender 已在" in note for note in second)

    conn = sqlite3.connect(path)
    row = conn.execute("SELECT username, gender FROM users").fetchone()
    conn.close()
    assert row == ("小红", "")


def test_last_member_can_leave_when_a_proposal_exists(session, demo):
    box: list = []
    submit_proposal(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        conversation_id=None,
        args={"content": "一起去海边", "subject": "both", "category": "其他"},
        sink=box,
    )
    assert leave_space(session, user_id=demo["hong"], space_id=demo["space_a"]) is False
    fresh, = list_my_spaces(session, user_id=demo["ming"])
    assert list_open_proposals(session, user_id=demo["ming"], space_id=fresh.id) == []
    assert leave_space(session, user_id=demo["ming"], space_id=fresh.id) is True
    assert session.get(CoupleSpace, demo["space_a"]) is not None
    assert session.exec(select(MemoryProposal)).one().space_id == demo["space_a"]


def test_solo_space_does_not_invent_a_partner(session):
    solo = User(username="solo", display_name="独行")
    session.add(solo)
    session.commit()
    space = CoupleSpace(spacename="一个人", invite_code="SOLO1111", created_by=solo.id)
    session.add(space)
    session.commit()
    from app.models import SpaceMember

    session.add(SpaceMember(space_id=space.id, user_id=solo.id))
    session.commit()
    text_out = build_system_prompt(
        session, space_id=space.id, query="在吗", user_id=solo.id, now=NOW
    )
    assert "另一半还没有加入这个空间" in text_out
    assert "当前说话人" not in text_out
