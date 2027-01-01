"""H02, goal-local marks, and the pending-goal exit on an isolated database."""

import pytest
from sqlalchemy import text
from test_goals import GOAL, GOALS, check_error, data, headers, login

from app.s1 import configure

V2 = "/api/v2/goals"


@pytest.fixture
def pilot(admin, client, temporary_learner):
    uid = temporary_learner.id
    with admin.begin() as db:
        configure(db, uid, write=True)
    login(client, temporary_learner.login())
    return uid


def pending(client):
    goal = data(client.post(GOALS, json=GOAL, headers=headers()), 201)
    return goal["id"]


def proposal(client, goal, **options):
    opts = {"goal_version": 1, **options}
    result = data(client.post(f"{V2}/{goal}/route-previews", json=opts))
    return {**opts, "input_revision": result["input_revision"], "accept_gaps": True}


def save(client, goal, **options):
    body = proposal(client, goal, **options)
    return data(client.post(f"{V2}/{goal}/routes", json=body, headers=headers()), 201)


def test_zh_six_gaps_and_compatible_reader(pilot, client, admin):
    goal = pending(client)
    body = proposal(client, goal, language="zh-CN")
    path = f"{V2}/{goal}/routes"
    check_error(
        client.post(path, json={**body, "accept_gaps": False}, headers=headers()),
        409,
        "MATERIAL_GAP",
    )
    check_error(
        client.post(path, json={**body, "input_revision": 0}, headers=headers()), 409, "PLAN_STALE"
    )
    key = headers()
    response = client.post(path, json=body, headers=key)
    result = data(response, 201)
    assert response.headers["Location"] == path[:-1]
    assert len(result["nodes"]) == 8 and len(result["dependencies"]) == 7
    assert [n["stage"] for n in result["nodes"]] == [1, 1, 2, 2, 2, 3, 3, 4]
    assert sum(n["gap"] is not None for n in result["nodes"]) == 6
    assert all(
        n["material"] is None or n["material"]["language"] == "zh-CN" for n in result["nodes"]
    )
    assert all(n["task_id"] is None and n["reason"] for n in result["nodes"] if n["gap"])
    assert result["schedule_count"] == 0 and result["route_version"] == 1
    with admin.begin() as db:
        configure(db, pilot, write=False)
    assert data(client.get(path[:-1])) == result
    replay = client.post(path, json=body, headers=key)
    assert data(replay, 201) == result and replay.headers["Idempotency-Replayed"] == "true"
    check_error(client.post(path, json=body, headers=headers()), 409, "FEATURE_DISABLED")


def test_all_missing_explicit_and_no_empty_tasks(pilot, client, admin):
    goal = pending(client)
    body = proposal(
        client,
        goal,
        excluded_media_types=[
            "course",
            "video",
            "book",
            "document",
            "project",
            "tutorial",
            "reference",
        ],
    )
    path = f"{V2}/{goal}/routes"
    legacy = {k: v for k, v in body.items() if k not in ("accept_gaps", "goal_version")}
    check_error(
        client.post(f"{GOALS}/{goal}/routes", json=legacy, headers=headers()), 409, "MATERIAL_GAP"
    )
    key = headers()
    route = data(client.post(path, json=body, headers=key), 201)
    assert len(route["nodes"]) == 8 and len(route["dependencies"]) == 7
    assert all(
        n["gap"] == "NO_ELIGIBLE_MATERIAL" and not n["material"] and n["task_id"] is None
        for n in route["nodes"]
    )
    assert data(client.post(path, json=body, headers=key), 201) == route
    assert len(data(client.get(f"{GOALS}/{goal}/route"))["stages"]) == 4
    with admin.connect() as db:
        for table in ["tasks", "task_goals", "plan_entries"]:
            assert (
                db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot})
                == 0
            )


