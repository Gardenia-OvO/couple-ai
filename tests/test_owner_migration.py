"""会话归属迁移只在临时库演练，测试密钥在内存生成。"""

import json

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.models import (
    Conversation, ConversationQuarantine, CoupleSpace, Memory, MemoryProposal, Message,
    MessagePlaces, User,
)
from app.services.memory_access import visible_memories
from scripts.migrate_conversation_owner import main, migrate


def _chat(session, demo, owner, authors, *, title="测试标题"):
    chat = Conversation(space_id=demo["space_a"], created_by=owner, title=title)
    session.add(chat)
    session.flush()
    for author in authors:
        session.add(Message(conversation_id=chat.id, role="user", content="测试发言", user_id=author))
    return chat.id


def test_resolve_all_authors_and_verify_per_account(session, demo):
    a, b = demo["ming"], demo["hong"]
    first = _chat(session, demo, None, [a, a])
    second = _chat(session, demo, b, [b])
    empty = _chat(session, demo, a, [])
    wrong = _chat(session, demo, a, [b])
    mixed = _chat(session, demo, a, [a, b])
    missing = _chat(session, demo, None, [a, None])
    missing_owner = _chat(session, demo, a, [None])
    empty_unknown = _chat(session, demo, None, [])
    assistant = _chat(session, demo, a, [])
    session.add(Message(conversation_id=assistant, role="assistant", content="无用户发言"))
    session.commit()

    notes = migrate(session.get_bind(), apply=True, key=Fernet.generate_key())
    assert "已补归属 1 个，冲突 2 个，未知 4 个" in notes[0]
    assert "2 个账号" in notes[1]
    assert dict(session.exec(select(Conversation.id, Conversation.created_by)).all()) == {
        first: a, second: b, empty: a, wrong: None, mixed: None,
        missing: None, missing_owner: None, empty_unknown: None, assistant: None,
    }
    assert dict(session.exec(select(
        ConversationQuarantine.conversation_id, ConversationQuarantine.reason
    )).all()) == {
        wrong: "conflict", mixed: "conflict", missing: "unknown", missing_owner: "unknown",
        empty_unknown: "unknown", assistant: "unknown",
    }


def test_anomalous_roles_and_proposals_cannot_authorize_a_conversation(session, demo):
    a, b = demo["ming"], demo["hong"]
    role = _chat(session, demo, a, [a])
    bad_reply = _chat(session, demo, None, [a])
    proposal = _chat(session, demo, None, [a])
    session.add_all([
        Message(conversation_id=role, role="User", content="异常角色", user_id=b),
        Message(conversation_id=bad_reply, role="assistant", content="异常作者", user_id=b),
        MemoryProposal(space_id=demo["space_a"], conversation_id=proposal,
                       proposed_by=b, content="其他账号提议"),
    ])
    session.commit()
    migrate(session.get_bind(), apply=True, key=Fernet.generate_key())
    assert dict(session.exec(select(
        ConversationQuarantine.conversation_id, ConversationQuarantine.reason
    )).all()) == {role: "unknown", bad_reply: "unknown", proposal: "conflict"}
    assert session.exec(select(Conversation.created_by)).all() == [None, None, None]


@pytest.mark.parametrize("column", ["places", "payload"])
def test_quarantine_preserves_and_encrypts_original_links(session, demo, column):
    _verify_archive_round_trip(session, demo, column)
    assert session.exec(visible_memories(demo["space_a"], demo["ming"])).all() == []


def verify_owner_migration_mysql(session):
    """在专用 MySQL 测试库复用隔离、重跑、密文回读和错误密钥回滚检查。"""
    a, b = User(username="audit-a"), User(username="audit-b")
    session.add_all([a, b])
    session.flush()
    space = CoupleSpace(spacename="模拟空间", invite_code="TESTPAIR", created_by=a.id)
    session.add(space)
    session.flush()
    _verify_archive_round_trip(session, {"ming": a.id, "hong": b.id, "space_a": space.id}, "payload")


