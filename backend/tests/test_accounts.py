"""PostgreSQL integration checks. Each test owns its synthetic accounts and invitations."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth import hasher, token_hash
from app.create_admin import insert_first_admin
from app.http import Problem
from app.privacy_cleanup import decisions, replay_events
from app.profile import Basis, Key, effective_preferences, propose
from app.seed import create_learner
from app.study_sessions import open_sessions, require_timer_stopped

API = "/api/v1"
SESSION = API + "/auth/session"
REGISTER = API + "/auth/registrations"
CLOSE = API + "/me/closure-requests"
REVERSE = API + "/auth/closure-reversals"
GROUP = API + "/me/group-consent"
PROFILE = API + "/me/profile"
SUGGESTIONS = API + "/me/profile-suggestions"
ACCOUNTS = API + "/admin/accounts"
INVITES = API + "/admin/invitations"


def key(**headers):
    return {"Idempotency-Key": str(uuid4()), **headers}


def secret():
    return secrets.token_urlsafe(24)


def login(client, credentials):
    response = client.post(SESSION, json=credentials)
    assert response.status_code == 200
    data = response.json()["data"]
    client.headers["X-CSRF-Token"] = data["csrf_token"]
    return data["account"]


@pytest.fixture
def other(settings):
    from app.main import create_app

    with TestClient(create_app(settings), base_url=settings.origin) as browser:
        browser.headers.update({"Origin": settings.origin, "X-SkillPath-Client": "web"})
        yield browser


@pytest.fixture
def owned(admin, temporary_learner):
    # Track exact, random names even if an assertion interrupts registration.
    names = [f"account_{uuid4().hex}" for _ in range(5)]
    credentials = {"username": names[0], "password": secret()}
    with admin.begin() as db:
        actor = create_learner(db, names[0], credentials["password"])
        db.execute(text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": actor})
    try:
        yield credentials, names[1:]
    finally:
        with admin.begin() as db:
            args = {"names": names, "uid": temporary_learner.id, "actor": actor}
            users = db.execute(
                text("SELECT id,public_id FROM users WHERE username=ANY(:names) OR id=:uid"), args
            ).all()
            ids = [r.id for r in users]
            db.execute(
                text("DELETE FROM account_events WHERE actor_id=ANY(:ids) OR target_id=ANY(:ids)"),
                {"ids": ids},
            )
            db.execute(text("DELETE FROM login_sessions WHERE user_id=ANY(:ids)"), {"ids": ids})
            db.execute(text("DELETE FROM users WHERE username=ANY(:names) AND id<>:actor"), args)
            db.execute(text("DELETE FROM invite_codes WHERE issuer_id=:actor"), args)
            db.execute(text("DELETE FROM users WHERE id=:actor"), args)
            # Undo the synthetic seven-day jump before temporary_learner's teardown.
            # Otherwise that teardown alone would emit a post-test erase event.
            db.execute(
                text("""
                UPDATE users SET closing_at=clock_timestamp()
                WHERE id=:uid AND status='closing' AND closing_at<=clock_timestamp()-interval '168 hours'
            """),
                args,
            )
            db.execute(
                text("DELETE FROM privacy_events WHERE subject=ANY(:subjects)"),
                {"subjects": [r.public_id for r in users]},
            )


def issue(client, uses=1):
    body = {"max_uses": uses, "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    headers = key()
    response = client.post(INVITES, json=body, headers=headers)
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["invite_code"]
    replay = client.post(INVITES, json=body, headers=headers)
    assert replay.status_code == 201 and replay.headers.get("Idempotency-Replayed") == "true"
    assert set(replay.json()["data"]) == {"id", "state"}
    assert (
        client.post(INVITES, json={**body, "max_uses": uses + 1}, headers=headers).status_code
        == 409
    )
    return data


def signup(name, invite):
    return {"username": name, "password": secret(), "invite_code": invite["invite_code"]}


def test_bootstrap_never_promotes_existing_learner(admin, owned, temporary_learner):
    with pytest.raises(ValueError), admin.begin() as db:
        insert_first_admin(db, temporary_learner.username, hasher.hash(secret()))
    with admin.begin() as db:
        assert (
            db.scalar(text("SELECT role FROM users WHERE id=:uid"), {"uid": temporary_learner.id})
            == "learner"
        )


def test_issuer_closure_permanently_revokes_invites(client, other, owned):
    operator, names = owned
    login(client, operator)
    invitation = issue(client)
    close = client.post(
        CLOSE, json={"current_password": operator["password"], "confirm": True}, headers=key()
    )
    assert close.status_code == 201
    assert other.post(REGISTER, json=signup(names[0], invitation), headers=key()).status_code == 422
    assert client.post(REVERSE, json={**operator, "confirm": True}).status_code == 204
    assert other.post(REGISTER, json=signup(names[1], invitation), headers=key()).status_code == 422


def test_invite_register_replay_rollback_and_limits(client, other, admin, owned):
    operator, names = owned
    login(client, operator)
    invite = issue(client, 2)
    body = signup(names[0], invite)
    headers = key()
    assert other.post(REGISTER, json=body).status_code == 400
    assert (
        other.post(REGISTER, json=body, headers=key(Origin="https://invalid.example")).status_code
        == 403
    )
    assert other.post(REGISTER, json={**body, "role": "admin"}, headers=headers).status_code == 422
    assert (
        other.post(
            REGISTER, json={**body, "username": operator["username"].upper()}, headers=key()
        ).status_code
        == 409
    )
    created = other.post(REGISTER, json=body, headers=headers)
    assert created.status_code == 201 and created.json()["data"]["role"] == "learner"
    assert not other.cookies
    replay = other.post(REGISTER, json=body, headers=headers)
    assert replay.headers.get("Idempotency-Replayed") == "true"
    assert replay.json()["data"] == created.json()["data"]
    assert (
        other.post(REGISTER, json={**body, "password": secret()}, headers=headers).status_code
        == 409
    )
    assert other.post(REGISTER, json=signup(names[1], invite), headers=key()).status_code == 201
    assert other.post(REGISTER, json=signup(names[2], invite), headers=key()).status_code == 422
    listing = client.get(INVITES, params={"state": "exhausted", "page_size": 100})
    assert listing.status_code == 200
    assert all(
        set(x) == {"id", "max_uses", "used_count", "expires_at", "state"}
        for x in listing.json()["data"]
    )
    with admin.begin() as db:
        row = db.execute(
            text("SELECT code_hash,used_count FROM invite_codes WHERE id=:id"),
            {"id": UUID(invite["id"])},
        ).one()
        assert row.used_count == 2 and row.code_hash == token_hash(invite["invite_code"])
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM users u JOIN planning_state p ON p.user_id=u.id
            WHERE invited_by_code=:id AND role='learner'
        """),
                {"id": UUID(invite["id"])},
            )
            == 2
        )
    login(other, {"username": body["username"], "password": body["password"]})
    assert other.get(API + "/workspace").status_code == 200
    assert other.post(REGISTER, json=body, headers=key()).status_code == 409


