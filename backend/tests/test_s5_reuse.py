"""S5-06. Only synthetic learners in the disposable test cluster."""

import io
import json
from datetime import date, timedelta
from uuid import uuid4
from zipfile import ZipFile

import conftest
import pytest
from sqlalchemy import text
from test_goals import GOALS, check_error, data, headers, login
from test_privacy import erase, impact, move
from test_s1_routes import V2, pending, save

from app import reuse
from app.backup import TABLES
from app.http import Problem
from app.privacy_cleanup import cleanup_subject, decisions
from app.s1 import configure

other = conftest.temporary_learner
OUT = "/api/v1/outcomes"


@pytest.fixture
def pilot(admin, client, temporary_learner):
    with admin.begin() as db:
        configure(db, temporary_learner.id, write=True)
    login(client, temporary_learner.login())
    return temporary_learner


def finish_goal(client, gid, version=1, action="complete"):
    return data(
        client.post(
            f"{GOALS}/{gid}/transitions",
            json={"version": version, "action": action},
            headers=headers(),
        )
    )["goal"]


def post(client, path, body, token=None):
    return client.post(path, json=body, headers=token or headers())


def usage(version=2, day="2025-01-02", **extra):
    return {
        "goal_version": version,
        "origin_key": str(uuid4()),
        "local_day": day,
        "text": "金额（元）已对齐，共五行。",
        **extra,
    }


def test_cross_month_paging_replay_and_rollback(pilot, client, admin, monkeypatch):
    gid = pending(client)
    end = finish_goal(client, gid)
    with admin.begin() as db:
        db.execute(
            text("UPDATE goals SET achieved_at='2024-12-30 08:00+08' WHERE user_id=:uid"),
            {"uid": pilot.id},
        )
    path = f"{V2}/{gid}/uses"
    body = usage(url="https://example.invalid/report/v2")
    key = headers()
    insert = reuse._insert

    def fail(*args):
        insert(*args)
        raise Problem(503, "SERVICE_UNAVAILABLE", "未保存")

    monkeypatch.setattr(reuse, "_insert", fail)
    check_error(post(client, path, body, key), 503, "SERVICE_UNAVAILABLE")
    assert not data(client.get(path))["items"]
    monkeypatch.setattr(reuse, "_insert", insert)
    first = post(client, path, body, key)
    entry = data(first, 201)
    assert first.headers["Location"] == path + "/" + entry["id"]
    assert (
        entry["goal_state"] == end["state"] == "completed" and "2024-12-30" in entry["achieved_at"]
    )
    assert entry["local_day"] == "2025-01-02" and entry["created_at"][:10] != "2025-01-02"
    assert data(post(client, path, body, key), 201) == entry
    assert data(post(client, path, body), 201) == entry
    check_error(post(client, path, {**body, "text": "不可覆盖"}), 409, "IDEMPOTENCY_MISMATCH")
    check_error(post(client, path, usage(1)), 409, "SOURCE_CHANGED")
    check_error(post(client, path, usage(day="2999-12-31")), 422, "VALIDATION_FAILED")
    assert post(client, path, usage(url="file:///private")).status_code == 422
    assert (
        post(client, path, usage(url="https://user:pwd@example.invalid/report")).status_code == 422
    )
    prior = data(post(client, path, usage(day="2024-12-31")), 201)
    page = data(client.get(path + "?limit=1"))
    assert page["next_cursor"] == entry["id"]
    assert (
        data(client.get(path + "?cursor=" + page["next_cursor"]))["items"][0]["id"] == prior["id"]
    )
    with admin.begin() as db:
        configure(db, pilot.id, write=False)
    found = data(client.get(path + "?start_day=2025-01-02&end_day=2025-01-03"))
    assert [i["id"] for i in found["items"]] == [entry["id"]]
    assert data(client.get(first.headers["Location"])) == entry
    assert data(post(client, path, body, key), 201) == entry
    check_error(post(client, path, usage()), 409, "FEATURE_DISABLED")
    with admin.connect() as db:
        for name in [
            "study_sessions",
            "study_records",
            "plan_entries",
            "weekly_plans",
            "outcomes",
            "tasks",
            "route_nodes",
        ]:
            assert not db.scalar(
                text(f"SELECT count(*) FROM {name} WHERE user_id=:uid"), {"uid": pilot.id}
            )


def restore(client, kind, key, version):
    return post(
        client,
        f"/api/v1/recycle-bin/{kind}/{key}/decisions",
        {"decision": "restore", "version": version},
    )


