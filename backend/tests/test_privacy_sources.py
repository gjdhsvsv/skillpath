"""F50/F51: exports must follow the actual source of feedback and copied positions."""

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from zipfile import ZipFile

import test_position_scope as scope
import test_privacy as privacy
from test_journals import DIFFICULTIES
from test_record_updates import edit, progress
from test_study import API, data, error, finish, headers, post, start, transition

from app import privacy as privacy_api
from app import study_sessions
from app.auth import lock_current

personal = privacy.personal
lesson = scope.lesson


def exported(client, user, category):
    response = client.post(
        f"{API}/me/exports",
        json={"categories": [category], "current_password": user.password},
    )
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as bundle:
        if category == "sessions":
            rows = list(
                csv.DictReader(io.StringIO(bundle.read("sessions.csv").decode("utf-8-sig")))
            )
        else:
            rows = json.loads(bundle.read("difficulties.json"))
        assert json.loads(bundle.read("manifest.json"))["counts"][category] == len(rows)
        return {row["id"]: row for row in rows}


def test_export_hides_session_only_feedback_until_its_record_is_restored(client, personal, lesson):
    task, _ = lesson
    previous = scope.partial(client, task)
    independent = scope.report(client, previous, "environment")
    running = start(client, task)
    body = {
        "session_id": running["id"],
        "category": "practice",
        "description": "合成反馈：选择工作表时卡住",
        "review_auth_rev": 0,
    }
    issue = data(post(client, DIFFICULTIES, body), 201)
    assert issue["record_id"] is None
    record = finish(client, running, "partial", duration_sec=90)
    path = f"{DIFFICULTIES}/{issue['id']}"
    error(
        client.patch(path, json={"record_id": previous["id"]}, headers=headers(etag=issue["etag"])),
        409,
        "RECORD_MISMATCH",
    )
    assert data(client.get(path))["record_id"] is None
    moved = privacy.move(client, "record", record["id"])
    live = start(client, task)
    current = data(
        post(client, DIFFICULTIES, {**body, "session_id": live["id"], "description": "进行中"}),
        201,
    )
    rows = exported(client, personal, "difficulties")
    assert set(rows) == {independent["id"], current["id"]}
    assert all(row["description"] != body["description"] for row in rows.values())

    restore = f"{API}/recycle-bin/record/{record['id']}/decisions"
    data(post(client, restore, {"version": moved["version"], "decision": "restore"}))
    restored = exported(client, personal, "difficulties")
    assert restored[issue["id"]]["description"] == body["description"]
    assert restored[issue["id"]]["record_id"] is None


def test_purge_removes_only_the_abandoned_copy_from_the_actual_source(client, personal, lesson):
    task, _ = lesson
    source = scope.partial(client, task)
    inherited = transition(client, start(client, task), "abandon")
    reentered = transition(client, start(client, task), "abandon", position=scope.POSITION)
    edited = transition(client, start(client, task), "position", position="自己写的位置")
    written = transition(client, edited, "abandon")
    newer = scope.partial(client, task)
    other = transition(client, start(client, task), "abandon")
    moved = privacy.move(client, "record", source["id"])
    before = exported(client, personal, "sessions")
    assert before[inherited["id"]]["position"] == scope.POSITION
    assert before[inherited["id"]]["state"] == "abandoned"

    scope.purge(client, personal, source, moved)
    after = exported(client, personal, "sessions")
    assert after[inherited["id"]] == {**before[inherited["id"]], "position": ""}
    assert progress(client, inherited) == (None, inherited["version"] + 1)
    for sid in (reentered["id"], written["id"], newer["session_id"], other["id"]):
        assert after[sid] == before[sid] and after[sid]["position"]


def test_source_correction_preserves_abandoned_snapshot_until_purge(client, personal, lesson):
    task, _ = lesson
    source = scope.partial(client, task)
    paused = transition(client, start(client, task), "pause")
    abandoned = transition(client, paused, "abandon")
    corrected = edit(client, source, position="更正后的来源位置")
    assert progress(client, abandoned) == (scope.POSITION, abandoned["version"])
    scope.purge(client, personal, corrected)
    assert progress(client, abandoned) == (None, abandoned["version"] + 1)
    assert exported(client, personal, "sessions")[abandoned["id"]]["position"] == ""


def test_restore_waiting_on_start_cannot_hide_the_inherited_source(
    client, personal, lesson, monkeypatch
):
    task, _ = lesson
    first = scope.partial(client, task, "第 1 步")
    second = scope.partial(client, task, "第 2 步")
    moved = privacy.move(client, "record", second["id"])
    path = f"{API}/recycle-bin/record/{second['id']}/decisions"
    body = {"decision": "restore", "version": moved["version"]}
    key = headers()
    locked, restoring = Event(), Event()

    def hold_start(db, request, current):
        lock_current(db, request, current)
        locked.set()
        assert restoring.wait(5)

    def wait_for_start(db, request, current):
        # Authentication has already started this transaction. Let the session
        # select its position and set started_at while it still owns the lock.
        restoring.set()
        lock_current(db, request, current)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(study_sessions, "lock_current", hold_start)
        patch.setattr(privacy_api, "lock_current", wait_for_start)
        pending = pool.submit(start, client, task)
        assert locked.wait(5)
        restored = data(client.post(path, json=body, headers=key))
        running = pending.result(timeout=5)

    assert running["position"] == first["position"]
    replay = client.post(path, json=body, headers=key)
    assert replay.headers["idempotency-replayed"] == "true" and data(replay) == restored
    scope.purge(client, personal, first)
    assert progress(client, running) == (None, running["version"] + 1)
    assert data(client.get(f"{API}/records/{second['id']}"))["position"] == second["position"]
