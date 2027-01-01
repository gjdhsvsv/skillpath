"""S1-05/06/07. Use synthetic accounts with the real HTTP, export and database layers."""

import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import text
from test_goals import GOAL, GOALS, data, headers, login
from test_s1_routes import save

from app.s1 import configure

API = "/api/v2"
ME = API + "/me/learning-items"
PREF = API + "/me/browsing-preferences"
RECENT = API + "/browsing-events"


def enroll(admin, user, write=True):
    with admin.begin() as db:
        configure(db, user.id, write=write)


@pytest.fixture
def pilot(admin, temporary_learner, client):
    enroll(admin, temporary_learner)
    login(client, temporary_learner.login())
    return temporary_learner


def route(client, name):
    goal = data(client.post(GOALS, headers=headers(), json={**GOAL, "title": name}), 201)["id"]
    plan = save(client, goal)
    nodes = {n["topic_id"]: n["node_id"] for n in plan["nodes"]}
    return goal, nodes


def add(client, gid, node, name):
    path = f"{API}/goals/{gid}"
    version = {"node_id": node, "route_version": 1, "position_version": 0, "position": name}
    key = headers()
    first = data(client.put(path + "/resume", json=version, headers=key))
    assert first["position"] == name and first["node_id"] == node
    assert data(client.put(path + "/resume", json=version, headers=key)) == first
    assert client.put(path + "/resume", json=version, headers=headers()).status_code == 409
    path += f"/route/nodes/{node}"
    key = headers()
    note = data(client.post(path + "/notes", json={"text": name + " 笔记"}, headers=key), 201)
    assert (
        data(client.post(path + "/notes", json={"text": name + " 笔记"}, headers=key), 201) == note
    )
    data(client.post(path + "/bookmarks", json={}, headers=headers()), 201)
    return note["id"]


def export(client, user):
    response = client.post(
        "/api/v1/me/exports",
        json={
            "categories": ["learning_items", "browsing", "routes"],
            "current_password": user.password,
        },
    )
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as z:
        return {
            key: json.loads(z.read(key + ".json"))
            for key in ["learning_items", "browsing", "routes"]
        }


def window():
    return {
        "X-Browsing-Client": "2",
        "X-Browsing-Notice": "shown",
        "X-Browsing-Window": str(uuid4()),
    }


def peek(client, w):
    return data(client.get(API + "/materials/dict?mode=peek", headers=w))


def opening(client, w):
    return {**peek(client, w)["opening"], "opened_at": datetime.now(UTC).isoformat()}


def remember(client, w):
    body = opening(client, w)
    h = {**w, **headers()}
    event = data(client.post(RECENT, json=body, headers=h), 201)
    assert data(client.post(RECENT, json=body, headers=h), 201) == event
    assert data(client.post(RECENT, json=body, headers={**w, **headers()}), 201) == event
    return event


def test_independent_positions_and_peek(pilot, client, admin):
    a, na = route(client, "月报甲")
    b, nb = route(client, "月报乙")
    assert na["py.rename"] != nb["py.rename"]
    add(client, a, na["py.rename"], "甲的表头")
    w = window()
    assert "opening" not in peek(client, {})
    peek(client, w)
    assert data(client.get(RECENT))["items"] == []
    event = remember(client, w)
    assert data(client.get(f"{API}/goals/{b}/resume"))["node_id"] is None
    add(client, b, nb["py.rename"], "乙的表头")
    for gid, word in [(a, "甲"), (b, "乙")]:
        here = data(client.get(f"{API}/goals/{gid}/resume"))
        assert here["position"] == word + "的表头" and here["note"]["text"] == word + "的表头 笔记"
        assert here["checked"] is False
        assert len(data(client.get(ME, params={"goal_id": gid}))["items"]) == 3
    assert len(data(client.get(ME, params={"q": "乙的表头"}))["items"]) == 2
    pack = export(client, pilot)
    assert len(pack["learning_items"]) == 6 and pack["browsing"][0]["id"] == event["id"]
    assert {s["goal_id"] for s in pack["routes"]} == {a, b}
    assert sum(len(s["nodes"]) for s in pack["routes"]) == 16
    with admin.connect() as db:
        for table in ["study_sessions", "study_records"]:
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot.id}
            )


