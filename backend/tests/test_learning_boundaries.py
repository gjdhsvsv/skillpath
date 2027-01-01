"""M6 checks at handoffs between routes, sessions, the library and privacy controls."""

import pytest
import test_privacy
from sqlalchemy import text
from test_goal_lifecycle import (
    API,
    KNOW,
    SESSIONS,
    confirm,
    data,
    decide,
    finish,
    headers,
    login,
    post,
    start,
    transition,
    workspace,
)
from test_study import WORKSPACE

personal = test_privacy.personal


@pytest.mark.parametrize("action", ["complete", "archive", "trash"])
@pytest.mark.parametrize("paused", [False, True])
def test_leaving_the_only_goal_requires_settling_a_paused_session(client, personal, action, paused):
    path, steps = confirm(client)
    attempt = transition(client, start(client, steps[0]["task_id"]), "pause", position="第 3 步")
    if paused:
        decide(client, path, "pause")
    before = client.get(path)

    def leave():
        if action == "trash":
            return client.delete(path, headers=headers(etag=before.headers["etag"]))
        return post(
            client, path + "/transitions", {"action": action, "version": data(before)["version"]}
        )

    assert leave().status_code == 409
    assert data(client.get(path)) == data(before)
    if paused:
        decide(client, path, "resume")
    assert workspace(client)["sessions"][0]["id"] == attempt["id"]
    transition(client, attempt, "abandon")
    assert decide(client, path, "archive")["state"] == "archived"


def test_shared_paused_session_keeps_other_active_entry(client, temporary_learner):
    login(client, temporary_learner)
    first, a = confirm(client)
    second, b = confirm(client, title="门店月报核对")
    assert a[0]["task_id"] == b[0]["task_id"]
    attempt = transition(client, start(client, a[0]["task_id"]), "pause")
    assert decide(client, first, "archive")["state"] == "archived"
    assert workspace(client)["sessions"][0]["id"] == attempt["id"]
    assert data(client.get(second))["state"] == "active"


def test_reject_invalidating_knowledge_required_by_a_preset(client, temporary_learner, admin):
    with admin.begin() as db:
        db.execute(
            text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": temporary_learner.id}
        )
    login(client, temporary_learner)
    path = API + "/admin/knowledge"
    before = data(client.get(path))
    node = next(t.copy() for t in before["topics"] if t["code"] == "py.export")
    node.pop("merged_into", None)
    for operation in [
        {"merges": [{"source": "py.export", "target": "py.check"}]},
        {"topics": [{**node, "active": False}]},
    ]:
        payload = {"version": before["version"], **operation}
        response = client.post(path + "/previews", json=payload)
        assert response.status_code == 422 and "py.export" in response.text
        assert (
            post(
                client, path + "/decisions", {"batch": payload, "input_revision": "0" * 64}
            ).status_code
            == 422
        )
        assert data(client.get(path)) == before
    assert (
        data(client.post(API + "/goal-previews", json={"template_id": "excel-monthly"}))["plan"][
            "gaps"
        ]
        == []
    )


def test_supplement_respects_goal_requirements_in_picker_and_write(client, temporary_learner):
    login(client, temporary_learner)
    path, _ = confirm(client, target_topic_ids=["py.files"], language="zh-CN")
    goal = data(client.get(path))
    options = KNOW + "/topics/py.read"
    assert data(client.get(options))["materials"]
    assert not data(client.get(options, params={"for_goal_id": goal["id"]}))["materials"]
    exercise = {"action": "add", "version": goal["version"], "topic_id": "py.read", "item_id": "io"}
    response = post(client, path + "/tasks", exercise)
    assert response.status_code == 422 and response.json()["error"]["code"] == "MATERIAL_GAP"
    assert data(client.get(path + "/progress"))["total"] == 1


def test_old_chapter_cannot_open_changed_activity_or_reuse_new_attempt(client, temporary_learner):
    login(client, temporary_learner)
    _, steps = confirm(client)
    task = steps[0]["task_id"]
    stale = {"task_id": task, "item_id": "read-excel"}
    assert post(client, SESSIONS, stale).status_code == 422
    assert not workspace(client)["sessions"]
    running = start(client, task, item_id=steps[0]["material"]["item_id"])
    assert post(client, SESSIONS, stale).status_code == 422
    assert workspace(client)["sessions"][0]["id"] == running["id"]


def test_deleted_evidence_is_not_counted_across_goal_routes_and_home(client, personal):
    path, steps = confirm(client)
    record = finish(client, start(client, steps[0]["task_id"]), "completed", duration_sec=600)
    assert data(client.get(path + "/progress"))["completed"] == 1
    test_privacy.move(client, "record", record["id"])
    result = data(client.get(path + "/progress"))
    assert result["tasks"][0]["task_needs_review"] and result["completed"] == 0
    assert data(client.get(path + "/route"))["stages"][0]["steps"][0]["state"] == "review"
    assert data(client.get(WORKSPACE))["goals"][0]["completed_count"] == 0
    assert not workspace(client)["tasks"]


def test_domain_defaults_are_private_and_do_not_change_existing_drafts(
    client, temporary_learner, learners
):
    login(client, temporary_learner)
    draft_path = API + "/drafts/goal/prior"
    raw = {
        "content": {
            "mode": "manual",
            "title": "原草稿",
            "preferred_language": "en",
            "session_min": 32,
        }
    }
    previous = data(
        client.put(draft_path, json=raw, headers={**headers(), "If-None-Match": "*"}), 201
    )
    manual = {
        "foundation": "只会基本语法",
        "preferred_language": "zh-CN",
        "free_only": True,
        "media_types": ["tutorial"],
        "session_min": 20,
    }
    data(
        client.put(
            API + "/me/profile",
            json={**manual, "major": "其他隐私"},
            headers={"If-None-Match": "*"},
        ),
        201,
    )
    assert data(client.get(API + "/domains"))[0]["defaults"] == manual
    assert data(client.get(draft_path)) == previous
    login(client, learners[1])
    assert data(client.get(API + "/domains"))[0]["defaults"] == {}
