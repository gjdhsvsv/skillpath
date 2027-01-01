"""Position inheritance through real session, correction and recycle routes on skillpath_test."""

from datetime import UTC, datetime, timedelta

import pytest
import test_privacy as privacy
from sqlalchemy import text
from test_journals import DIFFICULTIES, JOURNALS, decisions, extract, journal
from test_library_switch import RESOURCES, compare, confirm, stage
from test_record_updates import edit, progress
from test_study import API, RECORDS, SESSIONS, data, finish, post, start, transition

from app import study_sessions

personal = privacy.personal
POSITION = "第 3 步"


@pytest.fixture
def lesson(client, admin, personal):
    course = data(client.get(RESOURCES + "/pandas-api"))
    course["items"] = [item for item in course["items"] if item["id"] == "read-excel"]
    with admin.begin() as db:
        route, (task,) = stage(db, personal.id, course)
    return task, route


def partial(client, task, position: str | None = POSITION):
    return finish(client, start(client, task), "partial", duration_sec=60, position=position)


def purge(client, personal, record, moved=None):
    item = moved or privacy.move(client, "record", record["id"])
    path = f"{API}/recycle-bin/record/{record['id']}/decisions"
    response = post(client, path, privacy.erase(personal, item["version"]))
    assert response.status_code == 204
    assert client.get(f"{RECORDS}/{record['id']}").status_code == 404


def report(client, record, category):
    body = {"record_id": record["id"], "category": category, "review_auth_rev": 0}
    return data(post(client, DIFFICULTIES, body), 201)


@pytest.mark.parametrize("source", ["manual", "journal"])
def test_same_task_chapter_and_text_do_not_make_supplements_position_sources(
    client, personal, lesson, source
):
    task, _ = lesson
    original = partial(client, task)
    issue = report(client, original, "environment")
    paused = transition(client, start(client, task), "pause")
    assert paused["position"] == POSITION
    activity = {
        "task_id": task,
        "item_id": original["item_id"],
        "local_day": original["local_day"],
        "duration_sec": 120,
        "position": POSITION,
    }
    if source == "manual":
        extra = data(post(client, RECORDS, {**activity, "origin_key": "paper"}), 201)
    else:
        entry = journal(client, original["local_day"], "阅读讲义两分钟。")
        preview = data(extract(client, entry))
        (candidate,) = preview["items"]
        create = {"item_id": candidate["item_id"], "decision": "create", "activity": activity}
        path = f"{JOURNALS}/{entry['id']}/extraction-decisions"
        (rid,) = data(post(client, path, decisions(preview, create)))["created"]
        extra = data(client.get(f"{RECORDS}/{rid}"))
    assert extra["source"] == source and extra["session_id"] is None
    extra = edit(client, extra, position="补录更正")
    extra = edit(client, extra, position=POSITION)
    extra_issue = report(client, extra, "practice")
    purge(client, personal, extra)
    assert progress(client, paused) == (POSITION, paused["version"])
    assert data(client.get(f"{DIFFICULTIES}/{issue['id']}"))["record_id"] == original["id"]
    assert client.get(f"{DIFFICULTIES}/{extra_issue['id']}").status_code == 404
    edit(client, original, position="第 4 步")
    assert progress(client, paused) == ("第 4 步", paused["version"] + 1)


def test_null_position_on_previous_chapter_is_not_an_inheritance_link(client, lesson):
    task, route = lesson
    old = partial(client, task, None)
    replacement = data(client.get(RESOURCES + "/pandas-start"))
    preview = data(compare(client, replacement, route))
    data(confirm(client, replacement, route, preview), 201)
    running = start(client, task)
    assert old["item_id"] != running["material"]["item_id"]
    assert old["position"] is running["position"] is None
    assert edit(client, old, position=POSITION)["position"] == POSITION
    assert progress(client, running) == (None, running["version"])


