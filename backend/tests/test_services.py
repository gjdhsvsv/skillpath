"""M6 HTTP + PostgreSQL tests. Only synthetic adapters may consume this test queue."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from threading import Barrier, Event
from uuid import uuid4

import conftest
import pytest
import test_analyses as goals
import test_journals as journals
import test_review_jobs as reviews
import test_study as study
from sqlalchemy import text
from test_study import API, data, error, headers, login, post

from app import goal_provider, service_policy, services, worker
from app.config import GoalProvider
from app.goal_provider import ProviderFailure
from app.review_provider import review_difficulty
from app.service_candidates import Journal, Mapping, Recommendation, Reply
from app.service_maintenance import Maintenance, maintain
from app.service_policy import CATEGORIES, FLAGS
from app.service_templates import TEMPLATES as PROMPTS

other_learner = conftest.temporary_learner
second_window = conftest.client
source = goals.source
monthly = study.monthly
run_review = reviews.run
CONFIG = GoalProvider()
CONSENT = API + "/me/consents"
HISTORY = API + "/me/ai-activity"
JOBS = API + "/service-jobs"
ADMIN = API + "/admin/ai-settings"
USAGE = API + "/admin/usage"
AUDIT = API + "/admin/ai-audit"
TEMPLATES = API + "/admin/prompt-versions"
JOURNAL = {"purpose": "journal_extract", "confirmed": True, "text": "读表20分钟，整理笔记。"}
OUTLINE = {"purpose": "resource_mapping", "confirmed": True, "text": "读取 Excel\n综合演练"}
COMPARE = {
    "purpose": "resource_recommendation",
    "confirmed": True,
    "text": "练习读取表格",
    "item_codes": ["io", "read-excel"],
}
ACTIVITY = {
    "label": "读表",
    "duration_min": 20,
    "difficulty": None,
    "topic_refs": [],
    "evidence": "读表20分钟",
}
REPLY = Reply(Journal.model_validate({"activities": [ACTIVITY], "questions": []}), 120, 30)


def forbidden(*args, **options):
    pytest.fail("不应发起本次调用", pytrace=False)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(goal_provider, "_post", forbidden)


def allow(client, purpose="journal_extract", allowed=True, enabled=True):
    before = client.get(CONSENT)
    item = {"purpose": purpose, "category": CATEGORIES[purpose], "allowed": allowed}
    result = client.put(
        CONSENT,
        headers={"If-Match": before.headers["etag"]},
        json={"ai_enabled": enabled, "items": [item]},
    )
    return data(result)


@pytest.fixture
def ready(client, temporary_learner, monkeypatch, admin):
    login(client, temporary_learner)
    original = service_policy.deployed

    def deployed(request, config, purpose):
        if purpose in FLAGS:
            return config is not None
        return original(request, config, purpose)

    monkeypatch.setattr(service_policy, "deployed", deployed)
    monkeypatch.setattr(services, "deployed", deployed)
    engine = client.app.state.engine

    def once(adapter=forbidden, *, config=CONFIG, **kwargs):
        with admin.connect() as db:
            assert not db.scalar(
                text("""
                SELECT EXISTS(SELECT FROM service_drafts
                 WHERE status IN ('queued','running') AND user_id<>:uid)
            """),
                {"uid": temporary_learner.id},
            ), "有其他测试的任务，停止领取"
        return worker.run_service_once(engine, config, {k: adapter for k in FLAGS}, **kwargs)

    return once


@pytest.fixture
def operator(admin, temporary_learner, ready):
    # The suite is serial. Restore the exact original singleton and pointers even after a failure.
    with admin.begin() as db:
        settings = db.execute(text("SELECT * FROM service_settings")).mappings().one()
        purposes = db.execute(text("SELECT * FROM service_purposes")).mappings().all()
        db.execute(
            text("UPDATE users SET role='admin' WHERE id=:uid"), {"uid": temporary_learner.id}
        )
    try:
        yield temporary_learner
    finally:
        with admin.begin() as db:
            db.execute(
                text("DELETE FROM service_events WHERE actor_id=:uid"),
                {"uid": temporary_learner.id},
            )
            db.execute(
                text("""
                UPDATE service_settings SET version=:version, enabled=:enabled,monthly_tokens=:monthly_tokens,
                    input_price=:input_price,output_price=:output_price,price_target=:price_target,rotation_pending=:rotation_pending,
                    rotation_mark=:rotation_mark
            """),
                dict(settings),
            )
            db.execute(
                text("""
                UPDATE service_purposes SET enabled=:enabled,epoch=:epoch,template_version=:template_version
                 WHERE purpose=:purpose
            """),
                [dict(p) for p in purposes],
            )


def configure(client, operator, **changes):
    response = client.get(ADMIN)
    config = data(response)
    body = {
        k: config[k]
        for k in ("enabled", "switches", "monthly_tokens", "input_price", "output_price")
    }
    return client.put(
        ADMIN,
        headers=headers(etag=response.headers["etag"]),
        json={**body, "current_password": operator.password, **changes},
    )


def success(_, before_post):
    before_post()
    return REPLY


def consent_etag(client):
    return client.get(CONSENT).headers["etag"]


def reauthorize_elsewhere(client, other, learner, purposes):
    login(other, learner)
    target = GoalProvider(model="replacement-model")
    client.app.state.goal_provider = other.app.state.goal_provider = target
    for purpose in purposes:
        allow(other, purpose)
    return target


def submit_job(client, body, key=None):
    return client.post(JOBS, json=body, headers=headers(key, etag=consent_etag(client)))


def jobs(client, body=JOURNAL):
    return data(submit_job(client, body), 202)["id"]


def result(client, jid):
    return data(client.get(f"{JOBS}/{jid}"))


def test_consent_from_an_old_window_cannot_submit_to_a_new_target(
    client, ready, second_window, temporary_learner
):
    bodies = (JOURNAL, OUTLINE, COMPARE)
    purposes = [body["purpose"] for body in bodies]
    for purpose in purposes:
        allow(client, purpose)
    old = consent_etag(client)
    target = reauthorize_elsewhere(client, second_window, temporary_learner, purposes)
    for body in bodies:
        error(post(client, JOBS, body), 428, "PRECONDITION_REQUIRED")
        error(client.post(JOBS, json=body, headers=headers(etag=old)), 412, "VERSION_MISMATCH")
    assert not data(client.get(HISTORY))["items"] and not ready(config=target)

    # Several permissions changed separately. The displayed ETag tracks the
    # global revision, while the worker must still use the journal revision.
    command = headers(etag=consent_etag(client))
    job = data(client.post(JOBS, json=JOURNAL, headers=command), 202)
    replay = client.post(JOBS, json=JOURNAL, headers=command)
    assert replay.headers["idempotency-replayed"] == "true" and data(replay, 202) == job
    assert ready(success, config=target)
    assert data(client.post(JOBS, json=JOURNAL, headers=command))["status"] == "succeeded"
    assert not ready(config=target) and data(client.get(HISTORY))["usage"]["calls"] == 1


def test_default_off_never_reads_the_network_or_blocks_local_actions(client, temporary_learner):
    login(client, temporary_learner)
    initial = data(client.get(CONSENT))
    assert not initial["ai_enabled"] and len(initial["items"]) == 2
    assert len(initial["extensions"]) == 4 and not any(initial["availability"].values())
    allow(client)
    error(post(client, JOBS, JOURNAL), 503, "AI_DISABLED")
    assert not data(client.get(HISTORY))["items"]
    assert (
        client.post(API + "/goal-previews", json={"template_id": "excel-monthly"}).status_code
        == 200
    )
    assert client.get(API + "/workspace").status_code == 200
    for path in (ADMIN, TEMPLATES, AUDIT, USAGE):
        error(client.get(path), 403, "FORBIDDEN")


def test_new_permissions_are_separate_versioned_and_bound_to_deployment(client, ready):
    old = client.get(CONSENT)
    error(post(client, JOBS, JOURNAL), 403, "CONSENT_REQUIRED")
    allowed = allow(client)
    assert [i["purpose"] for i in allowed["extensions"] if i["allowed"]] == ["journal_extract"]
    error(post(client, JOBS, OUTLINE), 403, "CONSENT_REQUIRED")
    error(post(client, JOBS, COMPARE), 403, "CONSENT_REQUIRED")
    body = {"ai_enabled": True, "items": allowed["extensions"]}
    error(
        client.put(CONSENT, json=body, headers=headers(etag=old.headers["etag"])),
        412,
        "VERSION_MISMATCH",
    )
    body["items"][0]["category"] = "goal_draft"
    error(client.put(CONSENT, json=body, headers=headers()), 422, "VALIDATION_FAILED")
    queued = jobs(client)
    allow(client, "resource_mapping")
    allow(client, "resource_mapping", False)
    assert result(client, queued)["status"] == "queued"
    client.app.state.goal_provider = GoalProvider(model="different-model")
    assert not any(i["allowed"] for i in data(client.get(CONSENT))["extensions"])
    assert ready(config=client.app.state.goal_provider)
    assert result(client, queued)["status"] == "cancelled"


@pytest.mark.parametrize(
    "fields",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"base_url": "https://example.invalid"},
        {"secret": "invalid"},
        {"source_id": str(uuid4())},
        {"item_codes": ["io"]},
        {"text": "联系 sample@example.invalid"},
        {"text": "电话 123456789"},
        {"text": "参考 https://example.invalid"},
        {"text": "API_KEY=sample"},
    ],
)
def test_no_unconfirmed_private_or_unscoped_draft(client, ready, fields):
    allow(client)
    rejected = submit_job(client, {**JOURNAL, **fields})
    assert rejected.status_code == 422
    assert not data(client.get(HISTORY))["items"] and not ready()


def test_duplicate_queue_owner_csrf_etag_and_private_history(
    client, ready, temporary_learner, other_learner, admin
):
    allow(client)
    error(client.post(JOBS, json=JOURNAL), 400, "IDEMPOTENCY_KEY_REQUIRED")
    error(
        client.post(JOBS, json=JOURNAL, headers={**headers(), "X-CSRF-Token": "invalid"}),
        403,
        "CSRF_INVALID",
    )
    key = str(uuid4())
    response = submit_job(client, JOURNAL, key)
    first = data(response, 202)
    jid = first["id"]
    path = f"{JOBS}/{jid}"
    assert response.headers["location"] == path and response.headers["retry-after"] == "2"
    assert data(submit_job(client, JOURNAL, key), 202) == first and jobs(client) == jid
    error(submit_job(client, {**JOURNAL, "text": "其他"}, key), 409, "IDEMPOTENCY_MISMATCH")
    queued = data(client.get(HISTORY))
    assert queued["items"][0]["status"] == "queued" and queued["usage"]["accounted_tokens"] == 0
    assert ready(success) and not ready()
    found = client.get(path)
    job = data(found)
    assert job["result"]["activities"][0]["duration_min"] == 20
    assert data(submit_job(client, JOURNAL)) == job
    decision = {"version": job["version"], "decision": "accept"}
    error(
        client.post(
            path + "/decisions", json=decision, headers=headers(etag=response.headers["etag"])
        ),
        412,
        "VERSION_MISMATCH",
    )
    tag = headers(etag=found.headers["etag"])
    reviewed = data(client.post(path + "/decisions", json=decision, headers=tag))
    assert reviewed["decision"] == "accept"
    assert data(client.post(path + "/decisions", json=decision, headers=tag)) == reviewed
    entry = client.get(HISTORY)
    assert "读表" not in entry.text and "candidate" not in entry.text
    assert data(entry)["items"][0]["decision"] == "accept"
    assert data(entry)["usage"]["accounted_tokens"] == 150
    with admin.connect() as db:
        uid = {"uid": temporary_learner.id}
        assert (
            db.scalar(text("SELECT source_text FROM service_drafts WHERE user_id=:uid"), uid)
            is None
        )
        assert not db.scalar(text("SELECT count(*) FROM study_records WHERE user_id=:uid"), uid)
    login(client, other_learner)
    error(client.get(path), 404, "NOT_FOUND")
    error(client.post(path + "/decisions", json=decision, headers=tag), 404, "NOT_FOUND")
    assert not data(client.get(HISTORY))["items"]
    login(client, temporary_learner)
    allow(client, enabled=False)
    allow(client)
    assert result(client, jid)["result"] is None


@pytest.mark.parametrize("phase", ["queue", "connect", "sent"])
def test_withdrawal_fences_late_replies_and_preserves_usage(
    client, admin, ready, temporary_learner, phase
):
    allow(client)
    jid = jobs(client)
    calls = []

    def revoke():
        allow(client, allowed=False)
        allow(client)

    def stalled(_, before_post):
        if phase == "connect":
            revoke()
        before_post()
        calls.append(1)
        revoke()
        return REPLY

    if phase == "queue":
        revoke()
        assert not ready()
    else:
        assert ready(stalled)
    assert len(calls) == int(phase == "sent")
    assert result(client, jid)["result"] is None and result(client, jid)["status"] == "cancelled"
    with admin.connect() as db:
        rows = db.execute(
            text("""
            SELECT state,input_tokens,output_tokens FROM ai_calls WHERE user_id=:uid
        """),
            {"uid": temporary_learner.id},
        ).all()
        assert (
            rows
            == {"queue": [], "connect": [("cancelled", None, None)], "sent": [("stale", 120, 30)]}[
                phase
            ]
        )
        assert (
            db.scalar(
                text("SELECT source_text FROM service_drafts WHERE user_id=:uid"),
                {"uid": temporary_learner.id},
            )
            is None
        )


def test_old_job_receipt_cannot_show_results_after_reauthorization(
    client, ready, second_window, temporary_learner
):
    allow(client)
    command = headers(etag=consent_etag(client))
    original = data(client.post(JOBS, json=JOURNAL, headers=command), 202)["id"]
    allow(client, allowed=False)
    assert result(client, original)["status"] == "cancelled"
    target = reauthorize_elsewhere(client, second_window, temporary_learner, ["journal_extract"])
    current = jobs(second_window)
    assert ready(success, config=target)
    assert result(second_window, current)["status"] == "succeeded"
    error(client.get(f"{JOBS}/{original}"), 404, "NOT_FOUND")
    error(client.post(JOBS, json=JOURNAL, headers=command), 404, "NOT_FOUND")
    assert not ready(config=target) and data(client.get(HISTORY))["usage"]["calls"] == 1


def test_only_definitely_unsent_work_can_be_requeued_with_a_new_key(client, ready):
    allow(client)
    key = str(uuid4())
    jid = data(submit_job(client, JOURNAL, key), 202)["id"]

    def offline(_, before_post):
        raise ProviderFailure("AI_NOT_SENT")

    assert ready(offline)
    assert data(submit_job(client, JOURNAL, key))["status"] == "failed" and not ready()
    assert jobs(client) == jid
    assert ready(success)
    assert data(client.get(HISTORY))["usage"]["calls"] == 1


def test_invalid_model_result_does_not_escape_and_private_error_is_not_logged(
    client, ready, caplog
):
    allow(client)
    jid = jobs(client)

    def invalid(_, before_post):
        before_post()
        return Reply(
            REPLY.candidate.model_copy(update={"questions": ["https://example.invalid"]}), 100, 12
        )

    assert ready(invalid)
    rejected = result(client, jid)
    assert rejected["error_code"] == "AI_INVALID_OUTPUT" and rejected["result"] is None
    assert data(client.get(HISTORY))["usage"]["fallback_calls"] == 1
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 112
    assert "example.invalid" not in caplog.text and not ready()


def report_knowledge(client, description, **source):
    consent = client.get(CONSENT)
    body = {
        **source,
        "category": "knowledge",
        "description": description,
        "review_auth_rev": data(consent)["auth_rev"],
    }
    return data(
        client.post(reviews.ISSUES, json=body, headers=headers(etag=consent.headers["etag"])), 201
    )


@pytest.mark.parametrize("context", ["preset", "same_title_without_preset", "no_task"])
def test_review_topic_only_uses_owned_preset_and_never_includes_titles(
    client, temporary_learner, admin, monthly, run_review, context
):
    client.app.state.review_enabled = True
    reviews.permit(client)
    description = "为什么运行后得到空表？"
    if context == "no_task":
        record = data(
            post(
                client,
                study.RECORDS,
                {
                    "title": "不发送的私人记录标题",
                    "local_day": study.workspace(client)["week_start"],
                    "origin_key": str(uuid4()),
                },
            ),
            201,
        )
        issue = report_knowledge(client, description, record_id=record["id"])
    else:
        lesson = study.start(client, monthly["py.files"])
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE goals SET template_code=:template,title=:title WHERE user_id=:uid
            """),
                {
                    "uid": temporary_learner.id,
                    "template": "excel-monthly" if context == "preset" else None,
                    "title": "不发送的私人目标名称" if context == "preset" else "合并 Excel 月报",
                },
            )
        issue = report_knowledge(client, description, session_id=lesson["id"])
    assert issue["job_id"]
    sent = []

    def capture(draft, before_post):
        before_post()
        sent.append(draft.model_dump())
        return reviews.REPLY

    assert run_review(capture)
    expected = "Python 合并 Excel 月报" if context == "preset" else "自主学习练习"
    assert sent == [{"topic": expected, "description": description}]
    assert reviews.job(client, issue)["status"] == "succeeded"


