"""R2 shared calendar: immutable reservations, live goal links and logged time."""

from datetime import date, timedelta
from uuid import uuid4

import test_s6_calendar as weeks
import test_s6_shared as shared
from sqlalchemy import text
from test_calendar_m6 import confirm, lock, propose
from test_goals import GOAL, GOALS, data, headers, login
from test_plans import calendar, plans
from test_privacy import move
from test_s1_routes import save

from app.s1 import configure

pilot = shared.pilot
other = shared.other
d04 = weeks.d04


def setup_pair(client):
    a, b, x, y = shared.pair(client)
    change = weeks.change(calendar(client), weekly_min=300)
    cal = data(weeks.choose(client, change, weeks.inspect(client, change)))
    first = confirm(client, propose(client, cal))
    slot = next(e for e in first["items"] if e["task_id"] == x["task_id"])
    assert slot["minutes"] == 12 and not slot["locked"]
    locked = confirm(client, propose(client, calendar(client), lock_changes=[lock(slot)]))
    assert locked["scheduled_min"] == first["scheduled_min"]
    return a, b, x, y, first


def rename(client, gid, name):
    path = f"{GOALS}/{gid}"
    tag = client.get(path).headers["etag"]
    return data(client.patch(path, json={"title": name}, headers=headers(match=tag)))


def log(client, task, seconds, day):
    body = {
        "intent": "record_only",
        "task_id": task,
        "origin_key": str(uuid4()),
        "title": "读表",
        "local_day": day,
        "duration_sec": seconds,
    }
    return data(shared.post(client, "/api/v2/activities", body), 201)


def test_marks_rename_pause_and_immutable_history(client, pilot, admin):
    a, b, x, y, first = setup_pair(client)
    tid = x["task_id"]
    initial = calendar(client)
    current = initial["current"]

    def marks(one, two, done=False):
        before = weeks.snapshot(admin, pilot.id)
        view = calendar(client)
        assert weeks.snapshot(admin, pilot.id) == before
        assert view["current"]["id"] == current["id"]
        assert view["current"]["scheduled_min"] == current["scheduled_min"]
        (entry,) = (r for r in view["current"]["items"] if r["task_id"] == tid)
        assert entry["locked"] and entry["completed"] is done and entry["minutes"] == 12
        links = {r["goal_id"]: r for r in view["task_progress"][tid]["goals"]}
        assert set(links) == {a, b} and [links[a]["mark"], links[b]["mark"]] == [one, two]
        (old,) = plans(client, view, "history")
        assert old["items"] == first["items"] and "task_progress" not in old
        return links

    marks("unchecked", "unchecked")
    data(shared.decide(client, a, x, True))
    marks("checked", "unchecked")
    rename(client, b, GOAL["title"])
    both = marks("checked", "unchecked")
    assert both[a]["title"] == both[b]["title"] == GOAL["title"]
    rename(client, a, "新月报")
    assert marks("checked", "unchecked")[a]["title"] == "新月报"
    shared.change(client, b, "pause")
    assert marks("checked", "unchecked", True)[b]["state"] == "paused"
    shared.change(client, b, "resume")
    marks("checked", "unchecked")
    data(shared.decide(client, a, x, False))
    marks("unchecked", "unchecked")
    cmd, _ = shared.preview(client, a, x)
    data(shared.post(client, shared.endpoint(a, x), cmd))
    marks("checked", "checked", True)
    data(shared.decide(client, b, y, False))
    with admin.begin() as db:
        configure(db, pilot.id, write=False)
    marks("checked", "unchecked")


def test_logged_once_same_length_later_member_and_rollback(client, pilot, other, admin):
    a, b, x, y, _ = setup_pair(client)
    tid = x["task_id"]
    cal = calendar(client)
    day = cal["today"]

    def info():
        view = calendar(client)
        assert view["current"] == cal["current"]
        progress = view["task_progress"][tid]
        return progress["logged"], {g["goal_id"]: g["logged"] for g in progress["goals"]}

    first = log(client, tid, 900, day)
    total, by_goal = info()
    assert total == {"actual_sec": 900, "estimated_sec": None, "unknown": 0, "records": 1}
    assert by_goal == {a: total, b: total}
    single = data(client.get("/api/v2/history/summary", params={"start": day, "end": day}))[
        "selected"
    ]
    assert single["duration_sec"] == 900 and single["record_count"] == 1
    last_week = (date.fromisoformat(cal["week_start"]) - timedelta(days=1)).isoformat()
    log(client, tid, 100, last_week)
    c = data(shared.post(client, GOALS, {**GOAL, "title": "另一份月报"}), 201)["id"]
    assert shared.read(save(client, c))["task_id"] == tid
    assert info()[1][c]["records"] == 0
    shared.change(client, b, "pause")
    log(client, tid, 900, day)
    shared.change(client, b, "resume")
    total, by_goal = info()
    assert [total["actual_sec"], *(by_goal[g]["actual_sec"] for g in [a, b, c])] == [
        1800,
        1800,
        900,
        900,
    ]
    trash = move(client, "record", first["id"])
    assert info()[0]["actual_sec"] == 900 and info()[1][b]["records"] == 0
    shared.restore_record(client, first["id"], trash)
    assert info()[0]["actual_sec"] == 1800
    with admin.begin() as db:
        configure(db, other.id, write=True)
    login(client, other.login())
    assert calendar(client)["task_progress"] == {}
    assert client.get("/api/v1/plans/" + cal["current"]["id"]).status_code == 404


def test_unknown_zero_estimate_and_ordinary_record_do_not_grant_checks(client, pilot, admin):
    _, _, x, _, _ = setup_pair(client)
    tid = x["task_id"]
    day = calendar(client)["today"]
    log(client, tid, None, day)
    row = calendar(client)["task_progress"][tid]
    assert row["logged"] == {"actual_sec": None, "estimated_sec": None, "records": 1, "unknown": 1}
    log(client, tid, 0, day)
    record = log(client, tid, 300, day)
    with admin.begin() as db:
        db.execute(
            text(
                "UPDATE study_records SET duration_mode='estimated' WHERE user_id=:u AND public_id=:r"
            ),
            {"u": pilot.id, "r": record["id"]},
        )
    row = calendar(client)["task_progress"][tid]
    assert row["logged"] == {"actual_sec": 0, "estimated_sec": 300, "records": 3, "unknown": 1}
    assert all(g["mark"] == "unchecked" for g in row["goals"])


def test_unmapped_legacy_does_not_imply_a_goal_mark(client, d04):
    shared_task = next(
        row for row in d04["current"]["items"] if row["completed"] and len(row["goal_titles"]) > 1
    )
    links = d04["task_progress"][shared_task["task_id"]]["goals"]
    assert len(links) == 2 and all(g["mark"] == "unknown" for g in links)
    assert d04["current"] == plans(client, d04, "current")[0]
