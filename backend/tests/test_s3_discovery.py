"""Discovery persists only explicit choices, independently of passive browsing and old drafts."""

import io
import json
from uuid import UUID, uuid4
from zipfile import ZipFile

import conftest
import pytest
import test_s1_upgrade as upgrade
from sqlalchemy import text
from test_goals import GOAL, GOALS
from test_study import data, error, headers, login, post, race

from app.discovery import LOCAL_DEMOS, available_templates
from app.manage import bootstrap
from app.privacy_cleanup import cleanup_subject, decisions, replay_events
from app.s1 import configure

ME = "/api/v2/me/discovery"
OLD = "/api/v1/drafts/goal/independent"
DRAFT = {
    "intent": "想学 Python，或许能整理店里的月报？",
    "template_id": "excel-monthly",
    "preferences": {"free_only": True, "language": "zh-CN", "session_min": 20},
    "tried": ["file-organize", "excel-monthly"],
    "start": "py.rename",
    "return_to": "preview",
}
SAVED = ["excel-monthly", "case-match", "case-group", "case-rename"]
other_account = conftest.temporary_learner
isolated_db = upgrade.isolated_db


def enroll(admin, learner, write=True):
    with admin.begin() as db:
        configure(db, learner.id, write=write)


@pytest.fixture
def pilot(client, admin, temporary_learner):
    enroll(admin, temporary_learner)
    login(client, temporary_learner)
    return temporary_learner


def put(client, version, key=None, **fields):
    return client.put(ME, headers=headers(key), json={"version": version, **fields})


def state(client):
    return data(client.get(ME))


def counts(admin, uid):
    with admin.connect() as db:
        return {
            table: db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:id"), {"id": uid})
            for table in (
                "goals",
                "tasks",
                "route_nodes",
                "study_records",
                "study_sessions",
                "weekly_plans",
                "plan_entries",
                "browsing_events",
                "learner_profiles",
                "working_drafts",
                "edit_drafts",
                "discovery_state",
            )
        }


def exported(client, learner, **period):
    result = client.post(
        "/api/v1/me/exports",
        json={
            "categories": ["learning_items"],
            "current_password": learner.password,
            **period,
        },
    )
    assert result.status_code == 200, result.text
    with ZipFile(io.BytesIO(result.content)) as package:
        rows = json.loads(package.read("learning_items.json"))
        assert DRAFT["intent"] not in json.dumps(rows, ensure_ascii=False)
        return rows


def test_favorites_skip_draft_and_owner(client, admin, pilot, other_account):
    first = state(client)
    assert first["version"] == 0 and first["draft"] is None and first["favorites"] == []
    assert first["writable"] and not first["dismissed"]
    assert set(LOCAL_DEMOS) <= set(first["available_templates"])
    assert not any(counts(admin, pilot.id).values())
    key = str(uuid4())
    saved = data(put(client, 0, key, favorites=SAVED))
    assert saved["version"] == 1 and saved["favorites"] == SAVED and saved["draft"] is None
    reply = put(client, 0, key, favorites=SAVED)
    assert data(reply) == saved and reply.headers["Idempotency-Replayed"] == "true"
    error(put(client, 0, key, favorites=[]), 409, "IDEMPOTENCY_MISMATCH")
    idea = data(put(client, 1, draft=DRAFT))
    assert idea["draft"] == DRAFT and idea["favorites"] == SAVED
    hidden = data(put(client, 2, dismissed=True))
    assert hidden == {**idea, "dismissed": True, "version": 3}
    login(client, pilot)
    assert state(client) == hidden
    assert {r["case_id"] for r in exported(client, pilot) if r["kind"] == "case_favorite"} == set(
        SAVED
    )
    assert not exported(client, pilot, end_day="2000-01-01")
    assert data(put(client, 3, dismissed=False)) == {**idea, "version": 4}
    totals = counts(admin, pilot.id)
    assert totals.pop("discovery_state") == 1 and not any(totals.values())
    login(client, other_account)
    error(client.get(ME), 404, "NOT_FOUND")
    error(put(client, 0, draft=DRAFT), 404, "NOT_FOUND")
    enroll(admin, other_account)
    assert state(client) == first and exported(client, other_account) == []
    other = data(put(client, 0, key, draft={"intent": "only B"}))
    assert other["favorites"] == [] and other["draft"] == {"intent": "only B"}
    login(client, pilot)
    assert state(client) == {**idea, "version": 4}


def test_concurrent_writes_replay_and_read_only(client, admin, pilot):
    responses = race(
        lambda: put(client, 0, draft=DRAFT),
        lambda: put(client, 0, dismissed=True),
    )
    first = data(responses[0])
    error(responses[1], 409, "VERSION_MISMATCH")
    assert state(client) == first and first["version"] == 1
    key = str(uuid4())
    item = data(put(client, 1, key, draft=DRAFT, favorites=SAVED))
    enroll(admin, pilot, False)
    assert state(client) == dict(item, writable=False)
    error(put(client, 2, draft=None), 409, "FEATURE_DISABLED")
    reply = put(client, 1, key, draft=DRAFT, favorites=SAVED)
    assert reply.headers["Idempotency-Replayed"] == "true"
    assert data(reply) == dict(item, writable=False)
    enroll(admin, pilot)
    removed = data(put(client, 2, draft=None, favorites=[]))
    assert removed["version"] == 3 and removed["draft"] is None and removed["favorites"] == []
    assert data(put(client, 1, key, draft=DRAFT, favorites=SAVED)) == removed
    assert not exported(client, pilot)
    error(put(client, 2, draft=DRAFT), 409, "VERSION_MISMATCH")


