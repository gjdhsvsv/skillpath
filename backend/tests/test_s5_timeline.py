"""S5 actual path, explicit links and changing chapters on disposable learners."""

from datetime import UTC, datetime
from uuid import uuid4

import conftest
import pytest
import test_s2_timer as timer
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_goals import GOALS, data, headers, login
from test_journals import DIFFICULTIES, journal
from test_library_switch import compare, confirm
from test_s1_activity import ACTIVITIES
from test_s1_history import RECENT, change, enroll, route, window
from test_s1_routes import save
from test_s1_upgrade import connection, legacy, logged_in, migration
from test_s1_upgrade import isolated_db as isolated_db
from test_s4_materials import options, scope, setup_route
from test_s4_practice import FIRST
from test_study import post

from app.manage import bootstrap
from app.s1 import configure

HISTORY = "/api/v2/history/timeline"
other = conftest.temporary_learner
monthly = timer.monthly
at = timer.at


@pytest.fixture
def owner(admin, client, temporary_learner):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    return temporary_learner


def today(client, gid):
    return data(client.get(f"/api/v2/goals/{gid}/lesson"))["today"]


def record(client, gid, node, day, title, **fields):
    return data(
        post(
            client,
            ACTIVITIES,
            {
                "origin_key": str(uuid4()),
                "intent": "record_only",
                "local_day": day,
                "goal_id": gid,
                "node_id": node,
                "title": title,
                **fields,
            },
        ),
        201,
    )["id"]


def timeline(client, day, **opts):
    return data(client.get(HISTORY, params={"start": day, "end": day, **opts}))


def test_experience_is_not_the_suggestion_or_current_course(owner, client, admin):
    gid, step = setup_route(client)
    day = today(client, gid)
    suggestion = timeline(client, day, goal_id=gid)["route"]
    assert len(suggestion) == 8 and all(n["basis"] == "original" for n in suggestion)
    assert suggestion[1]["material"]["item_id"] == "read-excel"
    record(client, gid, suggestion[3]["id"], day, "先统一表头")
    record(client, gid, step["node_id"], day, "再读表")
    choices = options(client, gid, step)
    pick = next(i for i in choices["items"] if i["item_id"] == "io")
    doc = {"id": "pandas-start"}
    selection = scope(gid, step, pick)
    preview = data(compare(client, doc, selection))
    assert timeline(client, day, goal_id=gid)["total"] == 2
    data(confirm(client, doc, selection, preview), 201)
    record(client, gid, step["node_id"], day, "换课后再试")
    after = timeline(client, day, goal_id=gid, oldest=True)
    assert after["route"][1] == {**suggestion[1], "current_item": "io"}
    assert [x["source"] for x in after["items"]] == ["record", "record", "change", "record"]
    assert [
        x["extra"]["material"]["item_id"] for x in after["items"] if x["source"] == "record"
    ] == ["rename", "read-excel", "io"]
    assert after["items"][1]["extra"]["material"]["version"]
    assert "url" not in after["items"][1]["extra"]["material"]
    assert after["items"][2]["extra"]["to"] == "pandas-start"
    assert timeline(client, day)["items"][0]["title"] == "换课后再试"
    enroll(admin, owner, False)
    assert timeline(client, day, goal_id=gid, oldest=True)["items"] == after["items"]


def test_fold_only_linked_history_and_never_lose_unlinked_notes(owner, client, admin, other):
    gid, nodes = route(client, "甲的金额")
    day = today(client, gid)
    nid = nodes["py.rename"]
    practice = f"/api/v2/goals/{gid}/route/nodes/{nid}/practice"
    rid = record(client, gid, nid, day, "表头记录", note="当时的笔记")
    assert data(client.get(practice))["activities"][0]["id"] == rid
    entry = {**FIRST, "kind": "correction", "record_id": rid}
    data(post(client, practice, entry), 201)
    journal(client, day, "关联文字", record_ids=[rid])
    data(
        post(
            client,
            DIFFICULTIES,
            {"record_id": rid, "description": "为什么会少五十元", "category": "environment"},
        ),
        201,
    )
    view = timeline(client, day, goal_id=gid)
    assert view["total"] == 1
    row = view["items"][0]
    assert row["body"] == "当时的笔记"
    assert {c["source"] for c in row["related"]} == {"node", "journal", "difficulty"}
    assert row["extra"]["seconds"] is None
    record(client, gid, nid, day, "未关联的第二次", duration_sec=0)
    assert timeline(client, day)["total"] == 2
    assert timeline(client, day)["items"][0]["extra"]["seconds"] == 0
    assert post(client, practice.replace(nid, nodes["py.read"]), entry).status_code == 404
    with admin.begin() as db:
        db.execute(
            text("UPDATE study_records SET deleted_at=now() WHERE public_id=:rid"), {"rid": rid}
        )
    missing = timeline(client, day)
    assert missing["total"] == 3 and {x["source"] for x in missing["items"]} == {
        "record",
        "journal",
        "node",
    }
    assert "当时的笔记" not in str(missing) and "为什么会" not in str(missing)
    with admin.begin() as db:
        db.execute(
            text("UPDATE study_records SET deleted_at=NULL WHERE public_id=:rid"), {"rid": rid}
        )
    assert timeline(client, day)["total"] == 2
    enroll(admin, other)
    login(client, other.login())
    assert timeline(client, day)["items"] == []
    assert client.get(HISTORY, params={"start": day, "end": day, "goal_id": gid}).status_code == 404
    second, refs = route(client, "乙的表头")
    assert (
        post(
            client, f"/api/v2/goals/{second}/route/nodes/{refs['py.rename']}/practice", entry
        ).status_code
        == 404
    )