def test_worker_rejects_range_endpoint_as_duration(client, ready):
    allow(client)
    jid = jobs(client, JOURNAL | {"text": "练习20至30分钟"})

    def cropped(_, before_post):
        before_post()
        item = ACTIVITY | {"label": "练习", "duration_min": 30, "evidence": "30分钟"}
        return Reply(Journal.model_validate({"activities": [item], "questions": []}), 100, 12)

    assert ready(cropped)
    job = result(client, jid)
    assert job["result"] is None and job["error_code"] == "AI_INVALID_OUTPUT"
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 112
    assert not ready()


def test_material_comparison_uses_only_reviewed_public_aliases(client, ready):
    allow(client, "resource_recommendation")
    rejected = COMPARE | {"item_codes": ["io", "non-existent"]}
    error(submit_job(client, rejected), 409, "SOURCE_CHANGED")
    jid = jobs(client, COMPARE)

    def compare(draft, before_post):
        before_post()
        payload = draft.payload()
        assert list(payload) == ["need", "materials"]
        assert [x["ref"] for x in payload["materials"]] == ["r1", "r2"]
        assert all(
            not {"item_code", "url", "revision"}.intersection(m) for m in payload["materials"]
        )
        return Reply(
            Recommendation.model_validate(
                {
                    "choices": [{"ref": "r2", "reason": "提供读取示例。"}],
                    "missing_topics": [],
                }
            ),
            54,
            16,
        )

    assert ready(compare)
    assert result(client, jid)["result"]["choices"][0]["item_code"] == "read-excel"
    bad = jobs(client, COMPARE | {"text": "只练习表头"})

    def wrong(_, before_post):
        before_post()
        return Reply(
            Recommendation.model_validate(
                {
                    "choices": [{"ref": "r4", "reason": "越界"}],
                    "missing_topics": [],
                }
            ),
            54,
            16,
        )

    assert ready(wrong) and result(client, bad)["error_code"] == "AI_INVALID_OUTPUT"


