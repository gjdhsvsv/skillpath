"""S4-07: independent reads and optional short records. Disposable DB only."""

from uuid import uuid4

import conftest
import pytest
from sqlalchemy import text
from test_library import RESOURCES
from test_library_switch import compare, confirm
from test_s1_history import add, route
from test_study import RECOMMENDATIONS, RECORDS, data, error, fragment, headers, login, post

from app.fragment_activities import cards
from app.s1 import configure
from app.study_options import Fragment

BOOK = "/api/v2/fragment-activities"
NEXT = "/api/v2/me/next-lesson"
other_learner = conftest.temporary_learner


def enable(admin, user, write=True):
    with admin.begin() as db:
        configure(db, user.id, write=write)


@pytest.fixture
def owner(admin, client, temporary_learner):
    enable(admin, temporary_learner)
    login(client, temporary_learner)
    return temporary_learner


def options(client, minutes=15, device="phone", **opts):
    return fragment(client, device, short_view=True, available_min=minutes, **opts)


def command(client):
    row = next(
        i
        for i in options(client)["items"]
        if i["topic_id"] == "py.rename" and i["scope_kind"] == "step"
    )
    return {key: row[key] for key in ("goal_id", "node_id", "task_id", "estimate_tag")} | {
        "device": "phone",
        "available_min": 15,
        "origin_key": str(uuid4()),
    }


def counts(admin, user):
    with admin.connect() as db:
        return {
            table: db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": user.id}
            )
            for table in (
                "study_records",
                "study_sessions",
                "plan_entries",
                "tasks",
                "node_notes",
                "goal_resumes",
            )
        }


def test_fragment_inputs_no_match_read_only_and_real_position(owner, client, admin):
    assert options(client)["gaps"]
    gid, nodes = route(client, "首包月报")
    add(client, gid, nodes["py.rename"], "本次停在列名对照")
    before = data(client.get(NEXT))
    saved = counts(admin, owner)
    assert before["selected"] == nodes["py.rename"]
    for bad in (0, -1, 1.5, True, 1441):
        error(
            post(
                client,
                RECOMMENDATIONS,
                dict(scene="fragment", device="phone", available_min=bad, short_view=True),
            ),
            422,
            "VALIDATION_FAILED",
        )
    error(
        post(client, RECOMMENDATIONS, dict(scene="fragment", available_min=15, short_view=True)),
        422,
        "VALIDATION_FAILED",
    )
    assert options(client, 1)["items"] == []
    five = options(client, 5)["items"]
    assert len(five) == 1 and five[0]["scope_kind"] == "example" and five[0]["has_memo"]
    assert "250" in five[0]["example"] and five[0]["current_step"]
    for device in ("phone", "computer"):
        for available in (5, 8, 12, 15, 30):
            cards = options(client, available, device)["items"]
            assert all(
                0 < i["estimated_min"] <= available and i["device"] in ("any", device)
                for i in cards
            )
            if device == "phone":
                assert all(i["scope_kind"] in ("example", "step") and i["example"] for i in cards)
    assert any(i["scope_kind"] == "task" for i in options(client, 15, "computer")["items"])
    assert counts(admin, owner) == saved
    login(client, owner)
    assert data(client.get(NEXT)) == before
    assert all("estimate_tag" not in i for i in fragment(client)["items"])


def test_short_record_only_once_identity_and_disabled(owner, client, admin, other_learner):
    gid, nodes = route(client, "八分钟")
    add(client, gid, nodes["py.read"], "读表备忘")
    before = data(client.get(NEXT))
    old = counts(admin, owner)
    cmd = command(client)
    error(post(client, BOOK, {**cmd, "available_min": 5}), 409, "FRAGMENT_STALE")
    error(post(client, BOOK, {**cmd, "duration_sec": 3600}), 422, "VALIDATION_FAILED")
    error(post(client, BOOK, {**cmd, "node_id": str(uuid4())}), 409, "FRAGMENT_STALE")
    enable(admin, other_learner)
    login(client, other_learner)
    error(post(client, BOOK, cmd), 409, "FRAGMENT_STALE")
    login(client, owner)
    key = str(uuid4())
    record = data(post(client, BOOK, cmd, key), 201)
    assert record["scope_kind"] == "step" and record["duration_mode"] == "estimated"
    assert record["duration_sec"] == 480 and record["result"] is None
    assert record["goal_id"] == gid and record["node_id"] == nodes["py.rename"]
    assert record["session_id"] is None and record["item_id"] == "rename"
    assert record["topic_ids"] == ["py.rename"] and record["goal_ids"] == [gid]
    assert data(post(client, BOOK, cmd, key), 201) == data(post(client, BOOK, cmd), 201) == record
    login(client, owner)
    assert data(client.get(NEXT)) == before
    assert counts(admin, owner) == dict(old, study_records=1)
    enable(admin, owner, False)
    login(client, owner)
    error(post(client, BOOK, {**cmd, "origin_key": str(uuid4())}), 409, "FEATURE_DISABLED")
    assert data(post(client, BOOK, cmd, key), 201) == record


