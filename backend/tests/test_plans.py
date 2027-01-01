"""M3 API checks. Only fixture setup uses the isolated test database directly."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from threading import Barrier
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from app.seed import DEMO, add_example_goals

API = "/api/v1"
SESSION = f"{API}/auth/session"
CALENDAR = f"{API}/calendar"
RULES = f"{CALENDAR}/rules"
PLANS = f"{API}/plans"
PREVIEWS = f"{PLANS}/previews"
MONDAY = "2026-12-21"
NEXT_WEEK = "2026-12-28"


def data(response, status=200):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["trace_id"] == response.headers["x-request-id"]
    return body["data"]


def check_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def login(client, learner):
    if "X-CSRF-Token" in client.headers:
        assert client.delete(SESSION).status_code == 204
        client.headers.pop("X-CSRF-Token")
        client.cookies.clear()
    session = data(client.post(SESSION, json=learner.login()))
    client.headers["X-CSRF-Token"] = session["csrf_token"]


@pytest.fixture
def d04(client, admin, temporary_learner):
    with admin.begin() as db:
        add_example_goals(db, temporary_learner.id, json.loads(DEMO.read_text(encoding="utf8")))
    login(client, temporary_learner)
    return calendar(client)


def calendar(client, monday=None):
    if monday is None:
        return data(client.get(CALENDAR))
    sunday = date.fromisoformat(monday) + timedelta(days=6)
    params = {"start_day": monday, "end_day": sunday.isoformat()}
    return data(client.get(CALENDAR, params=params))


def plans(client, cal, view):
    result = data(client.get(PLANS, params={"week_start": cal["week_start"], "view": view}))
    assert result["input_revision"] == cal["input_revision"]
    return result["plans"]


def slot(day, start=1140, end=1200):
    return {"weekday": day, "start_min": start, "end_min": end}


def post(client, url, body, key=None):
    return client.post(url, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def rules_body(cal, slots, scope="once"):
    return {
        "week_start": cal["week_start"],
        "input_revision": cal["input_revision"],
        "scope": scope,
        "slots": slots,
    }


def change(client, cal, slots, scope="once"):
    updated = data(post(client, RULES, rules_body(cal, slots, scope)), 201)
    assert updated["input_revision"] > cal["input_revision"]
    return updated


def preview_body(cal):
    return {
        "week_start": cal["week_start"],
        "base_plan_id": cal["current"]["id"] if cal["current"] else None,
        "input_revision": cal["input_revision"],
    }


def preview(client, cal):
    body = preview_body(cal)
    candidate = data(post(client, PREVIEWS, body), 201)
    assert candidate["status"] == "candidate"
    assert {key: candidate[key] for key in body} == body
    assert candidate["strategy"] in {"initial", "local", "week"}
    return candidate


def decision(plan, action="confirm"):
    return f"{PLANS}/{plan['id']}/decisions", {
        "decision": action,
        "base_plan_id": plan["base_plan_id"],
        "input_revision": plan["input_revision"],
    }


def check_d04_preview(candidate, original):
    assert not candidate["conflicts"]
    assert (candidate["available_min"], candidate["cap_min"], candidate["scheduled_min"]) == (
        240,
        192,
        180,
    )
    old = {item["task_id"]: item for item in original["items"]}
    items = candidate["items"]
    assert len({UUID(item["task_id"]) for item in items}) == len(items) == len(old) == 5
    assert {item["task_id"] for item in items} == old.keys()
    entries = {item["title"]: item for item in items}
    shared, locked = entries["读取表格"], entries["写入工作表"]
    assert set(shared["goal_titles"]) == {"分析销售数据", "合并 Excel 月报"}
    assert shared["completed"] and shared["minutes"] == 30
    assert locked["locked"] and locked["minutes"] == 45
    assert (shared["day"], shared["start_min"]) == (MONDAY, 1140)
    assert (locked["day"], locked["start_min"]) == ("2026-12-23", 1140)
    assert shared["change"] == locked["change"] == "retained"

    # Either branch can be deferred. Check actual reservations and dependencies.
    occupied = set()
    for item in items:
        before = old[item["task_id"]]
        previous = (before["day"], before["start_min"])
        assert (item["old_day"], item["old_start_min"]) == previous
        assert item["minutes"] == before["minutes"]
        assert item["reason"].strip()
        if item["change"] == "unplaced":
            assert item["day"] is item["start_min"] is None
            continue
        position = (item["day"], item["start_min"])
        assert item["change"] == ("retained" if position == previous else "moved")
        assert item["day"] in {"2026-12-21", "2026-12-23", "2026-12-24", "2026-12-25"}
        start = item["start_min"]
        assert 1140 <= start < start + item["minutes"] <= 1200
        block = {(item["day"], minute) for minute in range(start, start + item["minutes"])}
        assert occupied.isdisjoint(block)
        occupied.update(block)
    assert len(occupied) == candidate["scheduled_min"]
    for parent, child in (("筛选数据", "分组汇总"), ("写入工作表", "批量导出")):
        if entries[child]["day"] is not None:
            assert entries[parent]["day"] and entries[parent]["day"] < entries[child]["day"]
    for item in items:
        if item["change"] == "unplaced":
            assert item["deadline_impact"], (item["title"], item["reason"])


def test_d04_reject_preview_again_confirm_and_refresh_history(client, d04):
    assert d04["sample_clock"] and d04["timezone"] == "Asia/Shanghai"
    assert d04["week_start"] == MONDAY and d04["today"] == "2026-12-22"
    assert d04["now_min"] == 1440 + 18 * 60
    assert d04["available_min"] == 300 and d04["cap_min"] == 240
    assert not d04["conflicts"] and d04["slots"] == [slot(i) for i in range(1, 6)]
    original = d04["current"]
    assert original["status"] == "current" and original["scheduled_min"] == 240
    changed = change(client, d04, [slot(2)])
    assert changed["current"] == original and changed["conflicts"]
    assert changed["available_min"] == 240 and changed["cap_min"] == 192
    assert changed["cancelled"] == [slot(2)]
    assert changed["slots"] == [slot(i) for i in (1, 3, 4, 5)]

    first = preview(client, changed)
    assert data(client.get(f"{PLANS}/{first['id']}")) == first
    assert calendar(client) == changed
    rejected = data(post(client, *decision(first, "reject")))
    assert rejected["id"] == first["id"] and rejected["status"] == "rejected"
    assert data(client.get(f"{PLANS}/{first['id']}")) == rejected
    refreshed = calendar(client, MONDAY)
    assert refreshed == changed and plans(client, refreshed, "current") == [original]
    assert post(client, *decision(first)).status_code == 409

    second = preview(client, refreshed)
    assert second["id"] != first["id"]
    confirmed = data(post(client, *decision(second)))
    assert confirmed["id"] == second["id"] and confirmed["status"] == "current"
    assert confirmed["version_no"] > original["version_no"]
    assert confirmed["items"] == second["items"]
    final = calendar(client)
    assert final["input_revision"] > refreshed["input_revision"]
    assert final["current"] == confirmed and not final["conflicts"]
    assert final["cancelled"] == [slot(2)]
    assert plans(client, final, "current") == [confirmed]
    history = plans(client, final, "history")
    assert len(history) == 1 and history[0]["status"] == "history"
    assert history[0]["id"] == original["id"] and history[0]["items"] == original["items"]
    assert data(client.get(f"{PLANS}/{original['id']}")) == history[0]
    check_d04_preview(first, original)
    check_d04_preview(second, original)


def test_two_windows_confirm_same_base_only_once(client, d04):
    changed = change(client, d04, [slot(2)])
    candidates = [preview(client, changed), preview(client, changed)]
    assert candidates[0]["id"] != candidates[1]["id"]
    start = Barrier(2, timeout=5)

    def confirm(candidate):
        start.wait()
        return post(client, *decision(candidate))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(confirm, candidates))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    current = data(responses[winner])
    assert current["id"] == candidates[winner]["id"]
    check_error(responses[1 - winner], 409, "PLAN_STALE")
    refreshed = calendar(client)
    assert refreshed["current"] == current and plans(client, refreshed, "current") == [current]
    assert [p["id"] for p in plans(client, refreshed, "history")] == [d04["current"]["id"]]
    old_base = {**preview_body(refreshed), "base_plan_id": d04["current"]["id"]}
    check_error(post(client, PREVIEWS, old_base), 409, "PLAN_STALE")
    assert calendar(client) == refreshed
    check_d04_preview(current, d04["current"])


def test_calendar_edit_invalidates_old_writes_and_candidate(client, d04):
    first = change(client, d04, [slot(2)])
    stale = preview(client, first)
    latest = change(client, first, [])
    assert not latest["cancelled"] and latest["slots"] == d04["slots"]
    assert not latest["conflicts"]
    check_error(post(client, RULES, rules_body(first, [slot(4)])), 409, "PLAN_STALE")
    check_error(post(client, PREVIEWS, preview_body(first)), 409, "PLAN_STALE")
    path, body = decision(stale)
    check_error(post(client, path, body), 409, "PLAN_STALE")
    # A new revision on the wire must not rebase an old candidate.
    forged = {**body, "input_revision": latest["input_revision"]}
    check_error(post(client, path, forged), 409, "PLAN_STALE")
    assert calendar(client) == latest
    assert latest["current"] == d04["current"] and not plans(client, latest, "history")


def test_retry_calendar_preview_and_confirmation_after_lost_responses(client, d04):
    def replay(url, body, status):
        key = str(uuid4())
        saved = data(post(client, url, body, key), status)
        retry = post(client, url, body, key)
        assert data(retry, status) == saved
        assert retry.headers["Idempotency-Replayed"] == "true"
        return saved, key

    changed, key = replay(RULES, rules_body(d04, [slot(2)]), 201)
    mismatch = post(client, RULES, rules_body(d04, [slot(3)]), key)
    check_error(mismatch, 409, "IDEMPOTENCY_MISMATCH")
    assert calendar(client) == changed
    candidate, _ = replay(PREVIEWS, preview_body(changed), 201)
    confirmed, _ = replay(*decision(candidate), 200)
    final = calendar(client)
    assert final["current"] == confirmed and confirmed["id"] == candidate["id"]
    assert plans(client, final, "current") == [confirmed]
    assert [p["id"] for p in plans(client, final, "history")] == [d04["current"]["id"]]


def test_foreign_calendar_and_plan_ids_are_private(client, d04, learners, temporary_learner):
    changed = change(client, d04, [slot(2)])
    candidate = preview(client, changed)
    login(client, learners[0])
    other = calendar(client, MONDAY)
    assert not other["sample_clock"] and other["current"] is None
    assert not other["rules"] and not other["cancelled"]
    assert not plans(client, other, "current") and not plans(client, other, "history")
    for plan in (d04["current"], candidate):
        check_error(client.get(f"{PLANS}/{plan['id']}"), 404, "NOT_FOUND")
    for action in ("confirm", "reject"):
        check_error(post(client, *decision(candidate, action)), 404, "NOT_FOUND")
    login(client, temporary_learner)
    assert calendar(client) == changed
    assert data(client.get(f"{PLANS}/{candidate['id']}")) == candidate


@pytest.mark.parametrize("endpoint", [CALENDAR, PLANS], ids=["calendar", "plans"])
def test_get_rejects_old_account_token(client, temporary_learner, learners, endpoint):
    login(client, temporary_learner)
    old_headers = {"X-CSRF-Token": client.headers["X-CSRF-Token"]}
    login(client, learners[1])
    params = {"week_start": MONDAY, "view": "current"} if endpoint == PLANS else {}
    stale = client.get(endpoint, params=params, headers=old_headers)
    check_error(stale, 403, "CSRF_INVALID")
    assert "data" not in stale.json()
    fresh = data(client.get(endpoint, params=params))
    assert fresh["plans" if endpoint == PLANS else "current"]


def test_confirmation_replay_rechecks_session_and_owner(client, d04, learners, temporary_learner):
    candidate = preview(client, change(client, d04, [slot(2)]))
    url, body = decision(candidate)
    key = str(uuid4())
    confirmed = data(post(client, url, body, key))
    saved = calendar(client)

    assert client.delete(SESSION).status_code == 204
    old_csrf = client.headers.pop("X-CSRF-Token")
    check_error(post(client, url, body, key), 401, "AUTH_REQUIRED")
    login(client, learners[1])
    other = calendar(client)
    headers = {"Idempotency-Key": key, "X-CSRF-Token": old_csrf}
    check_error(client.post(url, json=body, headers=headers), 403, "CSRF_INVALID")
    check_error(post(client, url, body, key), 404, "NOT_FOUND")
    assert calendar(client) == other

    login(client, temporary_learner)
    retry = post(client, url, body, key)
    assert data(retry) == confirmed and retry.headers["Idempotency-Replayed"] == "true"
    assert calendar(client) == saved
    assert [p["id"] for p in plans(client, saved, "history")] == [d04["current"]["id"]]


def test_replaying_preview_and_rejection_cannot_revive_an_old_candidate(client, d04):
    changed = change(client, d04, [slot(2)])
    body = preview_body(changed)
    preview_key, decision_key = str(uuid4()), str(uuid4())
    first = data(post(client, PREVIEWS, body, preview_key), 201)
    reject = decision(first, "reject")
    rejected = data(post(client, *reject, key=decision_key))
    second = preview(client, changed)
    current = data(post(client, *decision(second)))
    saved = calendar(client)
    assert saved["current"] == current and rejected["status"] == "rejected"

    replay = post(client, PREVIEWS, body, preview_key)
    assert data(replay, 201)["id"] == first["id"]
    assert replay.headers["Idempotency-Replayed"] == "true"
    retry = post(client, *reject, key=decision_key)
    assert data(retry) == rejected and retry.headers["Idempotency-Replayed"] == "true"
    changed_action = post(client, *decision(first), key=decision_key)
    check_error(changed_action, 409, "IDEMPOTENCY_MISMATCH")
    check_error(post(client, *decision(first)), 409, "PLAN_STALE")
    assert data(client.get(f"{PLANS}/{first['id']}")) == rejected
    assert calendar(client) == saved
    assert plans(client, saved, "current") == [current]
    assert [p["id"] for p in plans(client, saved, "history")] == [d04["current"]["id"]]


@pytest.mark.parametrize("days", [(3,), (1, 2, 3, 4, 5)], ids=["lock-cancelled", "zero-cap"])
def test_protected_items_survive_conflict_and_block_confirmation(client, d04, days):
    changed = change(client, d04, [slot(day) for day in days])
    assert changed["conflicts"] and changed["current"] == d04["current"]
    candidate = preview(client, changed)
    assert candidate["conflicts"] and all(reason.strip() for reason in candidate["conflicts"])
    items = {item["task_id"]: item for item in candidate["items"]}
    for old in d04["current"]["items"]:
        if old["locked"] or old["completed"]:
            kept = items[old["task_id"]]
            assert kept["change"] == "retained"
            for field in ("day", "start_min", "minutes", "completed", "locked"):
                assert kept[field] == old[field]
    if len(days) == 5:
        assert changed["available_min"] == changed["cap_min"] == 0
        assert candidate["scheduled_min"] == 75
        assert sum(item["day"] is not None for item in items.values()) == 2
    check_error(post(client, *decision(candidate)), 409, "PLAN_CONFLICT")
    assert calendar(client) == changed and not plans(client, changed, "history")


def test_real_clock_empty_calendar_union_cancellation_and_reset(client, temporary_learner):
    check_error(client.get(CALENDAR), 401, "AUTH_REQUIRED")
    login(client, temporary_learner)
    before = datetime.now(UTC)
    empty = calendar(client)
    after = datetime.now(UTC)
    zone = ZoneInfo(empty["timezone"])
    today = date.fromisoformat(empty["today"])
    assert not empty["sample_clock"]
    assert before.astimezone(zone).date() <= today <= after.astimezone(zone).date()
    monday = today - timedelta(days=today.weekday())
    assert empty["week_start"] == monday.isoformat()
    instant = datetime.combine(monday, time.min, zone) + timedelta(minutes=empty["now_min"])
    assert before - timedelta(minutes=1) <= instant <= after + timedelta(minutes=1)
    assert empty["rules"] == empty["cancelled"] == empty["slots"] == []
    assert empty["available_min"] == empty["cap_min"] == 0
    assert empty["current"] is None and not plans(client, empty, "current")

    # The two midnight endpoints touch, but belong to different days.
    weekend = [slot(6, 1410, 1440), slot(7, 0, 30)]
    raw = [slot(2), slot(2, 1170, 1230), slot(2), slot(2, 1230, 1260), *weekend]
    weekly = change(client, empty, raw, "future")
    assert weekly["slots"] == [slot(2, 1140, 1260), *weekend]
    assert (weekly["available_min"], weekly["cap_min"]) == (180, 144)
    split = change(client, weekly, [slot(2, 1170, 1200)])
    assert split["slots"] == [slot(2, 1140, 1170), slot(2, 1200, 1260), *weekend]
    assert (split["available_min"], split["cap_min"]) == (150, 120)
    assert calendar(client, empty["week_start"])["slots"] == split["slots"]
    following = calendar(client, (monday + timedelta(weeks=1)).isoformat())
    assert not following["cancelled"] and following["slots"] == weekly["slots"]
    restored = change(client, split, [])
    assert restored["slots"] == weekly["slots"] and not restored["cancelled"]
    cleared = change(client, restored, [], "future")
    assert cleared["rules"] == cleared["slots"] == [] and cleared["cap_min"] == 0
    assert not calendar(client, following["week_start"])["slots"]


def test_next_week_only_receives_unplaced_tasks_after_confirmation(client, d04):
    changed = change(client, d04, [slot(2)])
    rejected = preview(client, changed)
    assert data(post(client, *decision(rejected, "reject")))["status"] == "rejected"
    assert calendar(client)["current"] == d04["current"]
    following = calendar(client, NEXT_WEEK)
    assert following["current"] is None and not following["cancelled"]
    assert following["slots"] == d04["slots"] and following["available_min"] == 300
    # A rejected move does not free any task in the original current plan.
    after_reject = preview(client, following)
    assert not after_reject["items"] and after_reject["scheduled_min"] == 0

    replacement = preview(client, calendar(client))
    current = data(post(client, *decision(replacement)))
    assert current["status"] == "current" and current["scheduled_min"] == 180
    pending = {item["task_id"] for item in current["items"] if item["change"] == "unplaced"}
    assert len(pending) == 1
    following = calendar(client, NEXT_WEEK)
    empty = change(client, following, [], "future")
    assert not empty["slots"] and not empty["rules"]
    candidate = preview(client, empty)
    assert candidate["strategy"] == "initial" and candidate["base_plan_id"] is None
    assert candidate["available_min"] == candidate["cap_min"] == candidate["scheduled_min"] == 0
    assert {i["task_id"] for i in candidate["items"]} == pending
    for item in candidate["items"]:
        assert item["day"] is item["start_min"] is None
        assert item["change"] == "unplaced" and item["reason"].strip()
    assert calendar(client, NEXT_WEEK)["current"] is None

    # Reopening the week must not pull in this week's completed or reserved tasks.
    reopened = change(client, empty, d04["slots"], "future")
    initial = preview(client, reopened)
    assert initial["base_plan_id"] is None and not initial["conflicts"]
    assert initial["scheduled_min"] == 60
    assert {item["task_id"] for item in initial["items"]} == pending
    for item in initial["items"]:
        assert item["change"] == "added" and item["day"] >= NEXT_WEEK
        assert item["old_day"] is item["old_start_min"] is None
    confirmed = data(post(client, *decision(initial)))
    following = calendar(client, NEXT_WEEK)
    assert following["current"] == confirmed and confirmed["status"] == "current"
    assert not plans(client, following, "history")
    this_week = calendar(client)
    assert this_week["current"] == current
    assert this_week["cancelled"] == [slot(2)] and this_week["slots"] == changed["slots"]


def test_old_rules_key_cannot_replay_a_superseded_calendar(client, d04):
    key = str(uuid4())
    body = rules_body(d04, [slot(2)])
    first = data(post(client, RULES, body, key), 201)
    latest = change(client, first, [slot(2), slot(5)])
    retry = post(client, RULES, body, key)
    assert calendar(client) == latest
    check_error(retry, 409, "PLAN_STALE")


def reserve_thursday_prerequisite(client, d04):
    changed = change(client, d04, [slot(2), slot(5)])
    candidate = preview(client, changed)
    assert not candidate["conflicts"]
    current = data(post(client, *decision(candidate)))
    entries = {i["title"]: i for i in current["items"]}
    assert entries["筛选数据"]["day"] == "2026-12-24"
    assert entries["分组汇总"]["change"] == "unplaced"
    return entries["分组汇总"]["task_id"]


def test_cannot_remove_prerequisite_of_next_weeks_current_plan(client, d04):
    t4 = reserve_thursday_prerequisite(client, d04)
    following = preview(client, calendar(client, NEXT_WEEK))
    booked = data(post(client, *decision(following)))
    assert any(i["task_id"] == t4 and i["day"] for i in booked["items"])

    changed = change(client, calendar(client), [slot(2), slot(4), slot(5)])
    blocked = preview(client, changed)
    response = post(client, *decision(blocked))
    this_week = calendar(client)["current"]
    next_week = calendar(client, NEXT_WEEK)["current"]
    assert (bool(blocked["conflicts"]), response.status_code) == (True, 409), {
        "T2": [i["day"] for i in this_week["items"] if i["title"] == "筛选数据"],
        "T4": [i["day"] for i in next_week["items"] if i["task_id"] == t4],
    }
    check_error(response, 409, "PLAN_CONFLICT")
    explanation = " ".join(blocked["conflicts"])
    assert any(word in explanation for word in ("前置", "依赖", "筛选数据", "分组汇总"))
    assert this_week == changed["current"]
    assert next_week == booked


def test_cancelled_prior_slot_cannot_satisfy_next_weeks_dependency(client, d04):
    t4 = reserve_thursday_prerequisite(client, d04)
    changed = change(client, calendar(client), [slot(2), slot(4), slot(5)])
    assert changed["conflicts"]
    following = preview(client, calendar(client, NEXT_WEEK))
    dependent = next((i for i in following["items"] if i["task_id"] == t4), None)
    if dependent is not None and dependent["day"] is not None:
        response = post(client, *decision(following))
        check_error(response, 409, "PLAN_CONFLICT")
        assert calendar(client, NEXT_WEEK)["current"] is None
    elif dependent is not None:
        assert dependent["change"] == "unplaced" and dependent["reason"].strip()
    assert calendar(client)["current"] == changed["current"]


@pytest.fixture
def monthly_weeks(client, temporary_learner):
    login(client, temporary_learner)
    goal = {
        "title": "合并 Excel 月报",
        "kind": "project",
        "domain_id": "python",
        "criteria": "核对金额",
        "template_id": "excel-monthly",
    }
    created = data(post(client, f"{API}/goals", goal), 201)
    url = f"{API}/goals/{created['id']}"
    options = {"goal_version": created["version"], "known_topic_ids": [], "language": "any"}
    draft = data(client.post(f"{url}/route-previews", json=options))
    body = {"input_revision": draft["input_revision"], "selected_resources": {}}
    data(post(client, f"{url}/routes", body), 201)

    today = calendar(client)
    assert not today["sample_clock"]
    monday = date.fromisoformat(today["week_start"]) + timedelta(weeks=1)
    first, second = monday.isoformat(), (monday + timedelta(weeks=1)).isoformat()
    slots = [slot(1, 1140, 1170), slot(2, 1140, 1170)]
    weekly = change(client, calendar(client, first), slots, "future")
    assert (weekly["available_min"], weekly["cap_min"]) == (60, 48)
    booked = data(post(client, *decision(preview(client, weekly))))
    days = {item["title"]: item["day"] for item in booked["items"]}
    assert days["读取 Excel"] == first
    assert days["统一表头"] == (monday + timedelta(days=1)).isoformat()
    assert days["按列名筛选"] is None
    # Control: with both earlier days intact the second week can start with selection.
    following = preview(client, calendar(client, second))
    assert not following["conflicts"]
    assert any(i["title"] == "按列名筛选" and i["day"] for i in following["items"])
    return first, second, following


def test_transitive_prerequisite_after_rejected_reschedule(client, monthly_weeks):
    first, second, _ = monthly_weeks
    original = calendar(client, first)
    changed = change(client, original, [slot(1, 1140, 1170)])
    assert changed["slots"] == [slot(2, 1140, 1170)] and changed["conflicts"]
    rejected = data(post(client, *decision(preview(client, changed), "reject")))
    assert rejected["status"] == "rejected"
    refreshed = calendar(client, first)
    assert refreshed["current"] == original["current"] and refreshed["slots"] == changed["slots"]

    # Tuesday's rename slot still exists, but Monday's required Excel read is invalid.
    next_week = calendar(client, second)
    assert next_week["slots"] == original["slots"] and not next_week["cancelled"]
    following = preview(client, next_week)
    downstream = {"按列名筛选", "纵向合并", "核对汇总", "写出工作表"}
    waiting = {i["title"] for i in following["items"] if i["change"] == "unplaced" and not i["day"]}
    assert downstream <= waiting
    assert following["scheduled_min"] == 0
    assert calendar(client, second)["current"] is None


def test_transitive_prerequisite_warning_on_confirmed_next_week(client, monthly_weeks):
    first, second, following = monthly_weeks
    booked = data(post(client, *decision(following)))
    before = calendar(client, second)
    assert not before["conflicts"]
    changed = change(client, calendar(client, first), [slot(1, 1140, 1170)])
    assert changed["slots"] == [slot(2, 1140, 1170)] and changed["conflicts"]
    refreshed = calendar(client, second)
    assert refreshed["current"] == booked
    assert refreshed["slots"] == before["slots"] and not refreshed["cancelled"]
    assert any("前置" in reason or "依赖" in reason for reason in refreshed["conflicts"])


def test_invalid_slots_and_read_only_past_leave_calendar_unchanged(client, d04):
    for invalid in (
        slot(0),
        slot(8),
        slot(2, 1141, 1200),
        slot(2, 1140, 1199),
        slot(2, 1200, 1200),
        slot(2, 1200, 1140),
        slot(2, -30, 60),
        slot(2, 1410, 1470),
    ):
        body = rules_body(d04, [slot(4), invalid], "future")
        assert post(client, RULES, body).status_code == 422, invalid
    for start, end in (("2026-12-22", "2026-12-28"), (MONDAY, "2026-12-26")):
        query = {"start_day": start, "end_day": end}
        assert client.get(CALENDAR, params=query).status_code == 422
    past = calendar(client, "2026-12-14")
    for url, body in (
        (RULES, rules_body(past, [slot(4)], "future")),
        (RULES, rules_body(past, [slot(4)])),
        (PREVIEWS, preview_body(past)),
    ):
        assert post(client, url, body).status_code in (403, 409, 422)
    assert calendar(client, past["week_start"]) == past
    assert calendar(client) == d04


def test_all_plan_writes_require_csrf_and_idempotency_key(client, d04):
    candidate = preview(client, d04)
    for url, body in (
        (RULES, rules_body(d04, [slot(2)])),
        (PREVIEWS, preview_body(d04)),
        decision(candidate),
    ):
        check_error(client.post(url, json=body), 400, "IDEMPOTENCY_KEY_REQUIRED")
        headers = {"Idempotency-Key": str(uuid4()), "X-CSRF-Token": "wrong"}
        assert client.post(url, json=body, headers=headers).status_code == 403
    assert calendar(client) == d04
    assert data(client.get(f"{PLANS}/{candidate['id']}")) == candidate
