"""Calendar integration against the isolated PostgreSQL fixtures. No external calls."""

from datetime import date, timedelta
from uuid import uuid4

import conftest
import pytest
import test_plans as plans
import test_study as study
from sqlalchemy import text
from test_plans import (
    API,
    MONDAY,
    PREVIEWS,
    RULES,
    calendar,
    change,
    check_error,
    data,
    decision,
    login,
    post,
    preview,
    preview_body,
    slot,
)

d04 = plans.d04
monthly = study.monthly
other_learner = conftest.temporary_learner


def command(cal, **fields):
    return {
        "week_start": cal["week_start"],
        "input_revision": cal["input_revision"],
        "scope": "once",
        **fields,
    }


def save(client, cal, **fields):
    return data(post(client, RULES, command(cal, **fields)), 201)


def propose(client, cal, **fields):
    return data(post(client, PREVIEWS, {**preview_body(cal), **fields}), 201)


def confirm(client, candidate):
    return data(post(client, *decision(candidate)))


def entry(plan, title):
    return next(e for e in plan["items"] if e["title"] == title)


def lock(item, locked=True):
    return {
        "task_id": item["task_id"],
        "recommendation_id": item["recommendation_id"],
        "locked": locked,
    }


def headers(tag):
    return {"If-Match": tag, "Idempotency-Key": str(uuid4())}


def following(client, weeks=1):
    monday = date.fromisoformat(calendar(client)["week_start"])
    return calendar(client, (monday + timedelta(weeks=weeks)).isoformat())


def test_dated_overlays_union_and_copy_actual_week(client, d04):
    day = save(
        client,
        d04,
        start_date="2026-12-23",
        operation="add",
        slots=[slot(3, 1170, 1230), slot(3, 1170, 1230)],
    )
    assert day["available_min"] == 330 and following(client)["available_min"] == 300
    limited = save(
        client,
        day,
        scope="range",
        start_date="2026-12-23",
        end_date="2026-12-30",
        operation="cancel",
        slots=[slot(3, 1170, 1200)],
    )
    assert limited["available_min"] == 300
    assert [s for s in limited["slots"] if s["weekday"] == 3] == [
        slot(3, 1140, 1170),
        slot(3, 1200, 1230),
    ]
    assert following(client)["available_min"] == 270
    third = following(client, 2)
    assert third["available_min"] == 300
    copied = save(client, third, copy_from_week=MONDAY)
    assert copied["slots"] == limited["slots"] and copied["current"] is None
    again = save(client, copied, copy_from_week=MONDAY)
    assert again["slots"] == limited["slots"] and again["available_min"] == 300
    assert {r["id"] for r in copied["rule_items"]} == {r["id"] for r in again["rule_items"]}
    copied_rule = next(r for r in again["rule_items"] if r["operation"] == "replace")
    path = RULES + "/" + copied_rule["id"]
    assert client.delete(path, headers=headers(client.get(path).headers["etag"])).status_code == 204
    assert following(client, 2)["slots"] == d04["slots"]
    assert following(client, 3)["slots"] == d04["slots"]
    assert calendar(client)["current"] == d04["current"]