def test_invite_revoked_expired_or_invalid(client, other, admin, owned):
    operator, names = owned
    login(client, operator)
    assert (
        client.post(
            INVITES, json={"max_uses": 1, "expires_at": "2000-01-01T00:00:00Z"}, headers=key()
        ).status_code
        == 422
    )
    assert (
        client.post(
            INVITES, json={"max_uses": 0, "expires_at": "2099-01-01T00:00:00Z"}, headers=key()
        ).status_code
        == 422
    )
    revoked = issue(client, 2)
    first = signup(names[0], revoked)
    assert other.post(REGISTER, json=first, headers=key()).status_code == 201
    path = INVITES + "/" + revoked["id"] + "/revocations"
    assert client.post(path, json={"confirm": False}, headers=key()).status_code == 422
    headers = key()
    for _ in range(2):
        assert client.post(path, json={"confirm": True}, headers=headers).status_code == 204
    expired = issue(client)
    with admin.begin() as db:
        db.execute(
            text("UPDATE invite_codes SET expires_at=clock_timestamp() WHERE id=:id"),
            {"id": UUID(expired["id"])},
        )
    for invite in (expired, revoked, {"invite_code": secret()}):
        response = other.post(REGISTER, json=signup(names[1], invite), headers=key())
        assert (
            response.status_code == 422 and response.json()["error"]["code"] == "INVITATION_INVALID"
        )
    login(other, {"username": first["username"], "password": first["password"]})
    with admin.begin() as db:
        assert not db.scalar(text("SELECT id FROM users WHERE username=:name"), {"name": names[1]})


