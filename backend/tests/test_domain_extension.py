"""EXT-01. The Java catalog is synthetic, short-lived, and never becomes starter content."""

from itertools import pairwise
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_calendar_m6 import confirm as confirm_week
from test_calendar_m6 import following, propose, save
from test_goal_lifecycle import API, KNOW, confirm
from test_library import book, chapter
from test_study import data, finish, login, post, start, workspace


@pytest.fixture
def extension(admin):
    # Teardown after the temporary learner has been removed.
    code = "java" + uuid4().hex[:12]
    try:
        yield code
    finally:
        with admin.begin() as db:
            db.execute(
                text(
                    "DELETE FROM topic_edges WHERE from_code IN (SELECT code FROM topics WHERE domain_id=:code)"
                ),
                {"code": code},
            )
            db.execute(text("DELETE FROM topics WHERE domain_id=:code"), {"code": code})
            db.execute(text("DELETE FROM learning_domains WHERE code=:code"), {"code": code})


def test_ten_topics_selection_planning_and_study_without_domain_specific_logic(
    client, admin, extension, temporary_learner
):
    code = extension
    ids = [code + f".n{i}" for i in range(10)]
    uid = temporary_learner.id
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='admin' WHERE id=:id"), {"id": uid})
    login(client, temporary_learner)
    path = API + "/admin/knowledge"
    version = data(client.get(path))["version"]
    batch = {
        "version": version,
        "domains": [{"code": code, "title": "Java 扩展试验"}],
        "topics": [
            {
                "code": key,
                "name": f"Java 算法基础 {i}",
                "description": "在纸上完成合成练习",
                "domain_id": code,
                "minutes": 10,
                "difficulty": 2,
            }
            for i, key in enumerate(ids)
        ],
        "edges": [{"source": a, "target": b, "kind": "required"} for a, b in pairwise(ids)],
    }
    revision = data(client.post(path + "/previews", json=batch))["input_revision"]
    data(post(client, path + "/decisions", {"batch": batch, "input_revision": revision}))
    with admin.begin() as db:
        db.execute(text("UPDATE users SET role='learner' WHERE id=:id"), {"id": uid})
    login(client, temporary_learner)
    assert len(data(client.get(KNOW + "/graph", params={"domain_id": code}))["nodes"]) == 10
    source = book(*(chapter(f"教材第 {i + 1} 章", key, minutes=10) for i, key in enumerate(ids)))
    material = data(post(client, API + "/resources", source), 201)
    _, steps = confirm(
        client,
        title="Java 入门练习",
        domain_id=code,
        target_topic_ids=[ids[-1]],
        criteria="按顺序解决十个例题",
    )
    assert [s["topic_id"] for s in steps] == ids
    assert all(s["material"]["resource_id"] == material["id"] for s in steps)
    cal = save(client, following(client), weekly_min=150)
    week = confirm_week(client, propose(client, cal))
    assert week["scheduled_min"] == 100
    assert workspace(client)["tasks"][0]["topic_id"] == ids[0]
    session = start(client, steps[0]["task_id"])
    assert session["material"]["url"] is None
    record = finish(client, session, "completed", position="第 42 页", duration_sec=420)
    assert record["position"] == "第 42 页"
    assert workspace(client)["tasks"][0]["topic_id"] == ids[1]
