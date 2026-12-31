"""历史窗口：一次只带最近一段对话，而且被截过时模型得知道。

守的是三件事：
  ① 短会话不动 —— 别为了「以后会很长」把现在的对话也截了；
  ② 长了只留尾巴 —— 条数闸门和字数闸门都会真的生效；
  ③ 截断要留痕 —— system prompt 里多一节「更早的对话」，模型不能假装记得。
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage

from app.models import Message
from app.services.chat_service import (
    HISTORY_TRUNCATION_NOTE,
    MAX_HISTORY_CHARS,
    MAX_HISTORY_MESSAGES,
    build_history,
    send_message,
)
from app.services.space_service import create_conversation, list_messages
from tests.helpers import FakeModel

NOW = datetime(2026, 12, 12, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


def _conversation(session, demo):
    return create_conversation(session, user_id=demo["ming"], space_id=demo["space_a"])


def _add_rounds(session, conversation, rounds, *, chars=2):
    """加 rounds 轮「问 + 答」，每条正文约 chars 个字。"""
    for index in range(rounds):
        session.add(
            Message(
                conversation_id=conversation.id,
                user_id=conversation.created_by,
                role="user",
                content=f"问{index}：" + "啊" * chars,
            )
        )
        session.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=f"答{index}：" + "哦" * chars,
            )
        )
    session.commit()


def _body(history):
    return [(type(message).__name__, message.content) for message in history[1:]]


def test_short_conversation_is_left_alone(session, demo):
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 3)

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )

    assert len(_body(history)) == 6
    assert HISTORY_TRUNCATION_NOTE not in history[0].content


def test_exactly_the_limit_is_not_truncated(session, demo):
    """40 条整不该被当成「超了」——边界写成 > 而不是 >=。"""
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, MAX_HISTORY_MESSAGES // 2)

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )

    assert len(_body(history)) == MAX_HISTORY_MESSAGES
    assert HISTORY_TRUNCATION_NOTE not in history[0].content


def test_long_conversation_keeps_only_the_tail(session, demo):
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 30)  # 60 条

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )
    body = _body(history)

    assert len(body) == MAX_HISTORY_MESSAGES
    # 留下的是第 10 轮到第 29 轮，最早那几轮不该还在
    assert body[0][1].startswith("问10：")
    assert all("问0：" not in content for _, content in body)
    assert HISTORY_TRUNCATION_NOTE in history[0].content


def test_character_budget_wins_over_message_count(session, demo):
    """4 条 × 6666 字：条数没超，字数超了，照样要截。"""
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 2, chars=MAX_HISTORY_CHARS // 3)

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )
    body = _body(history)

    assert len(body) == 2
    assert body[0][1].startswith("问1：")
    assert body[1][1].startswith("答1：")
    assert HISTORY_TRUNCATION_NOTE in history[0].content


def test_history_never_starts_with_the_assistant(session, demo):
    """41 条 = 奇数量；截完会以助手的话开头，必须再去掉一条。"""
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 20)
    session.add(Message(
        conversation_id=conversation.id, user_id=demo["ming"], role="user", content="再问一句"
    ))
    session.commit()

    history = build_history(
        session, conversation.id, demo["space_a"], "然后呢", user_id=demo["ming"], now=NOW
    )
    body = _body(history)

    assert body[0][0] == "HumanMessage"
    assert body[0][1].startswith("问1：")
    assert HISTORY_TRUNCATION_NOTE in history[0].content


def test_send_message_gets_the_window_not_the_whole_chat(session, demo):
    """走真入口：模型收到的 = system + 窗口内的历史 + 这一句，不是 60 条全量。"""
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 30)

    model = FakeModel(["好。"])

    send_message(
        session,
        user_id=demo["ming"],
        space_id=demo["space_a"],
        content="现在呢",
        conversation_id=conversation.id,
        model=model,
        now=NOW,
    )

    sent = model.calls[0]
    assert HISTORY_TRUNCATION_NOTE in sent[0].content
    assert len(sent) == 1 + MAX_HISTORY_MESSAGES + 1
    assert isinstance(sent[-1], HumanMessage)
    assert sent[-1].content == "现在呢"


def test_list_messages_limit_returns_the_latest_in_order(session, demo):
    """SQL 那边是倒序取、再翻回来：limit 必须拿「最近」的，顺序仍是升序。"""
    conversation = _conversation(session, demo)
    _add_rounds(session, conversation, 5)  # 10 条

    rows = list_messages(session, conversation.id, limit=3, user_id=demo["ming"])

    assert [row.content.split("：")[0] for row in rows] == ["答3", "问4", "答4"]
    # 取全量仍是老行为：升序、一条不少
    assert len(list_messages(session, conversation.id, user_id=demo["ming"])) == 10
