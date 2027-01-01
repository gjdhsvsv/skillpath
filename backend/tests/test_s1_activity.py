"""S1 record-only integration tests for the isolated PostgreSQL harness."""

import io
import json
from uuid import uuid4
from zipfile import ZipFile

import conftest
import pytest
import test_study as study
from sqlalchemy import text
from test_journals import decisions, extract, journal
from test_study import RECORDS, SESSIONS, STATS, data, error, headers, login, post

from app.http import Problem
from app.s1 import configure
from app.writes import Write

ACTIVITIES = "/api/v2/activities"
TIMER = "/api/v2/study-sessions"
STATS2 = "/api/v2/statistics"
INTENT = {"intent": "record_only"}
COMPAT = {"X-SkillPath-Compatibility": "2"}
DAY = "2020-12-31"
DECEMBER = {"start_day": "2020-12-01", "end_day": "2021-01-01"}
JANUARY = {"start_day": "2021-01-01", "end_day": "2021-02-01"}
OTHER = "2021-01-02"
monthly = study.monthly
at = study.at
other_learner = conftest.temporary_learner


def switch(admin, account, write=True):
    with admin.begin() as db:
        configure(db, account.id, write=write)


def period(client, dates, **extra):
    stats = data(client.get(STATS2, params={**dates, **extra}))
    return stats["record_count"], stats["duration_sec"], stats["unknown_count"]


def with_fault(client, path, body, key, status, monkeypatch):
    # Simulate loss of the commit receipt inside the same transaction, after the
    # business write. A successful retry must see neither a partial record nor a receipt.
    def fail(self, ref):
        raise Problem(503, "SERVICE_UNAVAILABLE", "合成回滚")

    with monkeypatch.context() as patch:
        patch.setattr(Write, "remember", fail)
        error(post(client, path, body, key), 503, "SERVICE_UNAVAILABLE")
    first = post(client, path, body, key)
    saved = data(first, status)
    assert "idempotency-replayed" not in first.headers
    replay = post(client, path, body, key)
    assert data(replay, status) == saved
    assert first.headers["x-request-id"] != replay.headers["x-request-id"]
    assert replay.headers["idempotency-replayed"] == "true"
    return saved


def test_legacy_values_and_unknown_zero(client, admin, temporary_learner, monkeypatch):
    login(client, temporary_learner)
    old = {"origin_key": "implicit", "local_day": DAY}
    old_key = str(uuid4())
    default = data(post(client, RECORDS, old, old_key), 201)
    assert default["result"] == "completed"
    for result in ("partial", "unfinished"):
        body = {**old, "origin_key": result, "result": result}
        assert data(post(client, RECORDS, body), 201)["result"] == result
    entry = {**INTENT, "origin_key": "first", "local_day": OTHER, "title": "统一表头"}
    error(post(client, ACTIVITIES, entry), 409, "FEATURE_DISABLED")
    switch(admin, temporary_learner)
    assert data(post(client, RECORDS, old, old_key), 201) == default
    error(post(client, RECORDS, old), 409, "CLIENT_UPGRADE_REQUIRED")
    error(post(client, ACTIVITIES, dict(entry, result="completed")), 422, "VALIDATION_FAILED")
    key = str(uuid4())
    first = with_fault(client, ACTIVITIES, entry, key, 201, monkeypatch)
    assert first["result"] is first["duration_sec"] is None
    assert data(post(client, ACTIVITIES, entry), 201)["id"] == first["id"]
    error(post(client, ACTIVITIES, dict(entry, title="有变更"), key), 409, "IDEMPOTENCY_MISMATCH")
    error(post(client, ACTIVITIES, dict(entry, title="有变更")), 409, "ORIGIN_CONFLICT")
    known = dict(entry, origin_key="zero", duration_sec=0, result=None)
    assert data(post(client, ACTIVITIES, known), 201)["duration_sec"] == 0
    assert period(client, JANUARY) == (2, 0, 1)
    assert period(client, DECEMBER) == (3, 0, 3)
    for path in (RECORDS, f"{RECORDS}/{first['id']}"):
        error(client.get(path), 409, "CLIENT_UPGRADE_REQUIRED")
    error(client.get(STATS, params=JANUARY), 409, "CLIENT_UPGRADE_REQUIRED")
    assert data(client.get(STATS, params=DECEMBER))["record_count"] == 3
    assert data(client.get(f"{RECORDS}/{default['id']}")) == default
    client.headers.update(COMPAT)
    assert data(client.get(STATS, params=JANUARY)) == data(client.get(STATS2, params=JANUARY))
    switch(admin, temporary_learner, False)
    current = data(client.get(ACTIVITIES))["items"]
    assert {x["result"] for x in current} == {"completed", "partial", "unfinished", None}
    assert data(client.get(f"{ACTIVITIES}/{first['id']}")) == first
    assert data(client.get(f"{RECORDS}/{first['id']}"))["result"] is None
    assert data(post(client, ACTIVITIES, entry, key), 201) == first
    error(post(client, ACTIVITIES, dict(entry, origin_key="another")), 409, "FEATURE_DISABLED")


