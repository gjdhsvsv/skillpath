"""Practice versions never produce activity or change the mainline. Isolated users only."""

from contextlib import contextmanager
from inspect import unwrap

import pytest
from alembic import command
from conftest import temporary_learner
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_goals import data, headers, login
from test_s1_history import ME, enroll, export, route
from test_s1_upgrade import connection, legacy, logged_in, migration
from test_s1_upgrade import isolated_db as isolated_db
from test_study import post

from app.manage import bootstrap
from app.privacy_cleanup import decisions, replay_events
from app.s1 import FEATURES, configure


@pytest.fixture
def practice(admin, temporary_learner, client):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    gid, nodes = route(client, "合并月报")
    return temporary_learner, gid, f"/api/v2/goals/{gid}/route/nodes/{nodes['py.rename']}/practice"


STAR = {"exercise_code": "01", "kind": "exercise"}
FIRST = {**STAR, "kind": "solution", "text": "乙店金额列不一样"}
SECOND = {**FIRST, "text": "https://example.invalid/local-notebook"}


def test_separate_practice_history_no_side_effects(admin, client, practice):
    learner, gid, path = practice
    lesson = "/api/v2/goals/" + gid + "/lesson"
    original = data(client.get(lesson))
    assert not data(client.get(path))["items"]
    star = data(post(client, path, STAR), 201)
    key = headers()
    first = data(client.post(path, json=FIRST, headers=key), 201)
    assert first["edition"] == 1
    assert client.post(path, json=SECOND, headers=key).status_code == 409
    assert post(client, path, SECOND).status_code == 409
    second = data(post(client, path, {**SECOND, "previous_id": first["id"]}), 201)
    correction = data(
        post(
            client,
            path,
            {
                **FIRST,
                "previous_id": second["id"],
                "kind": "correction",
                "text": "同义且同单位，再统一列名",
            },
        ),
        201,
    )
    method = data(post(client, path, {**FIRST, "exercise_code": "02", "kind": "method"}), 201)
    assert data(client.post(path, json=FIRST, headers=key), 201) == first
    assert data(client.get(path))["items"] == [star, correction, second, first, method]
    assert [a["edition"] for a in (first, second, correction, method)] == [1, 2, 3, 1]
    assert data(client.get(lesson)) == original
    pack = export(client, learner)["learning_items"]
    assert [a["exercise_code"] for a in pack] == ["01"] * 4 + ["02"]
    assert [a["edition"] for a in pack] == [None, 1, 2, 3, 1]
    assert pack[2]["text"] == SECOND["text"]
    assert len(data(client.get(ME, params={"q": "同单位"}))["items"]) == 1
    with admin.connect() as db:
        for table in ["study_sessions", "study_records", "weekly_plans", "s1_topic_marks"]:
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": learner.id}
            )


def choice(client, item, action, version, **kwargs):
    return post(
        client,
        ME + "/" + item["id"] + "/decisions",
        {"kind": item["kind"], "version": version, "action": action, **kwargs},
    )


def test_stars_and_deletion_replay(admin, client, practice):
    learner, _, path = practice
    star = data(post(client, path, STAR), 201)
    assert post(client, path, STAR).status_code == 409
    data(choice(client, star, "trash", 1))
    new = data(post(client, path, STAR), 201)
    assert choice(client, star, "restore", 2).status_code == 409
    data(choice(client, new, "trash", 1))
    data(choice(client, star, "restore", 2))
    key = headers()
    first = data(client.post(path, headers=key, json=FIRST), 201)
    with admin.begin() as db:
        configure(db, learner.id, write=True, features=FEATURES - {"s4_learning"})
    assert post(client, path, {**STAR, "exercise_code": "02"}).status_code == 409
    assert data(client.post(path, headers=key, json=FIRST), 201) == first
    data(choice(client, first, "trash", 1))
    assert choice(client, first, "restore", 2).status_code == 409
    assert client.post(path, headers=key, json=FIRST).status_code == 404
    enroll(admin, learner, False)
    data(choice(client, first, "purge", 2, confirm=True, current_password=learner.password))
    assert [x["id"] for x in data(client.get(path))["items"]] == [star["id"]]
    assert len(export(client, learner)["learning_items"]) == 1
    enroll(admin, learner, True)
    assert client.post(path, headers=key, json=FIRST).status_code == 404


