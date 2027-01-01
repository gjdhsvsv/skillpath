"""S6-01: two synthetic goal owners, genuine APIs, no stored credentials."""

from uuid import uuid4

import conftest
import pytest
import test_calendar_m6 as weeks
import test_library as library
import test_study as study
from sqlalchemy import text
from test_goal_lifecycle import confirm as old_goal
from test_goals import GOAL, GOALS, check_error, data, headers, login
from test_journals import journal
from test_library_switch import compare, confirm
from test_privacy import erase, move
from test_s1_history import add
from test_s1_routes import V2, save
from test_s4_materials import options, scope

from app.s1 import configure

other = conftest.temporary_learner
manager = library.manager
operator = library.operator
at = study.at
DAY = "2026-01-08"


@pytest.fixture
def pilot(admin, client, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    login(client, temporary_learner.login())
    client.headers["X-SkillPath-Compatibility"] = "2"
    return temporary_learner


def post(client, path, body, key=None):
    return client.post(path, json=body, headers=key or headers())


def route(client, gid):
    return data(client.get(f"{V2}/{gid}/route"))


def read(plan):
    return next(n for n in plan["nodes"] if n["topic_id"] == "py.read")


def pair(client):
    goals = []
    for code, title in [("excel-monthly", "合并 Excel 月报"), ("sales-analysis", "门店销售分析")]:
        gid = data(post(client, GOALS, {**GOAL, "template_id": code, "title": title}), 201)["id"]
        save(client, gid)
        goals.append(gid)
    a, b = goals
    x, y = read(route(client, a)), read(route(client, b))
    assert x["task_id"] == y["task_id"] and x["task_id"] and x["node_id"] != y["node_id"]
    assert x["material"]["item_id"] == y["material"]["item_id"]
    return a, b, x, y


def reserve(db, uid, task):
    db.execute(
        text("""
      WITH p AS (
        INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,
                strategy,available_min,cap_min,scheduled_min)
        VALUES(:uid,DATE_TRUNC('week',current_date)::date+7,1,1,'sample','current','initial',60,48,15)
        RETURNING id,week_start)
      INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,
                              minutes,completed,locked,change,reason)
      SELECT :uid,p.id,t.id,t.title,ARRAY['合并 Excel 月报','门店销售分析'],p.week_start,720,15,false,true,'added','合成时段'
        FROM p,tasks t WHERE t.user_id=:uid AND t.public_id=:task
    """),
        {"uid": uid, "task": task},
    )


def calendar(db, uid):
    return db.execute(
        text("""
        SELECT p.id,e.task_id,e.day,e.start_min,e.minutes,e.locked,e.goal_titles
        FROM plan_entries e JOIN weekly_plans p ON p.id=e.plan_id
        WHERE e.user_id=:uid AND p.status='current'
    """),
        {"uid": uid},
    ).one()


def fixture(client, admin, uid, compact=False):
    a, b, x, y = pair(client)
    add(client, a, x["node_id"], "检查门店和日期")
    add(client, b, y["node_id"], "核对源表")
    with admin.begin() as db:
        reserve(db, uid, x["task_id"])
        if compact:
            # Rev2 J: two retained steps per template, including material gaps.
            db.execute(
                text("""
               UPDATE route_nodes n SET skipped=true FROM goals g
               WHERE n.user_id=:uid AND n.goal_id=g.id AND n.topic_code<>'py.read'
               AND n.topic_code<>CASE WHEN g.public_id=:a THEN 'py.rename' ELSE 'py.numeric' END
            """),
                {"uid": uid, "a": a},
            )
            db.execute(
                text("""
               UPDATE task_goals l SET skipped=n.skipped FROM route_nodes n
               WHERE l.user_id=:uid AND (n.user_id,n.goal_id,n.task_id)=(l.user_id,l.goal_id,l.task_id)
            """),
                {"uid": uid},
            )
        lock = calendar(db, uid)
    command = {
        "intent": "record_only",
        "task_id": x["task_id"],
        "local_day": DAY,
        "item_id": x["material"]["item_id"],
        "origin_key": str(uuid4()),
        "title": "核对月报和门店源表",
        "duration_sec": 900,
    }
    rec = data(post(client, "/api/v2/activities", command), 201)
    assert set(rec["goal_ids"]) == {a, b} and rec["result"] is None
    for title in ["检查行数", "复看同一次读表"]:
        journal(client, DAY, title, record_ids=[rec["id"]])
    return a, b, x, y, lock, rec


def stats(client, gid=None):
    params = {"start": DAY, "end": DAY, **({"goal_id": gid} if gid else {})}
    selected = data(client.get("/api/v2/history/summary", params=params))["selected"]
    return selected["record_count"], selected["duration_sec"]


def endpoint(gid, node):
    return f"{V2}/{gid}/route/nodes/{node['node_id']}/mark"


def choices(client, a, x):
    return data(client.get(endpoint(a, x) + "-options"))


def preview(client, a, x, checked=True):
    current = choices(client, a, x)
    (peer,) = current["peers"]
    both = {
        "route_version": current["route_version"],
        "checked": checked,
        "also": [{field: peer[field] for field in ["goal_id", "node_id", "route_version"]}],
    }
    impact = data(post(client, endpoint(a, x) + "-preview", both))
    return {**both, "input_revision": impact["input_revision"]}, impact


def decide(client, gid, node, value, key=None):
    return post(
        client,
        endpoint(gid, node),
        {"route_version": route(client, gid)["route_version"], "checked": value},
        key,
    )


def counts(client, a, b):
    return [(p["completed"], p["total"]) for p in [route(client, a), route(client, b)]]


def change(client, gid, action, task=None):
    path = f"{GOALS}/{gid}"
    body = {"version": data(client.get(path))["version"], "action": action}
    if task:
        body["task_id"] = task
    return data(post(client, path + ("/tasks" if task else "/transitions"), body))


def test_local_batch_cancel_replay_and_stale(client, pilot, admin, other):
    a, b, x, y, lock, rec = fixture(client, admin, pilot.id, True)
    for g in [None, a, b]:
        assert stats(client, g) == (1, 900)
    assert counts(client, a, b) == [(0, 2), (0, 2)]
    first = {"route_version": 1, "checked": True}
    key = headers()
    applied = data(post(client, endpoint(a, x), first, key))
    assert data(post(client, endpoint(a, x), first, key)) == applied
    assert counts(client, a, b) == [(1, 2), (0, 2)]
    data(decide(client, a, x, False))
    both, impact = preview(client, a, x)
    assert len(impact["targets"]) == 2 and counts(client, a, b) == [(0, 2), (0, 2)]
    for item in impact["targets"]:
        assert item["schedule"][0]["locked"] and item["schedule"][0]["minutes"] == 15
        assert item["dates"] == [str(lock.day)]
    check_error(post(client, endpoint(a, x), {**both, "input_revision": None}), 409, "PLAN_STALE")
    key = headers()
    done = data(post(client, endpoint(a, x), both, key))
    assert data(post(client, endpoint(a, x), both, key)) == done
    assert counts(client, a, b) == [(1, 2), (1, 2)]
    data(decide(client, b, y, False))
    assert counts(client, a, b) == [(1, 2), (0, 2)]
    again, _ = preview(client, a, x, False)
    change(client, b, "pause")
    check_error(post(client, endpoint(a, x), again), 409, "PLAN_STALE")
    assert counts(client, a, b) == [(1, 2), (0, 2)]
    change(client, b, "resume")
    with admin.begin() as db:
        assert calendar(db, pilot.id) == lock
        configure(db, other.id, write=True)
    assert stats(client) == (1, 900)
    login(client, other.login())
    check_error(client.get(endpoint(a, x) + "-options"), 404, "NOT_FOUND")
    check_error(post(client, endpoint(a, x), both), 404, "NOT_FOUND")
    assert client.get("/api/v2/activities/" + rec["id"]).status_code == 404


def test_split_switch_preserves_peer_and_original_activity(client, pilot, admin):
    a, b, x, y, lock, rec = fixture(client, admin, pilot.id)
    old = data(client.get(f"{V2}/{b}/lesson"))
    source = data(client.get(f"{V2}/{a}/lesson"))
    expected = route(client, a)
    new = next(
        i for i in options(client, a, x)["items"] if i["item_id"] != x["material"]["item_id"]
    )
    doc = {"id": new["resource_id"]}
    selection = scope(a, x, new)
    impact = data(compare(client, doc, selection))
    row = next(i for i in impact["requirements"] if i["topic_id"] == "py.read")
    assert (
        row["change"]
        and row["separate"]
        and not row["repair_shared"]
        and row["shared_goals"] == ["门店销售分析"]
    )
    assert route(client, a) == expected
    batch, _ = preview(client, a, x)
    assert not impact["blocked"]
    data(confirm(client, doc, selection, impact), 201)
    assert data(client.get(f"{V2}/{b}/lesson")) == old
    new_plan = route(client, a)
    after = read(new_plan)
    assert after["material"]["item_id"] == new["item_id"]
    assert after["task_id"] != x["task_id"] and after["node_id"] == x["node_id"]
    assert not after["scheduled"] and read(route(client, b))["scheduled"]
    assert data(client.get(f"{V2}/{a}/lesson"))["notes"] == source["notes"]
    check_error(post(client, endpoint(a, x), batch), 409, "PLAN_STALE")
    assert not choices(client, a, x)["peers"] and not choices(client, b, y)["peers"]
    batch.pop("input_revision")
    batch["route_version"] = new_plan["route_version"]
    check_error(post(client, endpoint(a, x) + "-preview", batch), 422, "INVALID_REFERENCE")
    data(decide(client, a, x, True))
    change(client, a, "skip", after["task_id"])
    assert route(client, a)["total"] == len(expected["nodes"]) - 1
    change(client, a, "restore", after["task_id"])
    assert read(route(client, a))["checked"]
    for action in ["pause", "resume", "archive"]:
        change(client, a, action)
        assert data(client.get(f"{V2}/{b}/lesson")) == old
    for g in [a, b, None]:
        assert stats(client, g) == (1, 900)
    assert set(data(client.get("/api/v2/activities/" + rec["id"]))["goal_ids"]) == {a, b}
    with admin.connect() as db:
        assert calendar(db, pilot.id) == lock


def test_paused_and_skipped_peer_keeps_its_original_chapter(client, pilot, admin):
    a, b, x, y, lock, _ = fixture(client, admin, pilot.id)
    original = read(route(client, a))
    data(decide(client, a, x, True))
    change(client, a, "skip", x["task_id"])
    assert not choices(client, b, y)["peers"]
    change(client, a, "pause")
    choose = next(
        i for i in options(client, b, y)["items"] if i["item_id"] != y["material"]["item_id"]
    )
    doc = {"id": choose["resource_id"]}
    selection = scope(b, y, choose)
    first = data(compare(client, doc, selection))
    assert any(i["topic_id"] == "py.read" and i["separate"] for i in first["requirements"])
    change(client, a, "resume")
    assert confirm(client, doc, selection, first).status_code == 409
    assert read(route(client, b))["task_id"] == y["task_id"]
    fresh = data(compare(client, doc, selection))
    data(confirm(client, doc, selection, fresh), 201)
    change(client, a, "restore", x["task_id"])
    assert read(route(client, a)) == {**original, "decision": True, "checked": True}
    with admin.begin() as db:
        assert calendar(db, pilot.id) == lock
        configure(db, pilot.id, write=False)
    check_error(client.get(endpoint(a, x) + "-options"), 409, "FEATURE_DISABLED")
    assert read(route(client, a))["checked"]


def alternative(client, gid, node, resource=None):
    available = options(client, gid, node)
    choice = next(
        n
        for n in available["items"]
        if n["item_id"] != available["current"] and (not resource or n["resource_id"] == resource)
    )
    doc = {"id": choice["resource_id"]}
    query = {**scope(gid, node, choice), "route_version": available["route_version"]}
    return doc, query, data(compare(client, doc, query))


def read_row(client, gid, node):
    preview = alternative(client, gid, node)[2]
    return next(n for n in preview["requirements"] if n["topic_id"] == "py.read")


def test_week_list_without_day_is_scheduled_and_displays_no_date(pilot, client):
    import test_s6_calendar as rules

    a, b, x, y = pair(client)
    chosen = rules.change(rules.calendar(client), weekly_min=300)
    ready = data(rules.choose(client, chosen, rules.inspect(client, chosen)))
    plan = weeks.confirm(client, weeks.propose(client, ready))
    (slot,) = [row for row in plan["items"] if row["task_id"] == x["task_id"]]
    assert slot["list_order"] and not slot["day"] and slot["start_min"] is None
    for g, n in [(a, x), (b, y)]:
        assert read(route(client, g))["scheduled"]
        (text_slot,) = read_row(client, g, n)["calendar"]
        assert plan["week_start"] in text_slot and f"第 {slot['list_order']} 项" in text_slot
    for target in preview(client, a, x)[1]["targets"]:
        assert not target["dates"]
        (planned,) = target["schedule"]
        assert planned["week"] == plan["week_start"] and planned["list_order"] == slot["list_order"]
        assert planned["day"] is None and planned["start_min"] is None


def test_only_this_goals_parent_controls_course_preview_and_reuse(client, pilot):
    a, b, x, y = pair(client)
    files = next(n for n in route(client, a)["nodes"] if n["topic_id"] == "py.files")
    prior = read_row(client, b, y)["prerequisites"]
    assert len(prior) == 1
    data(decide(client, a, files, True))
    assert (
        not read_row(client, a, x)["prerequisites"]
        and read_row(client, b, y)["prerequisites"] == prior
    )
    data(decide(client, a, files, False))
    assert read_row(client, a, x)["prerequisites"] == prior
    change(client, a, "skip", files["task_id"])
    assert (
        not read_row(client, a, x)["prerequisites"]
        and read_row(client, b, y)["prerequisites"] == prior
    )
    change(client, a, "restore", files["task_id"])
    private = library.private(client, library.book(library.chapter("月报目录单独练习", "py.files")))
    before = route(client, b)
    doc, choice, impact = alternative(client, a, files, private["id"])
    data(confirm(client, doc, choice, impact), 201)
    after = route(client, a)
    separated = next(n for n in after["nodes"] if n["topic_id"] == "py.files")
    assert separated["task_id"] != files["task_id"] and read(after)["task_id"] == x["task_id"]
    assert read_row(client, b, y)["prerequisites"] == prior
    change(client, a, "archive")
    assert route(client, b) == before and read_row(client, b, y)["prerequisites"] == prior
    c = data(post(client, GOALS, {**GOAL, "title": "另一份月报"}), 201)["id"]
    assert read(save(client, c))["task_id"] == y["task_id"]


def test_timer_membership_stays_at_settlement(client, pilot, at):
    a, b, x, y = pair(client)
    at(DAY + " 09:00")
    live = study.start(client, x["task_id"])
    at(DAY + " 09:15")
    end = f"/api/v2/study-sessions/{live['id']}/finish"
    body = {"intent": "record_only", "version": live["version"]}
    receipt = headers()
    result = data(post(client, end, body, receipt), 201)
    assert result["result"] is None and result["duration_sec"] == 900
    assert data(post(client, end, body, receipt), 201)["id"] == result["id"]
    assert set(result["goal_ids"]) == {a, b}
    change(client, a, "pause")
    assert [stats(client, g) for g in (a, b, None)] == [(1, 900)] * 3
    at(DAY + " 10:00")
    next_session = study.start(client, y["task_id"])
    at(DAY + " 10:05")
    follow = data(
        post(
            client,
            f"/api/v2/study-sessions/{next_session['id']}/finish",
            {**body, "version": next_session["version"]},
        ),
        201,
    )
    assert follow["goal_ids"] == [b]
    change(client, a, "resume")
    assert [stats(client, g) for g in (a, b, None)] == [(1, 900), (2, 1200), (2, 1200)]


def original(client, admin, user, n=1):
    uid = user.id
    login(client, user.login())
    goals = [
        old_goal(client, title=name)[0].rsplit("/", 1)[1]
        for name in ["合并 Excel 月报", "门店销售分析"]
    ]
    with admin.begin() as db:
        tid = db.scalar(
            text("""
            UPDATE tasks SET state='completed',completed_at=now()
             WHERE user_id=:uid AND topic_code='py.read' RETURNING id
        """),
            {"uid": uid},
        )
        refs = [
            str(
                db.scalar(
                    text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,result,feeling)
            VALUES(:uid,:tid,now(),current_date,60,:origin,'completed','已经会了') RETURNING public_id
        """),
                    {"uid": uid, "tid": tid, "origin": "legacy-" + str(i)},
                )
            )
            for i in range(n)
        ]
    data(
        post(
            client,
            "/api/v1/knowledge/topics/py.read/assessments",
            {
                "level": "applied",
                "progress_version": 0,
                "reason": "独立读表",
                "evidence_refs": [refs[0]],
            },
        ),
        201,
    )
    with admin.begin() as db:
        configure(db, uid, write=True)
        # Simulate an older conflicting feeling, independent of an active task review.
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,result,feeling,scope_kind)
            VALUES(:uid,:tid,now(),current_date,60,'later-step','completed','有些困难','step')
        """),
            {"uid": uid, "tid": tid},
        )
    a, b = goals
    x, y = read(route(client, a)), read(route(client, b))
    assert x["task_id"] == y["task_id"] and counts(client, a, b) == [(1, 2), (1, 2)]
    physical = data(
        post(
            client,
            "/api/v2/activities",
            {
                "intent": "record_only",
                "title": "只记一次",
                "task_id": x["task_id"],
                "origin_key": "manual-R",
                "local_day": DAY,
                "duration_sec": 900,
            },
        ),
        201,
    )
    assert set(physical["goal_ids"]) == {a, b}
    return a, b, x, y, refs


def reviews(client):
    meta = client.get("/api/v1/recycle-bin").json()["meta"]
    assert not meta["review_topics"]
    return meta["review_tasks"]


def restore_record(client, rid, item):
    path = f"/api/v1/recycle-bin/record/{rid}/decisions"
    key = headers()
    body = {"decision": "restore", "version": item["version"]}
    data(post(client, path, body, key))
    data(post(client, path, body, key))


@pytest.mark.parametrize("multiple,explicit", [(False, False), (True, False), (False, True)])
def test_delete_and_restore_legacy_credits(admin, client, temporary_learner, multiple, explicit):
    a, b, x, y, refs = original(client, admin, temporary_learner, 2 if multiple else 1)
    if explicit:
        data(decide(client, a, x, True))

    def evidence():
        return data(client.get("/api/v2/knowledge/topics/py.read"))["history"]

    before = evidence()
    assert before["evidence"][0]["evidence_refs"] == refs[:1]
    removed = move(client, "record", refs[0])
    assert not evidence()["evidence"][0]["evidence_refs"]
    assert evidence()["status"] == before["status"]
    assert counts(client, a, b) == [(int(explicit or multiple), 2), (int(multiple), 2)]
    assert reviews(client) == int(not multiple)
    assert read(route(client, a))["needs_review"] == (not multiple and not explicit)
    assert read(route(client, b))["needs_review"] == (not multiple)
    assert stats(client) == (1, 900)
    if explicit:
        data(decide(client, a, x, False))
        assert not read(route(client, a))["needs_review"]
    restore_record(client, refs[0], removed)
    assert counts(client, a, b) == [(int(not explicit), 2), (1, 2)] and not reviews(client)
    assert evidence() == before
    assert stats(client) == (1, 900)
    if not multiple:
        check_error(
            post(
                client,
                endpoint(b, y),
                {"checked": False, "expected_review": True, "route_version": 1},
            ),
            409,
            "PLAN_STALE",
        )


def test_independent_pending_material_review_survives(admin, client, manager, temporary_learner):
    login(client, manager.login())
    pending = data(
        post(
            client,
            library.INBOX,
            {
                "operation": "create",
                "items": [library.book(library.chapter("独立审核", "py.read"))],
            },
        ),
        201,
    )
    assert pending["state"] == "pending"
    a, b, x, y, refs = original(client, admin, temporary_learner)
    item = move(client, "record", refs[0])
    assert reviews(client) == 1
    restore_record(client, refs[0], item)
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT state FROM material_reviews WHERE id=:key AND submitted_by=:uid"),
                {"key": pending["id"], "uid": manager.id},
            )
            == "pending"
        )
        assert not db.scalar(
            text("SELECT count(*) FROM review_jobs WHERE user_id=:uid"),
            {"uid": temporary_learner.id},
        )