def test_last_place_has_one_winner(client, other, admin, owned):
    operator, names = owned
    login(client, operator)
    invite = issue(client)
    ready = Barrier(2, timeout=10)

    def compete(name):
        body = signup(name, invite)
        ready.wait()
        return other.post(REGISTER, json=body, headers=key()).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(compete, names[:2])) == [201, 422]
    with admin.begin() as db:
        args = {"id": UUID(invite["id"])}
        assert db.scalar(text("SELECT count(*) FROM users WHERE invited_by_code=:id"), args) == 1
        assert db.scalar(text("SELECT used_count FROM invite_codes WHERE id=:id"), args) == 1


def test_admin_cannot_delegate_role_or_read_private_data(
    client, other, owned, temporary_learner, settings
):
    operator, names = owned
    admin_id = login(client, operator)["id"]
    learner_id = login(other, temporary_learner.login())["id"]
    assert other.get(INVITES).status_code == other.get(ACCOUNTS).status_code == 403
    body = {"username": names[0], "initial_password": secret()}
    assert other.post(ACCOUNTS, json=body, headers=key()).status_code == 403
    assert client.post(ACCOUNTS, json={**body, "role": "admin"}, headers=key()).status_code == 422
    assert (
        client.post(ACCOUNTS, json=body, headers=key(**{"X-CSRF-Token": "invalid"})).status_code
        == 403
    )
    headers = key()
    response = client.post(ACCOUNTS, json=body, headers=headers)
    assert response.status_code == 201 and response.json()["data"]["role"] == "learner"
    assert set(response.json()["data"]) == {"username", "role", "id"}
    assert (
        client.post(ACCOUNTS, json=body, headers=headers).headers["Idempotency-Replayed"] == "true"
    )
    assert (
        client.post(
            ACCOUNTS, json={**body, "initial_password": secret()}, headers=headers
        ).status_code
        == 409
    )
    assert client.get(ACCOUNTS + "/" + admin_id).status_code == 404
    assert (
        client.patch(
            ACCOUNTS + "/" + admin_id,
            json={"status": "disabled", "reason": "security"},
            headers=key(),
        ).status_code
        == 404
    )
    assert client.get(ACCOUNTS + "/" + learner_id + "/profile").status_code == 404
    details = client.get(ACCOUNTS + "/" + learner_id)
    assert set(details.json()["data"]) == {"id", "username", "role", "status", "version"}
    assert (
        client.patch(
            ACCOUNTS + "/" + learner_id,
            json={"status": "active", "reason": "access", "role": "admin"},
            headers=key(),
        ).status_code
        == 422
    )
    assert client.get(ACCOUNTS, params={"page_size": 101}).status_code == 422
    runtime = settings.engine()
    try:
        with runtime.begin() as db:
            for operation in ("INSERT", "UPDATE"):
                assert not db.scalar(
                    text("SELECT has_column_privilege(current_user,'users','role',:op)"),
                    {"op": operation},
                )
            assert not db.scalar(text("SELECT has_table_privilege(current_user,'users','DELETE')"))
    finally:
        runtime.dispose()


def test_status_preconditions_and_invalidation(client, other, owned, temporary_learner):
    login(client, owned[0])
    target = login(other, temporary_learner.login())
    path = ACCOUNTS + "/" + target["id"]
    tag = client.get(path).headers["ETag"]
    headers = key(**{"If-Match": tag})
    change = {"status": "disabled", "reason": "security"}
    assert client.patch(path, json=change, headers=key()).status_code == 428
    response = client.patch(path, json=change, headers=headers)
    assert response.status_code == 200 and response.headers["ETag"] != tag
    assert (
        client.patch(path, json=change, headers=headers).headers["Idempotency-Replayed"] == "true"
    )
    assert other.get(SESSION).status_code == 401
    assert other.post(SESSION, json=temporary_learner.login()).status_code == 401
    change["status"] = "active"
    assert client.patch(path, json=change, headers=key(**{"If-Match": tag})).status_code == 412
    assert (
        client.patch(
            path, json=change, headers=key(**{"If-Match": response.headers["ETag"]})
        ).status_code
        == 200
    )
    assert other.get(SESSION).status_code == 401
    assert login(other, temporary_learner.login()) == target