def test_public_review_requires_admin_and_is_not_publication(client, ready):
    allow(client, "resource_mapping")
    error(post(client, JOBS, {**OUTLINE, "public_review": True}), 403, "FORBIDDEN")


def test_admin_outline_keeps_unknown_terms_out_of_catalog(client, ready, operator, admin):
    allow(client, "resource_mapping")
    jid = jobs(client, {**OUTLINE, "public_review": True})
    with admin.connect() as db:
        before = db.scalar(text("SELECT count(*) FROM topics"))

    def outline(draft, before_post):
        before_post()
        ref = next(k for k, pair in draft.context.topics.items() if pair[0] == "py.read")
        return Reply(
            Mapping.model_validate(
                {
                    "chapters": [
                        {"title": "读取 Excel", "topic_refs": [ref], "unknown_topics": []},
                        {"title": "综合演练", "topic_refs": [], "unknown_topics": ["综合演练"]},
                    ],
                    "gaps": ["缺练习说明"],
                }
            ),
            89,
            29,
        )

    assert ready(outline)
    response = client.get(f"{JOBS}/{jid}")
    job = data(response)
    assert job["result"]["chapters"][0]["topic_codes"] == ["py.read"]
    assert job["result"]["chapters"][1]["unknown_topics"] == ["综合演练"]
    assert job["result"]["chapters"][1]["topic_codes"] == []
    assert job["decision"] is None
    chosen = data(
        client.post(
            f"{JOBS}/{jid}/decisions",
            headers=headers(etag=response.headers["etag"]),
            json={"version": job["version"], "decision": "accept"},
        )
    )
    assert (
        chosen["decision"] == "accept" and data(client.get(AUDIT))[0]["action"] == "mapping_review"
    )
    with admin.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM topics")) == before
        assert not db.scalar(
            text("SELECT count(*) FROM material_reviews WHERE submitted_by=:uid"),
            {"uid": operator.id},
        )


