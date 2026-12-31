"""虚构账号的日程、约饭检查、确认凭据和复制。"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models import PersonalSchedule, ScheduleDraft, ScheduleException
from app.services import schedule_service as calendar, space_service
from scripts.sqlite_to_mysql import copy_database
from tests.helpers import FakeModel, describe
from tests.test_space_membership import token_of

ZONE = "Asia/Shanghai"
EVENT = dict(title="私人标记", zone=ZONE, start="2027-01-04T23:30", end="2027-01-05T01:00",
             frequency="weekly", until="2027-01-25")
QUERY = dict(zone=ZONE, day="2027-01-01", days=31)
MEAL = dict(zone=ZONE, start="2027-01-05T00:30", end="2027-01-05T01:30")


@pytest.fixture
def post(client, demo):
    def call(path, data, who="ming", status=200):
        response = client.post("/api/schedules/" + path, headers=token_of(demo, who), json=data)
        assert response.status_code == status, response.text
        if status == 200:
            assert "no-store" in response.headers["Cache-Control"]
        return response.json()
    return call


def save(post, change, who="ming"):
    draft = post("drafts", change, who)
    return post("confirm", dict(draft, confirmed=True), who)["id"]


def target(row, single=True):
    result = {"id": row["id"], "revision": row["revision"]}
    if single:
        result["original"] = row["original"]
    return result


def test_draft_never_becomes_an_event_without_owner_confirmation(post, session, demo, client):
    payload = {"text": "帮我添加日程 每周一 23:30 到次日 01:00 私人标记", "zone": ZONE}
    draft = post("assistant", payload)
    assert draft["change"]["event"]["frequency"] == "weekly"
    assert draft["change"]["event"]["title"] == EVENT["title"]
    assert not session.exec(select(PersonalSchedule)).all()
    assert EVENT["title"] not in str(session.exec(select(ScheduleDraft)).all())
    assert not post("occurrences", QUERY)
    assert not post("dining-check", MEAL)["conflicts"]
    data = dict(draft, confirmed=True)
    for who in ("gang", "hong"):
        post("confirm", data, who, 409)
    post("confirm", dict(draft, confirmed=False), status=400)
    post("confirm", dict(draft, confirmed=1), status=422)
    post("confirm", dict(data, change={"event": EVENT}), status=409)
    post("drafts", dict(event=EVENT, owner_id=demo["hong"]), status=422)
    assert client.post("/api/schedules/confirm", json=data).status_code == 401
    post("confirm", data)
    post("confirm", data, status=409)
    assert session.exec(select(PersonalSchedule)).one().owner_id == demo["ming"]


def test_expired_draft(post, monkeypatch):
    draft = post("drafts", {"event": EVENT})
    now = calendar.utcnow()
    monkeypatch.setattr(calendar, "utcnow", lambda: now + timedelta(minutes=31))
    post("confirm", dict(draft, confirmed=True), status=409)
    assert not post("occurrences", QUERY)


@pytest.mark.parametrize("instruction", [
    "明天开会", "每周三 23:00 到 01:00 夜读", "2027-02-29 09:00-10:00 开会",
    "明天上午9点到10点", "明天早上9点到10点和后天10:00到12:00开会", "每周三和周五 10:00-12:00 上课",
])
def test_uncertain_request_asks_first(post, session, instruction):
    assert post("assistant", {"text": instruction, "zone": ZONE})["question"]
    assert not session.exec(select(ScheduleDraft)).all()


def test_cross_day_private_conflicts_and_account_ownership(post, session, demo, caplog):
    sid = save(post, {"event": EVENT})
    rows = post("occurrences", QUERY)
    assert [r["original"] for r in rows] == ["2027-01-04", "2027-01-11", "2027-01-18", "2027-01-25"]
    assert post("occurrences", dict(QUERY, day="2027-01-05", days=1)) == rows[:1]
    assert post("occurrences", dict(QUERY, day="2027-01-04", days=1, zone="UTC")) == rows[:1]
    assert post("dining-check", MEAL)["conflicts"][0]["title"] == EVENT["title"]
    assert post("assistant", dict(text="2027-01-04 16:30-17:30 约饭", zone="UTC", dining=True))["conflicts"]
    assert not post("dining-check", dict(MEAL, start="2027-01-05T01:00"))["conflicts"]
    assert not post("dining-check", dict(MEAL, start="2027-01-04T22:00", end=EVENT["start"]))["conflicts"]
    for who in ("hong", "gang"):
        assert post("occurrences", QUERY, who) == []
        assert post("dining-check", MEAL, who) == {"conflicts": []}
        post("dining-check", dict(MEAL, owner_id=demo["ming"]), who, 422)
        for single in (True, False):
            post("drafts", {"target": target(rows[0], single)}, who, 404)
            post("drafts", {"target": target(rows[0], single), "event": dict(MEAL, title="修改")}, who, 404)
    space_service.leave_space(session, user_id=demo["ming"], space_id=demo["space_a"])
    assert post("occurrences", QUERY)[0]["id"] == sid
    assert not post("occurrences", QUERY, "hong")
    assert EVENT["title"] not in caplog.text


def test_moved_occurrence_keeps_original_key_and_stale_versions_fail(post, session):
    save(post, {"event": EVENT})
    row = post("occurrences", QUERY)[1]
    change = {"target": target(row), "event": dict(MEAL, title="改期", start="2027-02-02T18:00", end="2027-02-02T19:00")}
    stale = post("drafts", {"target": target(row)})
    post("drafts", dict(change, target=dict(target(row), original="2027-01-12")), status=422)
    post("drafts", dict(change, event=EVENT), status=422)
    save(post, change)
    post("confirm", dict(stale, confirmed=True), status=409)
    assert len(post("occurrences", QUERY)) == 3
    assert not post("dining-check", dict(MEAL, start="2027-01-12T00:15", end="2027-01-12T00:30"))["conflicts"]
    feb = dict(QUERY, day="2027-02-01", days=7)
    moved, = post("occurrences", feb)
    assert moved["original"] == row["original"] and moved["modified"]
    assert post("dining-check", {k: change["event"][k] for k in MEAL})["conflicts"]
    save(post, dict(change, target=target(moved), event=dict(change["event"], title="再改")))
    moved, = post("occurrences", feb)
    assert moved["title"] == "再改"
    save(post, {"target": target(moved)})
    assert not post("occurrences", feb)
    remaining = post("occurrences", QUERY)
    assert len(remaining) == 3 and all(r["title"] == EVENT["title"] for r in remaining)
    save(post, {"target": target(remaining[0], False)})
    assert not session.exec(select(ScheduleException)).all()
    assert not post("occurrences", QUERY)


def test_one_off_and_interval(post):
    save(post, {"event": dict(MEAL, title="单次")})
    row, = post("occurrences", QUERY)
    save(post, {"target": target(row, False), "event": dict(EVENT, frequency="daily", interval=3, until="2027-01-10")})
    assert [r["original"] for r in post("occurrences", QUERY)] == ["2027-01-04", "2027-01-07", "2027-01-10"]


def test_dst_keeps_local_hour_and_changes_utc(post):
    zone = "America/New_York"
    event = dict(EVENT, zone=zone, start="2027-03-07T09:00", end="2027-03-07T10:00", until=None)
    save(post, {"event": event})
    rows = post("occurrences", dict(zone=zone, day="2027-03-07", days=8))
    assert [r["start"] for r in rows] == ["2027-03-07T09:00:00-05:00", "2027-03-14T09:00:00-04:00"]
    for day, h in [("2027-03-14", "02"), ("2027-11-07", "01")]:
        post("drafts", {"event": dict(event, start=day+"T"+h+":30", end=day+"T04:00")}, status=422)
    post("drafts", {"event": dict(event, zone="Mars/Test")}, status=422)
    post("drafts", {"event": dict(event, start="2027-03-07T09:00Z")}, status=422)
    post("occurrences", dict(QUERY, days=1000000), status=422)


@pytest.mark.parametrize("endpoint", ["chat", "chat/stream"])
def test_dinner_check_not_recalled_or_sent_to_model(post, client, demo, monkeypatch, session, endpoint):
    from scripts.reindex_memories import reindex
    save(post, {"event": EVENT})
    assert post("dining-check", MEAL)["conflicts"]
    assert reindex(session) == 0
    model = FakeModel(["收到"])
    monkeypatch.setattr("app.ai.agent.get_model", lambda: model)
    monkeypatch.setattr("app.ai.places.map_ak", lambda: "")
    for actor in ("hong", "ming"):
        result = client.post(f"/api/spaces/{demo['space_a']}/{endpoint}", headers=token_of(demo, actor),
                             json={"content": "我们今晚吃什么"})
        assert result.status_code == 200 and model.calls
        assert EVENT["title"] not in describe(model.calls[-1]) + result.text


def check_copy(post, session, demo, target_engine):
    save(post, {"event": EVENT})
    save(post, {"target": target(post("occurrences", QUERY)[0]), "event": dict(MEAL, title="本次")})
    ticket = post("drafts", {"event": EVENT})
    copy_database(session.get_bind(), target_engine)
    with Session(target_engine) as db:
        assert db.get(ScheduleDraft, ticket["draft_id"]).owner_id == demo["ming"]
        start = datetime(2027, 1, 4, 16, 30, tzinfo=UTC)
        rows = calendar.occurrences(db, demo["ming"], start, start + timedelta(hours=1))
        assert len(rows) == 1 and rows[0]["title"] == "本次"
        assert not calendar.occurrences(db, demo["hong"], start, start + timedelta(hours=1))


def test_copy_and_rollback(post, session, demo):
    engine = create_engine("sqlite://")
    check_copy(post, session, demo, engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE personal_schedules SET title='原目标'"))
        conn.execute(text("""CREATE TRIGGER reject BEFORE INSERT ON schedule_exceptions
                            BEGIN SELECT RAISE(ABORT, 'rollback'); END"""))
    with pytest.raises(IntegrityError):
        copy_database(session.get_bind(), engine, truncate=True)
    with Session(engine) as db:
        assert db.exec(select(PersonalSchedule)).one().title == "原目标"
        assert db.exec(select(ScheduleException)).one().title == "本次"


def test_concurrent_double_confirmation_consumes_one_ticket(session, demo):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi import HTTPException

    uid = demo["ming"]
    draft = calendar.preview(session, uid, calendar.Change(event=EVENT))
    engine = session.get_bind()
    start = Barrier(2, timeout=10)

    def accept(_):
        with Session(engine) as db:
            start.wait()
            try:
                calendar.confirm(db, uid, **draft)
                return 200
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(accept, range(2))) == [200, 409]
    assert len(session.exec(select(PersonalSchedule)).all()) == 1


def test_recurrence_dst_gap_does_not_shift_following_week(post):
    zone = "America/New_York"
    event = dict(EVENT, zone=zone, start="2027-03-07T02:15", end="2027-03-07T03:00", until=None)
    save(post, {"event": event})
    rows = post("occurrences", dict(zone=zone, day="2027-03-07", days=15))
    assert [r["start"] for r in rows] == ["2027-03-07T02:15:00-05:00", "2027-03-21T02:15:00-04:00"]


def test_assistant_relative_time_uses_specified_zone(post, monkeypatch):
    monkeypatch.setattr("app.services.schedule_assistant.utcnow",
                        lambda: datetime(2027, 1, 1, 19, tzinfo=UTC))
    text = "帮我安排明天下午3点到4点开会"
    for zone, day in [(ZONE, "03"), ("UTC", "02")]:
        event = post("assistant", dict(zone=zone, text=text))["change"]["event"]
        assert event["start"] == "2027-01-" + day + "T15:00:00"
        assert event["title"] == "开会"
    for text in ["日程 9999-12-31 23:00 到次日 01:00 模拟", "日程 1899-01-01 14:00-15:00 模拟"]:
        assert post("assistant", dict(zone="UTC", text=text))["question"]
