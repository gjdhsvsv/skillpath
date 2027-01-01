"""Private unfinished practice. Every test uses a temporary learner and the real HTTP stack."""

from contextlib import contextmanager
from inspect import unwrap
from uuid import uuid4

import conftest
import pytest
from alembic import command
from conftest import temporary_learner
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_goals import data, headers, login
from test_privacy import erase, impact, move
from test_s1_activity import COMPAT
from test_s1_history import ME, enroll, export, route
from test_s1_upgrade import connection, legacy, logged_in, migration
from test_s1_upgrade import isolated_db as isolated_db
from test_s4_practice import FIRST, STAR
from test_s4_practice import practice as practice
from test_s5_timeline import record, today
from test_study import error, post, race

from app import backup
from app.manage import bootstrap
from app.privacy_cleanup import cleanup_subject, decisions, replay_events
from app.s1 import configure

RAW = "  排错草稿行首\n    print('同义同单位')\r\n\t"
ONE = {**FIRST, "text": RAW, "version": 0}
TWO = {**ONE, "exercise_code": "02", "kind": "correction", "text": "私有订正"}
DROP = {"exercise_code": "01", "version": 1, "discard": True}
second_window = conftest.client


def read(client, path):
    return data(client.get(path))


def put(client, path, *changes, epoch=None, key=None):
    return client.put(
        path + "/drafts",
        json={"draft_epoch": epoch or read(client, path)["draft_epoch"], "changes": list(changes)},
        headers=key or headers(),
    )


def test_four_groups_private_exact_restore_no_activity(admin, client, practice):
    learner, gid, path = practice
    lesson = f"/api/v2/goals/{gid}/lesson"
    before = read(client, lesson)
    original = read(client, path)
    assert original["drafts"] == [] and original["draft_versions"] == {}
    edits = (
        ONE,
        TWO,
        {**ONE, "exercise_code": "03", "kind": "method"},
        {**TWO, "exercise_code": "04"},
    )
    key = headers()
    saved = data(put(client, path, *edits, key=key))
    assert data(put(client, path, *edits, key=key)) == saved
    assert put(client, path, ONE, key=key).status_code == 409
    assert saved["draft_versions"] == dict.fromkeys(("01", "02", "03", "04"), 1)
    login(client, learner.login())
    result = read(client, path)
    assert result == {**original, **saved}
    for item, expected in zip(result["drafts"], edits, strict=True):
        assert all(item[k] == expected[k] for k in ("kind", "text", "exercise_code"))
        assert item["saved_at"] and item["record_id"] is None and not item["record_unavailable"]
    assert read(client, lesson) == before
    assert not data(client.get(ME, params={"q": "排错草稿行首"}))["items"]
    assert "排错草稿行首" not in str(export(client, learner))
    with admin.connect() as db:
        for table in [
            "study_records",
            "study_sessions",
            "goal_resumes",
            "node_notes",
            "weekly_plans",
            "s1_topic_marks",
        ]:
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": learner.id}
            )
        assert not db.scalar(
            text(
                "SELECT count(*) FROM request_keys WHERE user_id=:uid AND result_ref LIKE '%排错草稿行首%'"
            ),
            {"uid": learner.id},
        )


def test_independent_slots_stale_window_and_atomic_batch(client, practice):
    _, _, path = practice
    key = headers()
    data(put(client, path, ONE, key=key))
    current = data(put(client, path, TWO))
    assert put(client, path, {**ONE, "text": "旧窗"}).status_code == 409
    assert put(client, path, DROP, TWO).status_code == 409
    assert read(client, path)["drafts"] == current["drafts"]
    changed = data(put(client, path, {**ONE, "version": 1, "kind": "method"}))
    assert changed["drafts"][0]["kind"] == "method" and changed["drafts"][0]["text"] == RAW
    assert changed["drafts"][1] == current["drafts"][1]
    discard = headers()
    clear = {**DROP, "version": 2}
    after = data(put(client, path, clear, key=discard))
    assert after["drafts"] == [current["drafts"][1]] and after["draft_versions"]["01"] == 3
    assert data(put(client, path, clear, key=discard)) == after
    assert put(client, path, ONE, key=key).status_code == 409
    assert put(client, path, ONE).status_code == 409
    assert put(client, path, {**ONE, "version": 2}).status_code == 409
    assert data(put(client, path, {**ONE, "version": 3}))["draft_versions"]["01"] == 4
    assert put(client, path, clear, key=discard).status_code == 409


