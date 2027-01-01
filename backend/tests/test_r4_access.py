"""Local pilot by explicitly confirmed account, with the real learner API."""

from dataclasses import replace
from uuid import uuid4

import pytest
import test_study as study
from sqlalchemy import text
from test_goals import DRAFT, DRAFTS, GOAL, GOALS, SESSION, check_error, data, headers, login

from app.manage import main
from app.pilot import local_pilot
from app.s1 import FEATURES, configure

monthly = study.monthly
DISCOVERY = "/api/v2/me/discovery"


@pytest.mark.parametrize("env", ["dev", "prod", "invalid"])
def test_pilot_refuses_non_demo_before_connect(settings, env):
    with pytest.raises(ValueError, match="独立"):
        local_pilot(replace(settings, environment=env), "status", "demo", None)
    with pytest.raises(ValueError, match="配置"):
        local_pilot(replace(settings, database="wrong"), "status", "demo", None)


def test_no_automatic_entry_no_client_grant(admin, client, temporary_learner, settings):
    user = temporary_learner
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT has_table_privilege('skillpath_app','s1_rollout','INSERT,UPDATE,DELETE')")
        )
    forged = {"learning_mode": {"member": True, "features": sorted(FEATURES)}}
    check_error(client.post(SESSION, json={**user.login(), **forged}), 422, "VALIDATION_FAILED")
    login(client, user.login())
    spoof = {"X-SkillPath-Compatibility": "2", "X-SkillPath-Pilot": "1"}
    session = data(client.get(SESSION, headers=spoof))
    assert "learning_mode" not in session
    check_error(client.get(DISCOVERY, headers=spoof), 404, "NOT_FOUND")
    check_error(client.get("/api/v1/admin/invitations"), 403, "FORBIDDEN")
    uid = session["account"]["id"]
    assert "未入组" in local_pilot(settings, "status", user.username, None)
    with pytest.raises(ValueError, match="confirm"):
        main(["pilot", "enroll", user.username])
    with pytest.raises(ValueError, match="核对"):
        main(["pilot", "enroll", user.username, "--confirm", str(uuid4())])
    for op in ("pause", "resume"):
        with pytest.raises(ValueError, match="尚未"):
            main(["pilot", op, user.username, "--confirm", uid])
    assert "learning_mode" not in data(client.get(SESSION))


@pytest.mark.parametrize("change", ["role='admin'", "status='disabled'"])
def test_cannot_enroll_admin_or_disabled(admin, temporary_learner, change):
    with admin.begin() as db:
        public = db.scalar(
            text(f"UPDATE users SET {change} WHERE id=:uid RETURNING public_id"),
            {"uid": temporary_learner.id},
        )
    with pytest.raises(ValueError, match="核对"):
        main(["pilot", "enroll", temporary_learner.username, "--confirm", str(public)])


def test_preserve_partial_approval_and_idempotent_transition(admin, client, temporary_learner):
    user = temporary_learner
    login(client, user.login())
    uid = data(client.get(SESSION))["account"]["id"]
    with admin.begin() as db:
        configure(db, user.id, write=True, features=["discovery_v2"])
    for op in ["enroll", "pause", "pause", "resume", "resume"]:
        main(["pilot", op, user.username, "--confirm", uid])
        state = data(client.get(SESSION))["learning_mode"]
        assert state == {"member": True, "features": [] if op == "pause" else ["discovery_v2"]}
        if op == "pause":
            with pytest.raises(ValueError, match="resume"):
                main(["pilot", "enroll", user.username, "--confirm", uid])
    with admin.connect() as db:
        assert (
            db.scalar(text("SELECT generation FROM s1_rollout WHERE user_id=:u"), {"u": user.id})
            == 3
        )


def test_existing_route_receipts_and_draft_preserved_while_paused(
    monthly, client, admin, temporary_learner, capsys
):
    user = temporary_learner
    uid = data(client.get(SESSION))["account"]["id"]
    main(["pilot", "status", user.username])
    status = capsys.readouterr().out
    assert uid in status and "未入组" in status and user.password not in status
    draft_path = DRAFTS + "/goal/r4old"
    draft_key = headers(create=True)
    original = client.put(draft_path, json=DRAFT, headers=draft_key)
    content = data(original, 201)
    goal = data(client.get(GOALS))[0]
    gid = goal["id"]
    pending_key = headers()
    pending = data(client.post(GOALS, json=GOAL, headers=pending_key), 201)
    task = monthly["py.files"]
    for state in ["enroll", "enroll", "pause", "resume"]:
        main(["pilot", state, user.username, "--confirm", uid])
        login(client, user.login())
        mode = data(client.get(SESSION))["learning_mode"]
        assert mode["member"] and mode["features"] == ([] if state == "pause" else sorted(FEATURES))
        read = data(client.get(f"/api/v2/goals/{gid}/lesson"))
        assert len(read["nodes"]) == 8 and read["nodes"][0]["task_id"] == task
        assert data(client.get(draft_path)) == content
        if state == "pause":
            replay = client.post(GOALS, json=GOAL, headers=pending_key)
            assert data(replay, 201) == pending and replay.headers["Idempotency-Replayed"] == "true"
            assert data(client.put(draft_path, json=DRAFT, headers=draft_key), 201) == content
            stopped = [
                client.post(GOALS, json=GOAL, headers=headers()),
                client.put(draft_path, json=DRAFT, headers=headers(match=original.headers["etag"])),
                study.post(client, study.SESSIONS, {"task_id": task}),
                study.post(client, f"{GOALS}/{pending['id']}/routes", {"input_revision": 1}),
                study.post(
                    client,
                    f"{GOALS}/{gid}/transitions",
                    {"action": "pause", "version": goal["version"]},
                ),
                client.patch(
                    f"{GOALS}/{gid}", json={"title": "更名"}, headers=headers(match='"old"')
                ),
                client.put(DISCOVERY, json={"version": 0, "dismissed": True}, headers=headers()),
            ]
            for response in stopped:
                check_error(response, 409, "FEATURE_DISABLED")
    assert data(client.put(DISCOVERY, json={"version": 0, "dismissed": True}, headers=headers()))[
        "dismissed"
    ]
    with admin.connect() as db:
        for table, expected in [
            ("goals", 2),
            ("route_nodes", 8),
            ("study_sessions", 0),
            ("study_records", 0),
        ]:
            assert (
                db.scalar(text(f"SELECT count(*) FROM {table} WHERE user_id=:u"), {"u": user.id})
                == expected
            )