def test_switches_are_additional_gates_and_admin_input_is_allowlisted(client, ready, operator):
    first = client.get(ADMIN)
    original = data(first)
    assert not {"key", "secret", "base_url", "current_password"}.intersection(original)
    for field in ("model", "key", "base_url"):
        error(configure(client, operator, **{field: "untrusted"}), 422, "VALIDATION_FAILED")
    error(configure(client, operator, monthly_tokens=-1), 422, "VALIDATION_FAILED")
    error(configure(client, operator, input_price="1.20"), 422, "VALIDATION_FAILED")
    error(configure(client, operator, current_password="wrong"), 403, "FORBIDDEN")
    data(configure(client, operator, enabled=False))
    stale = {
        k: original[k]
        for k in ("enabled", "switches", "monthly_tokens", "input_price", "output_price")
    }
    stale["current_password"] = operator.password
    error(
        client.put(ADMIN, json=stale, headers=headers(etag=first.headers["etag"])),
        412,
        "VERSION_MISMATCH",
    )
    error(post(client, JOBS, JOURNAL), 503, "AI_DISABLED")
    data(configure(client, operator, enabled=True))
    error(post(client, JOBS, JOURNAL), 403, "CONSENT_REQUIRED")
    allow(client)
    jid = jobs(client)
    switches = original["switches"] | {"journal_extract": False}
    data(configure(client, operator, switches=switches))
    assert not data(client.get(CONSENT))["availability"]["journal_extract"]
    data(configure(client, operator, switches=original["switches"]))
    assert ready() and result(client, jid)["status"] == "cancelled"
    history = client.get(AUDIT)
    assert data(history)[0]["action"] == "settings"
    if operator.password in history.text or "current_password" in history.text:
        pytest.fail("管理审计不应含有口令", pytrace=False)


def test_safe_rotation_handoff_pauses_until_local_replacement(
    client, operator, tmp_path: Path, monkeypatch
):
    # Only random, non-provider test values in the isolated fixture directory.
    settings = replace(client.app.state.settings, environment="demo", directory=tmp_path)
    monkeypatch.setattr(client.app.state, "settings", settings)
    marker = tmp_path / "tongji_api_key"
    original, replacement = uuid4().hex, uuid4().hex
    marker.write_text(original, encoding="ascii")

    def rotate(step):
        before = client.get(ADMIN)
        return client.post(
            ADMIN + "/rotation",
            headers=headers(etag=before.headers["etag"]),
            json={"current_password": operator.password, "step": step},
        )

    assert data(rotate("start"))["rotation_pending"]
    error(rotate("finish"), 409, "STATE_CONFLICT")
    error(configure(client, operator, enabled=True), 409, "STATE_CONFLICT")
    incoming = tmp_path / "incoming"
    incoming.write_text(replacement, encoding="ascii")
    incoming.replace(marker)
    assert data(client.get(ADMIN))["rotation_changed"]
    done = data(rotate("finish"))
    assert not done["rotation_pending"] and not done["enabled"]
    events = data(client.get(AUDIT))
    if any(value in str((events, done)) for value in (original, replacement)):
        pytest.fail("轮换记录不得披露凭据内容", pytrace=False)
    assert [e["action"] for e in events[:2]] == [
        "rotation_finish",
        "rotation_start",
    ]


