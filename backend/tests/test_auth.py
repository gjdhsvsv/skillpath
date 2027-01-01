import hashlib
from time import monotonic

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.http import transaction
from app.manage import bootstrap

SESSION = "/api/v1/auth/session"
WORKSPACE = "/api/v1/workspace"


def sign_in(client, learner):
    response = client.post(SESSION, json=learner.login())
    assert response.status_code == 200, response.text
    assert response.json()["trace_id"] == response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    body = response.json()["data"]
    assert set(body["account"]) == {"id", "username", "role"}
    assert body["account"]["username"] == learner.username
    assert body["account"]["role"] == "learner"
    return body


def test_anonymous_requests_and_validation(client: TestClient, learners):
    first, _ = learners
    for url in (SESSION, WORKSPACE):
        result = client.get(url)
        assert result.status_code == 401
        assert result.json()["error"]["code"] == "AUTH_REQUIRED"
        assert result.headers["x-request-id"] == result.json()["trace_id"]
    bad = client.post(SESSION, json={**first.login(), "role": "admin"})
    assert bad.status_code == 422
    assert first.password not in bad.text
    failures = [
        client.post(SESSION, json={"username": name, "password": "wrong"})
        for name in [first.username, "unknown"]
    ]
    assert [r.status_code for r in failures] == [401, 401]
    assert failures[0].json()["error"] == failures[1].json()["error"]
    assert not client.cookies


def test_origin_and_csrf(client, learners, settings):
    first, _ = learners
    client.headers.pop("origin")
    assert client.post(SESSION, json=first.login()).status_code == 403
    for origin in ["null", "http://127.0.0.1:51730", "https://example.org"]:
        result = client.post(
            SESSION, headers={"Origin": origin, "Referer": settings.origin}, json=first.login()
        )
        assert result.status_code == 403
    client.headers["Referer"] = settings.origin + "/login"
    assert (
        client.post(SESSION, headers={"X-SkillPath-Client": ""}, json=first.login()).status_code
        == 403
    )
    session = sign_in(client, first)
    for headers in [
        {},
        {"X-CSRF-Token": "wrong"},
        {"Origin": "https://example.org", "X-CSRF-Token": session["csrf_token"]},
    ]:
        assert client.delete(SESSION, headers=headers).status_code == 403
    assert client.get(SESSION).json()["data"] == session


def test_logout_relogin_and_owner_isolation(client, learners, admin):
    first, second = learners
    active = sign_in(client, second)
    old_cookie = client.cookies.get("skillpath_test")
    assert old_cookie
    with admin.connect() as db:
        digest = hashlib.sha256(old_cookie.encode()).hexdigest()
        assert (
            db.scalar(
                text("SELECT user_id FROM login_sessions WHERE token_hash=:token"),
                {"token": digest},
            )
            == second.id
        )
    assert client.get(SESSION).json()["data"] == active
    assert client.post(SESSION, json=first.login()).status_code == 409
    data = client.get(WORKSPACE).json()["data"]
    assert data["account_id"] == active["account"]["id"]
    assert data["starter"] is None
    assert {g["title"] for g in data["goals"]} == {"合并 Excel 月报", "分析销售数据"}
    assert [(g["completed_count"], g["task_count"]) for g in data["goals"]] == [(1, 3), (1, 3)]
    assert data["recent"] == {
        "title": "读取表格",
        "goal_count": 2,
        "duration_sec": 1800,
        "local_day": "2026-12-21",
    }
    assert client.get(WORKSPACE + "?day=2026-12-20").json()["data"]["recent"] is None
    assert client.get(f"/api/v1/goals/{data['goals'][0]['id']}").status_code == 200

    logout = client.delete(SESSION, headers={"X-CSRF-Token": active["csrf_token"]})
    assert logout.status_code == 204 and not logout.content and logout.headers["x-request-id"]
    assert not client.cookies
    client.cookies.set("skillpath_test", old_cookie)
    assert client.get(WORKSPACE).status_code == 401
    client.cookies.clear()
    empty = sign_in(client, first)
    assert empty["csrf_token"] != active["csrf_token"]
    assert client.delete(SESSION, headers={"X-CSRF-Token": active["csrf_token"]}).status_code == 403
    workspace = client.get(WORKSPACE).json()["data"]
    study = workspace.pop("study")
    assert study.pop("week_start")
    assert study == {
        "record_count": 0,
        "duration_sec": 0,
        "today": [],
        "tasks": [],
        "sessions": [],
        "difficulties": [],
    }
    assert workspace == {
        "account_id": empty["account"]["id"],
        "goals": [],
        "recent": None,
        "starter": None,
        "demo_videos": True,
    }
    spoof = client.get(WORKSPACE, params={"user_id": active["account"]["id"]})
    assert spoof.status_code == 422 and "月报" not in spoof.text
    assert (
        client.get(WORKSPACE, headers={"X-User-Id": str(second.id)}).json()["data"]["goals"] == []
    )
    assert client.get(f"/api/v1/goals/{data['goals'][0]['id']}").status_code == 404


