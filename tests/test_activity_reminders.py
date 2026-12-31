from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlmodel import select

from app.models import Reminder
from app.security import create_token
from app.services.space_service import leave_space
from tests.helpers import TEST_SECRET, auth


@pytest.fixture()
def plan(demo):
    later = datetime.now(timezone(timedelta(hours=8))) + timedelta(days=1)
    return f"/api/spaces/{demo['space_a']}/reminders", {
        "body": "出发去测试餐厅", "confirmed": True,
        "trigger_at": later.isoformat(), "request_id": str(uuid4()),
    }


def headers(demo, who="ming"):
    return auth(create_token(demo[who], TEST_SECRET))


@pytest.mark.parametrize("invalid", [
    {"confirmed": False}, {"confirmed": "yes"}, {"body": "   "}, {"body": "x" * 151},
    {"trigger_at": "2039-01-01T12:00"}, {"trigger_at": "2000-01-01T12:00+08:00"},
    {"user_id": 2},
])
def test_requires_confirmation_future_time_and_zone(client, session, demo, plan, invalid):
    url, draft = plan
    res = client.post(url, json=draft | invalid, headers=headers(demo))
    assert res.status_code in (400, 422)
    assert session.exec(select(Reminder)).all() == []


def test_retry_is_idempotent_and_cancellation_is_terminal(client, session, demo, plan):
    url, draft = plan
    def submit(body):
        return client.post(url, json=body, headers=headers(demo))

    original = submit(draft)
    assert original.status_code == 200
    assert original.json() == submit(draft).json()
    assert submit(draft | {"body": "changed"}).status_code == 409
    assert session.exec(select(Reminder)).one().trigger_at == draft["trigger_at"]
    for status in ["failed", "scheduled", "cancelled", "cancelled", "scheduled", "received"]:
        r = client.patch(f"{url}/{draft['request_id']}", json={"status": status}, headers=headers(demo))
        assert r.status_code == 200
    assert submit(draft).json()["status"] == "cancelled"


def test_member_scope_and_cleanup(client, session, demo, plan):
    url, draft = plan
    assert client.post(url, json=draft, headers=headers(demo, "gang")).status_code == 403
    assert client.post(url, json=draft, headers=headers(demo)).status_code == 200
    target = f"{url}/{draft['request_id']}"
    for who, expected in [("hong", 404), ("gang", 403)]:
        r = client.patch(target, json={"status": "cancelled"}, headers=headers(demo, who))
        assert r.status_code == expected
    for status in ["scheduled", "received"]:
        r = client.patch(target, json={"status": status}, headers=headers(demo))
        assert r.json() == {"status": status}
    leave_space(session, user_id=demo["ming"], space_id=demo["space_a"])
    assert session.exec(select(Reminder)).all() == []


def test_leaving_invalidates_both_reminders_and_late_receipts(client, session, demo, plan):
    url, draft = plan
    for who in ("ming", "hong"):
        assert client.post(url, json=draft, headers=headers(demo, who)).status_code == 200
    assert len(session.exec(select(Reminder)).all()) == 2
    leave_space(session, user_id=demo["hong"], space_id=demo["space_a"])
    assert not session.exec(select(Reminder)).all()
    for who in ("ming", "hong"):
        late = client.patch(f"{url}/{draft['request_id']}", json={"status": "scheduled"},
                            headers=headers(demo, who))
        assert late.status_code == 403
    assert client.post(url, json=draft, headers=headers(demo)).status_code == 403
    assert not session.exec(select(Reminder)).all()
