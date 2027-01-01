"""Real transactions, fake provider. Never send learner text to the network."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import analyses
from app.config import GoalProvider
from app.goal_candidate import GoalCandidate
from app.goal_provider import Parsed, ProviderFailure

DRAFT = "/api/v1/drafts/goal/test_parse"
CONSENTS = "/api/v1/me/consents"
ANALYSE = "/api/v1/analyses"
DESCRIPTION = "合并各门店的 Excel 月报"
RESPONSE = Parsed(GoalCandidate(title="合并 Excel 月报", criteria="核对笔数", missing=[]), 120, 36)


def key():
    return {"Idempotency-Key": str(uuid4())}


def analysis_key(client):
    return {**key(), "If-Match": client.get(CONSENTS).headers["etag"]}


def fake_provider(result):
    def provide(_, before_post):
        before_post()
        return result

    return provide


@pytest.fixture
def source(client, temporary_learner):
    login = client.post("/api/v1/auth/session", json=temporary_learner.login())
    client.headers["X-CSRF-Token"] = login.json()["data"]["csrf_token"]
    saved = client.put(
        DRAFT,
        headers={**key(), "If-None-Match": "*"},
        json={
            "content": {
                "description": DESCRIPTION,
                "mode": "sentence",
                "title": "不应发送的私人备注",
            }
        },
    )
    assert saved.status_code == 201
    draft = saved.json()["data"]
    return {
        "purpose": "goal_parse",
        "source_ref": draft["source_ref"],
        "source_version": draft["source_version"],
    }


def permit(client, enabled=True, allowed=True):
    before = client.get(CONSENTS)
    body = {
        "ai_enabled": enabled,
        "items": [{"purpose": "goal_parse", "category": "goal_draft", "allowed": allowed}],
    }
    response = client.put(CONSENTS, json=body, headers={"If-Match": before.headers["etag"]})
    assert response.status_code == 200, response.text
    return response


def error(response, code, status):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def test_default_off_and_versioned_consent(client, source, admin, temporary_learner):
    initial = client.get(CONSENTS)
    assert initial.json()["data"]["available"] is False
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), "AI_DISABLED", 503)
    assert client.post("/api/v1/goal-previews", json={"description": DESCRIPTION}).json()["data"][
        "plan"
    ]
    client.app.state.goal_parser = lambda *_: pytest.fail("must not send")
    for switch, allowed in [(False, False), (True, False), (False, True)]:
        permit(client, switch, allowed)
        error(
            client.post(ANALYSE, json=source, headers=analysis_key(client)), "CONSENT_REQUIRED", 403
        )
    values = {
        "ai_enabled": True,
        "items": [{"purpose": "goal_parse", "category": "goal_draft", "allowed": True}],
    }
    error(
        client.put(CONSENTS, json=values, headers={"If-Match": initial.headers["etag"]}),
        "VERSION_MISMATCH",
        412,
    )
    permit(client)
    error(
        client.post(ANALYSE, json={**source, "source_version": 8}, headers=analysis_key(client)),
        "SOURCE_CHANGED",
        409,
    )
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM ai_calls WHERE user_id=:id"), {"id": temporary_learner.id}
        )


@pytest.mark.parametrize(
    "target",
    [GoalProvider(model="new-model"), GoalProvider(base_url="https://agi.tongji.edu.cn/api/v1")],
)
def test_consent_is_bound_to_the_configured_endpoint_and_model(client, source, target):
    client.app.state.goal_parser = lambda *_: pytest.fail("must not transfer permission")
    before = permit(client)
    data = before.json()["data"]
    assert data["provider_name"] == "同济大学人工智能服务平台"
    assert data["model"] == "Qwen4-35B-A3B"
    assert "base_url" not in data
    values = {"ai_enabled": True, "items": data["items"]}
    for field, value in (("model", target.model), ("base_url", target.base_url)):
        error(
            client.put(
                CONSENTS,
                json={**values, field: value},
                headers={"If-Match": before.headers["etag"]},
            ),
            "VALIDATION_FAILED",
            422,
        )
        error(
            client.post(ANALYSE, json={**source, field: value}, headers=analysis_key(client)),
            "VALIDATION_FAILED",
            422,
        )
    client.app.state.goal_provider = target
    changed = client.get(CONSENTS)
    assert not changed.json()["data"]["items"][0]["allowed"]
    assert changed.json()["data"]["model"] == target.model
    assert changed.headers["etag"] != before.headers["etag"]
    error(
        client.put(CONSENTS, json=values, headers={"If-Match": before.headers["etag"]}),
        "VERSION_MISMATCH",
        412,
    )
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), "CONSENT_REQUIRED", 403)
    assert permit(client).json()["data"]["auth_rev"] == data["auth_rev"] + 1


def test_tongji_usage_log_has_no_raw_response(client, source, admin, temporary_learner):
    target = GoalProvider("https://agi.tongji.edu.cn/api/v1", "custom-target")
    client.app.state.goal_provider = target
    client.app.state.goal_parser = fake_provider(
        Parsed(RESPONSE.candidate, 120, 36, "reported-model", 4, True)
    )
    permit(client)
    result = client.post(ANALYSE, json=source, headers=analysis_key(client))
    assert result.status_code == 200
    assert set(result.json()["data"]) == {"candidate", "analysis_id"}
    with admin.connect() as db:
        row = db.execute(
            text("""
            SELECT model, base_url, template_version, response_model, input_tokens, output_tokens,
                   reasoning_present, reasoning_tokens, coalesce(input_tokens+output_tokens,reserved_tokens)
              FROM ai_calls WHERE user_id=:uid
        """),
            {"uid": temporary_learner.id},
        ).one()
        assert tuple(row) == (
            target.model,
            target.base_url,
            "goal-2",
            "reported-model",
            120,
            36,
            True,
            4,
            156,
        )


def test_one_analysis_across_retries_and_no_automatic_goal(
    client, source, admin, temporary_learner
):
    seen = []

    def provider(draft, before_post):
        before_post()
        seen.append(draft.model_dump())
        with admin.connect() as db:
            assert (
                db.scalar(
                    text("SELECT state FROM ai_calls WHERE user_id=:uid"),
                    {"uid": temporary_learner.id},
                )
                == "running"
            )
        return RESPONSE

    client.app.state.goal_parser = provider
    permit(client)
    headers = analysis_key(client)
    first = client.post(ANALYSE, json=source, headers=headers)
    assert first.status_code == 200, first.text
    result = first.json()["data"]
    assert result["candidate"] == RESPONSE.candidate.model_dump()
    for retry in (headers, analysis_key(client)):
        assert client.post(ANALYSE, json=source, headers=retry).json()["data"] == result
    assert seen == [{"description": DESCRIPTION, "direction": "python"}]
    assert client.get("/api/v1/goals").json()["data"] == []
    assert client.get(DRAFT).json()["data"]["content"]["description"] == DESCRIPTION
    with admin.connect() as db:
        row = db.execute(
            text("""
            SELECT state,input_tokens,output_tokens,finished_at>=started_at FROM ai_calls WHERE user_id=:uid
        """),
            {"uid": temporary_learner.id},
        ).one()
        assert tuple(row) == ("succeeded", 120, 36, True)
    permit(client, False, False)
    error(client.post(ANALYSE, json=source, headers=headers), "CONSENT_REQUIRED", 403)
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT candidate FROM edit_drafts WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )
            is None
        )


@pytest.mark.parametrize(
    "limit,code,status",
    [("MONTH_LIMIT", "AI_BUDGET_EXHAUSTED", 503), ("CALL_LIMIT", "AI_BUSY", 429)],
)
def test_limits_preserve_rule_path(client, source, monkeypatch, limit, code, status):
    client.app.state.goal_parser = lambda *_: pytest.fail("no free budget or slot")
    permit(client)
    if limit == "MONTH_LIMIT":
        client.app.state.goal_provider = GoalProvider(monthly_tokens=0)
    else:
        monkeypatch.setattr(analyses, limit, 0)
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), code, status)
    assert (
        client.post("/api/v1/goal-previews", json={"template_id": "excel-monthly"}).status_code
        == 200
    )


@pytest.mark.parametrize(
    "change,code,status",
    [
        ("revoke", "CONSENT_REQUIRED", 403),
        ("rewrite", "SOURCE_CHANGED", 409),
        ("timeout", "AI_TIMEOUT", 503),
        ("invalid", "AI_INVALID_OUTPUT", 503),
    ],
)
def test_changed_authority_or_failed_provider_never_overwrites_draft(
    client, source, admin, temporary_learner, change, code, status
):
    uid = {"uid": temporary_learner.id}
    calls = []

    def provider(_, before_post):
        before_post()
        calls.append(1)
        if change == "timeout":
            raise ProviderFailure("AI_TIMEOUT")
        if change == "invalid":
            return Parsed(
                GoalCandidate(title="https://example.org", criteria=None, missing=[]), 20, 5
            )
        with admin.begin() as db:
            if change == "revoke":
                db.execute(
                    text("UPDATE users SET ai_enabled=false,auth_rev=auth_rev+1 WHERE id=:uid"), uid
                )
            else:
                db.execute(text("UPDATE edit_drafts SET version=version+1 WHERE user_id=:uid"), uid)
        return RESPONSE

    client.app.state.goal_parser = provider
    permit(client)
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), code, status)
    assert client.post(ANALYSE, json=source, headers=analysis_key(client)).status_code >= 400
    assert calls == [1]
    assert client.get("/api/v1/goals").json()["data"] == []
    with admin.connect() as db:
        assert db.scalar(text("SELECT candidate FROM edit_drafts WHERE user_id=:uid"), uid) is None
        row = db.execute(
            text("SELECT state,reserved_tokens FROM ai_calls WHERE user_id=:uid"), uid
        ).one()
        assert row.state == {"invalid": "invalid", "timeout": "uncertain"}.get(change, "stale")
        assert row.reserved_tokens > 800
        if change == "invalid":
            assert tuple(
                db.execute(
                    text("SELECT input_tokens,output_tokens FROM ai_calls WHERE user_id=:uid"), uid
                ).one()
            ) == (20, 5)


def test_revoke_during_connection_cancels_without_sending(client, source, admin, temporary_learner):
    uid = {"uid": temporary_learner.id}

    def provider(_, before_post):
        with admin.begin() as db:
            db.execute(
                text("UPDATE users SET ai_enabled=false,auth_rev=auth_rev+1 WHERE id=:uid"), uid
            )
        before_post()
        pytest.fail("POST must not be sent")

    client.app.state.goal_parser = provider
    permit(client)
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), "CONSENT_REQUIRED", 403)
    with admin.connect() as db:
        row = db.execute(
            text("SELECT state, started_at, finished_at FROM ai_calls WHERE user_id=:uid"), uid
        ).one()
        assert row.state == "cancelled" and row.started_at is None and row.finished_at is not None
    assert client.get(DRAFT).status_code == 200


def test_pre_send_db_failure_releases_reservation(
    client, source, admin, temporary_learner, monkeypatch
):
    def fail_check(*_):
        raise SQLAlchemyError("simulated interruption")

    client.app.state.goal_parser = fake_provider(RESPONSE)
    permit(client)
    monkeypatch.setattr(analyses, "verify_again", fail_check)
    error(
        client.post(ANALYSE, json=source, headers=analysis_key(client)), "SERVICE_UNAVAILABLE", 503
    )
    with admin.connect() as db:
        assert tuple(
            db.execute(
                text("SELECT state,started_at FROM ai_calls WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            ).one()
        ) == ("cancelled", None)


def test_target_changed_while_awaiting_response_discards_suggestion(
    client, source, admin, temporary_learner, tmp_path
):
    # Keep the real test engine. Only the fake deployment configuration is changed.
    client.app.state.settings = replace(
        client.app.state.settings, environment="demo", directory=tmp_path
    )

    def provider(_, before_post):
        before_post()
        (tmp_path / "goal_provider.json").write_text(
            '{"base_url":"https://agi.tongji.edu.cn/v1","model":"replacement"}', encoding="utf-8"
        )
        return RESPONSE

    client.app.state.goal_parser = provider
    permit(client)
    error(client.post(ANALYSE, json=source, headers=analysis_key(client)), "AI_DISABLED", 503)
    assert client.get(CONSENTS).json()["data"]["available"] is False
    with admin.connect() as db:
        row = db.execute(
            text("""
            SELECT state, input_tokens, output_tokens, d.candidate FROM ai_calls a
              JOIN edit_drafts d ON a.source_id=d.id WHERE a.user_id=:uid
            """),
            {"uid": temporary_learner.id},
        ).one()
        assert tuple(row) == ("stale", 120, 36, None)
    assert (
        client.post("/api/v1/goal-previews", json={"description": DESCRIPTION}).status_code == 200
    )


def test_private_descriptions_do_not_leave_device(client, source, admin, temporary_learner):
    client.app.state.goal_parser = lambda *_: pytest.fail("must not send private content")
    permit(client)
    for private in (
        "test@example.org",
        "学号 12345678",
        "138 0000 0000",
        "https://example.org/?sig=abc",
    ):
        old = client.get(DRAFT)
        updated = client.put(
            DRAFT,
            headers={**key(), "If-Match": old.headers["etag"]},
            json={"content": {"mode": "sentence", "description": DESCRIPTION + "，" + private}},
        )
        assert updated.status_code == 200
        source["source_version"] = updated.json()["data"]["source_version"]
        blocked = client.post(ANALYSE, json=source, headers=analysis_key(client))
        error(blocked, "PRIVATE_INPUT", 422)
        assert private not in blocked.text
    with admin.connect() as db:
        assert (
            db.scalar(
                text("SELECT count(*) FROM ai_calls WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )
            == 0
        )


def test_definitely_unsent_can_retry_only_with_new_key(client, source, admin, temporary_learner):
    attempts = []

    def provider(_, before_post):
        attempts.append(1)
        if len(attempts) == 1:
            raise ProviderFailure("AI_NOT_SENT")
        before_post()
        return RESPONSE

    client.app.state.goal_parser = provider
    permit(client)
    once = analysis_key(client)
    first = client.post(ANALYSE, json=source, headers=once)
    error(first, "AI_NOT_SENT", 503)
    assert first.json()["error"]["retryable"] is False
    assert client.post(ANALYSE, json=source, headers=once).status_code == 503
    assert len(attempts) == 1
    permit(client, False, False)
    permit(client)
    fresh = client.post(ANALYSE, json=source, headers=analysis_key(client))
    assert fresh.status_code == 200, fresh.text
    assert len(attempts) == 2
    with admin.connect() as db:
        assert db.execute(
            text("SELECT state FROM ai_calls WHERE user_id=:uid"), {"uid": temporary_learner.id}
        ).scalars().all() == ["succeeded"]


@pytest.mark.parametrize("revoke", [False, True])
def test_adoption_rechecks_same_draft_and_authorisation(client, source, revoke):
    client.app.state.goal_parser = fake_provider(RESPONSE)
    permit(client)
    result = client.post(ANALYSE, json=source, headers=analysis_key(client)).json()["data"]
    saved = client.get(DRAFT)
    adopted = {
        **saved.json()["data"]["content"],
        "mode": "manual",
        "title": "合并两家门店的 Excel 月报",
        "analysis_id": result["analysis_id"],
    }
    update = client.put(
        DRAFT, headers={**key(), "If-Match": saved.headers["etag"]}, json={"content": adopted}
    )
    assert update.status_code == 200, update.text
    if revoke:
        permit(client, False, False)
        permit(client)
    target = {
        "title": adopted["title"],
        "template_id": "excel-monthly",
        "analysis_id": result["analysis_id"],
        "source_ref": source["source_ref"],
        "source_version": update.json()["data"]["source_version"],
    }
    created = client.post("/api/v1/goals", headers=key(), json=target)
    if not revoke:
        assert created.status_code == 201, created.text
        assert created.json()["data"]["title"] == adopted["title"]
        return
    error(created, "CONSENT_REQUIRED", 403)
    assert client.get(DRAFT).status_code == 200
    assert client.get("/api/v1/goals").json()["data"] == []
    manual = client.put(
        DRAFT,
        headers={**key(), "If-Match": update.headers["etag"]},
        json={"content": {"mode": "manual", "title": "手动合并 Excel 月报"}},
    )
    assert manual.status_code == 200
    target.update(
        title="手动合并 Excel 月报",
        analysis_id=None,
        source_version=manual.json()["data"]["source_version"],
    )
    assert client.post("/api/v1/goals", headers=key(), json=target).status_code == 201