def test_private_accounts_and_item_lifecycle(pilot, admin, client):
    # The other user is also enrolled and has their own notes on the same topic.
    from contextlib import contextmanager
    from inspect import unwrap

    from conftest import temporary_learner

    a, nodes = route(client, "甲")
    node = nodes["py.rename"]
    note = add(client, a, node, "甲的收藏")
    event = remember(client, window())
    entries = data(client.get(ME))["items"]
    with contextmanager(unwrap(temporary_learner))(admin) as other:
        enroll(admin, other)
        login(client, other.login())
        b, other_nodes = route(client, "乙")
        add(client, b, other_nodes["py.rename"], "乙的收藏")
        for path in [
            f"/goals/{a}/resume",
            f"/goals/{a}/route/nodes/{node}/notes/{note}",
            f"/me/learning-items?goal_id={a}",
        ]:
            assert client.get(API + path).status_code == 404
        assert (
            client.post(
                f"{API}/goals/{b}/route/nodes/{node}/notes",
                json={"text": "跨目标"},
                headers=headers(),
            ).status_code
            == 404
        )
        for item in entries:
            body = {"kind": item["kind"], "action": "trash", "version": 1}
            assert (
                client.post(
                    ME + "/" + item["id"] + "/decisions", json=body, headers=headers()
                ).status_code
                == 404
            )
        assert (
            client.post(
                RECENT + "/clear",
                json={
                    "scope": "one",
                    "event_id": event["id"],
                    "history_epoch": 1,
                    "preference_version": 1,
                },
                headers=headers(),
            ).status_code
            == 404
        )
        pack = export(client, other)
        assert not pack["browsing"] and {r["goal_id"] for r in pack["learning_items"]} == {b}
        login(client, pilot.login())
    for item in entries:
        path = ME + "/" + item["id"] + "/decisions"
        body = {"kind": item["kind"], "action": "trash", "version": 1}
        key = headers()
        data(client.post(path, json=body, headers=key))
        data(client.post(path, json=body, headers=key))
        assert data(client.get(ME + "?trash=true"))["items"][0]["id"] == item["id"]
        assert len(data(client.get(ME))["items"]) == 2
        assert (
            client.post(
                path, json={**body, "version": 2, "action": "purge"}, headers=headers()
            ).status_code
            == 422
        )
        data(client.post(path, json={**body, "action": "restore", "version": 2}, headers=headers()))
    assert len(data(client.get(ME))["items"]) == 3
    assert data(client.get(f"{API}/goals/{a}/resume"))["note"]["id"] == note
    path = f"{ME}/{note}/decisions"
    data(
        client.post(path, json={"kind": "note", "version": 3, "action": "trash"}, headers=headers())
    )
    key = headers()
    body = {
        "kind": "note",
        "version": 4,
        "action": "purge",
        "confirm": True,
        "current_password": pilot.password,
    }
    for _ in range(2):
        data(client.post(path, json=body, headers=key))
    assert len(export(client, pilot)["learning_items"]) == 2


def change(client, **patch):
    p = data(client.get(PREF))
    return data(
        client.post(
            PREF,
            json={
                "preference_version": p["preference_version"],
                "history_epoch": p["history_epoch"],
                **patch,
            },
            headers=headers(),
        )
    )


def test_admin_gate_old_windows_and_explicit_off(pilot, admin, client):
    w = window()
    p = data(client.get(PREF))
    assert (
        p["enabled"]
        and p["source"] == "default"
        and p["retention_days"] == 14
        and not p["can_capture"]
    )
    assert "opening" not in peek(client, {"X-Browsing-Client": "2"})
    old = opening(client, w)
    for h, code in [
        ({}, "CLIENT_UPGRADE_REQUIRED"),
        ({"X-Browsing-Client": "2"}, "NOTICE_REQUIRED"),
        (window(), "STALE_OPENING"),
    ]:
        assert (
            client.post(RECENT, json=old, headers={**h, **headers()}).json()["error"]["code"]
            == code
        )
    e = remember(client, w)
    enroll(admin, pilot, False)
    assert (
        "opening" not in peek(client, w) and data(client.get(RECENT))["items"][0]["id"] == e["id"]
    )
    assert client.post(RECENT, json=old, headers={**w, **headers()}).status_code == 409
    enroll(admin, pilot)
    assert client.post(RECENT, json=old, headers={**w, **headers()}).status_code == 409
    old = opening(client, w)
    enroll(admin, pilot, False)
    off = change(client, enabled=False)
    assert not off["enabled"] and off["retained_count"] == 1
    enroll(admin, pilot)
    assert not data(client.get(PREF))["enabled"] and not data(client.get(RECENT))["items"]
    assert client.post(RECENT, json=old, headers={**w, **headers()}).status_code == 403
    assert change(client, enabled=True)["retained_count"] == 1
    assert client.post(RECENT, json=old, headers={**w, **headers()}).status_code == 409
    old = opening(client, w)
    req = {"scope": "all", "preference_version": 3, "history_epoch": 1}
    key = headers()
    for _ in range(2):
        assert data(client.post(RECENT + "/clear", json=req, headers=key))["deleted_count"] == 1
    assert client.post(RECENT, json=old, headers={**w, **headers()}).status_code == 409
    assert not data(client.get(RECENT))["items"]


