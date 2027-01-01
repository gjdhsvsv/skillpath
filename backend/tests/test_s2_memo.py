"""S2-03/04. Exercise the existing S1 note, not a parallel draft database."""

import conftest
import pytest
import test_s1_upgrade as upgrade
from alembic import command as migrate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_s1_history import API, ME, add, export, route
from test_study import data, error, headers, login, post, race

from app.manage import bootstrap
from app.s1 import FEATURES, configure

second_window = conftest.client
other_learner = conftest.temporary_learner
LESSON = FEATURES | {"lesson_v2"}
isolated_db = upgrade.isolated_db


def enable(admin, user, *, write=True, features=LESSON):
    with admin.begin() as db:
        configure(db, user.id, write=write, features=features)


def command(note, text):
    return {"note_id": note["id"], "version": note["version"], "text": text}


@pytest.fixture
def lesson(client, admin, temporary_learner):
    enable(admin, temporary_learner)
    login(client, temporary_learner)
    goal, nodes = route(client, "月报")
    return f"{API}/goals/{goal}/route/nodes/{nodes['py.rename']}/memo"


def test_s2_edit_existing_note_keeps_id_resume_and_single_export(client, admin, temporary_learner):
    enable(admin, temporary_learner, features=LESSON - {"lesson_v2"})
    login(client, temporary_learner)
    goal, nodes = route(client, "门店月报")
    node = nodes["py.rename"]
    base = f"{API}/goals/{goal}/route/nodes/{node}"
    path = base + "/memo"
    prior = data(post(client, base + "/notes", {"text": "第一条笔记"}), 201)
    key = add(client, goal, node, "乙店金额")
    original = data(client.get(path))
    assert original["id"] == key and original["text"] == "乙店金额 笔记"
    assert original["version"] == 1 and not original["writable"]
    notes = command(original, "乙店金额（元）\n  先核对单位。")
    error(client.put(path, json=notes, headers=headers()), 409, "FEATURE_DISABLED")
    enable(admin, temporary_learner)
    assert data(client.get(path)) == {**original, "writable": True}
    old_resume = data(client.get(f"{API}/goals/{goal}/resume"))
    op = headers()
    updated = data(client.put(path, json=notes, headers=op))
    assert updated["updated_at"] > original["updated_at"]
    assert updated == {
        **original,
        "text": notes["text"],
        "version": 2,
        "writable": True,
        "updated_at": updated["updated_at"],
    }
    replay = client.put(path, json=notes, headers=op)
    assert replay.headers["Idempotency-Replayed"] == "true" and data(replay) == updated
    error(
        client.put(path, json={**notes, "text": "其他内容"}, headers=op),
        409,
        "IDEMPOTENCY_MISMATCH",
    )
    stale = client.put(path, json=notes, headers=headers())
    error(stale, 409, "SOURCE_CHANGED")
    current = data(client.get(f"{API}/goals/{goal}/resume"))
    assert current == {**old_resume, "note": {"id": key, "text": notes["text"]}}
    assert data(client.get(base + "/notes/" + prior["id"])) == prior
    unchanged = command(updated, updated["text"])
    assert data(client.put(path, json=unchanged, headers=headers())) == updated
    assert len(data(client.get(ME, params={"q": "核对单位"}))["items"]) == 1
    enable(admin, temporary_learner, write=False)
    assert data(client.get(path)) == {**updated, "writable": False}
    assert data(client.get(base + "/notes/" + key))["text"] == notes["text"]
    assert data(client.put(path, json=notes, headers=op))["version"] == 2
    for features in (None, LESSON - {"resume_v2"}):
        if features is not None:
            enable(admin, temporary_learner, features=features)
        error(
            client.put(path, json=command(updated, "覆盖"), headers=headers()),
            409,
            "FEATURE_DISABLED",
        )
    items = export(client, temporary_learner)["learning_items"]
    assert len(items) == 4
    assert [i["text"] for i in items if i["id"] == key] == [notes["text"]]
    edited = next(i for i in items if i["id"] == key)
    assert edited["at"] != edited["updated_at"]
    assert data(client.get(ME))["items"][0]["id"] == key
    with admin.connect() as db:
        for table in ("study_records", "study_sessions", "browsing_events"):
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )


def test_s2_two_windows_cannot_duplicate_or_silently_overwrite(
    lesson, client, second_window, temporary_learner
):
    login(second_window, temporary_learner)
    key = headers()
    for version in (0, 1):
        before = data(client.get(lesson))
        assert before["version"] == version and data(second_window.get(lesson)) == before
        left = command(before, f"甲窗口 {version}")
        right = command(before, f"乙窗口 {version}")
        saved, rejected = race(
            lambda form=left: client.put(lesson, json=form, headers=headers()),
            lambda form=right: second_window.put(lesson, json=form, headers=headers()),
        )
        error(rejected, 409, "SOURCE_CHANGED")
        after = data(saved)
        assert data(client.get(lesson)) == after and after["version"] == version + 1
        assert len(data(client.get(ME))["items"]) == 1
    cmd = command(after, "断网前的最后一句")
    data(client.put(lesson, json=cmd, headers=key))
    newer = data(
        post(second_window, lesson.removesuffix("/memo") + "/notes", {"text": "新笔记"}), 201
    )
    error(client.put(lesson, json=cmd, headers=key), 409, "SOURCE_CHANGED")
    assert data(client.get(lesson))["id"] == newer["id"]