def test_workspace_starter_requires_the_live_public_chapter(
    client, temporary_learner, admin, monkeypatch
):
    sign_in(client, temporary_learner)

    def starter():
        response = client.get(WORKSPACE)
        assert response.status_code == 200
        material = response.json()["data"]["starter"]
        if material is None:
            assert "v1-run" not in response.text
        return material

    # Let the endpoint read the same transaction. No catalog changes are committed.
    with admin.connect() as db:
        monkeypatch.setitem(client.app.dependency_overrides, transaction, lambda: db)
        db.execute(
            text("""
            UPDATE resources SET status='published',library_managed=true
            WHERE code='python-tutorial'
        """)
        )
        material = starter()
        assert material is not None
        assert material["item_id"] == "v1-run" and material["resource_id"] == "python-tutorial"
        assert material["url"] == "https://docs.python.org/zh-cn/3.12/tutorial/interpreter.html"

        for change in (
            "UPDATE resources SET status='preview' WHERE code='python-tutorial'",
            "UPDATE resources SET status='withdrawn' WHERE code='python-tutorial'",
            "UPDATE resources SET owner_id=:uid WHERE code='python-tutorial'",
            "UPDATE resource_items SET active=false WHERE code='v1-run'",
            "UPDATE resource_items SET url='https://example.org/other' WHERE code='v1-run'",
            "DELETE FROM item_topics WHERE item_code='v1-run' AND topic_code='py.run'",
            "INSERT INTO goals(user_id,title,criteria,state) VALUES(:uid,'练习','完成','pending')",
        ):
            with db.begin_nested() as savepoint:
                db.execute(text(change), {"uid": temporary_learner.id})
                assert starter() is None, change
                savepoint.rollback()

        # Paused attempts without an active goal are hidden from the home session list.
        db.execute(
            text("""
            WITH task AS (
                INSERT INTO tasks(user_id,title,estimated_min,state)
                VALUES(:uid,'运行脚本',10,'pending') RETURNING id
            )
            INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,started_at)
            SELECT :uid,id,'运行脚本','完成','task','paused',now() FROM task
        """),
            {"uid": temporary_learner.id},
        )
        assert starter() is None


@pytest.mark.parametrize("change", ["expired", "disabled", "epoch"])
def test_server_invalidation(client, learners, admin, change):
    first, _ = learners
    sign_in(client, first)
    try:
        with admin.begin() as db:
            commands = {
                "expired": "UPDATE login_sessions SET expires_at=now() WHERE user_id=:uid",
                "disabled": "UPDATE users SET status='disabled' WHERE id=:uid",
                "epoch": "UPDATE users SET session_epoch=session_epoch+1 WHERE id=:uid",
            }
            db.execute(text(commands[change]), {"uid": first.id})
        assert client.get(SESSION).status_code == client.get(WORKSPACE).status_code == 401
        if change == "disabled":
            assert client.post(SESSION, json=first.login()).status_code == 401
    finally:
        with admin.begin() as db:
            db.execute(text("UPDATE users SET status='active' WHERE id=:uid"), {"uid": first.id})


def test_login_limit(client, learners):
    first, _ = learners
    client.app.state.login_limit.window.extend([monotonic()] * 20)
    result = client.post(SESSION, json=first.login())
    assert result.status_code == 429
    assert 0 < int(result.headers["retry-after"]) <= 61


def test_database_rejects_mixed_owner_links(admin: Engine, learners):
    first, second = learners
    with pytest.raises(IntegrityError), admin.begin() as db:
        task = db.scalar(
            text("""
            INSERT INTO tasks (user_id,title,state,estimated_min)
            VALUES (:uid, 'empty', 'pending', 5) RETURNING id
        """),
            {"uid": first.id},
        )
        db.execute(
            text("""
            INSERT INTO task_goals (user_id, task_id, goal_id, ordinal)
            SELECT :uid, :task, id, 1 FROM goals WHERE user_id=:other LIMIT 1
        """),
            {"uid": first.id, "task": task, "other": second.id},
        )


def test_repeat_bootstrap_preserves_data(client, learners, settings: Settings, admin):
    _, second = learners
    signed_in = sign_in(client, second)
    before = client.get(WORKSPACE).json()["data"]
    first = bootstrap(settings)
    assert bootstrap(settings) == first
    assert first["topics"] == 35 and first["resource_items"] == 37
    assert first["goal_templates"] == 8 and first["resources"] == 9
    assert client.get(SESSION).json()["data"] == signed_in
    assert client.get(WORKSPACE).json()["data"] == before
    with pytest.raises(ValueError, match="demo"):
        bootstrap(settings, "prototype")
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT EXISTS(SELECT FROM users WHERE username IN ('learner','planner'))")
        )
        assert not db.scalar(text("SELECT has_table_privilege('skillpath_app','users','UPDATE')"))
        assert not db.scalar(text("SELECT has_schema_privilege('skillpath_app','public','CREATE')"))


def test_unsafe_config_is_rejected(tmp_path, monkeypatch):
    config = tmp_path / "wrong.env"
    config.write_text("APP_ENV=test\nDB_NAME=skillpath_demo_v01\n", encoding="utf-8")
    monkeypatch.setenv("SP_ENV_FILE", str(config))
    with pytest.raises(ValueError, match="不符"):
        Settings.load()