def test_single_gap_rollback_and_binding(pilot, client, admin, monkeypatch):
    from app import route_v2
    from app.http import Problem

    goal = pending(client)
    path = f"{V2}/{goal}/route"
    old = proposal(client, goal)
    with admin.begin() as db:
        db.execute(text("UPDATE resource_items SET active=false WHERE code='rename'"))
    try:
        check_error(client.post(path + "s", json=old, headers=headers()), 409, "PLAN_STALE")
        body = proposal(client, goal)
        key = headers()
        real = route_v2.persist_graph

        def interrupt(*args):
            real(*args)
            raise Problem(503, "SERVICE_UNAVAILABLE", "合成中断")

        with monkeypatch.context() as patch:
            patch.setattr(route_v2, "persist_graph", interrupt)
            check_error(client.post(path + "s", json=body, headers=key), 503, "SERVICE_UNAVAILABLE")
        with admin.connect() as db:
            for table in [
                "route_heads",
                "route_nodes",
                "stages",
                "task_goals",
                "tasks",
                "route_edges",
            ]:
                assert (
                    db.scalar(
                        text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot}
                    )
                    == 0
                )
        saved = data(client.post(path + "s", json=body, headers=key), 201)
        node = saved["nodes"][3]
        assert node["topic_id"] == "py.rename" and node["gap"] == "NO_ELIGIBLE_MATERIAL"
        assert sum(not n["material"] for n in saved["nodes"]) == 1
        assert saved["nodes"][4]["material"]["item_id"] == "subset"
        bind = f"{path}/nodes/{node['node_id']}/material"
        unavailable = data(client.get(bind + "s"))
        assert unavailable["items"] == []
        resume = f"{V2}/{goal}/resume"
        before_position = data(
            client.put(
                resume,
                json={
                    "node_id": node["node_id"],
                    "route_version": 1,
                    "position_version": 0,
                    "position": "核对单位",
                },
                headers=headers(),
            )
        )
        notes = f"{path}/nodes/{node['node_id']}/notes"
        note_key = headers()
        note = data(client.post(notes, json={"text": "先核对金额单位。"}, headers=note_key), 201)
        assert (
            data(client.post(notes, json={"text": "先核对金额单位。"}, headers=note_key), 201)
            == note
        )
        with admin.begin() as db:
            configure(db, pilot, write=False)
        assert data(client.get(f"{notes}/{note['id']}")) == note
        assert data(client.get(path)) == saved
        with admin.begin() as db:
            configure(db, pilot, write=True)
    finally:
        with admin.begin() as db:
            db.execute(text("UPDATE resource_items SET active=true WHERE code='rename'"))
    options = data(client.get(bind + "s"))
    selection = {
        "route_version": 1,
        "item_id": "rename",
        "input_revision": options["input_revision"],
    }
    check_error(
        client.post(bind, json={**selection, "item_id": "concat"}, headers=headers()),
        422,
        "INVALID_REFERENCE",
    )
    check_error(
        client.post(
            bind,
            json={**selection, "input_revision": unavailable["input_revision"]},
            headers=headers(),
        ),
        409,
        "PLAN_STALE",
    )
    key = headers()
    filled = data(client.post(bind, json=selection, headers=key))
    assert filled["material"]["item_id"] == "rename" and filled["route_version"] == 2
    assert data(client.post(bind, json=selection, headers=key)) == filled
    now = data(client.get(path))
    assert [n["node_id"] for n in now["nodes"]] == [n["node_id"] for n in saved["nodes"]]
    assert now["route_id"] == saved["route_id"] and now["dependencies"] == saved["dependencies"]
    assert all(not n["gap"] and not n["scheduled"] for n in now["nodes"])
    assert data(client.get(f"{notes}/{note['id']}")) == note
    after_position = data(client.get(resume))
    assert after_position["material"]["item_id"] == "rename"
    for field in ["position", "position_version", "node_id", "id", "updated_at"]:
        assert after_position[field] == before_position[field]