def test_s2_trash_restore_purge_and_old_commands(lesson, client, temporary_learner):
    empty = data(client.get(lesson))
    cmd = command(empty, "统一门店列名")
    key = headers()
    saved = data(client.put(lesson, json=cmd, headers=key))
    path = f"{ME}/{saved['id']}/decisions"
    stale = command(saved, "旧窗口")

    def decide(version, action, **fields):
        body = {"kind": "note", "action": action, "version": version, **fields}
        data(post(client, path, body))
        for form, op in ((cmd, key), (stale, headers())):
            error(client.put(lesson, json=form, headers=op), 409, "SOURCE_CHANGED")

    decide(1, "trash")
    assert data(client.get(lesson)) == empty and not data(client.get(ME))["items"]
    decide(2, "restore")
    assert data(client.get(lesson)) == {**saved, "version": 3}
    decide(3, "trash")
    decide(4, "purge", confirm=True, current_password=temporary_learner.password)
    assert (
        data(client.get(lesson)) == empty
        and not export(client, temporary_learner)["learning_items"]
    )


def test_s2_memo_refuses_cross_scope_missing_keys_and_blank_edits(
    lesson, client, admin, temporary_learner, other_learner
):
    current = data(client.get(lesson))
    cmd = command(current, "本人笔记")
    error(client.put(lesson, json=cmd), 400, "IDEMPOTENCY_KEY_REQUIRED")
    for invalid in ("", " \n", "a\x00b", "字" * 12001):
        error(
            client.put(lesson, json=command(current, invalid), headers=headers()),
            422,
            "VALIDATION_FAILED",
        )
    saved = data(client.put(lesson, json=cmd, headers=headers()))
    foreign = command(saved, "不应覆盖")
    another, nodes = route(client, "另一份门店月报")
    wrong = lesson.replace(saved["goal_id"], another)
    error(client.get(wrong), 404, "NOT_FOUND")
    error(client.put(wrong, json=foreign, headers=headers()), 404, "NOT_FOUND")
    other = wrong.replace(saved["node_id"], nodes["py.rename"])
    error(client.put(other, json=foreign, headers=headers()), 409, "SOURCE_CHANGED")
    assert data(client.get(other))["id"] is None
    login(client, other_learner)
    error(client.get(lesson), 404, "NOT_FOUND")
    enable(admin, other_learner)
    error(client.get(lesson), 404, "NOT_FOUND")
    error(client.put(lesson, json=foreign, headers=headers()), 404, "NOT_FOUND")
    login(client, temporary_learner)
    assert data(client.get(lesson)) == saved


def test_s2_0024_note_survives_repeated_upgrade_and_refuses_lossy_downgrade(isolated_db):
    snapshot = isolated_db()
    with upgrade.connection(snapshot) as db:
        learner, _ = upgrade.legacy(db)
        migrate.upgrade(upgrade.migration(db), "0024_learning_history")
        configure(db, learner.id, write=True, features=LESSON - {"lesson_v2"})
        goal, node, note = db.execute(
            text("""
                WITH original AS (
                    INSERT INTO node_notes(user_id,goal_id,node_id,kind,body)
                    SELECT user_id,goal_id,id,'note','旧版备忘'
                    FROM route_nodes WHERE user_id=:uid AND topic_code='py.rename' LIMIT 1
                    RETURNING id,node_id,goal_id
                )
                SELECT g.public_id,n.node_id,n.id FROM original n JOIN goals g ON g.id=n.goal_id
            """),
            {"uid": learner.id},
        ).one()
    bootstrap(snapshot)
    bootstrap(snapshot)
    with upgrade.connection(snapshot) as db:
        configure(db, learner.id, write=True, features=LESSON)
    path = f"{API}/goals/{goal}/route/nodes/{node}/memo"
    with upgrade.logged_in(snapshot, learner) as client:
        original = data(client.get(path))
        assert original["id"] == str(note) and original["text"] == "旧版备忘"
        assert original["created_at"] == original["updated_at"]
        edited = data(client.put(path, json=command(original, "保留原标识"), headers=headers()))
        assert edited["id"] == str(note) and edited["created_at"] == original["created_at"]
    with upgrade.connection(snapshot) as db:
        with pytest.raises(DBAPIError, match="Keep note edit history"), db.begin_nested():
            migrate.downgrade(upgrade.migration(db), "0024_learning_history")
        assert db.scalar(text("SELECT count(*) FROM node_notes")) == 1
        assert db.scalar(text("SELECT body FROM node_notes")) == "保留原标识"
