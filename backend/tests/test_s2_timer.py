"""S2-05/06. Real HTTP handlers and timer state in the isolated PostgreSQL harness."""

from uuid import uuid4

import pytest
import test_study as study
from sqlalchemy import text
from test_study import SESSIONS, data, error, post, race, workspace

from app.s1 import configure

monthly = study.monthly
at = study.at
LESSON = {"lesson_timer": True}
INTENT = {**LESSON, "intent": "record_only"}


def switch(admin, learner, write=True):
    with admin.begin() as db:
        configure(db, learner.id, write=write)


def start(client, task):
    return data(post(client, SESSIONS, {**LESSON, "task_id": task}), 201)


def move(client, s, action, **fields):
    return post(
        client,
        f"{SESSIONS}/{s['id']}/transitions",
        {**LESSON, "version": s["version"], "action": action, **fields},
    )


def finish(s):
    return f"/api/v2/study-sessions/{s['id']}/finish"


@pytest.mark.parametrize("prior", ["running", "held", "verified", "resumed"])
def test_interrupted_read_first_5_plus_10_once(
    client, monthly, admin, temporary_learner, at, prior
):
    switch(admin, temporary_learner)
    at("2026-12-31 21:00")
    assert workspace(client)["sessions"] == []
    s = start(client, monthly["py.rename"])
    assert s["state"] == "running" and len(s["blocking_goal_ids"]) == 1
    goal = s["blocking_goal_ids"][0]
    at("2026-12-31 21:05")
    assert data(client.get(f"{SESSIONS}/{s['id']}"))["segment_sec"] == 300
    if prior == "held":
        s = data(move(client, s, "hold"))
    elif prior in {"verified", "resumed"}:
        s = data(move(client, s, "pause"))
        assert s["elapsed_sec"] == 300
        if prior == "resumed":
            s = data(move(client, s, "resume"))
    at("2027-01-01 06:05")
    # Nothing prompts a transition or awards nine hours during ordinary reads.
    snapshot = data(client.get(f"{SESSIONS}/{s['id']}"))
    for path in (
        f"/api/v2/goals/{goal}/route",
        f"/api/v2/goals/{goal}/resume",
        "/api/v2/materials/dict?mode=peek",
    ):
        data(client.get(path))
    assert workspace(client)["sessions"] == [snapshot]
    assert not data(client.get("/api/v2/activities"))["items"]
    base = {**INTENT, "version": s["version"]}
    body = {**base, "duration_mode": "corrected", "additional_sec": 600}
    if prior != "verified":
        for invalid in (base, body, dict(body, segment_sec=snapshot["segment_sec"] + 1)):
            error(post(client, finish(s), invalid), 422, "VALIDATION_FAILED")
        body["segment_sec"] = 0 if prior == "resumed" else 300
    for invalid in (dict(body, duration_sec=900), dict(body, additional_sec=86400)):
        error(post(client, finish(s), invalid), 422, "VALIDATION_FAILED")
    key = str(uuid4())
    saved = data(post(client, finish(s), body, key), 201)
    assert (saved["local_day"], saved["duration_sec"], saved["result"]) == ("2027-01-01", 900, None)
    assert saved["goal_ids"] == [goal] and saved["task_id"] == monthly["py.rename"]
    assert saved["session_id"] == s["id"] and saved["duration_mode"] == "corrected"
    replay = post(client, finish(s), body, key)
    assert data(replay, 201) == saved and replay.headers["idempotency-replayed"] == "true"
    error(post(client, finish(s), body), 409, "SESSION_ALREADY_SETTLED")
    error(post(client, finish(s), dict(body, additional_sec=0), key), 409, "IDEMPOTENCY_MISMATCH")
    stats = data(client.get("/api/v2/statistics?start_day=2027-01-01&end_day=2027-01-02"))
    assert (stats["record_count"], stats["duration_sec"]) == (1, 900)
    assert workspace(client)["sessions"] == []


def test_prior_goal_close_with_timer_then_finish_without_grading(
    client, monthly, admin, temporary_learner, at
):
    switch(admin, temporary_learner)
    at("2026-10-01 09:00")
    timer = start(client, monthly["py.rename"])
    gid = timer["blocking_goal_ids"][0]
    goal = f"/api/v1/goals/{gid}"
    route = f"/api/v2/goals/{gid}/route"
    nodes = data(client.get(route))["nodes"]
    cmd = {"version": data(client.get(goal))["version"], "action": "complete"}
    error(post(client, goal + "/transitions", cmd), 409, "STATE_CONFLICT")
    at("2026-10-01 09:05")
    paused = data(move(client, timer, "pause"))
    error(post(client, goal + "/transitions", cmd), 409, "STATE_CONFLICT")
    pause_goal = data(post(client, goal + "/transitions", dict(cmd, action="pause")))
    assert workspace(client)["sessions"] == [dict(paused, material=None, estimated_min=None)]
    assert paused["blocking_goal_ids"] == [gid]
    saved = data(post(client, finish(paused), {**INTENT, "version": paused["version"]}), 201)
    assert saved["duration_sec"] == 300 and saved["result"] is None
    assert data(client.get(goal))["state"] == "paused"
    done = data(
        post(client, goal + "/transitions", dict(cmd, version=pause_goal["goal"]["version"]))
    )
    assert done["goal"]["state"] == "completed"
    assert [n["node_id"] for n in data(client.get(route))["nodes"]] == [n["node_id"] for n in nodes]
    with admin.connect() as db:
        for sql in (
            "SELECT count(*) FROM outcomes WHERE user_id=:uid",
            "SELECT count(*) FROM route_nodes WHERE user_id=:uid AND checked IS NOT NULL",
        ):
            assert db.scalar(text(sql), {"uid": temporary_learner.id}) == 0


def test_simultaneous_switch_and_stop_gate(client, monthly, admin, temporary_learner, at):
    at("2026-10-01 09:00")
    cmd = {**LESSON, "task_id": monthly["py.rename"]}
    error(post(client, SESSIONS, cmd), 409, "FEATURE_DISABLED")
    switch(admin, temporary_learner)
    first, second = race(lambda: post(client, SESSIONS, cmd), lambda: post(client, SESSIONS, cmd))
    s = data(second, 201)
    assert data(first)["id"] == s["id"]
    other = {**LESSON, "task_id": monthly["py.read"]}
    error(post(client, SESSIONS, other), 409, "SESSION_RUNNING")
    at("2026-10-01 09:02")
    held = data(move(client, s, "hold"))
    error(post(client, SESSIONS, other), 409, "SESSION_RUNNING")
    pause = data(move(client, held, "pause", segment_sec=60))
    started = data(post(client, SESSIONS, other), 201)
    assert sum(x["state"] == "running" for x in workspace(client)["sessions"]) == 1
    error(move(client, pause, "resume"), 409, "SESSION_RUNNING")
    data(move(client, started, "abandon"))
    switch(admin, temporary_learner, False)
    assert data(client.get(f"{SESSIONS}/{pause['id']}"))["elapsed_sec"] == 60
    error(post(client, SESSIONS, other), 409, "FEATURE_DISABLED")
    error(move(client, pause, "resume"), 409, "FEATURE_DISABLED")
    body = {**INTENT, "version": pause["version"]}
    key = str(uuid4())
    error(post(client, finish(pause), body, key), 409, "FEATURE_DISABLED")
    switch(admin, temporary_learner)
    result = data(post(client, finish(pause), body, key), 201)
    assert result["duration_sec"] == 60
    switch(admin, temporary_learner, False)
    assert data(post(client, finish(pause), body, key), 201) == result