@pytest.mark.parametrize("newer_in_bin_at_start", [False, True])
def test_purge_checks_which_equal_position_was_visible_at_start(
    client, personal, lesson, newer_in_bin_at_start
):
    task, _ = lesson
    first, second = partial(client, task), partial(client, task)
    source, other = (first, second) if newer_in_bin_at_start else (second, first)
    moved = privacy.move(client, "record", other["id"]) if newer_in_bin_at_start else None
    running = start(client, task)
    assert running["position"] == POSITION
    purge(client, personal, other, moved)
    assert progress(client, running) == (POSITION, running["version"])
    edit(client, source, position="下一步")
    assert progress(client, running) == ("下一步", running["version"] + 1)


@pytest.mark.parametrize("restore_before_start", [False, True])
def test_restore_time_determines_which_record_was_inherited(client, lesson, restore_before_start):
    task, _ = lesson
    first, second = partial(client, task), partial(client, task)
    moved = privacy.move(client, "record", second["id"])
    path = f"{API}/recycle-bin/record/{second['id']}/decisions"
    running = None if restore_before_start else start(client, task)
    data(post(client, path, {"decision": "restore", "version": moved["version"]}))
    if running is None:
        running = start(client, task)
    restored = data(client.get(f"{RECORDS}/{second['id']}"))
    source, other = (restored, first) if restore_before_start else (first, restored)
    edit(client, other, position="未继承的位置")
    assert progress(client, running) == (POSITION, running["version"])
    edit(client, source, position="实际继承的位置")
    assert progress(client, running) == ("实际继承的位置", running["version"] + 1)


@pytest.mark.parametrize("restore_first", [True, False])
def test_database_order_decides_visibility_despite_app_clock_skew(
    client, admin, lesson, monkeypatch, restore_first
):
    task, _ = lesson
    clock = datetime.now(UTC) - timedelta(minutes=2)
    monkeypatch.setattr(study_sessions, "now_utc", lambda: clock)
    first = partial(client, task)
    clock += timedelta(seconds=1)
    second = partial(client, task)
    moved = privacy.move(client, "record", second["id"])
    path = f"{API}/recycle-bin/record/{second['id']}/decisions"
    # App time falls between deletion and restoration, or after both,
    # independently of the real order of the two serialized API writes.
    with admin.connect() as db:
        clock = db.scalar(text("SELECT clock_timestamp()"))
    if not restore_first:
        clock += timedelta(minutes=2)
    running = None if restore_first else start(client, task)
    data(post(client, path, {"decision": "restore", "version": moved["version"]}))
    if running is None:
        running = start(client, task)
    restored = data(client.get(f"{RECORDS}/{second['id']}"))
    source, other = (restored, first) if restore_first else (first, restored)
    # A second start request reuses this session. It must not change its source.
    assert start(client, task, 200)["id"] == running["id"]
    edit(client, other, position="另一条记录")
    assert progress(client, running) == (POSITION, running["version"])
    edit(client, source, position="继承来源")
    assert progress(client, running) == ("继承来源", running["version"] + 1)


def test_purging_actual_source_detaches_session_from_older_null_record(client, personal, lesson):
    task, _ = lesson
    older = partial(client, task, None)
    source = partial(client, task)
    paused = transition(client, start(client, task), "pause")
    purge(client, personal, source)
    assert progress(client, paused) == (None, paused["version"] + 1)
    edit(client, older, position="较旧位置")
    assert progress(client, paused) == (None, paused["version"] + 1)


def test_purge_keeps_session_position_reentered_by_learner(client, personal, lesson):
    task, _ = lesson
    source = partial(client, task)
    paused = transition(client, start(client, task), "pause", position=POSITION)
    purge(client, personal, source)
    assert progress(client, paused) == (POSITION, paused["version"])


def test_review_source_only_clears_its_own_unedited_position(client, personal, lesson):
    task, _ = lesson
    original = partial(client, task)
    issue = report(client, original, "knowledge")
    body = {"recommendation_id": issue["id"]}
    first = data(post(client, SESSIONS, body), 201)
    review = finish(client, first, "partial", duration_sec=30, position=POSITION)
    main = transition(client, start(client, task), "pause")
    active = data(post(client, SESSIONS, body), 201)
    assert active["position"] == main["position"] == POSITION
    purge(client, personal, review)
    assert progress(client, main) == (POSITION, main["version"])
    assert progress(client, active) == (None, active["version"] + 1)
    assert data(client.get(f"{DIFFICULTIES}/{issue['id']}"))["state"] == "open"