def test_draft_replacement_and_account_erasure(client, admin, pilot):
    data(put(client, 0, draft={"answer": 1}, favorites=SAVED))
    assert data(put(client, 1, draft={"answer": True}))["draft"]["answer"] is True
    data(put(client, 2, draft={"answer": True}))
    with admin.begin() as db:
        subject = db.scalar(
            text("""
            UPDATE users SET status='closing',closing_at=clock_timestamp()-interval '169 hours'
            WHERE id=:uid RETURNING public_id
            """),
            {"uid": pilot.id},
        )
        purges = [e.kind for e in decisions(db, subject=subject) if e.action == "purge"]
        assert purges == ["discovery_draft"]
        assert cleanup_subject(db, subject) == (1, 0)
        assert cleanup_subject(db, subject) == (0, 0)
    assert counts(admin, pilot.id)["discovery_state"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"draft": {}},
        {"draft": []},
        {"draft": {"token": "secret"}},
        {"draft": {"field": {"__proto__": {}}}},
        {"draft": {"name": "x\x00y"}},
        {"draft": {"name": "x" * 4001}},
        {"draft": {"large": ["学" * 4000] * 3}},
        {"favorites": ["unknown"]},
        {"favorites": ["excel-monthly"] * 2},
        {"dismissed": None},
        {"favorites": None},
        {"dismissed": 1},
        {"user_id": 5},
    ],
)
def test_invalid_fields_do_not_write(client, admin, pilot, change):
    error(put(client, 0, **change), 422, "VALIDATION_FAILED")
    assert counts(admin, pilot.id)["discovery_state"] == 0


def test_goal_create_consumes_both_sources_only_on_success(client, admin, pilot):
    draft = data(
        client.put(
            OLD,
            headers={**headers(), "If-None-Match": "*"},
            json={
                "content": {
                    "mode": "preset",
                    "template_id": GOAL["template_id"],
                    "title": GOAL["title"],
                },
            },
        ),
        201,
    )
    saved = data(put(client, 0, draft=DRAFT, favorites=SAVED))
    current = data(put(client, saved["version"], dismissed=True))
    assert data(client.get(OLD)) == draft
    cmd = {
        **GOAL,
        "discovery_version": saved["version"],
        "source_ref": draft["source_ref"],
        "source_version": draft["source_version"],
    }
    error(post(client, GOALS, cmd), 409, "SOURCE_CHANGED")
    assert data(client.get(OLD)) == draft and state(client) == current
    assert not counts(admin, pilot.id)["goals"]
    key = str(uuid4())
    cmd["discovery_version"] = current["version"]
    goal = data(post(client, GOALS, cmd, key), 201)
    assert goal["state"] == "pending"
    assert data(post(client, GOALS, cmd, key), 201) == goal
    assert state(client) == {**current, "version": 3, "draft": None}
    assert client.get(OLD).status_code == 404
    stats = counts(admin, pilot.id)
    assert stats.pop("goals") == 1 and stats.pop("discovery_state") == 1
    assert not any(stats.values())


def test_restore_does_not_resurrect_deleted_discovery(isolated_db):
    source = isolated_db()
    with upgrade.connection(source) as db:
        user, _ = upgrade.legacy(db)
    bootstrap(source)
    with upgrade.connection(source) as db:
        configure(db, user.id, write=True)
    key = str(uuid4())
    with upgrade.logged_in(source, user) as client:
        data(put(client, 0, key, draft=DRAFT, favorites=SAVED))
    restored = isolated_db(source)
    with upgrade.logged_in(source, user) as client:
        data(put(client, 1, draft=None, favorites=SAVED[1:]))
    with upgrade.connection(source) as db:
        events = decisions(db)
        purges = [e for e in events if (e.kind or "").startswith("discovery_")]
        assert sorted(e.kind or "" for e in purges) == ["discovery_draft", "discovery_favorite"]
        assert all(UUID(e.object_id) for e in purges)
    with upgrade.connection(restored) as db:
        assert replay_events(db, events) == 2
        assert replay_events(db, events) == 0
        assert decisions(db) == events
    with upgrade.logged_in(restored, user) as client:
        clean = state(client)
        assert clean["draft"] is None and clean["favorites"] == SAVED[1:]
        assert data(put(client, 0, key, draft=DRAFT, favorites=SAVED)) == clean
        assert {
            r["case_id"] for r in exported(client, user) if r["kind"] == "case_favorite"
        } == set(SAVED[1:])


def test_only_local_trials_when_publications_are_unavailable(admin, pilot):
    # All changes remain inside an uncommitted test transaction.
    with admin.connect() as db:
        db.execute(text("UPDATE resource_items SET active=false"))
        assert set(available_templates(db, pilot.id)) == set(LOCAL_DEMOS)
        db.execute(text("UPDATE learning_domains SET active=false WHERE code='python'"))
        assert available_templates(db, pilot.id) == []
