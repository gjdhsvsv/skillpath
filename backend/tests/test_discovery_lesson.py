"""Keep the confirmed starting point and private memo cues on every entry."""

import pytest
from sqlalchemy import text
from test_goals import GOALS, PREVIEWS, data, headers, login
from test_s1_routes import save

from app.s1 import FEATURES, configure

HOME = "/api/v2/me/next-lesson"


@pytest.fixture
def learner(admin, temporary_learner, client):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    login(client, temporary_learner.login())
    return temporary_learner


def confirm(client, template, **options):
    body = {"title": "自选起点", "template_id": template, **options}
    preview = data(client.post(PREVIEWS, json=body))
    first = next(s for stage in preview["plan"]["stages"] for s in stage["steps"])
    gid = data(client.post(GOALS, json=body, headers=headers()), 201)["id"]
    plan = save(client, gid, **options)
    nodes = [n for n in plan["nodes"] if not n["skipped"]]
    assert first["topic_id"] == nodes[0]["topic_id"]
    return f"/api/v2/goals/{gid}", nodes


@pytest.mark.parametrize(
    "template,first_chapter",
    [("python-fast", 6), ("file-organize", 4), ("html-tables", 7), ("public-api", 4)],
)
def test_selected_start_survives_mixed_coverage(client, learner, admin, template, first_chapter):
    goal, nodes = confirm(client, template)
    start = nodes[0]["node_id"]
    assert nodes[0]["topic_id"] == "py.run" and not nodes[0]["material"]
    chapter = next(n for n in nodes if n["material"])
    assert nodes.index(chapter) + 1 == first_chapter
    for url in (HOME, goal + "/lesson"):
        assert data(client.get(url))["selected"] == start
        assert data(client.get(url, params={"summary": True}))["selected"] == start
    by_task = data(client.get(goal + "/lesson", params={"task": chapter["task_id"]}))
    assert by_task["selected"] == chapter["node_id"]
    assert data(client.get(HOME))["selected"] == start
    with admin.begin() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM goal_resumes WHERE user_id=:uid"), {"uid": learner.id}
        )
        configure(db, learner.id, write=True, features=FEATURES - {"discovery_v2"})
    login(client, learner.login())
    for url in (HOME, goal + "/lesson"):
        assert data(client.get(url))["selected"] == chapter["node_id"]


def test_empty_first_and_manual_resume_take_priority(client, learner, admin):
    goal, nodes = confirm(client, "html-tables", known_topic_ids=["py.run", "py.values"])
    assert nodes[0]["topic_id"] == "py.text" and not nodes[0]["material"]
    assert any(n["material"] for n in nodes)
    assert data(client.get(HOME))["selected"] == nodes[0]["node_id"]
    chosen = nodes[1]["node_id"]
    assert not nodes[1]["material"]
    body = {"node_id": chosen, "position_version": 0, "route_version": 1}
    data(client.put(goal + "/resume", headers=headers(), json=body))
    for discovery in (True, False):
        if not discovery:
            with admin.begin() as db:
                configure(db, learner.id, write=True, features=FEATURES - {"discovery_v2"})
            login(client, learner.login())
        for url in (HOME, goal + "/lesson"):
            assert data(client.get(url))["selected"] == chosen


def test_summary_contains_no_memo_body_even_with_resume(client, learner):
    goal, nodes = confirm(client, "excel-monthly", language="zh-CN")
    chosen = nodes[1]["node_id"]
    assert nodes[1]["topic_id"] == "py.read" and not nodes[1]["material"]
    node = goal + "/route/nodes/" + chosen
    data(client.post(node + "/bookmarks", json={}, headers=headers()), 201)
    body = {"node_id": chosen, "position_version": 0, "route_version": 1}
    data(client.put(goal + "/resume", headers=headers(), json=body))
    assert not data(client.get(HOME + "?summary=true"))["has_memo"]
    secret = "private-not-on-home"
    note = data(
        client.put(
            node + "/memo",
            json={"version": 0, "text": secret, "note_id": None},
            headers=headers(),
        )
    )
    login(client, learner.login())
    for url in (HOME, goal + "/lesson"):
        response = client.get(url, params={"summary": True})
        summary = data(response)
        assert summary["has_memo"] and summary["selected"] == chosen
        assert summary["notes"] == [] and "note" not in summary["resume"]
        assert not summary["resume"]["position"] and secret not in response.text
    other = client.get(goal + "/lesson", params={"summary": True, "step": nodes[0]["node_id"]})
    assert not data(other)["has_memo"] and secret not in other.text
    assert data(client.get(goal + "/lesson"))["notes"][0]["text"] == secret
    for i, action in enumerate(("trash", "restore")):
        data(
            client.post(
                f"/api/v2/me/learning-items/{note['id']}/decisions",
                json={"kind": "note", "action": action, "version": note["version"] + i},
                headers=headers(),
            )
        )
        assert data(client.get(HOME + "?summary=true"))["has_memo"] == (action == "restore")
