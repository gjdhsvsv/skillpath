"""S6-03/04. HTTP integration with the isolated learner and the real review inbox."""

import conftest
import pytest
from sqlalchemy import text
from test_goals import GOALS, data, login
from test_library import INBOX, decide, manager, operator  # noqa: F401
from test_s1_history import add, enroll, route
from test_s1_routes import save
from test_s5_reuse import OUT, finish_goal, post

from app import chart_trial

other = conftest.temporary_learner
PREVIEW = "/api/v2/chart-previews"
CONFIRM = "/api/v2/chart-goals"
CASE = "/api/v2/case-practices/file-organize"
CANDIDATE = "/api/v2/admin/case-practices"


@pytest.fixture
def pilot(admin, client, temporary_learner):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    return temporary_learner


def proposal(client, **source):
    trial = {"sample": "monthly", **source}
    plan = data(post(client, PREVIEW, trial))
    assert plan["steps"] == 4 and len(plan["stages"]) == 2
    body = {
        **trial,
        "confirm": True,
        **{k: plan[k] for k in ("issued_at", "preview_id", "revision")},
    }
    return body, {"Idempotency-Key": plan["preview_id"]}


def counts(admin, user):
    with admin.connect() as db:
        return tuple(
            db.scalar(
                text("SELECT count(*) FROM " + table + " WHERE user_id=:uid"), {"uid": user.id}
            )
            for table in ("goals", "tasks", "study_records", "route_heads", "outcomes")
        )


def test_trial_keeps_original_and_replays_one_pending(pilot, client, admin):
    gid, nodes = route(client, "合并月报")
    add(client, gid, nodes["py.read"], "读表对照")
    out = data(post(client, OUT, {"title": "合并完成", "description": "五笔", "goal_id": gid}), 201)
    end = finish_goal(client, gid, version=2)
    assert out["goal_template"] == "excel-monthly"
    url = f"/api/v2/goals/{gid}/lesson"
    old = data(client.get(url))
    start = counts(admin, pilot)
    values = {"goal_id": gid, "outcome_id": out["id"], "outcome_version": 1}
    proposal(client, **values)
    proposal(client, sample="standalone")
    body, key = proposal(client, **values)
    assert post(client, CONFIRM, {**body, "sample": "standalone"}, key).status_code == 409
    assert post(client, CONFIRM, {**body, "confirm": False}, key).status_code == 422
    assert post(client, CONFIRM, {**body, "confirm": 1}, key).status_code == 422
    assert post(client, PREVIEW, {"sample": "monthly", **values, "filters": {}}).status_code == 422
    assert post(client, CONFIRM, body).status_code == 409
    assert counts(admin, pilot) == start
    goal = data(post(client, CONFIRM, body, key), 201)
    assert (
        goal["state"] == "pending"
        and goal["template_id"] == "sales-chart"
        and not goal["has_route"]
    )
    assert goal["options"]["chart_sample"] == "monthly"
    assert data(post(client, CONFIRM, body, key), 201) == goal
    assert counts(admin, pilot) == (start[0] + 1, *start[1:])
    assert data(client.get(url)) == old
    assert data(client.get(f"{GOALS}/{gid}")) == end
    save(client, goal["id"])
    assert data(client.get("/api/v2/goals/" + goal["id"] + "/lesson"))["chart_sample"] == "monthly"


def test_standalone_and_expiry(client, admin, pilot, monkeypatch):
    monkeypatch.setattr(chart_trial, "time", lambda: 1000)
    body, key = proposal(client, sample="standalone")
    monkeypatch.setattr(chart_trial, "time", lambda: 1900)
    assert post(client, CONFIRM, body, key).status_code == 409
    body, key = proposal(client, sample="standalone")
    monkeypatch.setattr(chart_trial, "time", lambda: 2799)
    goal = data(post(client, CONFIRM, body, key), 201)
    assert "chart_sample" not in goal["options"]
    enroll(admin, pilot, False)
    assert post(client, PREVIEW, {"sample": "standalone"}).status_code == 409
    assert data(post(client, CONFIRM, body, key), 201) == goal
    assert counts(admin, pilot) == (1, 0, 0, 0, 0)