def test_shared_marks_stale_preview_scope_and_restore(pilot, client, admin):
    a = pending(client)
    b = pending(client)
    aa = save(client, a)
    bb = save(client, b)
    x, y = aa["nodes"][1], bb["nodes"][1]
    assert x["node_id"] != y["node_id"] and x["task_id"] == y["task_id"]
    link = f"{V2}/{a}/route/nodes/{x['node_id']}/mark"
    peer = f"{V2}/{b}/route/nodes/{y['node_id']}/mark"
    single = {"route_version": 1, "checked": True}
    both = {**single, "also": [{"goal_id": b, "node_id": y["node_id"], "route_version": 1}]}
    impact = data(client.post(link + "-preview", json=both))
    assert [i["before"] for i in impact["targets"]] == [False, False]
    data(client.post(peer, json=single, headers=headers()))
    check_error(
        client.post(
            link, json={**both, "input_revision": impact["input_revision"]}, headers=headers()
        ),
        409,
        "PLAN_STALE",
    )
    assert data(client.get(f"{V2}/{a}/route"))["completed"] == 0
    assert data(client.get(f"{GOALS}/{b}/progress"))["completed"] == 1
    both["also"][0]["route_version"] = 2
    both["input_revision"] = data(client.post(link + "-preview", json=both))["input_revision"]
    key = headers()
    result = data(client.post(link, json=both, headers=key))
    assert data(client.post(link, json=both, headers=key)) == result
    assert data(client.get(f"{V2}/{a}/route"))["completed"] == 1
    data(client.post(peer, json={"checked": False, "route_version": 3}, headers=headers()))
    assert data(client.get(f"{GOALS}/{b}/progress"))["completed"] == 0
    for action, expected in [("skip", 0), ("restore", 1)]:
        ver = data(client.get(f"{GOALS}/{a}"))["version"]
        data(
            client.post(
                f"{GOALS}/{a}/tasks",
                json={"task_id": x["task_id"], "action": action, "version": ver},
                headers=headers(),
            )
        )
        after = data(client.get(f"{V2}/{a}/route"))
        assert after["completed"] == expected and after["total"] == 7 + expected
        assert after["nodes"][1]["node_id"] == x["node_id"]
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM study_records WHERE user_id=:uid"), {"uid": pilot})
            == 0
        )


@pytest.mark.parametrize("action", ["archive", "complete"])
def test_pending_exit_and_stale_confirmation(pilot, client, admin, action):
    goal = pending(client)
    body = proposal(client, goal)
    path = f"{GOALS}/{goal}"
    key = headers()
    choice = {"version": 1, "action": action}
    for _ in range(2):
        result = data(client.post(path + "/transitions", json=choice, headers=key))
        assert result["goal"]["state"] == ("archived" if action == "archive" else "completed")
    before = data(client.get(path + "/progress"))
    assert before["goal"]["has_route"] is False
    assert not data(client.get(path))["has_route"]
    assert (before["achieved_at"] is not None) == (action == "complete")
    if action == "complete":
        data(
            client.post(
                path + "/transitions", json={"version": 2, "action": "archive"}, headers=headers()
            )
        )
        assert data(client.get(path + "/progress"))["achieved_at"] == before["achieved_at"]
    check_error(client.post(f"{V2}/{goal}/routes", json=body, headers=headers()), 409, "PLAN_STALE")
    check_error(client.get(f"{V2}/{goal}/route"), 404, "NOT_FOUND")
    with admin.connect() as db:
        for table in ["tasks", "task_goals", "route_nodes", "plan_entries", "study_records"]:
            assert (
                db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot})
                == 0
            )
    other = pending(client)
    save(client, other)
    check_error(
        client.post(f"{GOALS}/{other}/transitions", json=choice, headers=headers()),
        409,
        "PLAN_STALE",
    )