def test_rule_etag_replay_foreign_owner_and_delete(client, d04, temporary_learner, other_learner):
    response = post(
        client,
        RULES,
        command(
            d04,
            scope="future",
            start_date="2026-12-24",
            operation="cancel",
            slots=[slot(2), slot(4)],
        ),
    )
    cal = data(response, 201)
    assert cal["available_min"] == 240 and following(client)["available_min"] == 180
    path = response.headers["location"]
    old = client.get(path)
    assert data(old)["start_date"] == "2026-12-24"
    tag = old.headers["etag"]
    body = command(cal, start_date="2026-12-25", operation="cancel", slots=[slot(5)])
    check_error(
        client.patch(path, json=body, headers={"Idempotency-Key": str(uuid4())}),
        428,
        "PRECONDITION_REQUIRED",
    )
    version = headers(tag)
    changed = data(client.patch(path, json=body, headers=version))
    assert changed["cancelled"] == [slot(5)] and not following(client)["cancelled"]
    retry = client.patch(path, json=body, headers=version)
    assert data(retry) == changed and retry.headers["Idempotency-Replayed"] == "true"
    check_error(client.delete(path, headers=headers(tag)), 412, "VERSION_MISMATCH")
    current_tag = client.get(path).headers["etag"]
    login(client, other_learner)
    check_error(client.get(path), 404, "NOT_FOUND")
    check_error(client.patch(path, json=body, headers=headers(current_tag)), 404, "NOT_FOUND")
    check_error(client.delete(path, headers=headers(current_tag)), 404, "NOT_FOUND")
    login(client, temporary_learner)
    key = headers(current_tag)
    assert client.delete(path, headers=key).status_code == 204
    assert client.delete(path, headers=key).headers["Idempotency-Replayed"] == "true"
    check_error(client.get(path), 404, "NOT_FOUND")
    assert calendar(client)["slots"] == d04["slots"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"weekly_min": -1},
        {"weekly_min": True},
        {"weekly_min": 10081},
        {"daily_min": [60] * 6},
        {"daily_min": [60] * 6 + [1441]},
        {"weekly_min": 60, "slots": []},
        {"weekly_min": 60, "start_date": "2026-12-23"},
        {
            "scope": "range",
            "start_date": "2026-12-25",
            "end_date": "2026-12-23",
            "slots": [slot(5)],
        },
        {
            "scope": "future",
            "start_date": "2026-12-25",
            "end_date": "2026-12-26",
            "slots": [slot(5)],
        },
        {"start_date": "2026-12-25", "operation": "add", "slots": [slot(4)]},
        {"copy_from_week": MONDAY},
        {"copy_from_week": "2026-12-22"},
        {"timezone": "UTC", "weekly_min": 60},
    ],
)
def test_invalid_sources_do_not_change_calendar(client, d04, invalid):
    assert post(client, RULES, command(d04, **invalid)).status_code == 422
    assert calendar(client) == d04


def test_daily_plan_without_a_clock_time_is_still_scheduled_today(client, monthly):
    cal = calendar(client)
    minutes = [0] * 7
    minutes[date.fromisoformat(cal["today"]).weekday()] = 60
    plan = confirm(client, preview(client, save(client, cal, daily_min=minutes)))
    scheduled = {e["task_id"] for e in plan["items"] if e["day"] == cal["today"]}
    today = study.workspace(client)["today"]
    assert scheduled and {t["task_id"] for t in today} == scheduled
    assert all(t["scheduled"] and t["start_min"] is None and not t["completed"] for t in today)