def switch_template(client, operator, old, new, reason):
    before = client.get(TEMPLATES)
    by_id = {p["id"]: p for p in data(before)}
    assert by_id[old]["active"] and by_id[old]["body"] != by_id[new]["body"]
    body = {
        "current_password": operator.password,
        "reason": reason,
        "expected_active_id": old,
    }
    tag = headers(etag=before.headers["etag"])
    path = TEMPLATES + "/" + new + "/activations"
    applied = data(client.post(path, headers=tag, json=body))
    assert data(client.post(path, headers=tag, json=body)) == applied
    assert any(p["id"] == new and p["active"] for p in applied)


def test_templates_selected_at_claim_snapshot_and_rollback(client, operator, ready):
    allow(client)
    observed = []

    def during_call(draft, before_post):
        before_post()
        observed.append(draft.version)
        if len(observed) == 1:
            switch_template(client, operator, "journal-2", "journal-1", "rollback")
        return REPLY

    jobs(client)
    switch_template(client, operator, "journal-1", "journal-2", "comparison")
    assert ready(during_call)
    jobs(client, JOURNAL | {"text": "今天读表20分钟"})
    assert ready(during_call)
    assert observed == ["journal-2", "journal-1"]
    first = data(client.get(HISTORY, params={"limit": 1}))
    second = data(client.get(HISTORY, params={"limit": 1, "cursor": first["next_cursor"]}))
    assert first["items"][0]["template_version"] == "journal-1"
    assert second["items"][0]["template_version"] == "journal-2" and second["next_cursor"] is None


def test_difficulty_three_truncation_billed_once_with_no_retry_or_text_retention(
    client, operator, run_review, monkeypatch, caplog
):
    client.app.state.review_enabled = True
    reviews.permit(client)
    record = data(
        post(
            client,
            study.RECORDS,
            {
                "title": "复习练习",
                "local_day": study.workspace(client)["week_start"],
                "origin_key": str(uuid4()),
            },
        ),
        201,
    )
    issue = report_knowledge(client, "怎样核对结果？", record_id=record["id"])
    switch_template(client, operator, "difficulty-1", "difficulty-3", "improvement")
    sent = []

    def limited(body, _secret, _config, *, before_post):
        before_post()
        sent.append(json.loads(body)["messages"][0]["content"])
        return json.dumps(
            {
                "choices": [
                    {"finish_reason": "length", "message": {"content": "synthetic-truncated"}}
                ],
                "usage": {"input_tokens": 164, "output_tokens": 800},
            }
        ).encode()

    monkeypatch.setattr(goal_provider, "_post", limited)

    def review(draft, before_post):
        return review_difficulty(draft, "synthetic-only", CONFIG, before_post=before_post)

    assert run_review(review)
    switch_template(client, operator, "difficulty-3", "difficulty-1", "rollback")
    job = reviews.job(client, issue)
    assert job["status"] == "failed" and job["result"] is None
    assert job["error_code"] == "AI_OUTPUT_LIMIT"
    repeated = client.post(
        goals.ANALYSE, json=reviews.submit(issue), headers=headers(etag=consent_etag(client))
    )
    assert data(repeated) == job and "Retry-After" not in repeated.headers
    assert not run_review(review) and sent == [PROMPTS["difficulty_review"]["difficulty-3"]]
    history = data(client.get(HISTORY))
    (entry,) = history["items"]
    assert entry["validation"] == "invalid" and entry["template_version"] == "difficulty-3"
    assert entry["error_code"] == "AI_OUTPUT_LIMIT"
    assert history["usage"]["accounted_tokens"] == 964 and history["usage"]["active"] == 0
    assert history["usage"]["errors"] == {"AI_OUTPUT_LIMIT": 1}
    assert "synthetic-truncated" not in str((job, history, caplog.text))


@pytest.mark.parametrize("transport_error", ["AI_TIMEOUT", "AI_UNAVAILABLE", None])
def test_withdrawal_after_send_preserves_fallback_count_on_settlement(
    client, operator, ready, transport_error
):
    allow(client)
    jid = jobs(client)

    def withdraw_after_send(_, before_post):
        before_post()
        allow(client, allowed=False)
        if transport_error:
            raise ProviderFailure(transport_error)
        # A successful late reply with missing usage also needs settlement.
        return replace(REPLY, input_tokens=None, output_tokens=None)

    assert ready(withdraw_after_send)
    filters = {"account_id": data(client.get(study.LOGIN))["account"]["id"]}
    expected_code = transport_error or "CONSENT_REQUIRED"
    expected_fallbacks = int(transport_error is not None)

    def check_usage(reconciled):
        report = data(client.get(USAGE, params=filters))
        history = data(client.get(HISTORY))
        for usage in (report["usage"], history["usage"]):
            assert usage["calls"] == 1 and usage["fallback_calls"] == expected_fallbacks
            assert usage["errors"] == {expected_code: 1}
        (item,) = history["items"]
        job = result(client, jid)
        assert item["job_id"] == jid and item["reconciled"] is reconciled
        assert item["validation"] == (
            "unchecked" if transport_error and not reconciled else "stale"
        )
        assert item["status"] == job["status"] == "cancelled"
        assert item["error_code"] == job["error_code"] == "CONSENT_REQUIRED"
        assert job["result"] is None and "读表" not in str((job, history, report))
        return report

    before = check_usage(False)
    (pending,) = before["pending"]
    assert pending["state"] == ("uncertain" if transport_error else "stale")
    assert pending["error_code"] == expected_code
    assert before["usage"]["active"] == int(transport_error is not None)
    assert before["usage"]["reserved_tokens"] > 0
    cid = pending["id"]
    body = {
        "current_password": operator.password,
        "confirmed_ended": True,
        "input_tokens": 120,
        "output_tokens": 30,
    }
    assert data(post(client, f"{API}/admin/ai-calls/{cid}/settlements", body)) == cid
    after = check_usage(True)
    assert after["pending"] == []
    assert after["usage"]["active"] == after["usage"]["reserved_tokens"] == 0
    assert after["usage"]["accounted_tokens"] == 150
    assert not ready()