def test_two_windows_race_save_then_discard_or_submit_once(client, second_window, practice):
    learner, _, path = practice
    login(second_window, learner.login())
    epoch = read(client, path)["draft_epoch"]
    saved, rejected = race(
        lambda: put(client, path, ONE, epoch=epoch),
        lambda: put(second_window, path, {**ONE, "text": "第二窗"}, epoch=epoch),
    )
    error(rejected, 409, "SOURCE_CHANGED")
    current = data(saved)
    assert current["draft_versions"] == {"01": 1}
    assert read(client, path)["drafts"] == read(second_window, path)["drafts"] == current["drafts"]
    formal = {**FIRST, "draft_epoch": epoch, "draft_version": 1}
    accepted, stale = race(
        lambda: put(client, path, DROP, epoch=epoch), lambda: post(second_window, path, formal)
    )
    error(stale, 409, "SOURCE_CHANGED")
    final = read(client, path)
    assert accepted.status_code in (200, 201)
    assert final["draft_versions"] == {"01": 2} and final["drafts"] == []
    assert len(final["items"]) == (1 if accepted.status_code == 201 else 0)


def test_publish_is_explicit_atomic_and_does_not_consume_newer_work(client, practice):
    _, _, path = practice
    saved = data(put(client, path, ONE, TWO))
    epoch = saved["draft_epoch"]
    modern = {**FIRST, "text": RAW, "draft_version": 1, "draft_epoch": epoch}
    data(post(client, path, STAR), 201)
    assert post(client, path, FIRST).status_code == 409
    for fields in [{"draft_version": 0}, {"draft_epoch": epoch + 1}, {"previous_id": str(uuid4())}]:
        assert post(client, path, {**modern, **fields}).status_code == 409
    assert read(client, path)["drafts"] == saved["drafts"]
    key = headers()
    published = data(client.post(path, json=modern, headers=key), 201)
    assert published["text"] == RAW
    assert published["draft_version"] == 2 and published["edition"] == 1
    result = read(client, path)
    assert result["drafts"] == [saved["drafts"][1]]
    assert result["draft_versions"] == {"01": 2, "02": 1}
    assert put(client, path, {**ONE, "version": 1}).status_code == 409
    data(put(client, path, {**ONE, "version": 2}))
    assert data(client.post(path, json=modern, headers=key), 201) == published
    assert read(client, path)["drafts"][0]["version"] == 3 and len(read(client, path)["items"]) == 2
    # A direct submission also guards a concurrent first draft.
    fresh = {**modern, "draft_version": 0, "exercise_code": "04"}
    assert data(post(client, path, fresh), 201)["draft_version"] == 1
    assert put(client, path, {**ONE, "exercise_code": "04"}).status_code == 409


def test_owner_goal_step_scope_and_bad_fields(admin, client, practice):
    learner, gid, path = practice
    data(put(client, path, ONE))
    other_gid, nodes = route(client, "第二个月报")
    other_path = f"/api/v2/goals/{other_gid}/route/nodes/{nodes['py.rename']}/practice"
    assert not read(client, other_path)["drafts"]
    data(put(client, other_path, TWO))
    assert not read(client, other_path.replace(nodes["py.rename"], nodes["py.read"]))["drafts"]
    assert put(client, path.replace(gid, other_gid), ONE, epoch=1).status_code == 404
    assert put(client, path, {**ONE, "exercise_code": "step"}).status_code == 404
    for edits in [
        [],
        [ONE, ONE],
        [{**ONE, "kind": "exercise"}],
        [{**DROP, "text": RAW}],
        [{**DROP, "discard": False}],
        [{**ONE, "version": True}],
        [{**ONE, "result": "completed"}],
        [{**ONE, "text": " \t"}],
        [{**ONE, "text": "\x00"}],
        [{**ONE, "text": "字" * 12001}],
    ]:
        assert put(client, path, *edits, epoch=1).status_code == 422
    with contextmanager(unwrap(temporary_learner))(admin) as other:
        enroll(admin, other)
        login(client, other.login())
        assert client.get(path).status_code == 404
        assert put(client, path, DROP, epoch=1).status_code == 404
        login(client, learner.login())
    assert read(client, path)["drafts"][0]["text"] == RAW