@pytest.mark.parametrize("mode", ["weekly", "daily"])
def test_ordered_budget_without_invented_times_and_cross_week_dedup(client, monthly, mode):
    raw = {"weekly_min": 60} if mode == "weekly" else {"daily_min": [30, 30, 0, 0, 0, 0, 0]}
    cal = save(client, following(client), scope="future", **raw)
    assert (cal["mode"], cal["available_min"], cal["cap_min"], cal["slots"]) == (mode, 60, 48, [])
    result = preview(client, cal)
    placed = [e for e in result["items"] if e["change"] != "unplaced"]
    titles = [e["title"] for e in placed]
    assert titles.index("读取 Excel") < titles.index("统一表头")
    assert all(e["start_min"] is None for e in result["items"])
    assert sum(e["minutes"] for e in placed) == result["scheduled_min"] <= 48
    if mode == "weekly":
        assert all(e["day"] is None for e in placed)
        assert [e["list_order"] for e in placed] == list(range(1, len(placed) + 1))
    else:
        assert sorted({e["day"] for e in placed}) == [
            cal["week_start"],
            (date.fromisoformat(cal["week_start"]) + timedelta(days=1)).isoformat(),
        ]
        for day in {e["day"] for e in placed}:
            items = [e for e in placed if e["day"] == day]
            assert sum(e["minutes"] for e in items) <= 30
            assert [e["list_order"] for e in items] == list(range(1, len(items) + 1))
    confirmed = confirm(client, result)
    assert following(client)["current"] == confirmed
    nxt = following(client, 2)
    next_plan = preview(client, nxt)
    assert {e["task_id"] for e in placed}.isdisjoint(e["task_id"] for e in next_plan["items"])
    assert entry(next_plan, "按列名筛选")["change"] != "unplaced"
    empty = save(client, nxt, weekly_min=0)
    unscheduled = preview(client, empty)
    assert unscheduled["scheduled_min"] == 0 and unscheduled["items"]
    assert all(e["change"] == "unplaced" and e["reason"] for e in unscheduled["items"])
    mixed = command(empty, start_date=empty["week_start"], operation="add", slots=[slot(1)])
    check_error(post(client, RULES, mixed), 422, "VALIDATION_FAILED")
    assert following(client, 2)["input_revision"] == empty["input_revision"]


def reserve_files(client, monthly):
    current = confirm(client, preview(client, save(client, calendar(client), weekly_min=20)))
    files = next(e for e in current["items"] if e["task_id"] == monthly["py.files"])
    assert files["minutes"] == 10 and files["change"] != "unplaced"
    assert entry(current, "读取 Excel")["change"] == "unplaced"
    save(client, following(client), weekly_min=120)
    return files


@pytest.mark.parametrize(
    ("remaining", "reason"), [(None, "剩余估时"), (60, "超过原安排的 10 分钟")]
)
def test_previous_week_must_cover_remaining_prerequisite(client, monthly, remaining, reason):
    files = reserve_files(client, monthly)
    before = preview(client, following(client))
    assert entry(before, "读取 Excel")["change"] != "unplaced"
    session = study.start(client, files["task_id"])
    study.finish(client, session, "partial", duration_sec=120, remaining_min=remaining)
    check_error(post(client, *decision(before)), 409, "PLAN_STALE")

    this_week = calendar(client)
    assert any(reason in warning for warning in this_week["conflicts"])
    assert entry(this_week["current"], files["title"])["minutes"] == 10
    blocked = entry(preview(client, following(client)), "读取 Excel")
    assert blocked["change"] == "unplaced" and blocked["list_order"] is None
    assert reason in blocked["reason"] and "重排前周" in blocked["reason"]
    assert monthly["py.read"] not in {t["task_id"] for t in study.workspace(client)["tasks"]}
    locked = propose(client, this_week, lock_changes=[lock(files)])
    assert any(reason in warning for warning in locked["conflicts"])
    check_error(post(client, *decision(locked)), 409, "PLAN_CONFLICT")
    assert following(client)["current"] is None


@pytest.mark.parametrize("remaining", [6, 10])
def test_previous_week_still_fits_and_correcting_estimate_invalidates_next_week(
    client, monthly, remaining
):
    files = reserve_files(client, monthly)
    record = study.finish(
        client,
        study.start(client, files["task_id"]),
        "partial",
        duration_sec=120,
        remaining_min=remaining,
    )
    assert not calendar(client)["conflicts"]
    booked = confirm(client, preview(client, following(client)))
    assert entry(booked, "读取 Excel")["change"] != "unplaced"
    assert not following(client)["conflicts"]
    assert monthly["py.read"] not in {t["task_id"] for t in study.workspace(client)["tasks"]}

    # Correction does not require an edit to the calendar. Confirmation still rechecks the input.
    candidate = preview(client, following(client))
    data(
        client.patch(
            f"{study.RECORDS}/{record['id']}",
            json={"remaining_min": 60},
            headers=headers(record["etag"]),
        )
    )
    check_error(post(client, *decision(candidate)), 409, "PLAN_STALE")
    affected = following(client)
    assert affected["current"] == booked
    assert monthly["py.read"] in affected["unavailable"]
    assert any("重排前周" in reason for reason in affected["conflicts"])
    assert entry(preview(client, affected), "读取 Excel")["change"] == "unplaced"

    expanded = save(client, calendar(client), weekly_min=80)
    revised = confirm(client, preview(client, expanded))
    assert entry(revised, files["title"])["minutes"] == 60
    assert not following(client)["conflicts"]


