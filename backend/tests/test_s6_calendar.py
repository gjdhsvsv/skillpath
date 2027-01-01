"""S6-02 calendar opt-in, previews, explicit decisions and unchanged locked plans."""

from uuid import uuid4

import pytest
import test_plans as plans
from sqlalchemy import text
from test_calendar_m6 import confirm, following, lock, propose
from test_goals import GOAL, GOALS, headers
from test_plans import RULES, calendar, check_error, data, decision, post, slot
from test_s1_routes import pending, save
from test_s1_routes import pilot as pilot
from test_study import start, transition

from app.s1 import FEATURES, configure

CHECK = "/api/v1/calendar/rule-previews"
CHOOSE = "/api/v1/calendar/rule-decisions"
d04 = plans.d04


@pytest.fixture
def pair(client, admin, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    plans.login(client, temporary_learner)
    first = save(client, pending(client))
    other = data(
        post(client, GOALS, {**GOAL, "title": "门店销售分析", "template_id": "sales-analysis"}), 201
    )
    second = save(client, other["id"])
    return first, second


@pytest.fixture
def existing(client, d04, admin, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    return calendar(client)


def change(cal, scope="once", **fields):
    revision = {"input_revision": cal["input_revision"], "week_start": cal["week_start"]}
    return {
        **revision,
        "change": {**revision, "scope": scope, "timezone": cal["timezone"], **fields},
    }


def inspect(client, selection, tag=None):
    return data(client.post(CHECK, json=selection, headers=headers(match=tag)))


def choose(client, selection, info, *, action="confirm", token=None):
    body = {"selection": selection, "preview_id": info["preview_id"], "decision": action}
    return client.post(CHOOSE, json=body, headers=token or headers())


def snapshot(admin, uid):
    """Compare stored facts including plan ids, time, entry locks, and input version."""
    with admin.connect() as db:
        return {
            table: db.scalar(
                text(f"""
            SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text),'[]'::jsonb)
              FROM {table} t WHERE user_id=:uid
        """),
                {"uid": uid},
            )
            for table in (
                "planning_state",
                "time_rules",
                "weekly_plans",
                "plan_entries",
                "study_records",
                "working_drafts",
            )
        }


def test_two_real_goals_study_first_and_five_hours_once(client, pair, admin, temporary_learner):
    first, second = pair
    a, b = [{n["topic_id"]: n for n in result["nodes"]} for result in (first, second)]
    assert a["py.read"]["task_id"] == b["py.read"]["task_id"]
    assert a["py.files"]["task_id"] == b["py.files"]["task_id"]
    session = start(client, a["py.read"]["task_id"])
    assert session["state"] == "running"
    transition(client, session, "abandon")
    cal = calendar(client)
    assert not cal["current"] and not cal["rule_items"]
    before = snapshot(admin, temporary_learner.id)
    cmd = change(cal, weekly_min=300)
    info = inspect(client, cmd)
    assert info["weeks"][0]["after"]["cap_min"] == 240
    assert before == snapshot(admin, temporary_learner.id)
    token = headers()
    updated = data(choose(client, cmd, info, token=token))
    assert updated["available_min"] == 300 and updated["cap_min"] == 240
    assert not updated["current"]
    replay = choose(client, cmd, info, token=token)
    assert data(replay) == updated and replay.headers["Idempotency-Replayed"] == "true"
    proposal = propose(client, updated)
    placed = [p for p in proposal["items"] if p["change"] != "unplaced"]
    assert 0 < sum(i["minutes"] for i in placed) == proposal["scheduled_min"] <= 240
    assert len(placed) == len({i["task_id"] for i in placed})
    shared = next(i for i in placed if i["task_id"] == a["py.read"]["task_id"])
    assert set(shared["goal_titles"]) == {GOAL["title"], "门店销售分析"}
    assert not calendar(client)["current"]
    confirm(client, proposal)
    locked = confirm(client, propose(client, calendar(client), lock_changes=[lock(shared)]))
    after = calendar(client)
    assert after["current"]["id"] == locked["id"]
    assert next(p for p in after["current"]["items"] if p["task_id"] == shared["task_id"])["locked"]
    cmd = change(after, weekly_min=0)
    check = inspect(client, cmd)
    assert check["weeks"][0]["locked_count"] == 1
    assert check["weeks"][0]["conflicts_after"]
    cut = data(choose(client, cmd, check))
    conflict = propose(client, cut)
    assert conflict["conflicts"]
    check_error(post(client, *decision(conflict)), 409, "PLAN_CONFLICT")
    assert calendar(client)["current"] == after["current"]


def test_cancel_and_reject_do_not_move_locked_position(client, existing, admin, temporary_learner):
    current = existing["current"]
    before = snapshot(admin, temporary_learner.id)
    cmd = change(existing, slots=[slot(3)])
    check = inspect(client, cmd)
    assert inspect(client, cmd) == check
    assert snapshot(admin, temporary_learner.id) == before
    diff = check["weeks"][0]
    assert diff["before"]["cap_min"] == 240 and diff["after"]["cap_min"] == 192
    assert any(
        row["entry"]["locked"] and row["entry"]["title"] == "写入工作表" for row in diff["affected"]
    )
    assert data(choose(client, cmd, check, action="reject")) == existing
    assert snapshot(admin, temporary_learner.id) == before
    check_error(post(client, RULES, cmd["change"]), 409, "PREVIEW_REQUIRED")
    changed = {**cmd, "change": {**cmd["change"], "slots": [slot(4)]}}
    check_error(choose(client, changed, check), 409, "PLAN_STALE")
    assert snapshot(admin, temporary_learner.id) == before
    saved = data(choose(client, cmd, check))
    assert saved["available_min"] == 240 and saved["current"] == current
    assert saved["conflicts"] == diff["conflicts_after"]
    conflict = propose(client, saved)
    assert conflict["conflicts"]
    check_error(post(client, *decision(conflict)), 409, "PLAN_CONFLICT")
    assert data(post(client, *decision(conflict, "reject")))["status"] == "rejected"
    assert calendar(client)["current"] == current
    assert calendar(client)["available_min"] == 240


def test_changed_revision_and_old_confirmations_cannot_overwrite(
    client, existing, admin, temporary_learner
):
    plan = propose(client, existing)
    cmd = change(existing, slots=[slot(4)])
    check = inspect(client, cmd)
    another = change(existing, slots=[slot(5)])
    data(choose(client, another, inspect(client, another)))
    before = snapshot(admin, temporary_learner.id)
    check_error(choose(client, cmd, check), 409, "PLAN_STALE")
    check_error(post(client, *decision(plan)), 409, "PLAN_STALE")
    assert snapshot(admin, temporary_learner.id) == before
    assert calendar(client)["current"] == existing["current"]


def test_patch_remove_and_old_client_guard(client, existing):
    cmd = change(existing, slots=[slot(3)])
    saved = data(choose(client, cmd, inspect(client, cmd)))
    old = next(r for r in saved["rule_items"] if r["operation"] == "cancel")
    url = RULES + "/" + old["id"]
    etag = client.get(url).headers["etag"]
    patch = {**change(saved, slots=[slot(4)]), "rule_id": old["id"]}
    check_error(client.post(CHECK, json=patch, headers=headers()), 428, "PRECONDITION_REQUIRED")
    check_error(
        client.patch(url, json=patch["change"], headers=headers(match=etag)),
        409,
        "PREVIEW_REQUIRED",
    )
    updated = data(choose(client, patch, inspect(client, patch, etag), token=headers(match=etag)))
    assert updated["current"] == existing["current"]
    remove = {**change(updated), "rule_id": old["id"]}
    del remove["change"]
    check_error(
        client.post(CHECK, json=remove, headers=headers(match=etag)), 412, "VERSION_MISMATCH"
    )
    tag = client.get(url).headers["etag"]
    check_error(client.delete(url, headers=headers(match=tag)), 409, "PREVIEW_REQUIRED")
    receipt = headers(match=tag)
    result = inspect(client, remove, tag)
    restored = data(choose(client, remove, result, token=receipt))
    assert restored["available_min"] == 300
    assert restored["current"] == existing["current"]
    assert data(choose(client, remove, result, token=receipt)) == restored


def test_future_template_shows_other_confirmed_weeks(client, pair):
    initial = calendar(client)
    base = change(initial, scope="future", slots=[slot(1)])
    # First availability without affected plans remains compatible.
    data(post(client, RULES, base["change"]), 201)
    following_week = following(client)
    current = confirm(client, propose(client, following_week))
    assert current["scheduled_min"] > 0
    selected = calendar(client)
    future = change(selected, scope="future", slots=[slot(2)])
    diff = inspect(client, future)
    assert [week["week_start"] for week in diff["weeks"]] == [
        selected["week_start"],
        following_week["week_start"],
    ]
    assert diff["weeks"][1]["affected"] and diff["weeks"][1]["plan_id"] == current["id"]
    check_error(post(client, RULES, future["change"]), 409, "PREVIEW_REQUIRED")
    data(choose(client, future, diff))
    assert following(client)["current"] == current
    # An intentionally one-week copy cannot alter a different confirmed week.
    copy = change(calendar(client), copy_from_week=following_week["week_start"])
    assert len(inspect(client, copy)["weeks"]) == 1


def test_rollout_recheck_and_nonmember_behavior(client, existing, admin, temporary_learner):
    cmd = change(existing, slots=[slot(3)])
    stale = inspect(client, cmd)
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True, features=FEATURES - {"s6_extension"})
    check_error(choose(client, cmd, stale), 409, "FEATURE_DISABLED")
    check_error(client.post(CHECK, json=cmd, headers=headers()), 409, "FEATURE_DISABLED")
    legacy = change(calendar(client), slots=[slot(3)])
    assert data(post(client, RULES, legacy["change"]), 201)["available_min"] == 240


def test_unrelated_rule_and_foreign_uuid(client, existing):
    other = following(client)
    assert (
        data(post(client, RULES, change(other, weekly_min=60)["change"]), 201)["available_min"]
        == 60
    )
    cmd = {
        "input_revision": calendar(client)["input_revision"],
        "week_start": existing["week_start"],
        "rule_id": str(uuid4()),
    }
    check_error(client.post(CHECK, json=cmd, headers=headers(match="other")), 404, "NOT_FOUND")


def test_cap_is_binding_for_a_full_week_of_pending_work(client, pair, admin, temporary_learner):
    # Synthetic estimates deliberately exceed the five-hour week.
    with admin.begin() as db:
        db.execute(
            text("UPDATE tasks SET estimated_min=60 WHERE user_id=:uid"),
            {"uid": temporary_learner.id},
        )
    cmd = change(calendar(client), weekly_min=300)
    saved = data(choose(client, cmd, inspect(client, cmd)))
    candidate = propose(client, saved)
    assert candidate["cap_min"] == candidate["scheduled_min"] == 240
    assert any(i["change"] == "unplaced" for i in candidate["items"])
    assert confirm(client, candidate)["scheduled_min"] == 240
    cmd = change(calendar(client), weekly_min=180)
    info = inspect(client, cmd)
    assert info["weeks"][0]["after"]["cap_min"] == 144
    assert info["weeks"][0]["conflicts_after"]
    assert data(choose(client, cmd, info, action="reject"))["current"]["scheduled_min"] == 240


def test_successful_replan_preserves_an_unchanged_lock(client, existing):
    old = next(e for e in existing["current"]["items"] if e["locked"])
    cmd = change(existing, slots=[slot(4)])
    update = data(choose(client, cmd, inspect(client, cmd)))
    original = update["current"]
    assert original["id"] == existing["current"]["id"]
    candidate = propose(client, update)
    assert not candidate["conflicts"]
    assert calendar(client)["current"] == original
    approved = confirm(client, candidate)
    same = next(e for e in approved["items"] if e["task_id"] == old["task_id"])
    for field in ("day", "start_min", "minutes", "locked", "goal_titles"):
        assert same[field] == old[field]
    assert approved["id"] != original["id"]


@pytest.mark.parametrize(
    ("parent", "child", "already_done"),
    [
        ("py.read", "py.rename", [(0, "py.files"), (1, "py.files"), (0, "py.dict")]),
        # Here the child as well as its parent is shared. The peer already
        # marked its own child, so its pending parent cannot block the learner.
        ("py.files", "py.read", [(1, "py.read")]),
    ],
)
def test_a_peer_later_lock_respects_local_checks(client, pilot, parent, child, already_done):
    import test_s6_shared as shared

    client.headers["X-SkillPath-Compatibility"] = "2"
    monthly, sales, *_ = shared.pair(client)

    def node(gid, topic):
        return next(n for n in shared.route(client, gid)["nodes"] if n["topic_id"] == topic)

    def item(plan, tid):
        (row,) = (r for r in plan["items"] if r["task_id"] == tid and not r["recommendation_id"])
        return row

    for index, code in [*already_done, (0, parent)]:
        gid = (monthly, sales)[index]
        data(shared.decide(client, gid, node(gid, code), True))
    parent_id = node(sales, parent)["task_id"]
    child_id = node(monthly, child)["task_id"]
    assert parent_id == node(monthly, parent)["task_id"]
    assert node(monthly, parent)["checked"] and not node(sales, parent)["checked"]

    shared.change(client, monthly, "pause")
    future = change(following(client), weekly_min=60)
    later = data(choose(client, future, inspect(client, future)))
    first = confirm(client, propose(client, later))
    reservation = item(first, parent_id)
    assert reservation["goal_titles"] == ["门店销售分析"]
    reserved = confirm(client, propose(client, following(client), lock_changes=[lock(reservation)]))
    assert item(reserved, parent_id)["locked"]

    shared.change(client, monthly, "resume")
    shared.change(client, sales, "pause")
    weekly = change(calendar(client), weekly_min=300)
    current = data(choose(client, weekly, inspect(client, weekly)))
    baseline = item(propose(client, current), child_id)
    assert baseline["change"] != "unplaced"
    local_route = shared.route(client, monthly)
    shared.change(client, sales, "resume")
    after = propose(client, calendar(client))
    assert shared.route(client, monthly) == local_route
    assert all(r["task_id"] != parent_id for r in after["items"])
    assert item(after, child_id)["change"] != "unplaced"
    assert following(client)["current"] == reserved

    # Undoing the local check restores the real prerequisite. Checking it
    # again must permit the child without unlocking or duplicating the peer.
    plan = after
    for checked in (False, True):
        data(shared.decide(client, monthly, node(monthly, parent), checked))
        plan = propose(client, calendar(client))
        child_row = item(plan, child_id)
        assert (child_row["change"] != "unplaced") == checked
        if not checked:
            assert "前置已安排在后续周" in child_row["reason"]
        assert all(r["task_id"] != parent_id for r in plan["items"])
        assert following(client)["current"] == reserved
    confirm(client, plan)
    assert not calendar(client)["conflicts"]