def test_dated_use_matches_search_timeline_and_summary(pilot, client, admin):
    gid = pending(client)
    finish_goal(client, gid, action="archive")
    path = f"{V2}/{gid}/uses"
    entry = data(post(client, path, usage()), 201)
    day = entry["local_day"]
    scope = {"goal_id": gid, "start": day, "end": day}
    history = "/api/v2/history"

    def assert_views(expected):
        query = {**scope, "q": "金额（元）", "kind": "use"}
        results = data(post(client, history + "/search", query))
        events = data(client.get(history + "/timeline", params=scope))
        facts = data(client.get(history + "/summary", params=scope))["selected"]
        assert [row["id"] for row in results["items"]] == expected
        assert [row["identity"] for row in events["items"] if row["source"] == "use"] == expected
        assert facts["reuse_count"] == len(expected)
        assert facts["record_count"] == facts["duration_sec"] == facts["outcome_count"] == 0

    assert_views([entry["id"]])
    assert (
        client.delete(path + "/" + entry["id"], headers=headers(match=entry["etag"])).status_code
        == 204
    )
    assert_views([])
    item = impact(client, "use", entry["id"])
    data(restore(client, "use", entry["id"], item["version"]))
    with admin.begin() as db:
        configure(db, pilot.id, write=False)
    assert_views([entry["id"]])


@pytest.mark.parametrize("action", ["archive", "complete"])
def test_no_route_trash_restore_permissions_and_purge(client, admin, pilot, other, action):
    gid = pending(client)
    path = f"{V2}/{gid}/uses"
    check_error(post(client, path, usage(1)), 409, "STATE_CONFLICT")
    first = finish_goal(client, gid, action=action)
    achieved = data(client.get(path))["achieved_at"]
    assert bool(achieved) == (action == "complete")
    if action == "complete":
        first = finish_goal(client, gid, 2, "archive")
    body = usage(first["version"], text=None, checklist="核对单位\n核对总行数")
    entry = data(post(client, path, body), 201)
    assert data(post(client, path, body), 201) == entry
    url = path + "/" + entry["id"]
    assert entry["achieved_at"] == achieved and entry["goal_state"] == "archived"
    with admin.begin() as db:
        configure(db, other.id, write=True)
    login(client, other.login())
    for other_request in [
        client.get(path),
        client.get(url),
        post(client, path, body),
        client.delete(url, headers=headers(match=entry["etag"])),
    ]:
        check_error(other_request, 404, "NOT_FOUND")
    login(client, pilot.login())
    goal = move(client, "goal", gid)
    check_error(post(client, path, body), 409, "STATE_CONFLICT")
    check_error(client.get(url), 404, "NOT_FOUND")
    data(restore(client, "goal", gid, goal["version"]))
    assert data(client.get(url))["achieved_at"] == achieved
    assert client.delete(url, headers=headers(match=entry["etag"])).status_code == 204
    assert not data(client.get(path))["items"]
    item = impact(client, "use", entry["id"])
    assert item["recoverable"]
    data(restore(client, "use", entry["id"], item["version"]))
    back = data(client.get(url))
    assert back["local_day"] == body["local_day"]
    assert client.delete(url, headers=headers(match=back["etag"])).status_code == 204
    item = impact(client, "use", entry["id"])
    result = post(
        client,
        "/api/v1/recycle-bin/use/" + entry["id"] + "/decisions",
        erase(pilot, item["version"]),
    )
    assert result.status_code == 204, result.text
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM privacy_events WHERE kind='use' AND object_id=:key"),
                {"key": entry["id"]},
            )
            == 1
        )
    check_error(client.get(url), 404, "NOT_FOUND")
    check_error(post(client, path, body), 404, "NOT_FOUND")
    assert not data(client.get(path))["items"]


def export(client, user, **extra):
    r = client.post(
        "/api/v1/me/exports",
        json={
            "current_password": user.password,
            "categories": ["uses", "outcomes", "records", "browsing", "learning_items"],
            **extra,
        },
    )
    assert r.status_code == 200, r.text[:300]
    with ZipFile(io.BytesIO(r.content)) as files:
        return {k: json.loads(files.read(k + ".json")) for k in ("uses", "outcomes")}