def test_purged_review_is_local_and_versioned(admin, client, temporary_learner, other):
    a, b, x, y, refs = original(client, admin, temporary_learner)
    gone = move(client, "record", refs[0])
    path = f"/api/v1/recycle-bin/record/{refs[0]}/decisions"
    assert post(client, path, erase(temporary_learner, gone["version"])).status_code == 204
    assert (
        post(client, path, {"decision": "restore", "version": gone["version"]}).status_code == 404
    )
    assert reviews(client) == 1
    choice = {"checked": True, "expected_review": True, "route_version": 1}
    data(post(client, endpoint(a, x), choice))
    assert counts(client, a, b) == [(1, 2), (0, 2)] and reviews(client) == 1
    assert read(route(client, b))["needs_review"]
    check_error(post(client, endpoint(a, x), {**choice, "checked": False}), 409, "PLAN_STALE")
    with admin.begin() as db:
        configure(db, other.id, write=True)
    login(client, other.login())
    check_error(post(client, endpoint(b, y), choice), 404, "NOT_FOUND")
    login(client, temporary_learner.login())
    data(post(client, endpoint(b, y), {**choice, "checked": False}))
    assert not reviews(client) and not read(route(client, b))["needs_review"]
    assert counts(client, a, b) == [(1, 2), (0, 2)]
    assert stats(client) == (1, 900)


