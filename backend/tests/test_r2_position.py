"""Exercise continuation belongs to a live mainline, never a browse, star or grade."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_goals import data, headers, login
from test_r1_practice_drafts import DROP, ONE, TWO, put, read
from test_s1_history import add, enroll, peek, route, window
from test_s1_upgrade import connection, legacy, logged_in, migration
from test_s1_upgrade import isolated_db as isolated_db
from test_s4_practice import FIRST, STAR, choice
from test_s4_practice import practice as practice
from test_study import post

from app import backup, practice_position
from app.manage import bootstrap
from app.privacy_cleanup import decisions, replay_events
from app.s1 import configure

NEXT = "/api/v2/me/next-lesson?summary=true"
FOUR = {**FIRST, "exercise_code": "04", "text": "只属于第 04 组的解法"}


def lesson(gid):
    return f"/api/v2/goals/{gid}/lesson"


def resume(gid):
    return f"/api/v2/goals/{gid}/resume"


def point(client, gid):
    return read(client, lesson(gid))["practice_position"]["exercise_code"]


def pick(client, gid, path, code="03"):
    last = read(client, resume(gid))
    state = read(client, path)
    return {
        "exercise_code": code,
        "resume_id": last["id"],
        "position_version": last["position_version"],
        "stamp": state["practice_position"]["stamp"],
        "draft_epoch": state["draft_epoch"],
    }


def test_save_relogin_peek_and_explicit_continuation(client, practice, admin):
    learner, gid, path = practice
    node = path.split("/")[-2]
    add(client, gid, node, "标记位置")
    original = read(client, resume(gid))
    key = str(uuid4())
    item = data(post(client, path, FOUR, key), 201)
    login(client, learner.login())
    home = read(client, NEXT)
    assert home["goal_id"] == gid and home["selected"] == node
    assert home["practice_position"]["exercise_code"] == "04"
    assert FOUR["text"] not in str(home) and "标记位置 笔记" not in str(home)
    data(post(client, path, STAR), 201)
    peek(client, window())
    assert point(client, gid) == "04"
    cmd = pick(client, gid, path)
    receipt = headers()
    saved = data(client.put(path + "/continue", json=cmd, headers=receipt))
    assert saved["exercise_code"] == "03"
    assert data(client.put(path + "/continue", json=cmd, headers=receipt)) == saved
    assert client.put(path + "/continue", json=cmd, headers=headers()).status_code == 409
    assert data(post(client, path, FOUR, key), 201) == item
    assert point(client, gid) == "03"
    assert read(client, resume(gid)) == original
    with admin.connect() as db:
        for table in ["study_records", "study_sessions", "weekly_plans", "s1_topic_marks"]:
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": learner.id}
            )


def test_group_follows_only_its_goal_and_step(client, practice):
    _, gid, path = practice
    node = path.split("/")[-2]
    add(client, gid, node, "本月")
    data(put(client, path, TWO, ONE))
    assert point(client, gid) == "01"
    peer, other = route(client, "合并月报")
    add(client, peer, other["py.rename"], "另一个目标")
    other_path = path.replace(gid, peer).replace(node, other["py.rename"])
    data(post(client, other_path, FOUR), 201)
    assert read(client, NEXT)["goal_id"] == peer and point(client, peer) == "04"
    assert point(client, gid) == "01"
    assert (
        client.put(
            other_path + "/continue", json=pick(client, gid, path), headers=headers()
        ).status_code
        == 409
    )
    assert client.get(path.replace(gid, peer)).status_code == 404
    old = pick(client, gid, path)
    first = read(client, lesson(gid))
    other_step = first["nodes"][0]["node_id"]

    def switch(to):
        return data(
            client.put(
                resume(gid),
                headers=headers(),
                json={
                    "node_id": to,
                    "route_version": first["route_version"],
                    "position_version": read(client, resume(gid))["position_version"],
                },
            )
        )

    switch(other_step)
    assert point(client, gid) is None
    assert client.put(path + "/continue", json=old, headers=headers()).status_code == 409
    data(post(client, path.replace(node, other_step), FOUR), 201)
    assert point(client, gid) == "04"
    switch(node)
    assert point(client, gid) == "01"
    data(put(client, path, DROP))
    assert point(client, gid) is None
    assert point(client, peer) == "04"


def test_practice_retirement_and_read_only_epoch(client, practice, admin, monkeypatch):
    learner, gid, path = practice
    add(client, gid, path.split("/")[-2], "已知位置")
    data(post(client, path, FOUR), 201)
    previous = pick(client, gid, path, "04")
    monkeypatch.setattr(practice_position, "AVAILABLE", ("01", "02", "03"))
    info = read(client, lesson(gid))
    assert (
        info["practice_position"]["exercise_code"] == "04"
        and "04" not in info["available_exercises"]
    )
    assert read(client, path)["items"][0]["text"] == FOUR["text"]
    assert client.put(path + "/continue", json=previous, headers=headers()).status_code == 409
    assert post(client, path, FOUR).status_code == 409
    assert put(client, path, {**ONE, "exercise_code": "04"}).status_code == 409
    stale = pick(client, gid, path, "01")
    enroll(admin, learner, False)
    assert point(client, gid) == "04"
    assert client.put(path + "/continue", json=stale, headers=headers()).status_code == 409
    enroll(admin, learner)
    assert client.put(path + "/continue", json=stale, headers=headers()).status_code == 409
    data(client.put(path + "/continue", json=pick(client, gid, path, "03"), headers=headers()))
    assert point(client, gid) == "03"


def test_erase_resume_and_sources_cannot_revive_exercise(client, practice, admin):
    learner, gid, path = practice
    add(client, gid, path.split("/")[-2], "主线")
    active = read(client, resume(gid))
    p = {**active, "kind": "position"}
    saved = data(post(client, path, FOUR), 201)
    data(choice(client, saved, "trash", 1))
    assert point(client, gid) is None
    data(choice(client, saved, "restore", 2))
    assert point(client, gid) == "04"
    data(choice(client, saved, "trash", 3))
    data(choice(client, saved, "purge", 4, confirm=True, current_password=learner.password))
    assert point(client, gid) is None
    data(put(client, path, ONE))
    stale = pick(client, gid, path)
    data(choice(client, p, "trash", 1))
    assert point(client, gid) is None
    assert client.put(path + "/continue", json=stale, headers=headers()).status_code == 409
    data(choice(client, p, "restore", 2))
    assert point(client, gid) == "01"
    data(choice(client, p, "trash", 3))
    data(choice(client, p, "purge", 4, confirm=True, current_password=learner.password))
    assert point(client, gid) is None and read(client, path)["drafts"]
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM practice_positions WHERE user_id=:uid"), {"uid": learner.id}
        )


def test_upgrade_old_work_twice_and_replay_removals(isolated_db):
    old = isolated_db()
    with connection(old) as db:
        learner, _ = legacy(db)
        command.upgrade(migration(db), "0030_practice_drafts")
        configure(db, learner.id, write=True)
        gid, node = db.execute(
            text("""
            UPDATE goals SET template_code='excel-monthly' FROM goal_resumes r
              WHERE goals.id=r.goal_id AND goals.user_id=r.user_id
              RETURNING goals.public_id,r.node_id
        """)
        ).one()
        db.execute(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,exercise_code,edition)
            SELECT user_id,goal_id,node_id,'solution','升级前原稿','04',1 FROM goal_resumes
        """)
        )
        db.execute(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body,exercise_code)
            SELECT user_id,goal_id,node_id,'exercise','收藏','01' FROM goal_resumes
        """)
        )
    bootstrap(old)
    bootstrap(old)
    with connection(old) as db:
        assert backup._inventory(db).counts["practice_positions"] == 1
        assert db.scalar(text("SELECT count(*) FROM edit_drafts WHERE draft_alias IS NULL")) == 1
        assert not db.scalar(
            text("""
          SELECT has_table_privilege('skillpath_app','practice_positions','DELETE,TRUNCATE')
             OR has_column_privilege('skillpath_app','practice_positions','user_id','UPDATE')
             OR has_function_privilege('skillpath_app','privacy_goal_draft_decision()','EXECUTE')
        """)
        )
        with pytest.raises(DBAPIError, match="Keep 0031"), db.begin_nested():
            command.downgrade(migration(db), "0030_practice_drafts")
        db.execute(text("UPDATE edit_drafts SET draft_alias='我的私人别名'"))
    path = f"/api/v2/goals/{gid}/route/nodes/{node}/practice"
    with logged_in(old, learner) as client:
        assert point(client, str(gid)) == "04"
        data(put(client, path, TWO))
        assert point(client, str(gid)) == "02"
    restored = isolated_db(old)
    with logged_in(old, learner) as client:
        data(put(client, path, {**DROP, "exercise_code": "02"}))
    with connection(old) as db:
        db.execute(text("UPDATE edit_drafts SET draft_alias=NULL"))
        events = decisions(db)
        assert "我的私人别名" not in str(events)
        assert {e.kind for e in events} == {"draft_alias", "practice_draft"}
    with connection(restored) as db:
        assert replay_events(db, events) == 2 and replay_events(db, events) == 0
        assert db.scalar(text("SELECT count(*) FROM edit_drafts WHERE draft_alias IS NULL")) == 1
        assert not db.scalar(text("SELECT count(draft_id) FROM practice_positions"))
    with logged_in(restored, learner) as client:
        assert point(client, str(gid)) is None
        assert any(x["text"] == "升级前原稿" for x in read(client, path)["items"])
    with connection(old) as db:
        db.execute(text("DELETE FROM edit_drafts"))
        events = decisions(db)
    with connection(restored) as db:
        assert replay_events(db, events) == 1
        assert not db.scalar(text("SELECT count(*) FROM edit_drafts"))