def test_saved_outcome_version_and_new_artifact_have_distinct_dates(pilot, client):
    gid = pending(client)
    plan = save(client, gid)
    template = {
        "title": "月报第一版",
        "goal_id": gid,
        "local_day": "2024-12-30",
        "script_location": "工作目录/合并.py",
    }
    old = data(post(client, OUT, template), 201)
    state = finish_goal(client, gid, plan["goal_version"])
    assert data(client.get(OUT + "/" + old["id"])) == {**old, "goal_state": "completed"}
    old = data(client.get(OUT + "/" + old["id"]))
    assert post(client, OUT, template).status_code == 409
    path = f"{V2}/{gid}/uses"
    body = usage(
        state["version"],
        url="https://example.invalid/test?v=hidden#part",
        script_location="月报/二版.py",
        checklist="检验每家门店的金额",
        new_outcome_title="新版月报",
        outcome_id=old["id"],
        outcome_version=old["version"],
    )
    check_error(post(client, path, {**body, "outcome_version": 2}), 409, "SOURCE_CHANGED")
    item = data(post(client, path, body), 201)
    assert data(post(client, path, body), 201) == item
    current = data(client.get(path))
    assert item["new_outcome_day"] == current["today"] != item["local_day"]
    assert data(client.get(OUT + "/" + old["id"])) == old
    edit = data(
        client.patch(
            OUT + "/" + old["id"], headers=headers(match=old["etag"]), json={"title": "后来改名"}
        )
    )
    assert edit["version"] == 2 and edit["script_location"] == template["script_location"]
    edition = data(client.get(path + "/" + item["id"]))["outcome"]
    assert edition["version"] == 1 and edition["title"] == old["title"]
    assert data(client.get(OUT + "/" + old["id"] + "/versions"))["items"] == [edition]
    bundle = export(client, pilot)
    assert len(bundle["outcomes"]) == 2 and bundle["uses"][0]["outcome_version"] == 1
    assert "hidden" not in str(bundle) and "二版.py" in str(bundle)
    period = export(
        client,
        pilot,
        start_day=body["local_day"],
        end_day=str(date.fromisoformat(body["local_day"]) + timedelta(days=1)),
    )
    assert not period["outcomes"] and len(period["uses"]) == 1
    removed = move(client, "outcome", old["id"])
    assert not data(client.get(path))["items"][0]["outcome"]
    data(restore(client, "outcome", old["id"], removed["version"]))
    assert data(client.get(path))["items"][0]["outcome"] == edition
    removed = move(client, "outcome", old["id"])
    assert (
        post(
            client,
            "/api/v1/recycle-bin/outcome/" + old["id"] + "/decisions",
            erase(pilot, removed["version"]),
        ).status_code
        == 204
    )
    assert data(client.get(path))["items"][0]["outcome"] is None
    assert old["title"] not in str(export(client, pilot))


def test_usage_pagination_expiry_and_account_erasure(pilot, client, admin):
    assert {"goal_uses", "outcome_editions"} <= TABLES
    gid = pending(client)
    finish_goal(client, gid, action="archive")
    path = f"{V2}/{gid}/uses"
    one = data(post(client, path, usage(new_outcome_title="第一次合并")), 201)
    two = data(post(client, path, usage(outcome_id=one["new_outcome_id"], outcome_version=1)), 201)
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO goal_uses(user_id,goal_id,local_day,text,origin_key,input_hash)
              SELECT g.user_id,g.id,'2025-02-01'::date+mod(i,20),'模拟复用','fixture.'||i,'fixture'
                FROM goals g,generate_series(1,103) i WHERE g.user_id=:uid AND g.public_id=:id
        """),
            {"uid": pilot.id, "id": gid},
        )
    page = data(client.get(path + "?limit=100"))
    more = data(client.get(path + "?limit=100&cursor=" + page["next_cursor"]))
    all_rows = [row["id"] for row in page["items"] + more["items"]]
    assert len(set(all_rows)) == len(all_rows) == 105 and more["next_cursor"] is None
    assert all_rows[-2:] == [two["id"], one["id"]]
    assert (
        client.delete(path + "/" + two["id"], headers=headers(match=two["etag"])).status_code == 204
    )
    with admin.begin() as db:
        subject = db.scalar(text("SELECT public_id FROM users WHERE id=:uid"), {"uid": pilot.id})
        db.execute(
            text(
                "UPDATE goal_uses SET deleted_at=clock_timestamp()-interval '721 hours' WHERE id=:id"
            ),
            {"id": two["id"]},
        )
        assert cleanup_subject(db, subject) == (0, 1)
        assert any(
            event.kind == "use" and event.object_id == two["id"]
            for event in decisions(db, subject=subject)
        )
    assert (
        post(
            client,
            "/api/v1/me/closure-requests",
            {"current_password": pilot.password, "confirm": True},
        ).status_code
        == 201
    )
    with admin.begin() as db:
        db.execute(
            text(
                "UPDATE users SET closing_at=clock_timestamp()-interval '169 hours' WHERE id=:uid"
            ),
            {"uid": pilot.id},
        )
        assert cleanup_subject(db, subject) == (1, 0)
        assert decisions(db, subject=subject)[-1].action == "erase"
        for table in ("goal_uses", "outcome_editions", "outcomes", "request_keys"):
            assert not db.scalar(
                text(f"SELECT count(*) FROM {table} WHERE user_id=:uid"), {"uid": pilot.id}
            )