@pytest.mark.parametrize(
    "rule",
    [
        {"daily_min": [30, 30, 0, 0, 0, 0, 0]},
        {"slots": [slot(1, 1140, 1170), slot(2, 1140, 1170)]},
    ],
    ids=["daily-budget", "fixed-slots"],
)
def test_estimate_invalidates_transitive_reservations_in_execution_order(client, monthly, rule):
    first = save(client, following(client), scope="future", **rule)
    booked = confirm(client, preview(client, first))
    files = next(e for e in booked["items"] if e["task_id"] == monthly["py.files"])
    assert entry(booked, "统一表头")["change"] != "unplaced"
    assert entry(preview(client, following(client, 2)), "按列名筛选")["change"] != "unplaced"
    study.finish(
        client, study.start(client, files["task_id"]), "partial", duration_sec=60, remaining_min=60
    )
    later = entry(preview(client, following(client, 2)), "按列名筛选")
    assert later["change"] == "unplaced"
    assert files["title"] in later["reason"] and first["week_start"] in later["reason"]
    assert following(client)["current"] == booked


def reserve_long_prerequisite(client, monthly, rule):
    study.finish(
        client,
        study.start(client, monthly["py.files"]),
        "partial",
        duration_sec=120,
        remaining_min=120,
    )
    first = save(client, following(client), scope="future", **rule)
    booked = confirm(client, preview(client, first))
    files = next(e for e in booked["items"] if e["task_id"] == monthly["py.files"])
    assert files["change"] != "unplaced"
    assert files["minutes"] == booked["scheduled_min"] == first["cap_min"] == 120
    return booked


@pytest.mark.parametrize(
    ("original", "reduced"),
    [
        ({"slots": [slot(1, 1140, 1290)]}, {"slots": [slot(1, 1140, 1260)]}),
        ({"daily_min": [150, 0, 0, 0, 0, 0, 0]}, {"daily_min": [120, 0, 0, 0, 0, 0, 0]}),
        ({"weekly_min": 150}, {"weekly_min": 120}),
    ],
    ids=["fixed-slots", "daily-budget", "weekly-budget"],
)
def test_previous_week_over_cap_cannot_supply_prerequisite(client, monthly, original, reduced):
    booked = reserve_long_prerequisite(client, monthly, original)
    second = save(client, following(client, 2), scope="future", weekly_min=120)
    before = preview(client, second)
    assert entry(before, "读取 Excel")["change"] != "unplaced"

    # The whole task still fits the remaining time, but exceeds the weekly cap.
    first = save(client, following(client), scope="future", **reduced)
    assert first["current"] == booked
    assert (first["available_min"], first["cap_min"]) == (120, 96)
    assert first["conflicts"] == ["原计划超过本周安排上限 24 分钟。"]
    check_error(post(client, *decision(before)), 409, "PLAN_STALE")
    candidate = preview(client, following(client, 2))
    blocked = entry(candidate, "读取 Excel")
    assert blocked["change"] == "unplaced" and blocked["list_order"] is None
    assert "24 分钟" in blocked["reason"] and first["week_start"] in blocked["reason"]
    confirmed = confirm(client, candidate)
    assert entry(confirmed, "读取 Excel")["change"] == "unplaced"
    assert entry(confirmed, "统一表头")["change"] == "unplaced"
    assert entry(confirmed, "字典映射")["change"] != "unplaced"


