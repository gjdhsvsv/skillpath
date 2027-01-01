"""Goal analysis over PostgreSQL. All adapters are in-process fakes."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Event
from uuid import uuid4

import conftest
import pytest
import test_analyses as goals
import test_review_jobs as reviews
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_study import LOGIN, data, error, login

from app import analyses, goal_provider
from app.config import GoalProvider
from app.goal_candidate import GoalCandidate
from app.goal_provider import Parsed, ProviderFailure
from app.service_maintenance import maintain
from app.service_templates import prompt

source = goals.source
other = conftest.client
other_learner = conftest.temporary_learner
d04 = reviews.d04
lesson = reviews.lesson
run = reviews.run


def forbidden(*_, **__):
    pytest.fail("不应调用模型")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(goal_provider, "_post", forbidden)


@pytest.fixture
def delayed(monkeypatch):
    """Pause between response and background execution, without a timer."""
    tasks = []

    def collect(self, func, *args, **kwargs):
        tasks.append(partial(func, *args, **kwargs))

    monkeypatch.setattr(analyses.BackgroundTasks, "add_task", collect)
    return tasks


def submit(client, source, headers=None):
    tag = client.get(goals.CONSENTS).headers["etag"]
    return client.post(
        goals.ANALYSE,
        json=source,
        headers={"Prefer": "respond-async", "If-Match": tag, **(headers or goals.key())},
    )


def pending(response):
    result = data(response, 202)
    path = f"{goals.ANALYSE}/{result['analysis_id']}"
    assert result == {"analysis_id": result["analysis_id"], "status": "pending"}
    assert response.headers["location"] == path
    assert response.headers["retry-after"] == "1"
    assert response.headers["cache-control"] == "no-store"
    return path


def ledger(admin, learner):
    with admin.connect() as db:
        return db.execute(
            text("""
            SELECT a.id,a.state,a.input_tokens,a.output_tokens,a.error_code,a.template_version,d.candidate
              FROM ai_calls a JOIN edit_drafts d ON d.id=a.source_id AND d.user_id=a.user_id
             WHERE a.user_id=:uid AND a.purpose='goal_parse'
        """),
            {"uid": learner.id},
        ).one()


def rewrite(client):
    tag = client.get(goals.DRAFT).headers["etag"]
    data(
        client.put(
            goals.DRAFT,
            headers={**goals.key(), "If-Match": tag},
            json={"content": {"mode": "sentence", "description": "学习筛选数据"}},
        )
    )


def test_response_received_while_adapter_running(client, source, admin, temporary_learner):
    # TestClient.post waits for Starlette background work. Observe delivery at
    # the ASGI boundary and use another request while the first one is blocked.
    delivered, running, release = Event(), Event(), Event()
    seen = []

    async def watch(scope, receive, send):
        async def capture(message):
            await send(message)
            if (
                scope["method"] == "POST"
                and message["type"] == "http.response.body"
                and not message.get("more_body")
            ):
                delivered.set()

        await client.app(scope, receive, capture)

    def provide(draft, before_post):
        before_post()
        seen.append(draft.model_dump())
        running.set()
        if not release.wait(10):
            pytest.fail("等待轮询超时")
        return goals.RESPONSE

    client.app.state.goal_parser = provide
    goals.permit(client)
    key = goals.key()
    sender = TestClient(
        watch, base_url=str(client.base_url), headers=client.headers, cookies=client.cookies
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(submit, sender, source, key)
        try:
            assert delivered.wait(5) and running.wait(5)
            row = ledger(admin, temporary_learner)
            assert row.state == "running" and row.candidate is None
            path = f"{goals.ANALYSE}/{row.id}"
            assert pending(client.get(path)) == path
            replay = submit(client, source, key)
            assert pending(replay) == path
            assert replay.headers["idempotency-replayed"] == "true"
            assert pending(submit(client, source)) == path
            error(
                client.post(goals.ANALYSE, json=source, headers=goals.analysis_key(client)),
                409,
                "REQUEST_IN_PROGRESS",
            )
        finally:
            release.set()
        response = first.result()
    assert pending(response) == path
    assert response.headers["preference-applied"] == "respond-async"
    expected = {"analysis_id": str(row.id), "candidate": goals.RESPONSE.candidate.model_dump()}
    assert data(client.get(path)) == data(submit(client, source, key)) == expected
    assert (
        data(client.post(goals.ANALYSE, json=source, headers=goals.analysis_key(client)))
        == expected
    )
    assert data(client.get("/api/v1/goals")) == []
    assert seen == [{"description": goals.DESCRIPTION, "direction": "python"}]
    row = ledger(admin, temporary_learner)
    assert (row.state, row.input_tokens, row.output_tokens) == ("succeeded", 120, 36)


def test_one_committed_reservation_and_pinned_template(
    client, source, delayed, admin, temporary_learner, monkeypatch
):
    versions = []

    def provide(_, before_post):
        before_post()
        versions.append(prompt("goal_parse"))
        return goals.RESPONSE

    client.app.state.goal_parser = provide
    goals.permit(client)
    original = goals.key()
    path = pending(submit(client, source, original))
    row = ledger(admin, temporary_learner)
    assert row.state == "reserved" and row.template_version == "goal-2"
    monkeypatch.setattr(analyses, "CALL_LIMIT", 0)
    assert pending(client.get(path)) == pending(submit(client, source)) == path
    error(submit(client, {**source, "source_version": 2}, original), 409, "IDEMPOTENCY_MISMATCH")
    assert len(delayed) == 1 and not versions
    update = text("UPDATE service_purposes SET template_version=:v WHERE purpose='goal_parse'")
    try:
        with admin.begin() as db:
            db.execute(update, {"v": "goal-3"})
        delayed[0]()
        assert data(client.get(path))["candidate"] == goals.RESPONSE.candidate.model_dump()
        assert versions == [prompt("goal_parse", "goal-2")]
    finally:
        with admin.begin() as db:
            db.execute(update, {"v": row.template_version})


def test_async_opt_in_does_not_change_difficulty_contract(
    client, lesson, run, delayed, admin, temporary_learner
):
    client.app.state.review_enabled = True
    issue = reviews.report(client, lesson)
    reviews.permit(client)
    response = submit(client, reviews.submit(issue))
    job = data(response, 202)
    assert job["status"] == "queued" and job["source_id"] == issue["id"]
    assert not delayed and "preference-applied" not in response.headers
    assert run(reviews.success)
    with admin.connect() as db:
        call = db.execute(
            text("SELECT id FROM ai_calls WHERE user_id=:uid AND purpose='difficulty_review'"),
            {"uid": temporary_learner.id},
        ).scalar_one()
    error(client.get(f"{goals.ANALYSE}/{call}"), 404, "NOT_FOUND")


def test_old_consent_page_cannot_submit_to_new_model(
    client, source, delayed, admin, temporary_learner
):
    client.app.state.goal_parser = forbidden
    old = goals.permit(client).headers["etag"]
    client.app.state.goal_provider = GoalProvider(model="DeepSeek-V4.1-Flash")
    new = goals.permit(client).headers["etag"]
    assert old != new
    error(submit(client, source, {**goals.key(), "If-Match": old}), 412, "VERSION_MISMATCH")
    stale = {**goals.key(), "If-Match": old}
    error(client.post(goals.ANALYSE, json=source, headers=stale), 412, "VERSION_MISMATCH")
    error(
        client.post(goals.ANALYSE, json=source, headers=goals.key()), 428, "PRECONDITION_REQUIRED"
    )
    missing = {"Prefer": "respond-async", **goals.key()}
    error(client.post(goals.ANALYSE, json=source, headers=missing), 428, "PRECONDITION_REQUIRED")
    assert not delayed
    with admin.connect() as db:
        assert not db.scalar(
            text("SELECT count(*) FROM ai_calls WHERE user_id=:uid"), {"uid": temporary_learner.id}
        )
    pending(submit(client, source, {**goals.key(), "If-Match": new}))
    assert len(delayed) == 1


def test_original_receipt_cannot_show_a_new_providers_result(client, source, delayed):
    def unsent(_, _before_send):
        raise ProviderFailure("AI_NOT_SENT")

    client.app.state.goal_parser = unsent
    goals.permit(client)
    original = goals.analysis_key(client)
    old = pending(submit(client, source, original))
    delayed[0]()
    error(client.get(old), 503, "AI_NOT_SENT")
    client.app.state.goal_provider = GoalProvider(model="replacement-model")
    client.app.state.goal_parser = goals.fake_provider(goals.RESPONSE)
    goals.permit(client)
    current = pending(submit(client, source))
    delayed[1]()
    assert data(client.get(current))["candidate"] == goals.RESPONSE.candidate.model_dump()
    error(client.get(old), 404, "NOT_FOUND")
    error(submit(client, source, original), 409, "SOURCE_CHANGED")
    assert len(delayed) == 2


def test_async_checks_before_reserving(client, source, delayed, monkeypatch):
    client.app.state.goal_parser = forbidden
    error(submit(client, source), 403, "CONSENT_REQUIRED")
    goals.permit(client)
    error(submit(client, source, {"X-CSRF-Token": "invalid"}), 403, "CSRF_INVALID")
    error(
        client.post(goals.ANALYSE, json=source, headers={"Prefer": "respond-async"}),
        400,
        "IDEMPOTENCY_KEY_REQUIRED",
    )
    error(submit(client, {**source, "source_version": 7}), 409, "SOURCE_CHANGED")
    client.app.state.goal_provider = GoalProvider(monthly_tokens=0)
    error(submit(client, source), 503, "AI_BUDGET_EXHAUSTED")
    monkeypatch.setattr(analyses, "CALL_LIMIT", 0)
    error(submit(client, source), 429, "AI_BUSY")
    assert not delayed


@pytest.mark.parametrize(
    "change,status,code",
    [
        ("logout", 401, "AUTH_REQUIRED"),
        ("revoke", 403, "CONSENT_REQUIRED"),
        ("rewrite", 409, "SOURCE_CHANGED"),
        ("disable", 503, "AI_DISABLED"),
    ],
)
def test_recheck_before_background_work(
    client, source, delayed, admin, temporary_learner, change, status, code
):
    client.app.state.goal_parser = forbidden
    goals.permit(client)
    path = pending(submit(client, source))
    if change == "logout":
        assert client.delete(LOGIN).status_code == 204
    elif change == "revoke":
        goals.permit(client, False, False)
        goals.permit(client)
    elif change == "rewrite":
        rewrite(client)
    else:
        client.app.state.goal_parser = None
    error(client.get(path), status, code)
    delayed[0]()
    row = ledger(admin, temporary_learner)
    assert row.state == "cancelled" and row.candidate is None and row.input_tokens is None


def test_poll_requires_owner_and_live_authority(
    client, source, other, other_learner, admin, temporary_learner
):
    client.app.state.goal_parser = goals.fake_provider(goals.RESPONSE)
    goals.permit(client)
    path = pending(submit(client, source))
    assert data(client.get(path))["candidate"] == goals.RESPONSE.candidate.model_dump()
    login(other, other_learner)
    error(other.get(path), 404, "NOT_FOUND")
    error(client.get(f"{goals.ANALYSE}/{uuid4()}"), 404, "NOT_FOUND")
    client.app.state.goal_parser = None
    error(client.get(path), 503, "AI_DISABLED")
    client.app.state.goal_parser = forbidden
    client.app.state.goal_provider = GoalProvider(model="other")
    error(client.get(path), 403, "CONSENT_REQUIRED")
    client.app.state.goal_provider = GoalProvider()
    goals.permit(client, False, False)
    goals.permit(client)
    error(client.get(path), 403, "CONSENT_REQUIRED")
    assert ledger(admin, temporary_learner).candidate is None


def test_poll_rechecks_service_epoch_and_stored_candidate(client, source, admin, temporary_learner):
    client.app.state.goal_parser = goals.fake_provider(goals.RESPONSE)
    goals.permit(client)
    result = data(client.post(goals.ANALYSE, json=source, headers=goals.analysis_key(client)))
    path = f"{goals.ANALYSE}/{result['analysis_id']}"
    client.app.state.goal_parser = forbidden
    assert data(client.get(path)) == result
    with admin.begin() as db:
        original = db.execute(
            text("""
            UPDATE service_purposes SET epoch=epoch+1 WHERE purpose='goal_parse' RETURNING epoch-1
        """)
        ).scalar_one()
    try:
        error(client.get(path), 503, "AI_DISABLED")
    finally:
        with admin.begin() as db:
            db.execute(
                text("UPDATE service_purposes SET epoch=:v WHERE purpose='goal_parse'"),
                {"v": original},
            )
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE edit_drafts SET candidate=jsonb_set(candidate,'{title}',to_jsonb(CAST(:value AS text)))
             WHERE user_id=:uid
        """),
            {"uid": temporary_learner.id, "value": "https://invalid.example/unsafe"},
        )
    failed = client.get(path)
    error(failed, 503, "AI_UNAVAILABLE")
    assert "unsafe" not in failed.text