@pytest.mark.parametrize("write", [False, True], ids=["R", "W"])
def test_old_default_form_and_receipts(client, admin, temporary_learner, write):
    login(client, temporary_learner)
    old = {"origin_key": "original", "local_day": DAY, "title": "旧记录", "result": "completed"}
    key = str(uuid4())
    previous = data(post(client, RECORDS, old, key), 201)
    value = journal(client, DAY, "今天学习了一会儿。")
    first = data(extract(client, value))
    one = first["items"][0]["item_id"]
    path = f"/api/v1/journals/{value['id']}/extraction-decisions"
    cmd = decisions(
        first,
        dict(item_id=one, decision="create", activity={"local_day": DAY, "result": "completed"}),
    )
    journal_key = str(uuid4())
    confirmed = data(post(client, path, cmd, journal_key))
    switch(admin, temporary_learner, write)
    assert data(post(client, RECORDS, old, key), 201) == previous
    assert data(post(client, path, cmd, journal_key)) == confirmed
    error(post(client, RECORDS, dict(old, origin_key="blocked")), 409, "CLIENT_UPGRADE_REQUIRED")
    new = journal(client, DAY, "今天学习了一会儿。")
    pv = data(extract(client, new))
    entry = dict(
        item_id=pv["items"][0]["item_id"],
        decision="create",
        activity={"local_day": DAY, "result": "completed"},
    )
    error(
        post(client, f"/api/v1/journals/{new['id']}/extraction-decisions", decisions(pv, entry)),
        409,
        "CLIENT_UPGRADE_REQUIRED",
    )
    assert period(client, DECEMBER) == (2, 0, 2)


def test_different_nodes_and_owner(client, admin, monthly, temporary_learner, other_learner):
    switch(admin, temporary_learner)
    with admin.connect() as db:
        rows = db.execute(
            text("""
            SELECT n.id,g.public_id,n.topic_code FROM route_nodes n
            JOIN goals g ON (g.user_id,g.id)=(n.user_id,n.goal_id)
            WHERE n.user_id=:uid AND n.topic_code IN ('py.rename','py.select') ORDER BY n.ordinal
        """),
            {"uid": temporary_learner.id},
        ).all()
    assert len(rows) == 2
    body = {**INTENT, "source": "manual", "local_day": DAY, "goal_id": str(rows[0].public_id)}
    ids = []
    for row in rows:
        cmd = dict(body, node_id=str(row.id), origin_key=row.topic_code)
        item = data(post(client, ACTIVITIES, cmd), 201)
        assert item["node_id"] == str(row.id) and item["goal_id"] == body["goal_id"]
        assert item["topic_ids"] == [row.topic_code] and item["task_id"] is None
        ids.append(item["id"])
    assert len(set(ids)) == 2
    assert period(client, DECEMBER, goal_id=body["goal_id"]) == (2, 0, 2)
    switch(admin, other_learner)
    login(client, other_learner)
    error(client.get(f"{ACTIVITIES}/{ids[0]}"), 404, "NOT_FOUND")
    error(
        post(client, ACTIVITIES, dict(body, origin_key="other", node_id=str(rows[0].id))),
        404,
        "NOT_FOUND",
    )
    assert period(client, DECEMBER) == (0, 0, 0)


