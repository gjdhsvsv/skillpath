"""M4 session, record and statistics checks against the isolated test database."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy import Connection, event, text
from sqlalchemy.exc import SQLAlchemyError

from app import study_sessions
from app.http import Problem
from app.seed import DEMO, add_example_goals
from app.week import Context

API = "/api/v1"
LOGIN = f"{API}/auth/session"
WORKSPACE = f"{API}/workspace"
SESSIONS = f"{API}/study-sessions"
RECORDS = f"{API}/records"
STATS = f"{API}/statistics"
RECOMMENDATIONS = f"{API}/recommendations"
# The session clock is fixed in these cases, while list defaults follow the server's week.
CLOCK_DAYS = {"start_day": "2026-12-21", "end_day": "2026-12-29"}


def data(response, status=200):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["trace_id"] == response.headers["x-request-id"]
    return body["data"]


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def login(client, learner):
    if "X-CSRF-Token" in client.headers:
        assert client.delete(LOGIN).status_code == 204
        client.headers.pop("X-CSRF-Token")
        client.cookies.clear()
    session = data(client.post(LOGIN, json=learner.login()))
    client.headers["X-CSRF-Token"] = session["csrf_token"]


def headers(key=None, etag=None):
    result = {"Idempotency-Key": key or str(uuid4())}
    if etag is not None:
        result["If-Match"] = etag
    return result


def post(client, path, body, key=None):
    tag = client.get(f"{API}/me/consents").headers["etag"] if path == f"{API}/analyses" else None
    return client.post(path, json=body, headers=headers(key, tag))


def workspace(client):
    return data(client.get(WORKSPACE))["study"]


def start(client, task_id, status=201, **options):
    return data(post(client, SESSIONS, {"task_id": task_id, **options}), status)


def transition(client, session, action, **options):
    body = {"version": session["version"], "action": action, **options}
    return data(post(client, f"{SESSIONS}/{session['id']}/transitions", body))


def finish(client, session, result, **options):
    body = {"version": session["version"], "result": result, **options}
    return data(post(client, f"{SESSIONS}/{session['id']}/finish", body), 201)


def fragment(client, device="phone", **filters):
    body = {"scene": "fragment", "available_min": 15, "device": device, **filters}
    return data(post(client, RECOMMENDATIONS, body))


def seed_d04(client, admin, learner, *, shared_done=True):
    sample = json.loads(DEMO.read_text(encoding="utf8"))
    if not shared_done:
        next(t for t in sample["tasks"] if t["code"] == "T1")["completed"] = False
    with admin.begin() as db:
        add_example_goals(db, learner.id, sample)
    login(client, learner)
    plan = data(client.get(f"{API}/calendar"))["current"]
    return {item["title"]: item["task_id"] for item in plan["items"]}


@pytest.fixture
def d04(client, admin, temporary_learner):
    return seed_d04(client, admin, temporary_learner)


@pytest.fixture
def monthly(client, temporary_learner):
    login(client, temporary_learner)
    body = {
        "title": "合并 Excel 月报",
        "kind": "project",
        "domain_id": "python",
        "criteria": "核对金额",
        "template_id": "excel-monthly",
    }
    goal = data(post(client, f"{API}/goals", body), 201)
    path = f"{API}/goals/{goal['id']}"
    options = {"goal_version": goal["version"], "known_topic_ids": [], "language": "any"}
    preview = data(client.post(f"{path}/route-previews", json=options))
    choice = {"input_revision": preview["input_revision"], "selected_resources": {}}
    route = data(post(client, f"{path}/routes", choice), 201)
    return {s["topic_id"]: s["task_id"] for stage in route["stages"] for s in stage["steps"]}


@pytest.fixture
def at(monkeypatch):
    """Change only the study clock. Inputs are local Shanghai times."""

    def set_local(local):
        instant = datetime.fromisoformat(local + "+08:00").astimezone(UTC)
        monkeypatch.setattr("app.study_sessions.now_utc", lambda: instant)

    return set_local


def race(left, right):
    barrier = Barrier(2, timeout=5)

    def submit(call):
        barrier.wait()
        return call()

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(submit, (left, right)))
    return sorted(replies, key=lambda response: response.status_code)


def test_home_and_calendar_start_once_then_resume_only_one(client, d04, admin, temporary_learner):
    ready = {task["title"]: task for task in workspace(client)["tasks"]}
    assert set(ready) == {"筛选数据", "写入工作表"}
    home, calendar = ready["筛选数据"]["task_id"], d04["筛选数据"]
    assert home == calendar and ready["筛选数据"]["estimated_min"] == 45
    reused, created = race(
        lambda: post(client, SESSIONS, {"task_id": home}),
        lambda: post(client, SESSIONS, {"task_id": calendar}),
    )
    running = data(created, 201)
    assert data(reused)["id"] == running["id"]
    assert running["state"] == "running" and running["task_id"] == home
    other = d04["写入工作表"]
    assert post(client, SESSIONS, {"task_id": other}).status_code == 409
    first = transition(client, running, "pause", position="筛选条件")
    paused = start(client, home, 200)
    assert paused["id"] == first["id"] and paused["state"] == "paused"
    second = transition(client, start(client, other), "pause")

    def resume(session):
        body = {"version": session["version"], "action": "resume"}
        return post(client, f"{SESSIONS}/{session['id']}/transitions", body)

    winner, refused = race(lambda: resume(first), lambda: resume(second))
    active = data(winner)
    assert active["state"] == "running" and refused.status_code == 409
    sessions = data(client.get(SESSIONS))["items"]
    assert {s["id"] for s in sessions} == {first["id"], second["id"]}
    assert [s["id"] for s in sessions if s["state"] == "running"] == [active["id"]]
    with admin.connect() as db:
        states = db.scalars(
            text("SELECT state FROM study_sessions WHERE user_id=:uid"),
            {"uid": temporary_learner.id},
        ).all()
    assert sorted(states) == ["paused", "running"]


def test_monthly_readiness_and_unique_concurrent_settlement(
    client, monthly, admin, temporary_learner
):
    initial = data(client.get(WORKSPACE))
    assert initial["goals"] and initial["recent"] is None
    tasks = {t["topic_id"]: t for t in initial["study"]["tasks"]}
    assert "py.read" not in tasks and tasks["py.files"]["material"]
    locked = post(client, SESSIONS, {"task_id": monthly["py.read"]})
    assert locked.status_code in (409, 422)
    session = start(client, monthly["py.files"])
    assert session["material"] == tasks["py.files"]["material"]
    assert session["completion_rule"] == tasks["py.files"]["completion_rule"]
    path = f"{SESSIONS}/{session['id']}/finish"
    body = {"version": session["version"], "result": "completed", "duration_sec": 600}
    saved, duplicate = race(lambda: post(client, path, body), lambda: post(client, path, body))
    record = data(saved, 201)
    error(duplicate, 409, "SESSION_ALREADY_SETTLED")
    assert record["id"] in str(duplicate.json()["error"]["details"])
    assert data(client.get(RECORDS))["items"] == [record]
    settled = data(client.get(f"{SESSIONS}/{session['id']}"))
    assert settled["state"] == "settled" and settled["record_id"] == record["id"]
    assert not data(client.get(SESSIONS))["items"]
    ready = {t["task_id"] for t in workspace(client)["tasks"]}
    assert monthly["py.files"] not in ready and monthly["py.read"] in ready
    with admin.connect() as db:
        rows = db.execute(
            text("""
                SELECT r.public_id::text, r.duration_sec, t.state
                FROM study_records r JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
                WHERE r.user_id=:uid AND r.session_id=:session
            """),
            {"uid": temporary_learner.id, "session": session["id"]},
        ).all()
    assert rows == [(record["id"], 600, "completed")]


def test_failed_commit_rolls_back_progress_and_allows_same_key_retry(client, monthly):
    session = start(client, monthly["py.files"])
    path = f"{SESSIONS}/{session['id']}"
    body = {"version": session["version"], "result": "completed", "duration_sec": 300}
    key = str(uuid4())
    observed = []

    def interrupt_commit(connection):
        # Verify that all writes reached PostgreSQL before simulating the failed commit.
        observed.extend(
            connection.execute(
                text("""
            SELECT s.state, t.state, r.duration_sec FROM study_sessions s
            JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
            JOIN study_records r ON (r.user_id,r.session_id)=(s.user_id,s.id)
            WHERE s.id=:sid
        """),
                {"sid": session["id"]},
            )
        )
        raise SQLAlchemyError("Test interruption before commit")

    engine = client.app.state.engine
    event.listen(engine, "commit", interrupt_commit)
    try:
        failed = post(client, f"{path}/finish", body, key)
    finally:
        event.remove(engine, "commit", interrupt_commit)
    assert observed == [("settled", "completed", 300)]
    error(failed, 503, "SERVICE_UNAVAILABLE")
    still_open = data(client.get(path))
    assert still_open["state"] == "running" and still_open["version"] == session["version"]
    assert not data(client.get(RECORDS))["items"]
    assert monthly["py.read"] not in {t["task_id"] for t in workspace(client)["tasks"]}
    retry = post(client, f"{path}/finish", body, key)
    record = data(retry, 201)
    assert "Idempotency-Replayed" not in retry.headers
    assert data(client.get(RECORDS))["items"] == [record]
    assert monthly["py.read"] in {t["task_id"] for t in workspace(client)["tasks"]}


def test_end_across_midnight_requests_confirmation_and_allows_hold(client, monthly, at):
    at("2026-12-27 23:55")
    session = start(client, monthly["py.files"])
    at("2026-12-28 00:05")
    path = f"{SESSIONS}/{session['id']}/transitions"
    pause = post(client, path, {"version": session["version"], "action": "pause"})
    error(pause, 422, "VALIDATION_FAILED")
    assert pause.json()["error"]["details"] == {"missing": "segment_sec"}
    held = data(post(client, path, {"version": session["version"], "action": "hold"}))
    assert held["state"] == "paused" and held["segment_sec"] == 600 and held["elapsed_sec"] == 0
    at("2026-12-28 00:10")
    assert workspace(client)["sessions"] == [held]


def test_f31_interrupted_sunday_settles_once_on_monday(client, monthly, temporary_learner, at):
    at("2026-12-27 21:00")
    session = start(client, monthly["py.files"])
    at("2026-12-27 21:10")
    session = transition(client, session, "position", position="已列出两个门店文件")
    at("2026-12-28 09:00")
    login(client, temporary_learner)
    recovered = workspace(client)["sessions"]
    assert len(recovered) == 1 and recovered[0]["id"] == session["id"]
    assert recovered[0]["position"] == session["position"]
    path = f"{SESSIONS}/{session['id']}"
    resume = {"version": session["version"], "action": "resume"}
    for invalid in (resume, {**resume, "segment_sec": -1}, {**resume, "segment_sec": 43201}):
        assert post(client, f"{path}/transitions", invalid).status_code == 422
    assert not data(client.get(RECORDS, params=CLOCK_DAYS))["items"]

    resume["segment_sec"] = 600
    key = str(uuid4())
    continued = data(post(client, f"{path}/transitions", resume, key))
    assert continued["elapsed_sec"] == 600 and continued["state"] == "running"
    replay = post(client, f"{path}/transitions", resume, key)
    assert data(replay) == continued and replay.headers["Idempotency-Replayed"] == "true"
    assert post(client, f"{path}/transitions", resume).status_code in (409, 412)

    at("2026-12-28 09:05")
    body = {"version": continued["version"], "result": "partial"}
    key = str(uuid4())
    record = data(post(client, f"{path}/finish", body, key), 201)
    assert (record["duration_sec"], record["local_day"]) == (900, "2026-12-28")
    assert record["remaining_min"] is None and record["position"] == session["position"]
    # The first response was lost. Recover with the original command after a new login.
    login(client, temporary_learner)
    retry = post(client, f"{path}/finish", body, key)
    assert data(retry, 201) == record and retry.headers["Idempotency-Replayed"] == "true"
    different = post(client, f"{path}/finish", {**body, "result": "completed"}, key)
    error(different, 409, "IDEMPOTENCY_MISMATCH")
    assert data(client.get(RECORDS, params=CLOCK_DAYS))["items"] == [record]
    stats = data(client.get(STATS, params=CLOCK_DAYS))
    assert (stats["record_count"], stats["duration_sec"]) == (1, 900)
    assert [d for d in stats["days"] if d["record_count"]] == [
        {"day": "2026-12-28", "duration_sec": 900, "record_count": 1}
    ]
    next_task = workspace(client)["tasks"][0]
    assert (
        next_task["task_id"] == session["task_id"] and next_task["position"] == record["position"]
    )
    assert next_task["estimated_min"] is None and next_task["estimate_source"] == "unknown"


def test_overnight_pause_before_closure_keeps_only_confirmed_time():
    start = datetime.fromisoformat("2026-12-26T23:00:00+08:00")
    now = start + timedelta(hours=9)
    ctx = Context(uid=1, revision=1, now=now, sample=False)
    row = SimpleNamespace(
        state="running", elapsed_sec=300, segment_started_at=start, segment_login_id=1, pauses=[]
    )
    pause = study_sessions.Transition(version=1, action="pause")
    with pytest.raises(Problem) as invalid:
        study_sessions._reconcile(row, pause, ctx, now, 1)
    assert invalid.value.status == 422
    pause.segment_sec = 600
    state, elapsed, pauses = study_sessions._reconcile(row, pause, ctx, now, 1)
    assert (state, elapsed) == ("paused", 900)
    assert pauses == [{"start": (start + timedelta(minutes=10)).isoformat(), "end": None}]

    row = SimpleNamespace(state=state, elapsed_sec=elapsed, segment_started_at=None, pauses=pauses)
    later = now + timedelta(days=6)
    finish = study_sessions.Finish(version=2, result="partial")
    assert study_sessions._duration(cast(Connection, None), row, finish, ctx, later, 2) == (
        "measured",
        900,
    )
    resume = study_sessions.Transition(version=2, action="resume")
    state, elapsed, pauses = study_sessions._reconcile(row, resume, ctx, later, 2)
    assert (state, elapsed, pauses[-1]["end"]) == ("running", 900, later.isoformat())


@pytest.mark.parametrize("action", ["pause", "resume"])
@pytest.mark.parametrize("confirmed", [0, 600, 32400])
def test_restored_closure_freezes_unchecked_segment_before_cooling_off(action, confirmed):
    start = datetime.fromisoformat("2026-12-26T23:00:00+08:00")
    closed = start + timedelta(hours=9)
    now = closed + timedelta(days=6)
    ctx = Context(uid=1, revision=1, now=now, sample=False)
    hold = {"start": closed.isoformat(), "end": None, "pending_start": start.isoformat()}
    row = SimpleNamespace(state="paused", elapsed_sec=300, segment_started_at=None, pauses=[hold])
    assert study_sessions.segment(row, now) == 32400
    measured = study_sessions.Finish(version=2, result="partial")
    with pytest.raises(Problem) as invalid:
        study_sessions._duration(cast(Connection, None), row, measured, ctx, now, 2)
    assert invalid.value.status == 422
    for seconds in (None, 32401):
        body = study_sessions.Transition(version=2, action=action, segment_sec=seconds)
        with pytest.raises(Problem) as invalid:
            study_sessions._reconcile(row, body, ctx, now, 2)
        assert invalid.value.status == 422

    body = study_sessions.Transition(version=2, action=action, segment_sec=confirmed)
    state, elapsed, pauses = study_sessions._reconcile(row, body, ctx, now, 2)
    assert elapsed == 300 + confirmed
    assert state == ("running" if action == "resume" else "paused")
    assert pauses == [
        {
            "start": (start + timedelta(seconds=confirmed)).isoformat(),
            "end": now.isoformat() if action == "resume" else None,
        }
    ]
    if action == "pause":
        row.pauses, row.elapsed_sec = pauses, elapsed
        assert study_sessions.segment(row, now) == 0
        assert study_sessions._duration(cast(Connection, None), row, measured, ctx, now, 2) == (
            "measured",
            elapsed,
        )


def test_resume_checks_only_the_latest_segment_and_keeps_earlier_time(client, monthly, at):
    at("2026-12-22 19:00")
    session = start(client, monthly["py.files"])
    at("2026-12-22 19:10")
    paused = transition(client, session, "pause")
    at("2026-12-22 19:20")
    running = transition(client, paused, "resume")
    at("2026-12-22 19:22")
    path = f"{SESSIONS}/{running['id']}/transitions"
    body = {"version": running["version"], "action": "resume"}
    assert post(client, path, body).status_code == 422
    assert post(client, path, {**body, "segment_sec": 121}).status_code == 422
    checked = transition(client, running, "resume", segment_sec=60)
    assert checked["elapsed_sec"] == 660 and checked["segment_sec"] == 0
    at("2026-12-22 19:25")
    assert finish(client, checked, "partial")["duration_sec"] == 840


@pytest.mark.parametrize("operation", ["pause", "finish", "switch"])
def test_same_day_relogin_requires_segment_check(client, monthly, temporary_learner, at, operation):
    at("2026-12-22 09:00")
    session = start(client, monthly["py.files"])
    at("2026-12-22 09:10")
    # The page disappears without a pause or logout request.
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token")
    at("2026-12-22 11:00")
    login(client, temporary_learner)
    path = f"{SESSIONS}/{session['id']}"
    recovered = data(client.get(path))
    assert recovered["state"] == "running" and recovered["segment_sec"] == 7200
    if operation == "switch":
        paused = transition(client, recovered, "pause", segment_sec=600)
        assert paused["state"] == "paused" and paused["elapsed_sec"] == 600
        other = start(client, monthly["py.dict"])
        assert other["state"] == "running" and other["id"] != session["id"]
        assert data(client.get(path))["elapsed_sec"] == 600
    else:
        if operation == "pause":
            body = {"action": "pause", "version": recovered["version"]}
            response = post(client, f"{path}/transitions", body)
        else:
            body = {
                "result": "partial",
                "duration_mode": "measured",
                "version": recovered["version"],
            }
            response = post(client, f"{path}/finish", body)
        error(response, 422, "VALIDATION_FAILED")
        assert data(client.get(path)) == recovered
    assert not data(client.get(RECORDS, params=CLOCK_DAYS))["items"]


@pytest.mark.parametrize("mode", ["corrected", "estimated"])
def test_hold_after_relogin_freezes_only_the_unchecked_segment(
    client, monthly, temporary_learner, at, mode
):
    at("2026-12-22 19:00")
    session = start(client, monthly["py.files"])
    at("2026-12-22 19:05")
    paused = transition(client, session, "pause", position="已找到门店文件")
    at("2026-12-22 19:10")
    running = transition(client, paused, "resume")
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token")
    at("2026-12-22 19:30")
    login(client, temporary_learner)
    recovered = workspace(client)["sessions"][0]
    assert recovered["id"] == running["id"] and recovered["state"] == "running"
    path = f"{SESSIONS}/{running['id']}"
    hold = {"action": "hold", "version": recovered["version"]}
    key = str(uuid4())
    held = data(post(client, f"{path}/transitions", hold, key))
    assert held["state"] == "paused" and held["segment_started_at"] is None
    assert (held["elapsed_sec"], held["segment_sec"]) == (300, 1200)
    assert held["version"] == running["version"] + 1 and held["position"] == paused["position"]
    assert held["pauses"][:-1] == running["pauses"] and held["pauses"][-1]["end"] is None

    at("2026-12-23 09:00")
    assert workspace(client)["sessions"] == [held]
    replay = post(client, f"{path}/transitions", hold, key)
    assert data(replay) == held and replay.headers["Idempotency-Replayed"] == "true"
    error(post(client, f"{path}/transitions", hold), 409, "VERSION_MISMATCH")
    error(post(client, SESSIONS, {"task_id": monthly["py.dict"]}), 409, "SESSION_RUNNING")
    body = {"version": held["version"], "result": "partial", "duration_mode": "measured"}
    error(post(client, f"{path}/finish", body), 422, "VALIDATION_FAILED")
    assert data(client.get(path)) == held
    assert not data(client.get(RECORDS, params=CLOCK_DAYS))["items"]

    body["duration_mode"] = mode
    if mode == "corrected":
        body["duration_sec"] = 540
    key = str(uuid4())
    record = data(post(client, f"{path}/finish", body, key), 201)
    expected = 540 if mode == "corrected" else running["estimated_min"] * 60
    assert (record["duration_mode"], record["duration_sec"]) == (mode, expected)
    retry = post(client, f"{path}/finish", body, key)
    assert data(retry, 201) == record and retry.headers["Idempotency-Replayed"] == "true"
    assert data(client.get(RECORDS, params=CLOCK_DAYS))["items"] == [record]


def test_hold_requires_running_without_seconds_and_zero_allows_switch(client, monthly, at):
    at("2026-12-22 19:00")
    session = start(client, monthly["py.files"])
    path = f"{SESSIONS}/{session['id']}/transitions"
    body = {"action": "hold", "version": session["version"]}
    for seconds in (None, 0, 1):
        error(post(client, path, {**body, "segment_sec": seconds}), 422, "VALIDATION_FAILED")
    at("2026-12-22 19:00:00.900")
    paused = data(post(client, path, body))
    assert paused["state"] == "paused" and paused["segment_sec"] == paused["elapsed_sec"] == 0
    error(post(client, path, {**body, "version": paused["version"]}), 422, "VALIDATION_FAILED")
    assert start(client, monthly["py.dict"])["state"] == "running"


def test_manual_note_on_same_task_keeps_position_and_remaining_time(client, monthly):
    task = monthly["py.files"]
    finish(
        client,
        start(client, task),
        "partial",
        duration_sec=120,
        remaining_min=12,
        position="第 3 步",
    )
    note = {
        "task_id": task,
        "origin_key": "offline-reading",
        "title": "复习通配符",
        "local_day": data(client.get(API + "/calendar"))["today"],
        "position": "纸书第 2 页",
        "duration_sec": 300,
    }
    data(post(client, RECORDS, note), 201)
    queued = next(t for t in workspace(client)["tasks"] if t["task_id"] == task)
    resumed = start(client, task)
    for item in (queued, resumed):
        assert (item["estimated_min"], item["position"]) == (12, "第 3 步")


def test_cleared_estimate_invalidates_paused_attempt(client, monthly):
    task = monthly["py.files"]
    previous = finish(client, start(client, task), "partial", duration_sec=120, remaining_min=12)
    paused = transition(client, start(client, task), "pause")
    assert paused["estimated_min"] == 12
    record_path = f"{RECORDS}/{previous['id']}"
    tag = client.get(record_path).headers["etag"]
    cleared = data(
        client.patch(record_path, json={"remaining_min": None}, headers=headers(etag=tag))
    )
    assert cleared["remaining_min"] is None
    path = f"{SESSIONS}/{paused['id']}"
    refreshed = data(client.get(path))
    assert refreshed["state"] == "paused"
    for source in (
        refreshed,
        data(client.get(SESSIONS))["items"][0],
        workspace(client)["sessions"][0],
    ):
        assert source["id"] == paused["id"] and source["estimated_min"] is None
    body = {"version": refreshed["version"], "result": "partial", "duration_mode": "estimated"}
    error(post(client, f"{path}/finish", body), 422, "VALIDATION_FAILED")
    assert data(client.get(path)) == refreshed
    assert data(client.get(RECORDS))["items"] == [cleared]


@pytest.mark.parametrize(
    ("begin", "end"),
    [("2026-12-22 23:55", "2026-12-23 00:05"), ("2026-12-22 09:00", "2026-12-22 13:01")],
    ids=["new-local-day", "over-four-hours"],
)
def test_unverified_running_segment_cannot_be_auto_counted(client, monthly, at, begin, end):
    at(begin)
    session = start(client, monthly["py.files"])
    at(end)
    path = f"{SESSIONS}/{session['id']}"
    version = {"version": session["version"]}
    assert post(client, f"{path}/transitions", {**version, "action": "pause"}).status_code == 422
    body = {**version, "result": "partial", "duration_mode": "measured"}
    assert post(client, f"{path}/finish", body).status_code == 422
    assert data(client.get(path))["version"] == session["version"]
    assert not data(client.get(RECORDS, params=CLOCK_DAYS))["items"]
    paused = transition(client, session, "pause", segment_sec=120)
    assert paused["state"] == "paused" and paused["elapsed_sec"] == 120
    record = finish(client, paused, "unfinished")
    assert record["duration_sec"] == 120


@pytest.mark.parametrize("choice", ["corrected", "estimated", "abandon"])
def test_interrupted_attempt_can_be_corrected_estimated_or_discarded(client, monthly, at, choice):
    at("2026-12-22 21:00")
    session = start(client, monthly["py.files"])
    at("2026-12-23 09:00")
    if choice == "abandon":
        abandoned = transition(client, session, "abandon")
        assert abandoned["state"] == "abandoned" and not abandoned["record_id"]
        body = {"version": abandoned["version"], "result": "completed", "duration_sec": 300}
        assert post(client, f"{SESSIONS}/{session['id']}/finish", body).status_code == 409
        assert not data(client.get(RECORDS, params=CLOCK_DAYS))["items"]
        assert start(client, session["task_id"])["id"] != session["id"]
    else:
        seconds = {"duration_sec": 321} if choice == "corrected" else {}
        record = finish(client, session, "partial", duration_mode=choice, **seconds)
        expected = 321 if choice == "corrected" else session["estimated_min"] * 60
        assert record["duration_sec"] == expected


def test_f28_pause_and_record_correction_change_only_actual_time(client, monthly, at):
    at("2026-12-22 19:00")
    session = start(client, monthly["py.files"])
    at("2026-12-22 19:12")
    paused = transition(client, session, "pause", position="第一份表")
    at("2026-12-22 19:17")
    resumed = transition(client, paused, "resume")
    at("2026-12-22 19:25")
    record = finish(client, resumed, "partial", remaining_min=25)
    assert record["duration_sec"] == 1200 and record["remaining_min"] == 25
    path = f"{RECORDS}/{record['id']}"
    detail = client.get(path)
    assert data(detail) == record
    tag = detail.headers["etag"]
    change = {"duration_sec": 875, "position": "第二份表", "remaining_min": 12}
    error(client.patch(path, json=change, headers=headers()), 428, "PRECONDITION_REQUIRED")
    conditions = headers(etag=tag)
    patched = client.patch(path, json=change, headers=conditions)
    corrected = data(patched)
    assert corrected["id"] == record["id"] and patched.headers["etag"] != tag
    assert {k: corrected[k] for k in change} == change
    replay = client.patch(path, json=change, headers=conditions)
    assert data(replay) == corrected and replay.headers["Idempotency-Replayed"] == "true"
    stale = client.patch(path, json=change, headers=headers(etag=tag))
    error(stale, 412, "VERSION_MISMATCH")
    params = {"start_day": "2026-12-22", "end_day": "2026-12-23"}
    stats = data(client.get(STATS, params=params))
    assert (stats["record_count"], stats["duration_sec"]) == (1, 875)
    activity = workspace(client)["tasks"][0]
    assert (activity["estimate_source"], activity["estimated_min"]) == ("user", 12)
    assert activity["position"] == change["position"]

    current = patched.headers["etag"]
    for invalid in ({"result": "completed"}, {"remaining_min": 0}, {"duration_sec": -1}):
        assert client.patch(path, json=invalid, headers=headers(etag=current)).status_code == 422
    clear = client.patch(path, json={"remaining_min": None}, headers=headers(etag=current))
    assert data(clear)["duration_sec"] == 875
    activity = workspace(client)["tasks"][0]
    assert activity["estimate_source"] == "unknown" and activity["estimated_min"] is None
    again = start(client, session["task_id"])
    assert again["position"] == change["position"] and again["estimated_min"] is None
    body = {"version": again["version"], "result": "partial", "duration_mode": "estimated"}
    assert post(client, f"{SESSIONS}/{again['id']}/finish", body).status_code == 422
    assert len(data(client.get(RECORDS, params=params))["items"]) == 1


def test_shared_completion_and_two_equal_durations_count_by_record(
    client, admin, temporary_learner
):
    tasks = seed_d04(client, admin, temporary_learner, shared_done=False)
    ready = workspace(client)["tasks"]
    assert [t["task_id"] for t in ready] == [tasks["读取表格"]]
    assert len(set(ready[0]["goal_ids"])) == 2
    shared = finish(client, start(client, tasks["读取表格"]), "completed", duration_sec=1800)
    assert shared["goal_count"] == 2
    home = data(client.get(WORKSPACE))
    assert home["recent"]["goal_count"] == 2
    assert [g["completed_count"] for g in home["goals"]] == [1, 1]
    for title in ("筛选数据", "写入工作表"):
        finish(client, start(client, tasks[title]), "partial", duration_sec=600)

    records = data(client.get(RECORDS))["items"]
    assert len({r["id"] for r in records}) == len(records) == 3
    assert sorted(r["duration_sec"] for r in records) == [600, 600, 1800]
    for goal in home["goals"]:
        scope = {"goal_id": goal["id"]}
        values = data(client.get(STATS, params=scope))
        assert (values["record_count"], values["duration_sec"]) == (2, 2400)
        visible = data(client.get(RECORDS, params=scope))["items"]
        assert len(visible) == 2 and shared["id"] in {r["id"] for r in visible}
    study = workspace(client)
    stats = data(client.get(STATS))
    assert study["week_start"] == stats["start_day"] == "2026-12-21"
    assert study["record_count"] == stats["record_count"] == 3
    assert study["duration_sec"] == stats["duration_sec"] == 3000
    assert sum(d["duration_sec"] for d in stats["days"]) == 3000


def test_eight_minute_step_survives_relogin_without_completing_whole_task(
    client, d04, temporary_learner
):
    blocked = fragment(client)
    assert not blocked["items"] and blocked["gaps"]
    finish(client, start(client, d04["筛选数据"]), "completed", duration_sec=600)
    task = d04["分组汇总"]
    option = next(t for t in workspace(client)["tasks"] if t["task_id"] == task)
    assert option["estimated_min"] == 60 and option["scope_kind"] == "task"
    (step,) = fragment(client, task_id=task)["items"]
    assert step["scope_kind"] == step["estimate_source"] == "step"
    assert step["estimated_min"] == 8 and step["stop_at"]
    invalid = post(client, SESSIONS, {"task_id": task, "stop_at": "没有核验的停止位置"})
    assert invalid.status_code in (409, 422)
    short = start(client, task, stop_at=step["stop_at"])
    paused = transition(client, short, "pause", position="已找到分组字段")
    login(client, temporary_learner)
    reused = start(client, task, 200)
    assert reused["id"] == paused["id"] and reused["state"] == "paused"
    assert reused["position"] == paused["position"] and reused["stop_at"] == step["stop_at"]
    assert reused["scope_kind"] == "step" and reused["estimated_min"] == 8
    active = transition(client, reused, "resume")
    body = {"version": active["version"], "result": "completed", "duration_mode": "estimated"}
    assert post(client, f"{SESSIONS}/{active['id']}/finish", body).status_code == 422
    before = workspace(client)
    saved = finish(client, active, "partial", duration_mode="estimated")
    assert saved["scope_kind"] == "step" and saved["duration_sec"] == 480
    assert saved["remaining_min"] is None and saved["result"] == "partial"
    after = workspace(client)
    assert after["duration_sec"] == before["duration_sec"] + 480
    assert after["record_count"] == before["record_count"] + 1
    assert not fragment(client, task_id=task)["items"]
    whole = start(client, task)
    assert whole["scope_kind"] == "task" and whole["estimated_min"] is None
    assert whole["id"] != short["id"] and whole["position"] == paused["position"]
    reused = start(client, task, 200, stop_at=step["stop_at"])
    assert reused["id"] == whole["id"] and reused["scope_kind"] == "task"


def test_monthly_material_no_longer_matches_this_learners_task(
    client, monthly, admin, temporary_learner
):
    task = monthly["py.files"]
    assert task in {item["task_id"] for item in workspace(client)["tasks"]}
    # Only the temporary learner's selection changes. The shared catalog stays intact.
    with admin.begin() as db:
        db.execute(
            text("""
                UPDATE tasks SET item_code='dict' WHERE user_id=:uid AND public_id=:task
                RETURNING id
            """),
            {"uid": temporary_learner.id, "task": task},
        ).scalar_one()
    assert task not in {item["task_id"] for item in workspace(client)["tasks"]}
    assert not fragment(client, "computer", task_id=task)["items"]
    assert post(client, SESSIONS, {"task_id": task}).status_code in (409, 422)
    assert not data(client.get(SESSIONS))["items"]


def check_write_guards(client, path, body, *, etag=None):
    send = client.patch if etag else client.post
    missing = {"If-Match": etag} if etag else {}
    error(send(path, json=body, headers=missing), 400, "IDEMPOTENCY_KEY_REQUIRED")
    wrong = {**headers(etag=etag), "X-CSRF-Token": "wrong"}
    error(send(path, json=body, headers=wrong), 403, "CSRF_INVALID")


def test_session_inputs_and_write_guards_do_not_create_extra_records(client, d04):
    task = d04["筛选数据"]
    check_write_guards(client, SESSIONS, {"task_id": task})
    for invalid in ({}, {"task_id": task, "recommendation_id": str(uuid4())}):
        assert post(client, SESSIONS, invalid).status_code == 422
    session = start(client, task)
    path = f"{SESSIONS}/{session['id']}"
    version = {"version": session["version"]}
    check_write_guards(client, f"{path}/transitions", {**version, "action": "pause"})
    check_write_guards(client, f"{path}/finish", {**version, "result": "partial"})
    before = workspace(client)["record_count"]
    for invalid in (
        {"result": "completed", "remaining_min": 10},
        {"result": "partial", "remaining_min": 0},
        {"result": "unfinished", "duration_sec": -1},
        {"result": "partial", "duration_mode": "corrected"},
        {"result": "partial", "duration_mode": "estimated", "duration_sec": 1},
    ):
        assert post(client, f"{path}/finish", {**version, **invalid}).status_code == 422
    assert workspace(client)["record_count"] == before
    assert data(client.get(path))["version"] == session["version"]
    record = finish(client, session, "partial", duration_sec=90)
    url = f"{RECORDS}/{record['id']}"
    check_write_guards(client, url, {"duration_sec": 30}, etag=client.get(url).headers["etag"])
    assert data(client.get(url)) == record