def test_current_reader_survives_write_stop_and_restart(pilot, admin, client):
    gid, nodes = route(client, "停写与恢复")
    path = f"{API}/goals/{gid}"
    node = nodes["py.rename"]
    add(client, gid, node, "留在表头")
    active = remember(client, window())
    form = {
        "intent": "record_only",
        "origin_key": "before-stop",
        "local_day": "2026-12-31",
        "title": "整理表头",
    }
    key = headers()
    original = data(client.post(API + "/activities", headers=key, json=form), 201)
    assert original["result"] is None and original["duration_sec"] is None
    snapshots = [data(client.get(url)) for url in (path + "/route", path + "/resume", ME)]
    enroll(admin, pilot, False)
    login(client, pilot.login())
    assert data(client.get(API + "/me/learning-mode")) == {"member": True, "features": []}
    old = f"{path}/route/nodes/{node}"
    for method, url, body in [
        ("post", API + "/activities", {**form, "origin_key": "stopped"}),
        ("post", old + "/notes", {"text": "本次不能写入"}),
        ("post", old + "/mark", {"checked": True, "route_version": 1}),
        (
            "put",
            path + "/resume",
            {"node_id": nodes["py.read"], "route_version": 1, "position_version": 1},
        ),
    ]:
        response = client.request(method, url, headers=headers(), json=body)
        assert (
            response.status_code == 409 and response.json()["error"]["code"] == "FEATURE_DISABLED"
        )
    for write in (False, True):
        enroll(admin, pilot, write)
        assert data(client.post(API + "/activities", headers=key, json=form), 201) == original
        assert data(client.get(API + "/activities/" + original["id"])) == original
        assert len(data(client.get(API + "/activities"))["items"]) == 1
        assert snapshots == [
            data(client.get(url)) for url in (path + "/route", path + "/resume", ME)
        ]
        assert data(client.get(RECENT))["items"] == [active]
        assert len(export(client, pilot)["learning_items"]) == 3
    data(client.post(old + "/notes", json={"text": "重新开启后手动保存"}, headers=headers()), 201)
    assert len(data(client.get(ME))["items"]) == 4


def age(admin, event, days):
    with admin.begin() as db:
        db.execute(
            text(
                """UPDATE browsing_events SET opened_at=opened_at-:age,expires_at=expires_at-:age WHERE id=:id"""
            ),
            {"age": timedelta(days=days), "id": event["id"]},
        )


def test_expiry_no_backfill_and_shortening_preview(pilot, admin, client):
    w = window()
    age(admin, remember(client, w), 14)
    young = remember(client, w)
    assert change(client, retention_days=30)["retained_count"] == 1
    age(admin, young, 16)
    req = {"preference_version": 2, "history_epoch": 1, "retention_days": 14}
    assert client.post(PREF, json=req, headers=headers()).status_code == 409

    def preview():
        return data(client.post(PREF + "/previews", json=req))

    first = preview()
    assert first["delete_count"] == 1 and data(client.get(PREF))["retention_days"] == 30
    fresh = remember(client, w)
    assert (
        client.post(
            PREF,
            json={**req, "confirm": True, "preview_id": first["preview_id"]},
            headers=headers(),
        ).status_code
        == 409
    )
    second = preview()
    assert second["delete_count"] == 1 and second["retained_count"] == 1
    assert (
        change(client, retention_days=14, confirm=True, preview_id=second["preview_id"])[
            "deleted_count"
        ]
        == 1
    )
    assert change(client, retention_days=30)["retained_count"] == 1
    current = data(client.get(RECENT))["items"]
    assert [row["id"] for row in current] == [fresh["id"]]
    row = current[0]
    assert datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(
        row["opened_at"]
    ) == timedelta(days=30)


def test_expired_personal_data_is_unavailable_before_cleanup(pilot, admin, client):
    from app.privacy_cleanup import cleanup_subject, due_subjects

    gid, nodes = route(client, "清理验证")
    add(client, gid, nodes["py.rename"], "原始位置")
    age(admin, remember(client, window()), 15)
    trashed = data(client.get(ME))["items"]
    for item in trashed:
        data(
            client.post(
                ME + "/" + item["id"] + "/decisions",
                json={"kind": item["kind"], "version": 1, "action": "trash"},
                headers=headers(),
            )
        )
    with admin.begin() as db:
        for table in ("goal_resumes", "node_notes"):
            db.execute(
                text(
                    f"UPDATE {table} SET deleted_at=clock_timestamp()-interval '720 hours' WHERE user_id=:uid"
                ),
                {"uid": pilot.id},
            )
        subject = db.scalar(text("SELECT public_id FROM users WHERE id=:uid"), {"uid": pilot.id})
        assert subject in due_subjects(db, 100)
    assert data(client.get(ME + "?trash=true"))["items"] == []
    assert not data(client.get(RECENT))["items"]
    for item in trashed:
        response = client.post(
            ME + "/" + item["id"] + "/decisions",
            json={"kind": item["kind"], "version": 2, "action": "restore"},
            headers=headers(),
        )
        assert response.status_code == 409
    with admin.begin() as db:
        assert cleanup_subject(db, subject, item_limit=2) == (0, 2)
        assert cleanup_subject(db, subject) == (0, 2)
        assert cleanup_subject(db, subject) == (0, 0)
        assert subject not in due_subjects(db, 100)


