"""Account-local quick entries use the first committed request, never the page date."""

from datetime import datetime
from uuid import uuid4

import pytest
import test_study as study
from sqlalchemy import text
from test_history_summary import counts, read
from test_s1_activity import ACTIVITIES, INTENT, switch
from test_study import data, error, post

from app import week
from app.http import Problem
from app.writes import Write

monthly = study.monthly


@pytest.fixture
def quick(monthly, admin, temporary_learner, monkeypatch):
    uid = temporary_learner.id
    switch(admin, temporary_learner)
    with admin.begin() as db:
        row = db.execute(
            text("""
            SELECT n.id,g.public_id FROM route_nodes n
            JOIN goals g ON (g.user_id,g.id)=(n.user_id,n.goal_id)
            WHERE n.user_id=:uid AND n.topic_code='py.rename'
        """),
            {"uid": uid},
        ).one()
        db.execute(
            text("UPDATE planning_state SET sample_day=NULL WHERE user_id=:uid"), {"uid": uid}
        )

    class Clock(datetime):
        instant = datetime.fromisoformat("2026-12-31T15:59:59Z")

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    def set_clock(instant, zone="Asia/Shanghai"):
        Clock.instant = datetime.fromisoformat(instant)
        with admin.begin() as db:
            db.execute(
                text("UPDATE users SET timezone=:zone WHERE id=:uid"), {"uid": uid, "zone": zone}
            )

    monkeypatch.setattr(week, "datetime", Clock)
    set_clock("2026-12-31T15:59:59Z")
    entry = dict(
        INTENT,
        source="quick",
        origin_key=str(uuid4()),
        title="统一表头",
        goal_id=str(row.public_id),
        node_id=str(row.id),
    )
    return entry, set_clock


def test_quick_across_midnight_and_write_stop(client, admin, temporary_learner, quick):
    entry, at = quick
    key = str(uuid4())
    first = data(post(client, ACTIVITIES, entry, key), 201)
    assert first["local_day"] == "2026-12-31"
    assert first["result"] is first["duration_sec"] is None
    assert first["node_id"] == entry["node_id"] and first["topic_ids"] == ["py.rename"]
    at("2026-12-31T16:00:00Z")
    replay = post(client, ACTIVITIES, entry, key)
    assert data(replay, 201) == first and replay.headers["idempotency-replayed"] == "true"
    assert data(post(client, ACTIVITIES, entry), 201) == first
    error(post(client, ACTIVITIES, dict(entry, title="变更"), key), 409, "IDEMPOTENCY_MISMATCH")
    another = data(post(client, ACTIVITIES, dict(entry, origin_key=str(uuid4()))), 201)
    assert another["local_day"] == "2027-01-01"
    for day in ("2026-12-31", "2027-01-01"):
        assert counts(read(client, start=day, end=day)["selected"]) == (1, 0, 1, 0)
    switch(admin, temporary_learner, False)
    assert data(post(client, ACTIVITIES, entry, key), 201) == first
    error(post(client, ACTIVITIES, dict(entry, origin_key=str(uuid4()))), 409, "FEATURE_DISABLED")


def test_quick_rollback_and_manual_day(client, quick, monkeypatch):
    entry, at = quick
    key = str(uuid4())

    def fail(self, ref):
        raise Problem(503, "SERVICE_UNAVAILABLE", "合成回滚")

    with monkeypatch.context() as patch:
        patch.setattr(Write, "remember", fail)
        error(post(client, ACTIVITIES, entry, key), 503, "SERVICE_UNAVAILABLE")
    at("2026-12-31T16:00:00Z")
    assert data(post(client, ACTIVITIES, entry, key), 201)["local_day"] == "2027-01-01"
    for extra in ({"local_day": "2026-12-31"}, {"duration_sec": 0}, {"result": "completed"}):
        error(post(client, ACTIVITIES, dict(entry, **extra)), 422, "VALIDATION_FAILED")
    old = "2026-12-31"
    assert counts(read(client, start=old, end=old)["selected"]) == (0, 0, 0, 0)
    manual = dict(entry, source="manual", origin_key=str(uuid4()), local_day=old, duration_sec=0)
    assert data(post(client, ACTIVITIES, manual), 201)["local_day"] == old
    assert counts(read(client, start=old, end=old)["selected"]) == (1, 0, 0, 1)


@pytest.mark.parametrize(
    "zone,day", [("America/Los_Angeles", "2028-02-29"), ("Asia/Shanghai", "2028-03-01")]
)
def test_quick_uses_account_zone(client, quick, zone, day):
    entry, at = quick
    at("2028-03-01T07:59:59Z", zone)
    assert data(post(client, ACTIVITIES, entry), 201)["local_day"] == day