def test_legacy_mapping_deleted_evidence_and_personal_override(admin, client, temporary_learner):
    from test_goal_lifecycle import confirm

    uid = temporary_learner.id
    login(client, temporary_learner.login())
    path_a, aa = confirm(client)
    path_b, bb = confirm(client)
    assert aa[0]["task_id"] == bb[0]["task_id"]
    with admin.begin() as db:
        tid = db.scalar(
            text("""
            UPDATE tasks SET state='completed',completed_at=now() WHERE public_id=:id RETURNING id
        """),
            {"id": aa[0]["task_id"]},
        )
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,result)
            VALUES (:uid,:tid,now(),current_date,900,'synthetic-legacy','completed')
        """),
            {"uid": uid, "tid": tid},
        )
        configure(db, uid, write=True)
        db.execute(text("SELECT map_legacy_routes(:uid)"), {"uid": uid})
        assert (
            db.scalar(text("SELECT count(*) FROM route_nodes WHERE user_id=:uid"), {"uid": uid})
            == 4
        )
        assert (
            db.scalar(text("SELECT count(*) FROM route_edges WHERE user_id=:uid"), {"uid": uid})
            == 2
        )
    url_a = path_a.replace("/v1/", "/v2/") + "/route"
    url_b = path_b.replace("/v1/", "/v2/") + "/route"
    a = data(client.get(url_a))
    assert a["completed"] == 1 and a["total"] == 2
    assert data(client.get(url_b))["completed"] == 1
    node = a["nodes"][0]
    mark = f"{url_a}/nodes/{node['node_id']}/mark"
    data(client.post(mark, json={"checked": True, "route_version": 1}, headers=headers()))
    with admin.begin() as db:
        db.execute(
            text("UPDATE study_records SET deleted_at=clock_timestamp() WHERE user_id=:uid"),
            {"uid": uid},
        )
    assert data(client.get(url_a))["completed"] == 1
    assert data(client.get(url_b))["nodes"][0]["needs_review"] is True
    peer_node = data(client.get(url_b))["nodes"][0]["node_id"]
    assert data(client.get(path_b + "/progress"))["tasks"][0]["node_id"] == peer_node
    assert data(client.get(path_b + "/route"))["stages"][0]["steps"][0]["node_id"] == peer_node
    # Newer records are activities, never replacement evidence for an older
    # task. Even an old-format client reporting completion cannot lift review.
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,result)
            VALUES (:uid,:tid,now(),current_date,60,'synthetic-after-rollout','completed')
        """),
            {"uid": uid, "tid": tid},
        )
        db.execute(text("SELECT map_legacy_routes(:uid)"), {"uid": uid})
    assert data(client.get(url_b))["nodes"][0]["needs_review"] is True
    assert data(client.get(url_b))["completed"] == 0
    data(client.post(mark, json={"checked": False, "route_version": 2}, headers=headers()))
    assert not data(client.get(url_a))["nodes"][0]["needs_review"]
    with admin.begin() as db:
        db.execute(
            text("UPDATE study_records SET deleted_at=NULL WHERE user_id=:uid"), {"uid": uid}
        )
    assert data(client.get(url_b))["completed"] == 1
    assert data(client.get(url_a))["completed"] == 0