def test_journal_atomicity_and_reuse(client, admin, temporary_learner, monkeypatch):
    login(client, temporary_learner)
    switch(admin, temporary_learner)
    raw = "今天看了半小时 Pandas 教程，又花四十分钟合并两张表，还是不知道怎么处理重复列名。昨天学的列表推导式今天能自己写了。"
    original = journal(client, DAY, raw)
    preview = data(extract(client, original))
    assert not preview["ability_hints"] and len(preview["items"]) == 2
    assert period(client, DECEMBER) == (0, 0, 0)
    a, b = preview["items"]
    path = f"/api/v2/journals/{original['id']}/extraction-decisions"
    create = {"item_id": b["item_id"], "decision": "create", **INTENT, "local_day": DAY}
    missing = {"item_id": a["item_id"], "decision": "link", "record_id": str(uuid4())}
    old = {"item_id": b["item_id"], "action": "create", "local_day": DAY}
    error(
        post(client, path.replace("/v2/", "/v1/"), decisions(preview, old)),
        409,
        "CLIENT_UPGRADE_REQUIRED",
    )
    error(post(client, path, decisions(preview, create, missing)), 404, "NOT_FOUND")
    assert period(client, DECEMBER) == (0, 0, 0)
    existing = data(
        post(
            client,
            ACTIVITIES,
            {**INTENT, "local_day": DAY, "origin_key": "example", "duration_sec": 1800},
        ),
        201,
    )
    command = decisions(
        preview, dict(missing, record_id=existing["id"]), dict(create, duration_sec=2400)
    )
    error(post(client, path, dict(command, source_version=9)), 409, "SOURCE_CHANGED")
    key = str(uuid4())
    result = with_fault(client, path, command, key, 200, monkeypatch)
    assert result["linked"] == [existing["id"]] and len(result["created"]) == 1
    assert result["items"][1]["result"] is None
    assert result["items"][1]["source"] == "journal"
    assert result["items"][1]["duration_sec"] == 2400
    assert data(post(client, path, command)) == result
    assert period(client, DECEMBER) == (2, 4200, 0)
    value = data(client.get(f"/api/v1/journals/{original['id']}"))
    assert value["body"] == raw and set(value["record_ids"]) == {existing["id"], *result["created"]}
    switch(admin, temporary_learner, False)
    assert data(post(client, path, command, key)) == result
    error(post(client, path, command), 409, "FEATURE_DISABLED")


def test_timer_month_boundary(client, admin, at, temporary_learner, monthly, monkeypatch):
    at("2020-12-31 23:45")
    session = study.start(client, monthly["py.files"])
    at("2020-12-31 23:55")
    held = study.transition(client, session, "hold")
    switch(admin, temporary_learner)
    at("2021-01-01 00:10")
    resumed = study.transition(client, held, "resume", segment_sec=600)
    assert resumed["elapsed_sec"] == 600
    at("2021-01-01 00:15")
    legacy = f"{SESSIONS}/{session['id']}/finish"
    old = {"version": resumed["version"], "result": "completed"}
    error(post(client, legacy, old), 409, "CLIENT_UPGRADE_REQUIRED")
    error(post(client, legacy, dict(old, result="partial")), 409, "CLIENT_UPGRADE_REQUIRED")
    path = f"{TIMER}/{session['id']}/finish"
    cmd = {**INTENT, "version": resumed["version"], "duration_mode": "measured"}
    key = str(uuid4())
    saved = with_fault(client, path, cmd, key, 201, monkeypatch)
    assert saved["result"] is None and saved["duration_sec"] == 900
    assert saved["local_day"] == "2021-01-01" and saved["session_id"] == session["id"]
    error(post(client, path, cmd), 409, "SESSION_ALREADY_SETTLED")
    error(post(client, legacy, old), 409, "SESSION_ALREADY_SETTLED")
    assert period(client, DECEMBER) == (0, 0, 0)
    assert period(client, JANUARY) == (1, 900, 0)
    with admin.begin() as db:
        uid = temporary_learner.id
        db.execute(
            text("UPDATE users SET timezone='America/Los_Angeles' WHERE id=:uid"), {"uid": uid}
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM route_nodes WHERE user_id=:uid AND checked IS NOT NULL"),
                {"uid": uid},
            )
            == 0
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM tasks WHERE user_id=:uid AND state='completed'"),
                {"uid": uid},
            )
            == 0
        )
    switch(admin, temporary_learner, False)
    at("2021-01-02 00:05")
    response = post(client, path, cmd, key)
    assert data(response, 201) == saved and response.headers["Idempotency-Replayed"] == "true"
    error(post(client, path, dict(cmd, version=1), key), 409, "IDEMPOTENCY_MISMATCH")
    assert period(client, JANUARY) == (1, 900, 0)
    item = data(client.get(f"{ACTIVITIES}/{saved['id']}"))
    assert item["result"] is None and item["duration_sec"] == 900
    error(post(client, path, cmd), 409, "FEATURE_DISABLED")
    # The account now displays Pacific time, when the original instant was
    # still in December. Portable records keep their original local settlement day.
    for dates, count in ((DECEMBER, 0), (JANUARY, 1)):
        exported = client.post(
            "/api/v1/me/exports",
            json={
                "categories": ["records"],
                "current_password": temporary_learner.password,
                **dates,
            },
        )
        assert exported.status_code == 200
        with ZipFile(io.BytesIO(exported.content)) as archive:
            rows = json.loads(archive.read("records.json"))
            assert len(rows) == count
            if count:
                assert rows[0]["id"] == saved["id"] and rows[0]["local_day"] == "2021-01-01"
                assert rows[0]["duration_sec"] == 900 and rows[0]["result"] is None