def test_remove_only_record_note_and_review_are_not_task_credits(pilot, client, admin):
    a, b, x, y, lock, rec = fixture(client, admin, pilot.id, True)
    data(decide(client, a, x, True))
    invisible = move(client, "record", rec["id"])
    assert all(stats(client, g) == (0, 0) for g in [a, b, None])
    restore_record(client, rec["id"], invisible)
    assert all(stats(client, g) == (1, 900) for g in [a, b, None])
    memo = data(client.get(f"{V2}/{a}/lesson"))["notes"][0]["id"]
    for version, action in [(1, "trash"), (2, "restore")]:
        data(
            post(
                client,
                f"/api/v2/me/learning-items/{memo}/decisions",
                {"kind": "note", "version": version, "action": action},
            )
        )
        assert stats(client) == (1, 900) and not reviews(client)
    # Synthetic older review source, outside the January time interval of R.
    with admin.begin() as db:
        params = {"uid": pilot.id, "task": x["task_id"]}
        followup = str(
            db.scalar(
                text("""
          WITH base AS (
             INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,started_at,ended_at)
             SELECT :uid,id,'旧练习','核对','task','settled',now(),now() FROM tasks WHERE user_id=:uid AND public_id=:task
             RETURNING id,task_id
          ), origin AS (
             INSERT INTO study_records(user_id,task_id,session_id,occurred_at,local_day,duration_sec,origin_key)
             SELECT :uid,task_id,id,now(),current_date,60,'first' FROM base RETURNING id,task_id,session_id
          ), need AS (
             INSERT INTO difficulties(user_id,task_id,session_id,record_id,category,description)
             SELECT :uid,task_id,session_id,id,'knowledge','核对' FROM origin RETURNING id,task_id
          ), supplement AS (
             INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,recommendation_id,started_at,ended_at)
             SELECT :uid,task_id,'旧补学','核对','task','settled',id,now(),now() FROM need RETURNING id,task_id,recommendation_id
          )
          INSERT INTO study_records(user_id,task_id,session_id,recommendation_id,occurred_at,local_day,duration_sec,origin_key)
          SELECT :uid,task_id,id,recommendation_id,now(),current_date,45,'supplement' FROM supplement RETURNING public_id
        """),
                params,
            )
        )
    item = move(client, "record", followup)
    assert not reviews(client)
    restore_record(client, followup, item)
    assert counts(client, a, b) == [(1, 2), (0, 2)] and not reviews(client)
    with admin.connect() as db:
        assert calendar(db, pilot.id) == lock