def test_link_removed_must_be_resolved(client, practice):
    _, gid, path = practice
    node = path.split("/")[-2]
    rid = record(client, gid, node, today(client, gid), "本人的实际活动")
    other_gid, nodes = route(client, "其他月份")
    other = record(client, other_gid, nodes["py.rename"], today(client, other_gid), "另一个月")
    assert put(client, path, ONE, {**TWO, "record_id": other}).status_code == 404
    assert not read(client, path)["drafts"]
    saved = data(put(client, path, {**ONE, "record_id": rid}, {**TWO, "record_id": rid}))
    assert saved["drafts"][0]["record_id"] == rid
    preserved = data(put(client, path, {**TWO, "version": 1, "kind": "method"}))
    assert preserved["drafts"][1]["record_id"] == rid
    assert impact(client, "record", rid)["counts"]["practice_drafts"] == 2
    client.headers.update(COMPAT)
    trashed = move(client, "record", rid)
    row = read(client, path)["drafts"][0]
    assert row["record_unavailable"] and row["record_id"] is None
    assert put(client, path, {**ONE, "version": 1}).status_code == 409
    modern = {**FIRST, "draft_version": 1, "draft_epoch": saved["draft_epoch"]}
    assert post(client, path, modern).status_code == 409
    fixed = data(put(client, path, {**ONE, "version": 1, "record_id": None}))
    assert fixed["drafts"][0]["record_id"] is None and not fixed["drafts"][0]["record_unavailable"]
    assert data(post(client, path, {**modern, "draft_version": 2}), 201)["record_id"] is None
    assert (
        client.post(
            f"/api/v1/recycle-bin/record/{rid}/decisions",
            json=erase(practice[0], trashed["version"]),
            headers=headers(),
        ).status_code
        == 204
    )
    remaining = read(client, path)["drafts"][0]
    assert remaining["record_unavailable"] and remaining["text"] == TWO["text"]


def test_goal_restore_purge_and_account_erasure(admin, client, practice):
    learner, gid, path = practice
    data(put(client, path, ONE, TWO))
    entry = move(client, "goal", gid)
    assert entry["counts"]["practice_drafts"] == 2 and "练习草稿" in entry["impact"]
    assert (
        client.get(path).status_code == 404 and put(client, path, DROP, epoch=1).status_code == 404
    )
    action = f"/api/v1/recycle-bin/goal/{gid}/decisions"
    data(post(client, action, {"decision": "restore", "version": entry["version"]}))
    assert read(client, path)["drafts"][1]["text"] == TWO["text"]
    assert put(client, path, {**TWO, "version": 1}).status_code == 409
    data(put(client, path, DROP))
    entry = move(client, "goal", gid)
    assert entry["counts"]["practice_drafts"] == 1
    assert post(client, action, erase(learner, entry["version"])).status_code == 204
    args = {"uid": learner.id}
    count = text("SELECT count(*) FROM practice_drafts WHERE user_id=:uid")
    with admin.connect() as db:
        assert db.scalar(count, args) == 0
    next_goal, nodes = route(client, "后续合并月报")
    next_path = f"/api/v2/goals/{next_goal}/route/nodes/{nodes['py.rename']}/practice"
    data(put(client, next_path, ONE))
    with admin.begin() as db:
        assert db.scalar(count, args) == 1
        checkpoint = db.begin_nested()
        subject = db.scalar(
            text("""
            UPDATE users SET status='closing',closing_at=clock_timestamp()-interval '168 hours'
            WHERE id=:uid RETURNING public_id
        """),
            args,
        )
        assert cleanup_subject(db, subject) == (1, 0) and db.scalar(count, args) == 0
        checkpoint.rollback()