def test_foreign_goal_and_private_work(admin, client, practice):
    learner, gid, path = practice
    item = data(post(client, path, FIRST), 201)
    other_gid, _ = route(client, "第二个月报")
    assert post(client, path.replace(gid, other_gid), FIRST).status_code == 404
    assert client.get(path.removesuffix("practice") + "notes/" + item["id"]).status_code == 404
    for change in [
        {"exercise_code": "05"},
        {"text": "  "},
        {"kind": "exercise"},
        {"result": "completed"},
        {"text": "x" * 12001},
        {"previous_id": "wrong"},
    ]:
        assert post(client, path, {**FIRST, **change}).status_code == 422
    with contextmanager(unwrap(temporary_learner))(admin) as other:
        enroll(admin, other)
        login(client, other.login())
        assert client.get(path).status_code == 404
        assert post(client, path, FIRST).status_code == 404
        assert choice(client, item, "trash", 1).status_code == 404
        assert not export(client, other)["learning_items"]
        login(client, learner.login())
    assert data(client.get(path))["items"] == [item]


def test_practice_upgrade_restore_and_erasure(isolated_db):
    source = isolated_db()
    with connection(source) as db:
        learner, _ = legacy(db)
        command.upgrade(migration(db), "0026_discovery")
        configure(db, learner.id, write=True, features=FEATURES - {"s4_learning"})
        goal, node = db.execute(
            text("""
            SELECT g.public_id,r.node_id FROM goal_resumes r
              JOIN goals g ON (g.user_id,g.id)=(r.user_id,r.goal_id) WHERE r.user_id=:uid
        """),
            {"uid": learner.id},
        ).one()
        db.execute(
            text("""
            INSERT INTO node_notes (user_id,goal_id,node_id,kind,body)
            SELECT user_id,goal_id,node_id,'note','0026 备忘' FROM goal_resumes WHERE user_id=:uid
        """),
            {"uid": learner.id},
        )
    bootstrap(source)
    bootstrap(source)
    path = f"/api/v2/goals/{goal}/route/nodes/{node}/practice"
    with logged_in(source, learner) as client:
        assert not data(client.get(path))["items"]
        assert len(data(client.get(ME, params={"q": "0026"}))["items"]) == 1
        assert post(client, path, {**FIRST, "exercise_code": "step"}).status_code == 409
    with connection(source) as db:
        configure(db, learner.id, write=True)
        # A capability alone must not block a rollback with no practice data,
        # nor should a subsequent bootstrap opt this learner back in.
        command.downgrade(migration(db), "0026_discovery")
        command.upgrade(migration(db), "head")
        assert "s4_learning" not in db.scalar(text("SELECT features FROM s1_rollout"))
        assert db.scalar(text("SELECT body FROM node_notes")) == "0026 备忘"
        configure(db, learner.id, write=True)
    with logged_in(source, learner) as client:
        item = data(post(client, path, {**FIRST, "exercise_code": "step"}), 201)
        keep = data(
            post(client, path, {**SECOND, "exercise_code": "step", "previous_id": item["id"]}), 201
        )
    restored = isolated_db(source)
    with logged_in(source, learner) as client:
        data(choice(client, item, "trash", 1))
        data(choice(client, item, "purge", 2, confirm=True, current_password=learner.password))
    with connection(source) as db:
        events = decisions(db)
        assert [e.object_id for e in events if e.kind == "node_item"] == [item["id"]]
        with pytest.raises(DBAPIError, match="compatibility reads"), db.begin_nested():
            command.downgrade(migration(db), "0026_discovery")
    with connection(restored) as db:
        assert replay_events(db, events) == 1 and replay_events(db, events) == 0
        configure(db, learner.id, write=False)
    with logged_in(restored, learner) as client:
        assert data(client.get(path))["items"] == [keep]
        assert len(data(client.get(ME, params={"q": "0026"}))["items"]) == 1