def test_cost_snapshot_and_repeated_settlement_stay_in_original_month(
    client, admin, operator, ready
):
    data(configure(client, operator, input_price="1.5", output_price="3"))
    allow(client)
    jid = jobs(client)

    def timeout(_, before_post):
        before_post()
        raise ProviderFailure("AI_TIMEOUT")

    assert ready(timeout) and result(client, jid)["status"] == "needs_review"
    assert data(submit_job(client, JOURNAL))["id"] == jid and not ready()
    with admin.begin() as db:
        cid = db.scalar(
            text("""
            UPDATE ai_calls SET created_at='2025-02-28 15:59:59+00'
             WHERE user_id=:uid AND source_id=:id AND state='uncertain' RETURNING id
        """),
            {"uid": operator.id, "id": jid},
        )
        public = db.scalar(text("SELECT public_id FROM users WHERE id=:uid"), {"uid": operator.id})
    filters = {"month": "2025-02", "account_id": str(public)}
    summary = data(client.get(USAGE, params=filters))
    assert summary["global_active"] >= 1 and summary["usage"]["active"] == 1
    assert summary["usage"]["fallback_calls"] == 1
    assert summary["usage"]["reserved_tokens"] > 800 and summary["usage"]["estimated_cny"] is None
    data(configure(client, operator, input_price="20", output_price="25"))
    path = f"{API}/admin/ai-calls/{cid}/settlements"
    body = {
        "current_password": operator.password,
        "confirmed_ended": True,
        "input_tokens": 120,
        "output_tokens": 30,
    }
    error(post(client, path, body | {"confirmed_ended": False}), 422, "VALIDATION_FAILED")
    key = str(uuid4())
    assert data(post(client, path, body, key)) == data(post(client, path, body, key)) == str(cid)
    error(post(client, path, body), 409, "STATE_CONFLICT")
    settled = data(client.get(USAGE, params=filters))["usage"]
    assert settled["reserved_tokens"] == settled["active"] == 0
    assert settled["fallback_calls"] == 1
    assert settled["accounted_tokens"] == 150 and Decimal(settled["estimated_cny"]) == Decimal(
        "0.00027"
    )
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 0
    assert data(client.get(HISTORY))["items"][0]["reconciled"]
    assert not ready()


def test_six_simultaneous_jobs_share_five_slots_and_no_queue_charge(
    client, admin, ready, temporary_learner
):
    allow(client)
    ids = [jobs(client, JOURNAL | {"text": f"第{n}次读表20分钟"}) for n in range(6)]
    barrier = Barrier(6, timeout=15)
    release = Event()
    uid = {"uid": temporary_learner.id}

    def held(_, before_post):
        before_post()
        barrier.wait()
        assert release.wait(timeout=15)
        return REPLY

    with ThreadPoolExecutor(max_workers=5) as pool:
        try:
            futures = [pool.submit(ready, held) for _ in range(5)]
            barrier.wait()
            assert not ready()
            assert result(client, ids[5])["status"] == "queued"
            with admin.connect() as db:
                assert (
                    db.scalar(
                        text(
                            "SELECT count(*) FROM ai_calls WHERE user_id=:uid AND state='running'"
                        ),
                        uid,
                    )
                    == 5
                )
            assert data(client.get(HISTORY))["usage"]["calls"] == 5
        finally:
            release.set()
        assert all(f.result() for f in futures)
    assert ready(success) and not ready()
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 900


def test_budget_exhaustion_is_local_and_can_retry_without_a_prior_send(client, operator, ready):
    allow(client)
    jid = jobs(client)
    data(configure(client, operator, monthly_tokens=0))
    assert ready() and result(client, jid)["error_code"] == "AI_BUDGET_EXHAUSTED"
    assert data(client.get(HISTORY))["usage"]["calls"] == 0
    assert client.get(API + "/workspace").status_code == 200
    assert (
        client.post(API + "/goal-previews", json={"template_id": "excel-monthly"}).status_code
        == 200
    )
    data(configure(client, operator, monthly_tokens=20000000))
    assert jobs(client) == jid and ready(success)