@pytest.mark.parametrize("during", [True, False])
def test_draft_change_hides_result(client, source, delayed, admin, temporary_learner, during):
    def provide(_, before_post):
        before_post()
        if during:
            rewrite(client)
        return goals.RESPONSE

    client.app.state.goal_parser = provide
    goals.permit(client)
    path = pending(submit(client, source))
    delayed[0]()
    if not during:
        assert data(client.get(path))["candidate"] == goals.RESPONSE.candidate.model_dump()
        rewrite(client)
    error(client.get(path), 409, "SOURCE_CHANGED")
    row = ledger(admin, temporary_learner)
    assert row.state == ("stale" if during else "succeeded")
    assert (row.candidate, row.input_tokens, row.output_tokens) == (None, 120, 36)


@pytest.mark.parametrize(
    "code,state",
    [
        ("AI_NOT_SENT", "cancelled"),
        ("AI_TIMEOUT", "uncertain"),
        ("AI_INVALID_OUTPUT", "invalid"),
        ("AI_OUTPUT_LIMIT", "invalid"),
        ("AI_UNAVAILABLE", "uncertain"),
    ],
)
def test_failure_polled_without_retry_or_payload(
    client, source, admin, temporary_learner, code, state, caplog
):
    calls = []
    private = "https://invalid.example/forbidden"

    def provide(_, before_post):
        calls.append(1)
        if code == "AI_NOT_SENT":
            raise ProviderFailure(code)
        before_post()
        if code == "AI_INVALID_OUTPUT":
            return Parsed(GoalCandidate(title=private, criteria=None, missing=[]), 41, 8)
        if code == "AI_OUTPUT_LIMIT":
            raise ProviderFailure("AI_INVALID_OUTPUT", 41, 800, output_limited=True)
        if code == "AI_UNAVAILABLE":
            raise RuntimeError(private)
        raise ProviderFailure(code)

    client.app.state.goal_parser = provide
    goals.permit(client)
    key = goals.key()
    path = pending(submit(client, source, key))
    for _ in range(2):
        failed = client.get(path)
        error(failed, 503, code)
        assert not failed.json()["error"]["retryable"]
        assert private not in failed.text and goals.DESCRIPTION not in failed.text
    error(submit(client, source, key), 503, "AI_UNAVAILABLE")
    row = ledger(admin, temporary_learner)
    assert (row.state, row.error_code, row.candidate) == (state, code, None)
    assert calls == [1] and private not in caplog.text


def test_maintenance_fences_late_task_and_polls_never_restart_it(
    client, source, delayed, admin, temporary_learner
):
    client.app.state.goal_parser = forbidden
    goals.permit(client)
    key = goals.key()
    path = pending(submit(client, source, key))
    with admin.begin() as db:
        db.execute(
            text("UPDATE ai_calls SET created_at=now()-interval '5 minutes' WHERE user_id=:uid"),
            {"uid": temporary_learner.id},
        )
    with client.app.state.engine.begin() as db:
        assert maintain(db).cancelled_goals == 1
    error(client.get(path), 503, "WORKER_INTERRUPTED")
    error(submit(client, source, key), 503, "AI_UNAVAILABLE")
    assert len(delayed) == 1 and ledger(admin, temporary_learner).state == "cancelled"
    # Only an explicit new command can reuse an unsent reservation.
    assert pending(submit(client, source)) == path
    delayed[0]()
    assert pending(client.get(path)) == path
    client.app.state.goal_parser = goals.fake_provider(goals.RESPONSE)
    delayed[1]()
    assert data(client.get(path))["candidate"] == goals.RESPONSE.candidate.model_dump()