def test_sample_keeps_only_explicit_material_preferences(client, pilot):
    filters = {"language": "zh-CN", "excluded_media_types": ["video"], "session_min": 15}
    body, key = proposal(client, sample="standalone", filters=filters)
    assert post(client, CONFIRM, {**body, "filters": {}}, key).status_code == 409
    goal = data(post(client, CONFIRM, body, key), 201)
    assert all(goal["options"][k] == v for k, v in filters.items())
    assert not goal["options"]["known_topic_ids"] and not goal["options"]["selected_resources"]
    filters["selected_resources"] = {"1": "pandas-start"}
    assert post(client, PREVIEW, {"sample": "standalone", "filters": filters}).status_code == 422


def test_stale_goal_or_artifact_and_privacy(client, pilot, admin, other):
    gid, _ = route(client, "第一份月报")
    out = data(
        post(client, OUT, {"title": "五笔", "goal_id": gid, "description": "本人合成样例"}), 201
    )
    values = {"goal_id": gid, "outcome_id": out["id"], "outcome_version": 1}
    body, key = proposal(client, **values)
    with admin.begin() as db:
        db.execute(text("UPDATE outcomes SET version=2 WHERE id=:id"), {"id": out["id"]})
    assert post(client, CONFIRM, body, key).status_code == 409
    body, key = proposal(client, goal_id=gid)
    finish_goal(client, gid, version=2)
    assert post(client, CONFIRM, body, key).status_code == 409
    assert counts(admin, pilot)[0] == 1
    enroll(admin, other)
    login(client, other.login())
    assert post(client, PREVIEW, {"sample": "monthly", **values}).status_code == 404
    assert post(client, CONFIRM, body, key).status_code == 404
    assert counts(admin, other)[0] == 0


def test_inbox_publication_location_withdrawal(manager, pilot, client, admin, other):  # noqa: F811
    assert client.get(CANDIDATE).status_code == 403
    assert not data(client.get(CASE))["items"]
    login(client, manager.login())
    candidate = data(client.get(CANDIDATE))
    entry = data(post(client, INBOX, {"operation": "create", "items": candidate}), 201)
    assert entry["state"] == "pending" and not entry["issues"], entry
    login(client, pilot.login())
    assert not data(client.get(CASE))["items"]
    login(client, manager.login())
    code = data(decide(client, entry))["published_codes"][0]
    login(client, pilot.login())
    items = data(client.get(CASE))["items"]
    assert [(i["stage"], i["topic_id"]) for i in items] == [
        (1, "py.pathparts"),
        (2, "py.conflicts"),
        (3, "py.move"),
    ]
    assert all(i["resource_id"] == code and i["guidance"] and i["location"] for i in items)
    for query in ["language=en", "exclude_project=true"]:
        assert not data(client.get(CASE + "?" + query))["items"]
    gid = data(post(client, GOALS, {"title": "整理文件", "template_id": "file-organize"}), 201)[
        "id"
    ]
    plan = save(client, gid, language="zh-CN")
    node = next(n for n in plan["nodes"] if n["topic_id"] == "py.conflicts")
    assert node["material"]["resource_id"] == code
    url = CASE + "?goal_id=" + gid
    assert len(data(client.get(url))["items"]) == 3
    enroll(admin, other)
    login(client, other.login())
    assert client.get(url).status_code == 404
    login(client, manager.login())
    removal = data(
        post(client, INBOX, {"operation": "withdraw", "target_id": code, "base_version": 1}), 201
    )
    data(decide(client, removal))
    login(client, pilot.login())
    assert not data(client.get(CASE))["items"]
    after = data(client.get(url))
    assert not after["items"] and "py.conflicts" in after["unavailable"]
    now = data(client.get(f"/api/v2/goals/{gid}/lesson"))
    assert next(n for n in now["nodes"] if n["topic_id"] == "py.conflicts")["material"] is None