def test_personal_off_hide_export_and_schedule_erasure(pilot, admin, client):
    from app.privacy_cleanup import cleanup_subject, decisions
    from app.s1 import FEATURES

    gid, nodes = route(client, "清理本人数据")
    w = window()
    first = remember(client, w)
    second = remember(client, w)
    data(
        client.post(
            RECENT + "/clear",
            headers=headers(),
            json={
                "scope": "one",
                "event_id": first["id"],
                "preference_version": 1,
                "history_epoch": 1,
            },
        )
    )
    assert [e["id"] for e in data(client.get(RECENT))["items"]] == [second["id"]]
    assert (
        client.post(
            PREF, json={"preference_version": 1, "retention_days": 15}, headers=headers()
        ).status_code
        == 422
    )
    change(client, enabled=False)
    login(client, pilot.login())
    assert not data(client.get(PREF))["enabled"] and "opening" not in peek(client, w)
    with admin.begin() as db:
        configure(db, pilot.id, write=True, features=FEATURES - {"browse_events"})
    add(client, gid, nodes["py.rename"], "停记期间主动保存")
    p = export(client, pilot)
    assert p["browsing"] == [] and len(p["learning_items"]) == 3
    enroll(admin, pilot)
    assert not data(client.get(PREF))["enabled"]
    change(client, enabled=True)
    assert data(client.get(RECENT))["items"][0]["id"] == second["id"]
    with admin.begin() as db:
        configure(db, pilot.id, write=True, features=FEATURES - {"browse_events"})
    assert "opening" not in peek(client, w)
    assert data(client.get(RECENT))["items"][0]["id"] == second["id"]
    data(
        client.put(
            API + "/knowledge/topics/py.files/revisit", headers=headers(), json={"marked": True}
        )
    )
    assert (
        client.post(
            "/api/v1/me/closure-requests",
            headers=headers(),
            json={"current_password": pilot.password, "confirm": True},
        ).status_code
        == 201
    )
    assert client.get(ME).status_code == 401
    with admin.begin() as db:
        subject = db.scalar(
            text(
                "UPDATE users SET closing_at=clock_timestamp()-interval '169 hours' WHERE id=:uid AND status='closing' RETURNING public_id"
            ),
            {"uid": pilot.id},
        )
        assert cleanup_subject(db, subject) == (1, 0)
        assert decisions(db, subject=subject)[-1].action == "erase"
        for table in (
            "goal_resumes",
            "node_notes",
            "browsing_events",
            "browsing_preferences",
            "route_heads",
            "route_nodes",
            "route_edges",
            "s1_rollout",
            "s1_topic_marks",
            "s1_material_feedback",
        ):
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot.id}
            )


def test_explicit_material_feedback_is_private_and_can_be_removed_in_r(pilot, admin, client):
    path = API + "/materials/python/feedback"
    first = data(client.get(path))
    assert first["available"] and first["helpful"] is None and not first["allowed"]
    body = {"version": 0, "resource_version": first["resource_version"], "helpful": True}
    key = headers()
    current = data(client.put(path, headers=key, json=body))
    assert current["helpful"] and current["version"] != 0
    assert data(client.put(path, headers=key, json=body)) == current
    assert client.put(path, headers=headers(), json={**body, "helpful": False}).status_code == 409
    assert len(data(client.get(API + "/me/material-feedback"))["items"]) == 1

    def ratings():
        z = client.post(
            "/api/v1/me/exports",
            json={"current_password": pilot.password, "categories": ["material_feedback"]},
        )
        assert z.status_code == 200
        with ZipFile(io.BytesIO(z.content)) as pack:
            return json.loads(pack.read("material_feedback.json"))

    assert ratings()[0]["helpful"] is True
    enroll(admin, pilot, False)
    update = {**body, "version": current["version"]}
    assert client.put(path, headers=headers(), json={**update, "helpful": False}).status_code == 409
    assert (
        data(client.put(path, headers=headers(), json={**update, "helpful": None}))["helpful"]
        is None
    )
    assert data(client.put(path, headers=key, json=body))["helpful"] is None
    assert not ratings()