@pytest.mark.parametrize("phase", ["before", "after"])
def test_recovery_fences_old_workers_before_and_after_send(
    client, ready, admin, temporary_learner, phase
):
    allow(client)
    jid = jobs(client)

    def stalled(_, before_post):
        if phase == "after":
            before_post()
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE service_drafts SET started_at=now()-interval '5 minutes'
                WHERE id=:id AND user_id=:uid AND status='running'
            """),
                {"id": jid, "uid": temporary_learner.id},
            )
        assert ready()
        if phase == "before":
            before_post()
            pytest.fail("已失效的工作进程不能发送")
        return REPLY

    assert ready(stalled) and not ready()
    job = result(client, jid)
    assert job["result"] is None and job["error_code"] == "WORKER_INTERRUPTED"
    assert job["status"] == ("failed" if phase == "before" else "needs_review")
    assert data(client.get(HISTORY))["usage"]["calls"] == int(phase == "after")


@pytest.mark.parametrize("sent", [False, True])
def test_abandoned_goal_is_recovered_once_and_old_callback_cannot_finish(
    client, source, admin, temporary_learner, sent
):
    engine = client.app.state.engine
    uid = {"uid": temporary_learner.id}
    callbacks = []
    reports = []

    def stalled(_, before_post):
        callbacks.append(before_post)
        if sent:
            before_post()
        with engine.begin() as db:
            reports.append(maintain(db))
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE ai_calls SET created_at=created_at-interval '5 minutes',
                       started_at=started_at-interval '5 minutes'
                 WHERE user_id=:uid AND purpose='goal_parse'
            """),
                uid,
            )
        with engine.begin() as db:
            reports.append(maintain(db))
            reports.append(maintain(db))
        if not sent:
            before_post()
            pytest.fail("中断回收后不能继续发送")
        return goals.RESPONSE

    client.app.state.goal_parser = stalled
    goals.permit(client)
    consent = consent_etag(client)
    original = headers(etag=consent)
    first = client.post(goals.ANALYSE, json=source, headers=original)
    if sent:
        error(first, 409, "SOURCE_CHANGED")
    else:
        error(first, 503, "AI_NOT_SENT")
    assert reports == [
        Maintenance(0, 0, 0),
        Maintenance(0, int(not sent), int(sent)),
        Maintenance(0, 0, 0),
    ]
    with admin.connect() as db:
        row = db.execute(
            text("""
            SELECT state,error_code,finished_at IS NULL AS pending,
                   reserved_tokens,input_tokens,output_tokens
              FROM ai_calls WHERE user_id=:uid
        """),
            uid,
        ).one()
        assert row.state == ("uncertain" if sent else "cancelled")
        assert row.error_code == "WORKER_INTERRUPTED" and row.pending == sent
        assert row.reserved_tokens > 0 and row.input_tokens is row.output_tokens is None
        assert db.scalar(text("SELECT candidate FROM edit_drafts WHERE user_id=:uid"), uid) is None
    client.app.state.goal_parser = forbidden
    error(client.post(goals.ANALYSE, json=source, headers=original), 503, "AI_UNAVAILABLE")
    if sent:
        error(
            client.post(goals.ANALYSE, json=source, headers=headers(etag=consent)),
            503,
            "AI_UNAVAILABLE",
        )
    else:

        def retry(_, before_post):
            # The same id is now reserved again. An old callback must not claim it.
            with pytest.raises(ProviderFailure, match="AI_NOT_SENT"):
                callbacks[0]()
            before_post()
            return goals.RESPONSE

        client.app.state.goal_parser = retry
        assert (
            client.post(goals.ANALYSE, json=source, headers=headers(etag=consent)).status_code
            == 200
        )
    assert len(callbacks) == 1


def test_recovery_skips_recent_send_locked_reservation_and_other_purposes(
    client, admin, temporary_learner
):
    uid = {"uid": temporary_learner.id}
    with admin.begin() as db:
        db.execute(
            text("""
            INSERT INTO ai_calls (user_id,purpose,source_id,source_version,auth_rev,model,
                                  template_version,reserved_tokens,state,created_at,started_at)
            VALUES
             (:uid,'goal_parse',gen_random_uuid(),1,1,'offline','goal-1',100,'reserved',now()-interval '5 minutes',NULL),
             (:uid,'goal_parse',gen_random_uuid(),1,1,'offline','goal-1',100,'reserved',now()-interval '35 seconds',NULL),
             (:uid,'goal_parse',gen_random_uuid(),1,1,'offline','goal-1',100,'running',now()-interval '5 minutes',now()),
             (:uid,'difficulty_review',gen_random_uuid(),1,1,'offline','review-1',100,'reserved',now()-interval '5 minutes',NULL)
        """),
            uid,
        )
    engine = client.app.state.engine
    with admin.begin() as writer:
        writer.execute(
            text("""
            SELECT id FROM ai_calls WHERE user_id=:uid AND purpose='goal_parse'
               AND state='reserved' ORDER BY created_at LIMIT 1 FOR UPDATE
        """),
            uid,
        ).one()
        with engine.begin() as db:
            db.execute(text("SET LOCAL lock_timeout='1s'"))
            assert maintain(db) == Maintenance(0, 0, 0)
    with engine.begin() as db:
        assert maintain(db) == Maintenance(0, 1, 0)
        active = db.execute(
            text("""
            SELECT purpose,state FROM ai_calls WHERE user_id=:uid AND state<>'cancelled'
             ORDER BY purpose,state
        """),
            uid,
        ).all()
        assert active == [
            ("difficulty_review", "reserved"),
            ("goal_parse", "reserved"),
            ("goal_parse", "running"),
        ]


def test_offline_maintenance_clears_expired_queue_and_candidate_only(
    client, admin, ready, temporary_learner, monkeypatch
):
    allow(client)
    done = jobs(client)
    assert ready(success)
    overdue = jobs(client, JOURNAL | {"text": "整理笔记15分钟"})
    fresh = jobs(client, JOURNAL | {"text": "复习10分钟"})
    params = {"uid": temporary_learner.id, "done": done, "overdue": overdue}
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE service_drafts SET expires_at=now()-interval '1 second'
             WHERE user_id=:uid AND id IN (:done,:overdue)
        """),
            params,
        )
    monkeypatch.setattr(service_policy, "deployed", forbidden)
    with client.app.state.engine.begin() as db:
        assert maintain(db) == Maintenance(2, 0, 0)
        assert maintain(db) == Maintenance(0, 0, 0)
        rows = db.execute(
            text("""
            SELECT id,status,source_text IS NULL AS erased,candidate IS NULL AS hidden,
                   finished_at IS NOT NULL AS ended
              FROM service_drafts WHERE user_id=:uid
        """),
            params,
        ).all()
        assert {str(r.id): tuple(r)[1:] for r in rows} == {
            done: ("stale", True, True, True),
            overdue: ("stale", True, True, True),
            fresh: ("queued", False, True, False),
        }


def test_expiry_during_send_erases_text_and_keeps_settlement(
    client, admin, ready, temporary_learner
):
    allow(client)
    jid = jobs(client)
    params = {"uid": temporary_learner.id, "id": jid}

    def during_send(_, before_post):
        before_post()
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE service_drafts SET expires_at=now()-interval '1 second'
                 WHERE user_id=:uid AND id=:id
            """),
                params,
            )
        with client.app.state.engine.begin() as db:
            assert maintain(db) == Maintenance(1, 0, 0)
            assert db.scalar(
                text("""
                SELECT status='running' AND source_text IS NULL AND candidate IS NULL
                  FROM service_drafts WHERE user_id=:uid AND id=:id
            """),
                params,
            )
        return REPLY

    assert ready(during_send)
    job = result(client, jid)
    assert job["status"] == "stale" and job["result"] is None
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 150