def test_only_scoped_opens_appear_and_epoch_clear_applies_immediately(owner, client):
    gid, nodes = route(client, "甲的字典")
    second, _ = route(client, "乙的字典")
    day = today(client, gid)
    record(client, gid, nodes["py.rename"], day, "保留这次")
    w = window()
    details = data(
        client.get("/api/v2/materials/dict", headers=w, params={"origin": "peek", "goal_id": gid})
    )
    body = {**details["opening"], "opened_at": datetime.now(UTC).isoformat()}
    assert (
        client.post(
            RECENT, json={**body, "goal_id": second}, headers={**w, **headers()}
        ).status_code
        >= 400
    )
    data(client.post(RECENT, json=body, headers={**w, **headers()}), 201)
    assert not timeline(client, day, goal_id=second)["items"]
    view = timeline(client, day, goal_id=gid)
    assert view["expires_at"] and view["items"][0]["extra"]["origin"] == "peek"
    change(client, retention_days=30)
    assert timeline(client, day)["expires_at"] > view["expires_at"]
    change(client, enabled=False)
    assert timeline(client, day)["total"] == 1 and not timeline(client, day)["expires_at"]


def test_period_and_pagination_do_not_fake_links_or_truncate(owner, client):
    gid, nodes = route(client, "按日期查")
    day = today(client, gid)
    node = nodes["py.rename"]
    rid = record(client, gid, node, "2020-12-31", "上个月的表头")
    assert timeline(client, "2020-12-31")["items"][0]["extra"]["material"] is None
    journal(client, day, "这次另外记的文字", record_ids=[rid])
    assert timeline(client, day)["items"][0]["source"] == "journal"
    for i in range(20):
        record(client, gid, node, day, str(i))
    view = timeline(client, day)
    assert len(view["items"]) == 20 and view["total"] == 21
    assert timeline(client, day, page=2)["items"][0]["source"] == "journal"
    assert timeline(client, day, page=3)["items"] == []
    assert client.get(HISTORY, params={"start": day, "end": "2020-01-01"}).status_code == 422


def test_legal_same_stage_move_preserves_original_order(owner, client):
    gid = data(
        post(
            client,
            GOALS,
            {
                "title": "核对工作表字段",
                "kind": "skill",
                "domain_id": "python",
                "criteria": "按字段找出明细",
                "target_topic_ids": ["py.read", "py.dict"],
            },
        ),
        201,
    )["id"]
    saved = save(client, gid)
    nodes = saved["nodes"]
    assert [n["topic_id"] for n in nodes] == ["py.files", "py.read", "py.dict"]
    data(
        post(
            client,
            f"{GOALS}/{gid}/tasks",
            {
                "action": "move",
                "version": saved["goal_version"],
                "task_id": nodes[2]["task_id"],
                "ordinal": 2,
            },
        )
    )
    day = today(client, gid)
    record(client, gid, nodes[2]["node_id"], day, "先看字典")
    record(client, gid, nodes[1]["node_id"], day, "再读表")
    view = timeline(client, day, goal_id=gid, oldest=True)
    assert [s["original"] for s in view["route"]] == [1, 2, 3]
    assert [s["current_order"] for s in view["route"]] == [1, 3, 2]
    assert [e["title"] for e in view["items"]] == ["先看字典", "再读表"]


def test_held_session_preserves_opening_version(client, monthly, admin, temporary_learner, at):
    enroll(admin, temporary_learner)
    at("2026-12-31 23:45")
    session = timer.start(client, monthly["py.rename"])
    at("2026-12-31 23:55")
    paused = data(timer.move(client, session, "pause"))
    with admin.connect() as db:
        opened = db.scalar(
            text("SELECT history_material FROM study_sessions WHERE id=:sid"),
            {"sid": session["id"]},
        )
    assert opened and opened["item_id"] == "rename"
    at("2027-01-01 00:10")
    data(post(client, timer.finish(paused), {**timer.INTENT, "version": paused["version"]}), 201)
    assert timeline(client, "2026-12-31")["total"] == 0
    actual = timeline(client, "2027-01-01")["items"][0]
    assert actual["extra"]["material"] == opened and actual["extra"]["seconds"] == 600


def test_old_route_is_not_labeled_original_and_new_history_blocks_loss(isolated_db):
    source = isolated_db()
    with connection(source) as db:
        learner, _ = legacy(db)
        command.upgrade(migration(db), "0028_reuse")
    bootstrap(source)
    bootstrap(source)
    with connection(source) as db:
        configure(db, learner.id, write=True)
        assert set(db.scalars(text("SELECT history_basis FROM route_nodes"))) == {"observed"}
    with logged_in(source, learner) as client:
        old = timeline(client, "2020-12-31")
        assert all(
            e["extra"].get("material") is None for e in old["items"] if e["source"] == "record"
        )
        gid, nodes = route(client, "新版测试")
        day = today(client, gid)
        record(client, gid, nodes["py.rename"], day, "新的经过")
        expected = timeline(client, day, goal_id=gid)
        assert expected["items"][0]["extra"]["material"]["item_id"] == "rename"
    with (
        connection(source) as db,
        pytest.raises(DBAPIError, match="Keep 0029"),
        db.begin_nested(),
    ):
        command.downgrade(migration(db), "0028_reuse")
    restored = isolated_db(source)
    with connection(restored) as db:
        configure(db, learner.id, write=False)
    with logged_in(restored, learner) as client:
        assert timeline(client, day, goal_id=gid)["items"] == expected["items"]