def test_verified_admin_reset_effect_and_audit(client, other, admin, owned, temporary_learner):
    operator = owned[0]
    login(client, operator)
    target = login(other, temporary_learner.login())
    path = ACCOUNTS + "/" + target["id"] + "/password-resets"
    body = {
        "version": 1,
        "current_password": operator["password"],
        "identity_verified": True,
        "new_password": secret(),
    }
    headers = key()
    for patch, expected in [
        ({"identity_verified": False}, 422),
        ({"identity_verified": "true"}, 422),
        ({"current_password": temporary_learner.password}, 403),
        ({"version": 2}, 409),
        ({"new_password": temporary_learner.password}, 422),
        ({"private_evidence": "x"}, 422),
    ]:
        assert client.post(path, json={**body, **patch}, headers=headers).status_code == expected
    assert other.get(SESSION).status_code == 200
    result = client.post(path, json=body, headers=headers)
    assert result.status_code == 204 and not result.content
    assert client.post(path, json=body, headers=headers).headers["Idempotency-Replayed"] == "true"
    assert (
        client.post(path, json={**body, "new_password": secret()}, headers=headers).status_code
        == 409
    )
    assert other.get(SESSION).status_code == 401
    assert other.post(SESSION, json=temporary_learner.login()).status_code == 401
    login(other, {"username": temporary_learner.username, "password": body["new_password"]})
    with admin.begin() as db:
        rows = (
            db.execute(
                text("""
            SELECT e.trace_id FROM account_events e JOIN users a ON a.id=e.actor_id
            WHERE e.action='verified_password_reset' AND e.target_id=:uid AND a.role='admin'
        """),
                {"uid": temporary_learner.id},
            )
            .scalars()
            .all()
        )
        assert rows == [UUID(result.headers["X-Request-ID"])]