@pytest.mark.parametrize("action", ["settle", "abandon", "hold"])
def test_pending_segment_only_counts_on_settlement(
    client, admin, monthly, temporary_learner, at, action
):
    switch(admin, temporary_learner)
    at("2020-12-31 23:45")
    live = study.start(client, monthly["py.files"])
    at("2020-12-31 23:55")
    paused = study.transition(client, live, "hold")
    at("2021-01-01 00:10")
    path = f"{TIMER}/{live['id']}/finish"
    cmd = {**INTENT, "version": paused["version"]}
    error(post(client, path, cmd), 422, "VALIDATION_FAILED")
    if action == "settle":
        saved = data(post(client, path, dict(cmd, duration_sec=600)), 201)
        assert saved["result"] is None
    elif action == "abandon":
        study.transition(client, paused, "abandon")
    else:
        study.transition(client, paused, "pause", segment_sec=600)
    assert period(client, DECEMBER) == (0, 0, 0)
    assert period(client, JANUARY) == ((1, 600, 0) if action == "settle" else (0, 0, 0))


def test_shared_activity_delete_and_hidden_replay(client, admin, temporary_learner):
    study.seed_d04(client, admin, temporary_learner, shared_done=False)
    switch(admin, temporary_learner)
    with admin.connect() as db:
        task = db.scalar(
            text("""
            SELECT t.public_id FROM tasks t JOIN task_goals l ON (l.user_id,l.task_id)=(t.user_id,t.id)
            WHERE t.user_id=:uid GROUP BY t.public_id HAVING count(*)=2 LIMIT 1
        """),
            {"uid": temporary_learner.id},
        )
    assert task
    key = str(uuid4())
    body = {
        **INTENT,
        "origin_key": "shared",
        "task_id": str(task),
        "duration_sec": 900,
        "local_day": DAY,
    }
    result = data(post(client, ACTIVITIES, body, key), 201)
    assert len(result["goal_ids"]) == 2
    assert period(client, DECEMBER) == (1, 900, 0)
    for goal in result["goal_ids"]:
        assert period(client, DECEMBER, goal_id=goal) == (1, 900, 0)
    deleted = client.delete(
        f"{RECORDS}/{result['id']}", headers={**COMPAT, **headers(etag=result["etag"])}
    )
    assert deleted.status_code == 204
    error(post(client, ACTIVITIES, body, key), 404, "NOT_FOUND")
    error(post(client, ACTIVITIES, body), 409, "RECORD_DELETED")
    assert period(client, DECEMBER) == (0, 0, 0)
    impact = data(
        client.get("/api/v1/deletion-impact", params={"kind": "record", "id": result["id"]})
    )
    restore = f"/api/v1/recycle-bin/record/{result['id']}/decisions"
    command = {"decision": "restore", "version": impact["version"]}
    request_headers = {**COMPAT, **headers(etag=impact["impact_etag"])}
    data(client.post(restore, json=command, headers=request_headers))
    assert (
        client.post(restore, json=command, headers=request_headers).headers["idempotency-replayed"]
        == "true"
    )
    assert period(client, DECEMBER) == (1, 900, 0)
    assert all(period(client, DECEMBER, goal_id=g) == (1, 900, 0) for g in result["goal_ids"])
    assert data(client.get(f"{ACTIVITIES}/{result['id']}"))["result"] is None
