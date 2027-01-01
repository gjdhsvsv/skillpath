"""IT-12 / NFR-03.3. Exercise the mounted routes with disposable test accounts."""

from uuid import uuid4

import test_accounts as accounts
from test_library import RESOURCES, book, impact, private, remove
from test_study import API, LOGIN, data, error, headers, login

from app import auth
from app.service_policy import CATEGORIES

owned = accounts.owned


def limited(response):
    error(response, 429, "RATE_LIMITED")
    retry = int(response.headers["Retry-After"])
    assert 0 < retry <= 61
    problem = response.json()["error"]
    assert problem["retryable"] is True
    assert f"{retry} 秒" in problem["message"]
    return retry


def test_anonymous_windows_release_only_expired_attempts(client, temporary_learner, monkeypatch):
    now = 100.0
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    invalid = {"username": uuid4().hex, "password": uuid4().hex}
    error(client.post(LOGIN, json=invalid), 401, "AUTH_REQUIRED")

    # Prime the real limiter without repeating password hashing for every earlier attempt.
    now = 110.0
    signup = {**invalid, "invite_code": uuid4().hex}
    for kind, path, body, expected in (
        ("login", LOGIN, invalid, (401, "AUTH_REQUIRED")),
        ("register", accounts.REGISTER, signup, (422, "INVITATION_INVALID")),
        ("reverse", accounts.REVERSE, {**invalid, "confirm": True}, (401, "AUTH_REQUIRED")),
    ):
        for _ in range(18 if kind == "login" else 19):
            client.app.state.login_limit.check(kind)
        error(client.post(path, json=body, headers=headers()), *expected)
        limited(client.post(path, json=body, headers=headers()))

    now = 159.5
    assert limited(client.post(LOGIN, json=temporary_learner.login())) == 1
    assert not client.cookies
    now = 160.0
    error(client.post(LOGIN, json=invalid), 401, "AUTH_REQUIRED")
    limited(client.post(LOGIN, json=temporary_learner.login()))
    now = 170.0
    login(client, temporary_learner)


def check_reverification(client, kind, path, *, method="POST", etag=None, **fields):
    body = {"current_password": uuid4().hex, **fields}
    for _ in range(19):
        client.app.state.login_limit.check(kind)
    # The twentieth attempt reaches password verification. A new request key cannot reset it.
    error(client.request(method, path, json=body, headers=headers(etag=etag)), 403, "FORBIDDEN")
    limited(client.request(method, path, json=body, headers=headers(etag=etag)))


def test_personal_reverification_windows_are_independent(client, temporary_learner):
    login(client, temporary_learner)
    check_reverification(
        client, "change-password", API + "/me/password", method="PUT", new_password=uuid4().hex
    )
    check_reverification(client, "close", accounts.CLOSE, confirm=True)
    check_reverification(client, "export", API + "/me/exports", categories=["profile"])
    assert client.get(LOGIN).status_code == 200


def test_material_and_recycle_purge_share_a_window_but_replay_is_free(client, temporary_learner):
    login(client, temporary_learner)
    deleted = f"{RESOURCES}/{private(client, book())['id']}"
    first = impact(client, deleted)
    key = str(uuid4())
    assert remove(client, deleted, first, temporary_learner, key).status_code == 204
    material = f"{RESOURCES}/{private(client, book())['id']}"
    preview = impact(client, material)
    path = f"{API}/recycle-bin/note/{uuid4()}/decisions"
    for _ in range(18):
        client.app.state.login_limit.check("purge")
    # A failed material recheck consumes the last slot for both permanent deletion routes.
    denied = remove(client, material, preview, temporary_learner, current_password=uuid4().hex)
    error(denied, 403, "FORBIDDEN")
    purge = {"decision": "purge", "version": 1, "confirm": True, "current_password": uuid4().hex}
    limited(client.post(path, json=purge, headers=headers()))
    limited(remove(client, material, preview, temporary_learner))
    assert impact(client, material) == preview
    replay = remove(client, deleted, first, temporary_learner, key)
    assert replay.status_code == 204 and replay.headers["Idempotency-Replayed"] == "true"
    error(client.get(deleted), 404, "NOT_FOUND")
    # Restoration does not require password verification and must still reach the object lookup.
    restore = client.post(path, json={"decision": "restore", "version": 1}, headers=headers())
    error(restore, 404, "NOT_FOUND")


def test_ai_admin_writes_share_one_window_separate_from_account_reset(client, owned):
    accounts.login(client, owned[0])
    check_reverification(
        client,
        "reset-password",
        f"{accounts.ACCOUNTS}/{uuid4()}/password-resets",
        version=1,
        identity_verified=True,
        new_password=uuid4().hex,
    )
    settings = API + "/admin/ai-settings"
    tag = client.get(settings).headers["etag"]
    check_reverification(client, "service-admin", settings + "/rotation", etag=tag, step="start")
    wrong = {"current_password": uuid4().hex}
    body = {
        **wrong,
        "enabled": False,
        "switches": dict.fromkeys(CATEGORIES, False),
        "monthly_tokens": 0,
        "input_price": None,
        "output_price": None,
    }
    limited(client.put(settings, json=body, headers=headers(etag=tag)))
    templates = client.get(API + "/admin/prompt-versions")
    goals = {t["active"]: t["id"] for t in data(templates) if t["purpose"] == "goal_parse"}
    activation = {**wrong, "expected_active_id": goals[True], "reason": "rollback"}
    settlement = {**wrong, "confirmed_ended": True, "input_tokens": 0, "output_tokens": 0}
    path = f"{API}/admin/prompt-versions/{goals[False]}/activations"
    limited(client.post(path, json=activation, headers=headers(etag=templates.headers["etag"])))
    path = f"{API}/admin/ai-calls/{uuid4()}/settlements"
    limited(client.post(path, json=settlement, headers=headers()))