def _verify_archive_round_trip(session, demo, column):
    a, b = demo["ming"], demo["hong"]
    cid = _chat(session, demo, a, [a, b])
    # 单条正常 TEXT 内的消息，加密后整段会话会超过 64 KB。
    body = "测试回复" * 5000
    reply = Message(conversation_id=cid, role="assistant", content=body)
    memory = Memory(space_id=demo["space_a"], created_by=a, content="已确认的独立记录")
    session.add_all([reply, memory])
    session.flush()
    mid, rid = memory.id, reply.id
    session.add(MessagePlaces(message_id=rid, payload=[{"name": "模拟地点"}]))
    session.add(MemoryProposal(space_id=demo["space_a"], conversation_id=cid, proposed_by=a,
                               memory_id=mid, content="测试提议", status="accepted"))
    session.commit()
    engine = session.get_bind()
    if column == "places":
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE message_places RENAME COLUMN payload TO places"))
    key = Fernet.generate_key()
    report = migrate(engine, apply=True, key=key)
    ciphertext = session.exec(select(ConversationQuarantine.ciphertext)).one()
    record = json.loads(Fernet(key).decrypt(ciphertext))
    assert record["conversation"]["created_by"] == a
    assert record["conversation"]["title"] == "测试标题"
    assert [m["user_id"] for m in record["messages"]] == [a, b, None]
    assert record["messages"][-1]["content"] == body
    assert json.loads(record["message_places"][0][column]) == [{"name": "模拟地点"}]
    assert record["memory_proposals"][0]["content"] == "测试提议"
    assert record["memory_proposals"][0]["memory_id"] == mid
    assert "测试" not in str(report) + ciphertext
    assert session.get(Conversation, cid).title == ""
    assert session.exec(select(Message.content)).all() == ["", "", ""]
    assert session.scalar(text(f"SELECT {column} FROM message_places")) == "[]"
    proposal = session.exec(select(MemoryProposal)).one()
    assert (proposal.content, proposal.status) == ("", "quarantined")
    assert (proposal.conversation_id, proposal.memory_id) == (cid, mid)
    assert session.get(Memory, mid).content == "已确认的独立记录"
    session.commit()
    migrate(engine, apply=True, key=key)
    assert session.exec(select(ConversationQuarantine.ciphertext)).one() == ciphertext
    new = _chat(session, demo, None, [a])
    session.commit()
    with pytest.raises(ValueError, match="密钥"):
        migrate(engine, apply=True, key=Fernet.generate_key())
    assert session.get(Conversation, new).created_by is None
    session.commit()
    migrate(engine, apply=True, key=key)
    assert session.get(Conversation, new).created_by == a


def test_missing_or_different_key_never_splits_an_archive(session, demo):
    engine = session.get_bind()
    original = _chat(session, demo, None, [None])
    session.commit()
    with pytest.raises(ValueError, match="INSYNC_QUARANTINE_KEY"):
        migrate(engine, apply=True)
    assert session.get(Conversation, original).title == "测试标题"
    session.commit()
    key = Fernet.generate_key()
    migrate(engine, apply=True, key=key)
    added = _chat(session, demo, demo["ming"], [demo["hong"]])
    session.commit()
    with pytest.raises(ValueError, match="密钥"):
        migrate(engine, apply=True, key=Fernet.generate_key())
    assert session.exec(select(ConversationQuarantine.conversation_id)).all() == [original]
    assert session.get(Conversation, added).created_by == demo["ming"]
    session.commit()
    migrate(engine, apply=True, key=key)
    assert session.get(Conversation, added).created_by is None


@pytest.mark.parametrize("failure", ["abort", "corrupt"])
def test_partial_failure_or_checksum_mismatch_rolls_back_everything(session, demo, failure):
    claimed = _chat(session, demo, None, [demo["ming"]])
    unknown = _chat(session, demo, demo["ming"], [None])
    session.commit()
    engine = session.get_bind()
    with engine.begin() as conn:
        if failure == "abort":
            conn.execute(text("""CREATE TRIGGER fail BEFORE UPDATE ON messages
                                  BEGIN SELECT RAISE(ABORT, 'simulated'); END"""))
        else:
            conn.execute(text(f"""CREATE TRIGGER fail AFTER UPDATE ON messages
                                  WHEN NEW.conversation_id={unknown}
                                  BEGIN UPDATE messages SET content='损坏'
                                  WHERE conversation_id={claimed}; END"""))
    with pytest.raises(IntegrityError if failure == "abort" else ValueError):
        migrate(engine, apply=True, key=Fernet.generate_key())
    assert session.exec(select(ConversationQuarantine)).all() == []
    assert session.exec(select(Message.content)).all() == ["测试发言", "测试发言"]
    assert session.get(Conversation, claimed).created_by is None
    assert session.get(Conversation, unknown).created_by == demo["ming"]


def test_cli_must_select_database_and_opt_in(session, demo, monkeypatch, capsys):
    cid = _chat(session, demo, None, [demo["ming"]])
    session.commit()
    url = str(session.get_bind().url)
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(SystemExit):
        main(["--apply"])
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("INSYNC_QUARANTINE_KEY", raising=False)
    assert main([]) == 0
    assert session.get(Conversation, cid).created_by is None
    session.commit()
    assert main(["--apply"]) == 0
    assert session.get(Conversation, cid).created_by == demo["ming"]
    report = capsys.readouterr()
    assert "测试" not in report.out + report.err