def test_password_change_invalidates_every_login(client, other, owned, temporary_learner):
    login(client, temporary_learner.login())
    login(other, temporary_learner.login())
    path = API + "/me/password"
    body = {"current_password": temporary_learner.password, "new_password": secret()}
    assert client.put(path, json={**body, "current_password": secret()}).status_code == 403
    assert client.put(path, json=body, headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert client.put(path, json=body).status_code == 204
    assert client.get(SESSION).status_code == other.get(PROFILE).status_code == 401
    assert client.post(SESSION, json=temporary_learner.login()).status_code == 401
    login(client, {"username": temporary_learner.username, "password": body["new_password"]})


def test_group_choice_is_independent_versioned_and_private(
    client, other, admin, owned, temporary_learner
):
    login(client, temporary_learner.login())
    login(other, owned[0])
    before = client.get(GROUP)
    assert before.json()["data"] == {"allowed": False, "version": 1}
    headers = {"If-Match": before.headers["ETag"]}
    assert client.put(GROUP, json={"allowed": True}).status_code == 428
    assert client.put(GROUP, json={"allowed": "true"}, headers=headers).status_code == 422
    assert other.put(GROUP, json={"allowed": True}, headers=headers).status_code == 412
    after = client.put(GROUP, json={"allowed": True}, headers=headers)
    assert after.json()["data"] == {"allowed": True, "version": 2}
    assert client.put(GROUP, json={"allowed": False}, headers=headers).status_code == 412
    assert other.get(GROUP).json()["data"]["allowed"] is False
    withdraw = client.put(
        GROUP, json={"allowed": False}, headers={"If-Match": after.headers["ETag"]}
    )
    assert withdraw.json()["data"] == {"allowed": False, "version": 3}
    with admin.begin() as db:
        assert db.execute(
            text("SELECT ai_enabled,auth_rev,allow_group_stats FROM users WHERE id=:uid"),
            {"uid": temporary_learner.id},
        ).one() == (False, 1, False)


def candidate(db, uid, key_name: Key = "preferred_language", value: object = "en"):
    # Synthetic input to the trusted producer, never an external model call.
    return propose(
        db,
        uid,
        key_name,
        value,
        source="model",
        basis=Basis(description="合成偏好依据"),
        scope="选择学习材料",
    )


def test_optional_profile_manual_priority_and_owner_boundary(
    client, other, admin, owned, temporary_learner
):
    login(client, temporary_learner.login())
    login(other, owned[0])
    empty = client.get(PROFILE)
    assert not empty.json()["data"]["exists"] and "ETag" not in empty.headers
    assert client.put(PROFILE, json={}).status_code == 428
    create = {"If-None-Match": "*"}
    assert client.put(PROFILE, json={"role": "admin"}, headers=create).status_code == 422
    saved = client.put(PROFILE, json={}, headers=create)
    assert saved.status_code == 201 and saved.json()["data"]["manual"] == {}
    assert client.put(PROFILE, json={}, headers=create).status_code == 412
    manual = {
        "preferred_language": "zh-CN",
        "free_only": True,
        "media_types": ["video"],
        "foundation": "仅有入门基础",
    }
    previous = {"If-Match": saved.headers["ETag"]}
    response = client.put(PROFILE, json=manual, headers=previous)
    assert response.status_code == 200 and response.json()["data"]["effective"] == manual
    assert client.put(PROFILE, json={}, headers=previous).status_code == 412
    with admin.begin() as db:
        sid = candidate(db, temporary_learner.id)
    path = f"{SUGGESTIONS}/{sid}/decisions"
    pending = client.get(SUGGESTIONS, params={"state": "pending"}).json()["data"][0]
    assert pending["source"] == "model" and pending["basis"]["description"] == "合成偏好依据"
    assert other.get(SUGGESTIONS).json()["data"] == []
    assert other.get(PROFILE).json()["data"]["manual"] == {}
    decision = {"decision": "accept", "version": 1}
    assert other.post(path, json=decision, headers=key()).status_code == 404
    headers = key()
    assert client.post(path, json=decision, headers=headers).status_code == 200
    assert (
        client.post(path, json=decision, headers=headers).headers["Idempotency-Replayed"] == "true"
    )
    after = client.get(PROFILE)
    assert after.json()["data"]["effective"] == manual
    assert after.json()["data"]["sources"]["preferred_language"] == "manual"
    assert after.headers["ETag"] != response.headers["ETag"]
    with admin.begin() as db:
        assert effective_preferences(db, temporary_learner.id) == manual
    clear = client.put(PROFILE, json={}, headers={"If-Match": after.headers["ETag"]})
    assert clear.json()["data"]["effective"] == {"preferred_language": "en"}
    assert clear.json()["data"]["sources"] == {"preferred_language": "model"}


def test_correct_reject_delete_disable_inferences(client, admin, owned, temporary_learner):
    login(client, temporary_learner.login())
    uid = temporary_learner.id
    with admin.begin() as db:
        sid = candidate(db, uid, "session_min", 20)
        rejected = candidate(db, uid, "free_only", True)
    path = f"{SUGGESTIONS}/{sid}/decisions"
    assert client.get(PROFILE).json()["data"]["effective"] == {}
    for value in (False, None, "35", 0, 1441, {"session_min": 35}):
        assert (
            client.post(
                path, json={"version": 1, "decision": "edit", "value": value}, headers=key()
            ).status_code
            == 422
        )
    change = {"version": 1, "decision": "edit", "value": 35}
    assert client.post(path, json=change, headers=key()).status_code == 200
    assert client.post(path, json=change, headers=key()).status_code == 409
    assert client.get(PROFILE).json()["data"]["effective"] == {"session_min": 35}
    assert (
        client.post(
            f"{SUGGESTIONS}/{rejected}/decisions",
            json={"version": 1, "decision": "reject"},
            headers=key(),
        ).status_code
        == 200
    )
    assert client.get(PROFILE).json()["data"]["effective"] == {"session_min": 35}
    args = {"version": 2, "decision": "delete"}
    headers = key()
    assert client.post(path, json=args, headers=headers).status_code == 200
    assert client.post(path, json=args, headers=headers).headers["Idempotency-Replayed"] == "true"
    assert client.get(PROFILE).json()["data"]["effective"] == {}
    with admin.begin() as db:
        assert not db.scalar(text("SELECT id FROM profile_suggestions WHERE id=:id"), {"id": sid})
        sid = candidate(db, uid, "session_min", 25)
    tag = client.get(PROFILE).headers["ETag"]
    disabled = client.put(
        PROFILE, json={"disabled_inferences": ["session_min"]}, headers={"If-Match": tag}
    )
    assert disabled.json()["data"]["disabled_inferences"] == ["session_min"]
    assert (
        client.post(
            f"{SUGGESTIONS}/{sid}/decisions",
            json={"version": 1, "decision": "accept"},
            headers=key(),
        ).status_code
        == 409
    )
    assert client.get(SUGGESTIONS, params={"state": "pending"}).json()["data"] == []
    with admin.begin() as db:
        with pytest.raises(Problem) as error:
            candidate(db, uid, "session_min", 25)
        assert error.value.status == 409


def add_task(db, uid):
    return db.scalar(
        text("""
        INSERT INTO tasks(user_id,title,estimated_min,state) VALUES(:uid,'合成任务',30,'pending') RETURNING id
    """),
        {"uid": uid},
    )


def test_only_real_duration_samples_generate_local_suggestions(
    client, admin, owned, temporary_learner
):
    login(client, temporary_learner.login())
    uid = temporary_learner.id
    assert (
        client.post(
            SUGGESTIONS, json={"source": "model", "user_id": uid}, headers=key()
        ).status_code
        == 422
    )
    assert client.post(SUGGESTIONS, headers=key()).status_code == 409
    with admin.begin() as db:
        task = add_task(db, uid)
        for seconds, mode, deleted in [
            (600, "measured", False),
            (1800, "corrected", False),
            (2100, "measured", False),
            (120, "estimated", False),
            (45, "measured", True),
        ]:
            db.execute(
                text("""
                INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,duration_mode,origin_key,deleted_at)
                VALUES(:uid,:task,now(),current_date,:seconds,:mode,:origin,CASE WHEN :deleted THEN now() END)
            """),
                {
                    "uid": uid,
                    "task": task,
                    "seconds": seconds,
                    "mode": mode,
                    "origin": uuid4().hex,
                    "deleted": deleted,
                },
            )
    stats = client.get(PROFILE).json()["data"]["statistics"]
    assert (stats["record_count"], stats["sample_count"], stats["median_sec"]) == (4, 3, 1800)
    headers = key()
    item = client.post(SUGGESTIONS, headers=headers).json()["data"]
    assert (
        item["source"] == "statistics"
        and item["proposed_value"] == 30
        and item["basis"]["count"] == 3
    )
    assert client.post(SUGGESTIONS, headers=headers).json()["data"]["id"] == item["id"]
    assert client.get(PROFILE).json()["data"]["effective"] == {}
    with admin.begin() as db:
        db.execute(
            text(
                "UPDATE study_records SET duration_sec=1200 WHERE user_id=:uid AND duration_sec=1800"
            ),
            {"uid": uid},
        )
    accept = {"decision": "accept", "version": 1}
    assert (
        client.post(f"{SUGGESTIONS}/{item['id']}/decisions", json=accept, headers=key()).status_code
        == 409
    )
    fresh = client.post(SUGGESTIONS, headers=key()).json()["data"]
    assert (
        client.post(
            f"{SUGGESTIONS}/{fresh['id']}/decisions", json=accept, headers=key()
        ).status_code
        == 200
    )
    assert client.get(PROFILE).json()["data"]["effective"] == {"session_min": 20}


def enqueue_synthetic_work(db, uid):
    args = {"uid": uid, "task": add_task(db, uid)}
    db.execute(
        text("""
        UPDATE users SET ai_enabled=true,allow_goal_parse=true,allow_difficulty_review=true,
            allow_group_stats=true,goal_target='test',review_target='test' WHERE id=:uid
    """),
        args,
    )
    db.execute(
        text("""
        INSERT INTO service_permissions(user_id,purpose,target,revision) VALUES(:uid,'journal_extract','test',1)
    """),
        args,
    )
    db.execute(
        text("""
        INSERT INTO service_drafts(user_id,purpose,source_tag,source_text,context_tag,target,auth_rev)
        VALUES(:uid,'journal_extract','test','合成内容','test','test',1)
    """),
        args,
    )
    db.execute(
        text("""
        INSERT INTO edit_drafts(user_id,kind,draft_key,content,candidate)
        VALUES(:uid,'goal','test','{}','{}')
    """),
        args,
    )
    db.execute(
        text("""
        WITH running AS (
            INSERT INTO study_sessions(user_id,task_id,title,completion_rule,scope_kind,state,
                started_at,segment_started_at,elapsed_sec,position,position_edited,pauses)
            VALUES(:uid,:task,'合成任务','完成练习','task','running',
                now()-interval '9 hours 15 minutes',now()-interval '9 hours',300,'第 3 步',true,
                jsonb_build_array(jsonb_build_object('start',now()-interval '9 hours 10 minutes',
                                                    'end',now()-interval '9 hours'))) RETURNING id
        ), source AS (
            INSERT INTO difficulties(user_id,task_id,session_id,category,description,suggestion)
            SELECT :uid,:task,id,'knowledge','合成困难','{}' FROM running RETURNING id
        )
        INSERT INTO review_jobs(user_id,source_id,source_version,auth_rev,target)
        SELECT :uid,id,1,1,'test' FROM source
    """),
        args,
    )


def test_close_stops_work_and_only_owner_can_reverse_on_day_six(
    client, other, admin, owned, temporary_learner
):
    uid = temporary_learner.id
    args = {"uid": uid}
    operator = owned[0]
    target = login(client, temporary_learner.login())
    login(other, temporary_learner.login())
    with admin.begin() as db:
        enqueue_synthetic_work(db, uid)
    body = {"current_password": temporary_learner.password, "confirm": True}
    headers = key()
    assert client.post(CLOSE, json={**body, "confirm": False}, headers=headers).status_code == 422
    assert (
        client.post(CLOSE, json={**body, "current_password": secret()}, headers=headers).status_code
        == 403
    )
    assert client.post(CLOSE, json=body).status_code == 400
    assert other.get(SESSION).status_code == 200
    # The earlier five minutes are confirmed. Nine hours since the last resume are not.
    (active,) = client.get(API + "/study-sessions").json()["data"]["items"]
    path = API + "/study-sessions/" + active["id"]
    blocked = client.post(CLOSE, json=body, headers=headers)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "SESSION_RUNNING"
    assert other.get(SESSION).status_code == 200
    unchanged = client.get(path).json()["data"]
    assert unchanged["state"] == "running" and unchanged["version"] == active["version"]
    assert unchanged["elapsed_sec"] - unchanged["segment_sec"] == 300
    pause = {"version": active["version"], "action": "pause"}
    assert client.post(path + "/transitions", json=pause, headers=key()).status_code == 422
    pause["segment_sec"] = 600
    checked = client.post(path + "/transitions", json=pause, headers=key()).json()["data"]
    assert checked["elapsed_sec"] == 900 and checked["segment_sec"] == 0
    assert checked["position"] == "第 3 步" and checked["pauses"][0] == active["pauses"][0]
    response = client.post(CLOSE, json=body, headers=headers)
    assert response.status_code == 201
    receipt = response.json()["data"]
    assert datetime.fromisoformat(receipt["due_at"]) - datetime.fromisoformat(
        receipt["requested_at"]
    ) == timedelta(hours=168)
    assert client.get(SESSION).status_code == other.get(PROFILE).status_code == 401
    assert client.post(SESSION, json=temporary_learner.login()).status_code == 401
    with admin.begin() as db:
        row = db.execute(
            text("""
            SELECT status,closing_at,ai_enabled,allow_goal_parse,allow_difficulty_review,goal_target,
                   review_target,allow_group_stats,auth_rev,goal_rev,review_rev,group_rev,session_epoch
            FROM users WHERE id=:uid
        """),
            args,
        ).one()
        assert row.status == "closing" and row.closing_at is not None
        assert not any(row[2:8]) and all(rev > 1 for rev in row[8:])
        assert not db.scalar(
            text("SELECT id FROM login_sessions WHERE user_id=:uid AND revoked_at IS NULL"), args
        )
        assert not db.scalar(
            text(
                "SELECT target FROM service_permissions WHERE user_id=:uid AND target IS NOT NULL"
            ),
            args,
        )
        assert (
            db.scalar(text("SELECT status FROM review_jobs WHERE user_id=:uid"), args)
            == "cancelled"
        )
        assert db.execute(
            text("SELECT status,source_text,candidate FROM service_drafts WHERE user_id=:uid"), args
        ).one() == ("cancelled", None, None)
        assert db.scalar(text("SELECT candidate FROM edit_drafts WHERE user_id=:uid"), args) is None
        assert (
            db.scalar(text("SELECT suggestion FROM difficulties WHERE user_id=:uid"), args) is None
        )
        assert (
            db.scalar(text("SELECT state FROM study_sessions WHERE user_id=:uid"), args) == "paused"
        )
        assert db.scalar(text("SELECT revision FROM planning_state WHERE user_id=:uid"), args) > 1
        db.execute(
            text(
                "UPDATE users SET closing_at=clock_timestamp()-interval '144 hours' WHERE id=:uid"
            ),
            args,
        )
    login(client, operator)
    path = ACCOUNTS + "/" + target["id"]
    state = client.get(path)
    assert state.json()["data"]["status"] == "closing"
    assert (
        client.patch(
            path,
            json={"status": "active", "reason": "requested"},
            headers=key(**{"If-Match": state.headers["ETag"]}),
        ).status_code
        == 409
    )
    reset = {
        "current_password": operator["password"],
        "new_password": secret(),
        "identity_verified": True,
        "version": state.json()["data"]["version"],
    }
    assert client.post(path + "/password-resets", json=reset, headers=key()).status_code == 409
    reverse = {**temporary_learner.login(), "confirm": True}
    assert client.post(REVERSE, json=reverse).status_code == 409
    assert other.post(REVERSE, json={**reverse, "confirm": False}).status_code == 422
    assert other.post(REVERSE, json={**reverse, "password": secret()}).status_code == 401
    assert (
        other.post(REVERSE, json=reverse, headers={"Origin": "https://invalid.example"}).status_code
        == 403
    )
    assert other.post(REVERSE, json=reverse).status_code == 204
    assert other.get(SESSION).status_code == 401
    login(other, temporary_learner.login())
    assert other.post(CLOSE, json=body, headers=headers).status_code == 409
    assert other.get(GROUP).json()["data"]["allowed"] is False
    session_path = API + "/study-sessions/" + active["id"]
    assert other.get(session_path).json()["data"] == checked
    finish = {"version": checked["version"], "result": "partial"}
    record = other.post(session_path + "/finish", json=finish, headers=key())
    assert record.status_code == 201
    assert record.json()["data"]["duration_sec"] == 900
    assert record.json()["data"]["position"] == "第 3 步"
    with admin.begin() as db:
        assert db.execute(
            text("SELECT status,closing_at,ai_enabled,allow_group_stats FROM users WHERE id=:uid"),
            args,
        ).one() == ("active", None, False, False)


def test_replayed_closure_keeps_unchecked_time_visible_until_review(admin, temporary_learner):
    uid = temporary_learner.id
    args = {"uid": uid}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        enqueue_synthetic_work(db, uid)
        checkpoint = db.begin_nested()
        db.execute(text("UPDATE users SET status='closing',closing_at=now() WHERE id=:uid"), args)
        db.execute(text("UPDATE users SET status='active',closing_at=NULL WHERE id=:uid"), args)
        events = decisions(db, subject=subject)
        checkpoint.rollback()
        assert replay_events(db, events) == 2
        assert replay_events(db, events) == 0
        # The synthetic task has no active goal. A blocking hold must still be reachable.
        (held,) = open_sessions(db, uid, workspace=True)
        assert (held.state, held.elapsed_sec, held.segment_sec) == ("paused", 300, 32400)
        assert held.position == "第 3 步" and len(held.pauses) == 2
        with pytest.raises(Problem) as blocked:
            require_timer_stopped(db, uid)
        assert blocked.value.code == "SESSION_RUNNING"
        require_timer_stopped(db, uid, resuming=held.id)


def test_full_seven_days_cannot_reverse_even_before_cleanup(
    client, admin, owned, temporary_learner
):
    login(client, temporary_learner.login())
    response = client.post(
        CLOSE, json={"current_password": temporary_learner.password, "confirm": True}, headers=key()
    )
    assert response.status_code == 201
    args = {"uid": temporary_learner.id}
    with admin.begin() as db:
        db.execute(
            text(
                "UPDATE users SET closing_at=clock_timestamp()-interval '168 hours' WHERE id=:uid"
            ),
            args,
        )
    assert (
        client.post(REVERSE, json={**temporary_learner.login(), "confirm": True}).status_code == 401
    )
    assert client.post(SESSION, json=temporary_learner.login()).status_code == 401
    with admin.begin() as db:
        assert db.scalar(text("SELECT status FROM users WHERE id=:uid"), args) == "closing"