def test_previous_week_over_cap_invalidates_chain_across_confirmed_weeks(client, monthly):
    original = [slot(1, 1140, 1290)]
    reserve_long_prerequisite(client, monthly, {"slots": original})
    second = save(client, following(client, 2), scope="future", weekly_min=30)
    middle = confirm(client, preview(client, second))
    assert entry(middle, "读取 Excel")["change"] != "unplaced"
    third = save(client, following(client, 3), scope="future", weekly_min=120)
    booked = confirm(client, preview(client, third))
    rename = entry(booked, "统一表头")
    assert rename["change"] != "unplaced"

    first = save(client, following(client), scope="future", slots=[slot(1, 1140, 1260)])
    assert monthly["py.read"] in following(client, 2)["unavailable"]
    affected = following(client, 3)
    assert affected["current"] == booked and rename["task_id"] in affected["unavailable"]
    assert any(first["week_start"] in reason for reason in affected["conflicts"])
    blocked = entry(preview(client, affected), "统一表头")
    assert blocked["change"] == "unplaced" and first["week_start"] in blocked["reason"]
    locked = propose(client, affected, lock_changes=[lock(rename)])
    check_error(post(client, *decision(locked)), 409, "PLAN_CONFLICT")
    save(client, following(client), scope="future", slots=original)
    restored = following(client, 3)
    assert restored["current"] == booked and not restored["conflicts"]


@pytest.mark.parametrize("action", ["reject", "confirm"])
def test_plan_trace_links_decision_to_preview_without_repeating_text(
    client, d04, action, admin, temporary_learner
):
    changed = change(client, d04, [slot(2)])
    first_key, second_key = str(uuid4()), str(uuid4())
    first = post(client, PREVIEWS, preview_body(changed), first_key)
    proposed = data(first, 201)
    assert data(post(client, PREVIEWS, preview_body(changed), first_key), 201) == proposed
    request = decision(proposed, action)
    second = post(client, *request, key=second_key)
    final = data(second)
    assert data(post(client, *request, key=second_key)) == final
    check_error(post(client, *request), 409, "PLAN_STALE")
    with admin.connect() as db:
        rows = db.execute(
            text("""
            SELECT e.action,e.actor_id,e.trace_id,e.created_at,p.id,p.base_plan_id,p.input_revision,
                   p.source,p.version_no,cardinality(p.conflicts) AS conflicts,p.status
              FROM account_events e JOIN weekly_plans p ON p.id=e.plan_id
             WHERE e.actor_id=:uid ORDER BY e.created_at
        """),
            {"uid": temporary_learner.id},
        ).all()
    assert [r.action for r in rows] == ["plan_preview", "plan_" + action]
    assert [r.trace_id.hex for r in rows] == [r.headers["x-request-id"] for r in (first, second)]
    for r in rows:
        assert str(r.id) == proposed["id"] and str(r.base_plan_id) == d04["current"]["id"]
        assert r.version_no == proposed["version_no"] and r.status == final["status"]
        assert r.actor_id == temporary_learner.id and r.input_revision == changed["input_revision"]
        assert r.source == proposed["source"] and r.conflicts == 0