def test_one_remaining_legacy_source_and_no_credit_for_short_step(admin, client, temporary_learner):
    from test_goal_lifecycle import confirm

    uid = temporary_learner.id
    login(client, temporary_learner.login())
    path, steps = confirm(client)
    with admin.begin() as db:
        for label, step, scope in [
            ("old-a", 0, "task"),
            ("old-b", 0, "task"),
            ("old-step", 1, "step"),
        ]:
            tid = db.scalar(
                text("""
                UPDATE tasks SET state='completed',completed_at=now() WHERE public_id=:id RETURNING id
            """),
                {"id": steps[step]["task_id"]},
            )
            db.execute(
                text("""
                INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,
                                          result,scope_kind)
                VALUES (:uid,:tid,now(),current_date,900,:key,'completed',:scope)
            """),
                {"uid": uid, "tid": tid, "key": label, "scope": scope},
            )
        configure(db, uid, write=True)
    url = path.replace("/v1/", "/v2/") + "/route"
    before = data(client.get(url))
    assert before["completed"] == 1
    assert before["nodes"][1]["checked"] is False
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE study_records SET deleted_at=now() WHERE user_id=:uid AND origin_key='old-a'
        """),
            {"uid": uid},
        )
    assert data(client.get(url)) == before


def test_chinese_gap_rejects_permanent_inversion(pilot, client, admin):
    from test_library import book, chapter, private

    from app.s1 import FEATURES

    # S1 filled gaps from the owner's private books automatically. Keep that
    # fixture for the legacy ordering assertion. S4 tests opt into a book first.
    with admin.begin() as db:
        configure(db, pilot, write=True, features=FEATURES - {"s4_learning"})

    topics = ["py.read", "py.select", "py.concat", "py.check", "py.export"]
    private(client, book(*(chapter("自备练习 " + topic, topic, minutes=10) for topic in topics)))
    goal = pending(client)
    saved = save(client, goal, language="zh-CN")
    assert [n["topic_id"] for n in saved["nodes"] if n["gap"]] == ["py.rename"]
    move = {
        "action": "move",
        "version": saved["goal_version"],
        "task_id": saved["nodes"][2]["task_id"],
        "ordinal": saved["nodes"][4]["ordinal"],
    }
    check_error(
        client.post(f"{GOALS}/{goal}/tasks", json=move, headers=headers()), 409, "STATE_CONFLICT"
    )
    assert data(client.get(f"{V2}/{goal}/route")) == saved


def test_open_later_material_even_if_earlier_gap_or_checked(pilot, client, admin):
    from test_study import start, transition

    goal = pending(client)
    with admin.begin() as db:
        db.execute(text("UPDATE resource_items SET active=false WHERE code='rename'"))
    try:
        saved = save(client, goal)
        select = saved["nodes"][4]
        assert select["material"]["item_id"] == "subset" and saved["nodes"][3]["gap"]
        # The gap has no task_links on either side. A permanent swap would
        # invert both edges despite each old task being independently usable.
        before = data(
            client.put(
                f"{V2}/{goal}/resume",
                json={
                    "route_version": 1,
                    "position_version": 0,
                    "node_id": saved["nodes"][3]["node_id"],
                    "position": "从金额单位开始",
                },
                headers=headers(),
            )
        )
        for left, right in [(2, 4), (4, 2)]:
            move = {
                "action": "move",
                "version": saved["goal_version"],
                "task_id": saved["nodes"][left]["task_id"],
                "ordinal": saved["nodes"][right]["ordinal"],
            }
            check_error(
                client.post(f"{GOALS}/{goal}/tasks", json=move, headers=headers()),
                409,
                "STATE_CONFLICT",
            )
            assert data(client.get(f"{V2}/{goal}/route")) == saved
            assert data(client.get(f"{V2}/{goal}/resume")) == before
        mark = f"{V2}/{goal}/route/nodes/{select['node_id']}/mark"
        for version, checked in enumerate([None, True, False]):
            if checked is not None:
                data(
                    client.post(
                        mark, json={"route_version": version, "checked": checked}, headers=headers()
                    )
                )
            session = start(client, select["task_id"], item_id="subset")
            assert session["state"] == "running"
            transition(client, session, "abandon")
        check_error(
            client.post(
                "/api/v1/study-sessions",
                json={"task_id": select["task_id"], "item_id": "rename"},
                headers=headers(),
            ),
            422,
            "INVALID_REFERENCE",
        )
    finally:
        with admin.begin() as db:
            db.execute(text("UPDATE resource_items SET active=true WHERE code='rename'"))


def test_cannot_cross_goals_or_read_after_trash(pilot, client, admin, learners):
    goal = pending(client)
    other = pending(client)
    saved = save(client, goal)
    save(client, other)
    node = saved["nodes"][0]["node_id"]
    tail = f"/route/nodes/{node}/mark"
    body = {"route_version": 1, "checked": True}
    check_error(client.post(f"{V2}/{other}" + tail, json=body, headers=headers()), 404, "NOT_FOUND")
    key = headers()
    data(client.post(f"{V2}/{goal}" + tail, json=body, headers=key))
    check_error(
        client.post(f"{V2}/{goal}" + tail, json={**body, "checked": False}, headers=key),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    old = data(client.get(f"{GOALS}/{goal}"))
    assert (
        client.delete(
            f"{GOALS}/{goal}", headers=headers(match=f'"{goal}.{old["version"]}"')
        ).status_code
        == 204
    )
    check_error(client.post(f"{V2}/{goal}" + tail, json=body, headers=key), 404, "NOT_FOUND")
    login(client, learners[0].login())
    check_error(client.get(f"{V2}/{other}/route"), 404, "NOT_FOUND")
