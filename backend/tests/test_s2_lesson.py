"""S2 lesson reads on a real isolated database, including existing S1 notes."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from test_goals import GOALS, data, headers, login
from test_s1_history import add, enroll, remember, route, window
from test_s1_routes import pending, save

NEXT = "/api/v2/me/next-lesson"


@pytest.fixture
def user(admin, temporary_learner, client):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    return temporary_learner


def link(gid):
    return f"/api/v2/goals/{gid}/lesson"


def test_one_owner_one_step_no_implicit_effects(client, user, admin):
    assert data(client.get(NEXT)) is None
    gid, nodes = route(client, "本月汇总")
    a = data(client.get(NEXT))
    assert a["selected"] == nodes["py.files"]
    assert a["resume"]["position_version"] == 0
    assert a["template_id"] == "excel-monthly" and a["goal_title"] == "本月汇总"
    note = add(client, gid, nodes["py.rename"], "金额（元）先改成金额")
    other, _ = route(client, "另一个目标")
    remember(client, window())
    for url in (NEXT, link(gid), link(gid) + "?step=" + nodes["py.rename"]):
        p = data(client.get(url))
        assert p["goal_id"] == gid and p["selected"] == nodes["py.rename"]
        assert p["nodes"][3]["bookmarked"] and p["nodes"][3]["material"]["material_version"]
        assert p["notes"][0]["id"] == note and len(p["notes"]) == 1
        assert p["completed"] == 0 and p["resume"]["position_version"] == 1
    assert not data(client.get(link(other)))["notes"]
    preview = data(client.get(link(gid), params={"task": a["nodes"][1]["task_id"]}))
    assert (
        preview["selected"] == nodes["py.read"]
        and preview["resume"]["node_id"] == nodes["py.rename"]
    )
    with admin.begin() as db:
        for table in ("study_sessions", "study_records"):
            assert (
                db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:u"), {"u": user.id})
                == 0
            )


def test_unknown_foreign_and_ambiguous_reference(user, client, learners, admin):
    gid, nodes = route(client, "旧步骤")
    second, _ = route(client, "另一条路线")
    assert client.get(link(second), params={"step": nodes["py.rename"]}).status_code == 404
    assert client.get(link(gid), params={"task": str(uuid4())}).status_code == 404
    assert (
        client.get(link(gid), params={"task": str(uuid4()), "step": nodes["py.read"]}).status_code
        == 422
    )
    login(client, learners[0].login())
    assert client.get(link(gid)).status_code == 404 and client.get(NEXT).status_code == 404
    enroll(admin, learners[0])
    login(client, learners[0].login())
    assert client.get(link(gid)).status_code == 404
    assert data(client.get(NEXT)) is None


def test_stop_writes_keeps_reading_and_early_review(client, user, admin):
    gid, nodes = route(client, "无需验收结果")
    note = add(client, gid, nodes["py.rename"], "留下原文")
    plan = data(client.get(NEXT))
    body = {"action": "complete", "version": plan["goal_version"], "outcome_ids": []}
    data(client.post(f"{GOALS}/{gid}/transitions", json=body, headers=headers()))
    assert data(client.get(NEXT)) is None
    result = data(client.get(link(gid)))
    assert result["goal_state"] == "completed" and result["achieved_at"]
    assert result["selected"] == nodes["py.rename"] and result["notes"][0]["id"] == note
    assert result["completed"] == 0 and all(not n["checked"] for n in result["nodes"])
    enroll(admin, user, False)
    login(client, user.login())
    assert data(client.get(link(gid))) == result


def test_gap_has_no_stale_link(user, client):
    gid = pending(client)
    save(client, gid, language="zh-CN")
    p = data(client.get(link(gid)))
    gap = next(n for n in p["nodes"] if n["gap"])
    other = data(client.get(link(gid), params={"step": gap["node_id"]}))
    assert other["selected"] == gap["node_id"] and not gap["material"]
    assert not other["resume"]["node_id"]


def test_record_from_lesson_keeps_task_independent(user, client):
    gid, nodes = route(client, "记录")
    p = data(client.get(link(gid)))
    origin = str(uuid4())
    command = {
        "intent": "record_only",
        "origin_key": origin,
        "local_day": p["today"],
        "title": "统一表头",
        "goal_id": gid,
        "node_id": nodes["py.rename"],
    }
    h = headers()
    a = data(client.post("/api/v2/activities", json=command, headers=h), 201)
    assert a["result"] is None and a["duration_sec"] is None and a["node_id"] == nodes["py.rename"]
    assert a == data(client.post("/api/v2/activities", json=command, headers=h), 201)
    assert data(client.get(link(gid)))["completed"] == 0