def test_stopped_writes_still_allow_discard_but_old_window_is_fenced(admin, client, practice):
    learner, _, path = practice
    epoch = data(put(client, path, ONE, TWO))["draft_epoch"]
    enroll(admin, learner, False)
    frozen = read(client, path)
    assert len(frozen["drafts"]) == 2 and frozen["draft_epoch"] > epoch
    assert put(client, path, DROP, epoch=epoch).status_code == 409
    assert put(client, path, {**ONE, "version": 1}).status_code == 409
    assert post(client, path, FIRST).status_code == 409
    assert data(put(client, path, DROP))["drafts"] == [frozen["drafts"][1]]
    enroll(admin, learner, True)
    assert put(client, path, {**TWO, "version": 1}, epoch=epoch).status_code == 409
    assert data(put(client, path, {**TWO, "version": 1}))["draft_versions"] == {"01": 2, "02": 2}


def test_upgrade_twice_guard_downgrade_and_replay_erase_on_old_snapshot(isolated_db):
    source = isolated_db()
    with connection(source) as db:
        learner, _ = legacy(db)
        command.upgrade(migration(db), "0029_history")
        configure(db, learner.id, write=True)
        goal, node = db.execute(
            text("""
            SELECT g.public_id,r.node_id FROM goal_resumes r
              JOIN goals g ON (g.user_id,g.id)=(r.user_id,r.goal_id) WHERE r.user_id=:uid
        """),
            {"uid": learner.id},
        ).one()
    bootstrap(source)
    bootstrap(source)
    with connection(source) as db:
        assert backup._inventory(db).counts["practice_drafts"] == 0
        assert not db.scalar(
            text("""
            SELECT has_table_privilege('skillpath_app','practice_drafts','DELETE,TRUNCATE')
                OR has_function_privilege('skillpath_app','privacy_practice_decision()','EXECUTE')
                OR has_column_privilege('skillpath_app','practice_drafts','user_id','UPDATE')
                OR has_column_privilege('skillpath_app','practice_drafts','node_id','UPDATE')
        """)
        )
        command.downgrade(migration(db), "0029_history")
        command.upgrade(migration(db), "head")
    path = f"/api/v2/goals/{goal}/route/nodes/{node}/practice"
    with logged_in(source, learner) as client:
        data(put(client, path, {**ONE, "exercise_code": "step"}))
    with connection(source) as db:
        assert backup._inventory(db).counts["practice_drafts"] == 1
        with pytest.raises(DBAPIError, match="Keep 0030"), db.begin_nested():
            command.downgrade(migration(db), "0029_history")
    restored = isolated_db(source)
    with logged_in(source, learner) as client:
        data(put(client, path, {**ONE, "exercise_code": "step", "version": 1, "text": "修订稿"}))
        data(put(client, path, {**DROP, "exercise_code": "step", "version": 2}))
    with connection(source) as db:
        events = decisions(db)
        assert [e.kind for e in events] == ["practice_draft"]
        assert not db.scalar(text("SELECT count(body) FROM practice_drafts"))
        with pytest.raises(DBAPIError, match="Keep 0030"), db.begin_nested():
            command.downgrade(migration(db), "0029_history")
    with connection(restored) as db:
        assert replay_events(db, events) == 1 and replay_events(db, events) == 0
        assert not db.scalar(text("SELECT count(body) FROM practice_drafts"))
    with logged_in(restored, learner) as client:
        assert not read(client, path)["drafts"]
        assert put(client, path, {**ONE, "exercise_code": "step", "version": 1}).status_code == 409