def test_budget_never_silently_drops_or_moves_locks(client, d04, admin):
    weekly = save(client, d04, weekly_min=300)
    blocked = preview(client, weekly)
    original = entry(d04["current"], "写入工作表")
    fixed = entry(blocked, original["title"])
    assert fixed["locked"] and fixed["day"] == original["day"] and fixed["start_min"] == 1140
    check_error(post(client, *decision(blocked)), 409, "PLAN_CONFLICT")
    candidate = propose(client, weekly, lock_changes=[lock(original, False)])
    assert not candidate["conflicts"] and candidate["scheduled_min"] == 240
    assert entry(candidate, "读取表格")["completed"]
    assert all(e["day"] is e["start_min"] is None for e in candidate["items"] if not e["completed"])
    approved = confirm(client, candidate)
    chosen = entry(approved, "筛选数据")
    locked = confirm(client, propose(client, calendar(client), lock_changes=[lock(chosen)]))
    assert entry(locked, "筛选数据")["list_order"] == chosen["list_order"]
    zero = save(client, calendar(client), weekly_min=0)
    conflict = preview(client, zero)
    assert conflict["conflicts"] and entry(conflict, "筛选数据")["locked"]
    assert conflict["scheduled_min"] == 75
    check_error(post(client, *decision(conflict)), 409, "PLAN_CONFLICT")
    with admin.connect() as db:
        actions = db.scalars(
            text("SELECT action FROM account_events WHERE plan_id=:id"), {"id": conflict["id"]}
        ).all()
    assert actions == ["plan_conflict"]


def test_history_restoration_rechecks_completed_locks_dates_and_source(client, d04):
    original = d04["current"]
    reduced = change(client, d04, [slot(2)])
    active = confirm(client, preview(client, reduced))
    selected = entry(active, "分组汇总")
    locked = confirm(client, propose(client, calendar(client), lock_changes=[lock(selected)]))
    assert entry(locked, "分组汇总")["locked"]
    session = study.start(client, entry(locked, "筛选数据")["task_id"])
    study.finish(client, session, "completed", duration_sec=120)
    cal = calendar(client)
    restored = propose(client, cal, restore_from_id=original["id"])
    assert restored["restore_from_id"] == original["id"] and "恢复" in restored["source"]
    assert entry(restored, "筛选数据")["completed"]
    assert entry(restored, "筛选数据")["minutes"] == 45
    assert entry(restored, "筛选数据")["day"] == entry(locked, "筛选数据")["day"]
    assert entry(restored, "分组汇总")["locked"]
    assert entry(restored, "分组汇总")["day"] == selected["day"]
    assert calendar(client)["current"] == cal["current"]
    bad = {**preview_body(cal), "restore_from_id": locked["id"]}
    check_error(post(client, PREVIEWS, bad), 409, "PLAN_CONFLICT")
    check_error(post(client, PREVIEWS, {**bad, "restore_from_id": str(uuid4())}), 404, "NOT_FOUND")
    confirm(client, restored)
    now = calendar(client)
    assert now["current"]["version_no"] > locked["version_no"]
    assert now["cancelled"] == [slot(2)]
    assert original["id"] in {p["id"] for p in plans.plans(client, now, "history")}


def test_lock_edit_and_priority_change_require_a_new_preview(client, d04, admin, temporary_learner):
    old = entry(d04["current"], "筛选数据")
    candidate = propose(client, d04, lock_changes=[lock(old)])
    assert entry(candidate, old["title"])["locked"]
    assert not entry(calendar(client)["current"], old["title"])["locked"]
    bad = {**preview_body(d04), "lock_changes": [lock(old), lock(old, False)]}
    check_error(post(client, PREVIEWS, bad), 422, "VALIDATION_FAILED")
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET priority=1 WHERE user_id=:uid AND priority=5"),
            {"uid": temporary_learner.id},
        )
    check_error(post(client, *decision(candidate)), 409, "PLAN_STALE")
    reranked = propose(client, calendar(client), reorder=True)
    assert entry(reranked, "批量导出")["day"] == "2026-12-24"
    assert entry(reranked, "分组汇总")["day"] == "2026-12-25"
    assert "优先级" in reranked["source"] and not entry(reranked, "筛选数据")["locked"]
    assert calendar(client)["current"]["id"] == d04["current"]["id"]