def test_sixty_minutes_already_studied_45_does_not_imply_15_left(owner, client, admin):
    route(client, "剩余时间")
    cmd = command(client)
    task = cmd["task_id"]
    params = {"uid": owner.id, "task": task}
    with admin.begin() as db:
        db.execute(
            text("UPDATE tasks SET estimated_min=60 WHERE user_id=:uid AND public_id=:task"), params
        )
        db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,local_day,occurred_at,duration_sec,
                source,item_code,origin_key,result)
            SELECT user_id,id,current_date,clock_timestamp(),2700,'session',item_code,'partial-test','partial'
            FROM tasks WHERE user_id=:uid AND public_id=:task
        """),
            params,
        )
    for remain in (None, 25, 12):
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE study_records SET remaining_min=:remain WHERE user_id=:uid AND origin_key='partial-test'
            """),
                dict(params, remain=remain),
            )
        items = options(client, 15, "computer", task_id=task)["items"]
        whole = [i for i in items if i["scope_kind"] == "task"]
        assert [i["estimated_min"] for i in whole] == ([12] if remain == 12 else [])
        assert [i["estimated_min"] for i in items if i["scope_kind"] == "step"] == [8]
    record = data(post(client, BOOK, cmd), 201)
    assert record["duration_sec"] == 480 and record["scope_kind"] == "step"
    assert any(
        i["estimated_min"] == 12 for i in options(client, 15, "computer", task_id=task)["items"]
    )
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT sum(duration_sec) FROM study_records WHERE user_id=:uid"), params
            )
            == 3180
        )
        assert not db.scalar(
            text("SELECT 1 FROM route_nodes WHERE user_id=:uid AND checked"), params
        )


def test_old_fragment_is_refused_after_course_replacement(owner, client, admin):
    gid, _ = route(client, "更换材料")
    old = command(client)
    book = data(client.get(RESOURCES + "/pandas-start"))
    body = {"goal_id": gid, "stage": 1}
    shown = data(compare(client, book, body))
    data(confirm(client, book, body, shown), 201)
    error(post(client, BOOK, old), 409, "FRAGMENT_STALE")
    assert counts(admin, owner)["study_records"] == 0
    assert old["estimate_tag"] != command(client)["estimate_tag"]
    with admin.connect() as db:
        db.execute(text("UPDATE resource_items SET active=false WHERE code='rename'"))
        request = Fragment(scene="fragment", device="phone", available_min=15, short_view=True)
        assert not any(
            i["scope_kind"] == "step" and i["topic_id"] == "py.rename"
            for i in cards(db, owner.id, request)["items"]
        )


def test_short_record_cannot_be_recreated_after_deletion(owner, client, admin):
    route(client, "小段删除")
    key, cmd = str(uuid4()), command(client)
    record = data(post(client, BOOK, cmd, key), 201)
    deleted = client.delete(
        f"{RECORDS}/{record['id']}",
        headers={"X-SkillPath-Compatibility": "2", **headers(etag=record["etag"])},
    )
    assert deleted.status_code == 204, deleted.text
    error(post(client, BOOK, cmd, key), 404, "NOT_FOUND")
    error(post(client, BOOK, cmd), 404, "NOT_FOUND")
    assert counts(admin, owner)["study_records"] == 1
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT 1 FROM study_records WHERE user_id=:u AND deleted_at IS NULL"),
            {"u": owner.id},
        )