@pytest.mark.parametrize("loss,choice", [("revoked", "create"), ("expired", "ignore")])
def test_partial_journal_after_ai_loss_is_local_review_only(
    client, admin, ready, temporary_learner, loss, choice
):
    allow(client)
    day = study.workspace(client)["week_start"]
    body = "我复习了20分钟。又练习了8分钟。"
    entry = journals.journal(client, day, body)
    jid = jobs(client, JOURNAL | {"text": body})

    def two_activities(_, before_post):
        before_post()
        # Deliberately reverse the order relative to the local extraction.
        activities = [
            ACTIVITY | {"label": "模型专用标签", "evidence": "又练习了8分钟", "duration_min": 8},
            ACTIVITY | {"label": "复习", "evidence": "我复习了20分钟"},
        ]
        return Reply(Journal.model_validate({"activities": activities, "questions": []}), 120, 30)

    assert ready(two_activities)
    job = client.get(f"{JOBS}/{jid}")
    accepted = client.post(
        f"{JOBS}/{jid}/decisions",
        headers=headers(etag=job.headers["etag"]),
        json={"decision": "accept", "version": data(job)["version"]},
    )
    assert data(accepted)["decision"] == "accept"
    original = data(journals.extract(client, entry, use_accepted=True))
    first, second = original["items"]
    path = f"{journals.JOURNALS}/{entry['id']}/extraction-decisions"
    item = {"item_id": first["item_id"], "decision": choice}
    if choice == "create":
        item["activity"] = {"local_day": day, "title": "已核对的练习", "duration_sec": 480}
    receipt = data(post(client, path, journals.decisions(original, item)))
    local = data(journals.extract(client, entry))
    assert local["decisions"] == receipt["items"]
    assert data(journals.extract(client, entry, use_accepted=True)) == {
        **original,
        "decisions": receipt["items"],
    }
    if loss == "revoked":
        allow(client, allowed=False)
    else:
        with admin.begin() as db:
            db.execute(
                text("UPDATE service_drafts SET expires_at=now() WHERE user_id=:uid AND id=:id"),
                {"uid": temporary_learner.id, "id": jid},
            )
    assert result(client, jid)["result"] is None
    error(journals.extract(client, entry, service_job_id=jid), 409, "SOURCE_CHANGED")
    error(journals.extract(client, entry, confirmed=False), 403, "CONSENT_REQUIRED")
    assert local == data(journals.extract(client, entry))
    assert local["service_job_id"] is None and "模型专用标签" not in str(local)
    assert [row["duration_sec"] for row in local["items"]] == [1200, 480]
    for row in (second, local["items"][0]):
        command = journals.decisions(local, {"item_id": row["item_id"], "decision": "ignore"})
        error(post(client, path, command), 409, "SOURCE_CHANGED")
    current = data(client.get(f"{journals.JOURNALS}/{entry['id']}"))
    assert current["record_ids"] == receipt["created"]
    assert data(client.get(study.STATS))["duration_sec"] == (480 if choice == "create" else 0)
    assert not ready()
    assert local == data(journals.extract(client, entry))


def test_expired_candidate_hidden_and_draft_cleared(client, admin, ready, temporary_learner):
    allow(client)
    jid = jobs(client)
    assert ready(success)
    old = client.get(f"{JOBS}/{jid}")
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE service_drafts SET expires_at=now()-interval '1 second' WHERE user_id=:uid AND id=:id
        """),
            {"uid": temporary_learner.id, "id": jid},
        )
    assert result(client, jid)["result"] is None
    response = client.post(
        f"{JOBS}/{jid}/decisions",
        headers=headers(etag=old.headers["etag"]),
        json={"decision": "accept", "version": data(old)["version"]},
    )
    error(response, 409, "SOURCE_CHANGED")
    assert not ready()
    with admin.connect() as db:
        assert db.scalar(
            text("SELECT candidate IS NULL FROM service_drafts WHERE id=:id"), {"id": jid}
        )


def test_changed_deployment_does_not_inherit_quote_or_consent(client, operator, ready):
    data(configure(client, operator, input_price="2", output_price="3"))
    allow(client)
    changed = GoalProvider(model="another-validated-model")
    client.app.state.goal_provider = changed
    assert data(client.get(ADMIN))["input_price"] is None
    error(post(client, JOBS, JOURNAL), 403, "CONSENT_REQUIRED")
    allow(client)
    jobs(client)
    assert ready(success, config=changed)
    usage = data(client.get(HISTORY))["usage"]
    assert usage["estimated_cny"] is None and usage["unpriced"] == 1
    assert usage["fallback_calls"] == 0


@pytest.mark.parametrize("phase", ["before", "after"])
def test_source_changes_fence_dispatch_and_result(client, ready, admin, temporary_learner, phase):
    allow(client)
    jid = jobs(client)
    sent = []

    def change_source(_, before_post):
        if phase == "after":
            before_post()
            sent.append(1)
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE service_drafts SET context_tag='changed' WHERE user_id=:uid AND id=:id
            """),
                {"uid": temporary_learner.id, "id": jid},
            )
        if phase == "before":
            before_post()
            pytest.fail("已变化的资料不应发送")
        return REPLY

    assert ready(change_source)
    saved = result(client, jid)
    assert saved["result"] is None and saved["error_code"] == "SOURCE_CHANGED"
    assert len(sent) == int(phase == "after")
    assert data(client.get(HISTORY))["usage"]["accounted_tokens"] == 150 * len(sent)