def test_paused_and_skipped_goals_preserve_shared_work_once(client, d04, admin, temporary_learner):
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET state='paused' WHERE user_id=:uid AND title='分析销售数据'"),
            {"uid": temporary_learner.id},
        )
        db.execute(
            text("""UPDATE task_goals l SET skipped=true FROM tasks t
                   WHERE t.user_id=:uid AND (l.user_id,l.task_id)=(t.user_id,t.id)
                     AND t.title='批量导出'"""),
            {"uid": temporary_learner.id},
        )
    cal = calendar(client)
    assert cal["active_tasks"] == 1
    candidate = preview(client, cal)
    assert {i["title"] for i in candidate["items"]} == {"读取表格", "写入工作表"}
    assert entry(candidate, "读取表格")["goal_titles"] == ["合并 Excel 月报"]
    assert candidate["scheduled_min"] == 75
    assert calendar(client)["current"]["id"] == d04["current"]["id"]


def test_deleted_evidence_is_not_a_completed_prerequisite(client, d04, admin, temporary_learner):
    before = preview(client, d04)
    with admin.begin() as db:
        db.execute(
            text("""UPDATE study_records SET deleted_at=now()
                         WHERE user_id=:uid AND result='completed'"""),
            {"uid": temporary_learner.id},
        )
    check_error(post(client, *decision(before)), 409, "PLAN_STALE")
    changed = calendar(client)
    assert not entry(changed["current"], "读取表格")["completed"]
    pending = preview(client, changed)
    shared = entry(pending, "读取表格")
    assert shared["change"] == "unplaced" and "核对" in shared["reason"]
    assert entry(pending, "筛选数据")["change"] == "unplaced"
    assert pending["conflicts"]


def test_confirmed_review_is_distinct_and_does_not_settle_original(client, d04):
    task = entry(d04["current"], "筛选数据")
    session = study.transition(client, study.start(client, task["task_id"]), "pause")
    report = data(
        post(
            client,
            f"{API}/difficulties",
            {
                "session_id": session["id"],
                "category": "knowledge",
                "review_auth_rev": 0,
            },
        ),
        201,
    )
    ref = {"recommendation_id": report["id"]}
    cal = change(client, calendar(client), [*d04["rules"], slot(6)], "future")
    assert [r["recommendation_id"] for r in cal["reviews"]] == [report["id"]]
    assert all(not i["recommendation_id"] for i in preview(client, cal)["items"])
    chosen = propose(client, cal, adjustments=[ref])
    pair = [i for i in chosen["items"] if i["task_id"] == task["task_id"]]
    assert len(pair) == 2 and {i["minutes"] for i in pair} == {12, 45}
    assert all(i["change"] != "unplaced" for i in pair)
    assert chosen["scheduled_min"] == 252
    confirm(client, chosen)
    review = data(post(client, study.SESSIONS, ref), 201)
    study.finish(client, review, "completed", duration_sec=120)
    updated = calendar(client)
    assert not updated["reviews"] and not entry(updated["current"], "筛选数据")["completed"]
    assert next(e for e in updated["current"]["items"] if e["recommendation_id"])["completed"]


def test_calendar_draft_is_consumed_only_with_matching_base_and_etag(client, d04):
    path = f"{API}/working-drafts/calendar/{MONDAY}"
    body = {"base_version": d04["input_revision"], "content": {"panel": "weekly", "weekly": 120}}
    created = data(
        client.put(
            path, json=body, headers={"Idempotency-Key": str(uuid4()), "If-None-Match": "*"}
        ),
        201,
    )
    saved = data(client.put(path, json=body, headers=headers(created["etag"])))
    request = command(d04, weekly_min=120, source={"key": MONDAY, "etag": created["etag"]})
    check_error(post(client, RULES, request), 409, "SOURCE_CHANGED")
    assert data(client.get(path)) == saved and calendar(client) == d04
    request["source"]["etag"] = saved["etag"]
    applied = data(post(client, RULES, request), 201)
    assert applied["weekly_min"] == 120 and applied["current"] == d04["current"]
    check_error(client.get(path), 404, "NOT_FOUND")
