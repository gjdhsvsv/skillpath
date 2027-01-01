"""M5 with temporary learners, real transactions and in-process synthetic reviewers."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import conftest
import pytest
import test_analyses as goals
import test_study as study
from sqlalchemy import text
from test_study import API, RECORDS, data, error, finish, headers, login, post, start

from app import analyses, worker
from app.config import GoalProvider
from app.goal_provider import ProviderFailure
from app.review_provider import ReviewCandidate, Reviewed, ReviewInput

d04 = study.d04
other_learner = conftest.temporary_learner
reopened = conftest.client
source = goals.source
ISSUES = f"{API}/difficulties"
TEXT = "筛选门店后金额列为什么不见了？"
ANSWER = {
    "possible_cause": "可能只选中了门店列。",
    "next_action": "检查筛选前的列名。",
    "check": "核对金额列是否还在。",
}
REPLY = Reviewed(ReviewCandidate(**ANSWER), 120, 36)
TARGET = GoalProvider()


def success(_, before_post):
    before_post()
    return REPLY


def forbidden(*_):
    pytest.fail("本次不应调用适配器")


@pytest.fixture
def run(client, temporary_learner):
    def once(reviewer=forbidden, *, config=TARGET, app=client.app, **options):
        engine = app.state.engine
        # run_once consumes a shared queue. Never drain another test's work.
        with engine.connect() as db:
            assert not db.scalar(
                text("""SELECT EXISTS(SELECT FROM review_jobs
                         WHERE user_id<>:uid AND status IN ('queued','running'))"""),
                {"uid": temporary_learner.id},
            ), "测试库有其他用户的未完成作业，停止领取"
        return worker.run_once(engine, config, reviewer, **options)

    return once


@pytest.fixture
def calls(admin, temporary_learner):
    def ledger():
        with admin.connect() as db:
            return db.execute(
                text("""SELECT state,input_tokens,output_tokens FROM ai_calls
                        WHERE user_id=:uid AND purpose='difficulty_review' ORDER BY created_at"""),
                {"uid": temporary_learner.id},
            ).all()

    return ledger


def permit(client, allowed=True):
    tag = client.get(goals.CONSENTS).headers["etag"]
    item = {"purpose": "difficulty_review", "category": "difficulty", "allowed": allowed}
    body = {"ai_enabled": True, "items": [item]}
    return data(client.put(goals.CONSENTS, headers={"If-Match": tag}, json=body))


def report(client, session, description: str | None = TEXT, category="knowledge", key=None):
    body = {"session_id": session["id"], "category": category, "description": description}
    body["review_auth_rev"] = data(client.get(goals.CONSENTS))["auth_rev"]
    return data(post(client, ISSUES, body, key), 201)


def submit(issue):
    return {
        "purpose": "difficulty_review",
        "source_ref": {"kind": "difficulty", "id": issue["id"]},
        "source_version": issue["source_version"],
    }


def change(client, issue, **body):
    path = f"{ISSUES}/{issue['id']}"
    auth = headers(etag=issue["etag"])
    saved = data(client.patch(path, json=body, headers=auth))
    if "record_id" in body:
        assert data(client.patch(path, json=body, headers=auth)) == saved
    return saved


def path(issue):
    return f"{API}/jobs/{issue['job_id']}"


def job(client, issue):
    return data(client.get(path(issue)))


@pytest.fixture
def lesson(client, d04):
    return start(client, d04["筛选数据"])


@pytest.fixture
def queued(client, lesson):
    client.app.state.review_enabled = True
    permit(client)
    issue = report(client, lesson)
    assert issue["job_id"] and issue["advice"]
    return issue


def test_no_keys_and_independent_consent_switches(client, lesson, run, calls):
    prefs = data(client.get(goals.CONSENTS))
    assert not prefs["available"] and not prefs["review_available"]
    assert prefs["items"] == [
        {"purpose": "goal_parse", "category": "goal_draft", "allowed": False},
        {"purpose": "difficulty_review", "category": "difficulty", "allowed": False},
    ]
    assert worker.configured_reviewer(client.app.state.settings, TARGET) is None
    local = report(client, lesson)
    assert local["job_id"] is None and local["advice"]
    error(post(client, goals.ANALYSE, submit(local)), 503, "AI_DISABLED")
    client.app.state.review_enabled = True
    prefs = data(goals.permit(client))
    assert prefs["review_available"] and not prefs["available"]
    assert report(client, lesson)["job_id"] is None
    error(post(client, goals.ANALYSE, submit(local)), 403, "CONSENT_REQUIRED")
    assert all(item["allowed"] for item in permit(client)["items"])
    assert data(goals.permit(client, allowed=False))["items"][1]["allowed"]
    old = report(client, lesson)
    off = data(goals.permit(client, enabled=False, allowed=False))
    assert not off["ai_enabled"] and not off["items"][1]["allowed"]
    assert report(client, lesson)["job_id"] is None
    permit(client)
    assert run() and not run() and not calls()
    assert job(client, old)["status"] == "cancelled"
    error(post(client, goals.ANALYSE, submit(old)), 409, "SOURCE_CHANGED")
    assert report(client, lesson)["job_id"] and run(success)


def test_ineligible_reports_keep_local_advice_and_do_not_queue(client, lesson, run, calls):
    client.app.state.review_enabled = True
    permit(client)
    for category, description, code in (
        ("environment", "电脑不在身边", "VALIDATION_FAILED"),
        ("knowledge", None, "VALIDATION_FAILED"),
        ("knowledge", "  ", "VALIDATION_FAILED"),
        ("knowledge", "联系 sample@example.invalid 核对", "PRIVATE_INPUT"),
        ("knowledge", "学号 12345678", "PRIVATE_INPUT"),
    ):
        issue = report(client, lesson, description, category)
        assert issue["job_id"] is None and issue["advice"]
        error(post(client, goals.ANALYSE, submit(issue)), 422, code)
    assert not run() and not calls()
    assert finish(client, lesson, "partial", duration_sec=180)["duration_sec"] == 180


def test_review_auth_rev_preserves_local_or_stale_feedback_after_regrant(
    client, lesson, run, calls
):
    client.app.state.review_enabled = True
    old = permit(client)["auth_rev"]
    permit(client, False)
    current = permit(client)["auth_rev"]
    assert current > old > 0
    body = {"session_id": lesson["id"], "category": "knowledge", "description": TEXT}
    for revision in (0, old, current + 1):
        key = str(uuid4())
        request = {**body, "review_auth_rev": revision}
        local = data(post(client, ISSUES, request, key), 201)
        assert local["job_id"] is None and local["advice"] and local["description"] == TEXT
        assert data(client.get(f"{ISSUES}/{local['id']}")) == local
        for retry in (request, {**body, "review_auth_rev": current}, body):
            replay = post(client, ISSUES, retry, key)
            assert data(replay, 201) == local and replay.headers["Idempotency-Replayed"] == "true"
        changed = {**request, "description": "筛选后有一行金额不一致。"}
        error(post(client, ISSUES, changed, key), 409, "IDEMPOTENCY_MISMATCH")
    assert not run() and not calls()
    local = data(post(client, ISSUES, body), 201)
    assert local["job_id"] is None and local["advice"] and not run()
    issue = data(post(client, ISSUES, {**body, "review_auth_rev": current}), 201)
    assert issue["job_id"] and job(client, issue)["status"] == "queued"
    assert run(success) and len(calls()) == 1 and not run()
    for invalid in (-1, True, 1.0, str(current), None):
        error(post(client, ISSUES, {**body, "review_auth_rev": invalid}), 422, "VALIDATION_FAILED")


def test_mixed_categories_remain_local_even_on_explicit_submit(client, lesson, run, calls):
    client.app.state.review_enabled = True
    body = {
        "session_id": lesson["id"],
        "category": "knowledge",
        "categories": ["knowledge", "condition"],
        "description": TEXT,
        "review_auth_rev": permit(client)["auth_rev"],
    }
    issue = data(post(client, ISSUES, body), 201)
    assert not issue["job_id"] and issue["advice"]
    error(post(client, goals.ANALYSE, submit(issue)), 422, "VALIDATION_FAILED")
    assert not run() and not calls()


def test_manual_review_requires_the_displayed_consent(client, lesson, run, calls):
    client.app.state.review_enabled = True
    local = report(client, lesson)
    permit(client)
    old = client.get(goals.CONSENTS).headers["etag"]
    permit(client, False)
    permit(client)
    for tag, status, code in ((None, 428, "PRECONDITION_REQUIRED"), (old, 412, "VERSION_MISMATCH")):
        response = client.post(goals.ANALYSE, json=submit(local), headers=headers(etag=tag))
        error(response, status, code)
    assert not run() and not calls()
    assert data(post(client, goals.ANALYSE, submit(local)), 202)["status"] == "queued"
    assert run(success) and len(calls()) == 1


def test_manual_and_automatic_submission_deduplicate_by_source(client, lesson, run, calls):
    client.app.state.review_enabled = True
    local = report(client, lesson)
    permit(client)
    assert not run()
    body = submit(local)
    study.check_write_guards(client, goals.ANALYSE, body)
    error(post(client, goals.ANALYSE, {**body, "source_version": 99}), 409, "SOURCE_CHANGED")
    key = str(uuid4())
    first = data(post(client, goals.ANALYSE, body, key), 202)
    assert first["status"] == "queued" and first["source_id"] == local["id"]
    assert first["source_version"] == local["source_version"] and first["result"] is None
    assert data(post(client, goals.ANALYSE, body, key), 202) == first
    assert data(post(client, goals.ANALYSE, body), 202) == first
    assert data(client.get(f"{ISSUES}/{local['id']}"))["job_id"] == first["id"]
    key = str(uuid4())
    auto = report(client, lesson, key=key)
    assert report(client, lesson, key=key) == auto
    assert data(post(client, goals.ANALYSE, submit(auto)), 202)["id"] == auto["job_id"]
    assert auto["job_id"] != first["id"]
    assert run(success) and len(calls()) == 1
    assert run(success) and not run() and len(calls()) == 2


@pytest.mark.parametrize("phase", ["queued", "running"])
def test_it14_link_does_not_invalidate_or_duplicate_review(
    client, lesson, queued, phase, run, calls
):
    record = finish(client, lesson, "partial", duration_sec=300, note="不应发送的个人笔记")
    seen = []

    def link():
        linked = change(client, queued, record_id=record["id"])
        assert linked["record_id"] == record["id"]
        assert linked["version"] == queued["version"] + 1
        assert linked["source_version"] == queued["source_version"]
        assert linked["job_id"] == queued["job_id"]
        current = data(post(client, goals.ANALYSE, submit(linked)), 202)
        assert current["id"] == linked["job_id"] and current["status"] == phase

    def reviewer(value, before_post):
        before_post()
        seen.append(value.model_dump())
        if phase == "running":
            link()
        return REPLY

    if phase == "queued":
        link()
    assert run(reviewer) and not run()
    assert seen == [ReviewInput(topic="自主学习练习", description=TEXT).model_dump()]
    done = job(client, queued)
    assert done["status"] == "succeeded" and done["result"] == ANSWER
    assert done["source_version"] == queued["source_version"] and done["error_code"] is None
    assert data(client.get(f"{RECORDS}/{record['id']}")) == record
    assert calls() == [("succeeded", 120, 36)]


@pytest.mark.parametrize("decision", ["accept", "reject"])
def test_decide_once_edit_only_on_accept_without_changing_study(client, queued, run, decision):
    url = path(queued) + "/decisions"
    initial = {"version": job(client, queued)["version"], "decision": decision}
    error(post(client, url, initial), 409, "STATE_CONFLICT")
    assert run(success)
    candidate = job(client, queued)
    assert candidate["result"] == ANSWER and candidate["decision"] is None
    error(post(client, url, initial), 409, "STATE_CONFLICT")
    body = {"version": candidate["version"], "decision": decision}
    study.check_write_guards(client, url, body)
    action = "只选两行样例重新筛选。"
    edit = {**body, "next_action": action}
    if decision == "reject":
        error(post(client, url, edit), 422, "VALIDATION_FAILED")
    else:
        body = edit
    key = str(uuid4())
    chosen = data(post(client, url, body, key))
    assert chosen["decision"] == decision and chosen["version"] == candidate["version"] + 1
    assert chosen["chosen_action"] == body.get("next_action")
    assert chosen["result"] is None and data(post(client, url, body, key)) == chosen
    error(post(client, url, body), 409, "STATE_CONFLICT")
    assert job(client, queued) == data(post(client, goals.ANALYSE, submit(queued))) == chosen
    saved = data(client.get(f"{ISSUES}/{queued['id']}"))
    assert saved["state"] == "open" and saved["advice"] and not saved["reviewed"]
    assert data(client.get(f"{study.SESSIONS}/{queued['session_id']}"))["state"] == "running"
    permit(client, False)
    replay = data(post(client, url, body, key))
    assert replay["result"] is None and replay["chosen_action"] is None
    assert not run()


def invalidate(client, issue, reason):
    if reason == "revoke":
        permit(client, False)
    elif reason == "resolve":
        closed = change(client, issue, state="resolved")
        assert closed["source_version"] == issue["source_version"] + 1
    elif reason == "disabled":
        client.app.state.review_enabled = False
    else:
        client.app.state.goal_provider = GoalProvider(model="different-model")


@pytest.mark.parametrize("reason", ["revoke", "resolve"])
@pytest.mark.parametrize("phase", ["queued", "connecting", "sent"])
def test_invalidated_before_claim_send_or_writeback(client, queued, run, calls, phase, reason):
    sent = []

    def reviewer(_, before_post):
        if phase == "connecting":
            invalidate(client, queued, reason)
        before_post()
        sent.append(True)
        invalidate(client, queued, reason)
        return REPLY

    if phase == "queued":
        invalidate(client, queued, reason)
        assert run()
    else:
        assert run(reviewer)
    assert len(sent) == int(phase == "sent")
    assert [row.state for row in calls()] == {
        "queued": [],
        "connecting": ["cancelled"],
        "sent": ["stale"],
    }[phase]
    saved = job(client, queued)
    assert saved["status"] == ("cancelled" if reason == "revoke" else "stale")
    assert saved["result"] is None and saved["chosen_action"] is None and not run()


def test_outdated_process_leaves_work_for_restarted_worker(client, queued, run, calls):
    changed = GoalProvider(monthly_tokens=50_000)
    assert not run(current_config=lambda: changed)
    assert job(client, queued)["status"] == "queued" and not calls()
    assert run(success, config=changed, current_config=lambda: changed)
    assert job(client, queued)["result"] == ANSWER


def test_changed_worker_target_cannot_claim_old_permission(client, queued, run, calls):
    assert run(config=GoalProvider(model="different-model"))
    assert job(client, queued)["status"] == "cancelled" and not calls()
    assert not run(success)


@pytest.mark.parametrize(
    "replacement", [None, GoalProvider(model="other-model")], ids=["off", "changed"]
)
def test_config_changed_in_flight_discards_reply_even_after_restore(
    client, queued, run, calls, replacement
):
    def reviewer(_, before_post):
        before_post()
        client.app.state.goal_provider = replacement
        return REPLY

    assert run(reviewer, current_config=lambda: client.app.state.goal_provider)
    assert client.app.state.goal_provider is replacement
    client.app.state.goal_provider = TARGET
    saved = job(client, queued)
    assert saved["status"] in {"cancelled", "stale"} and saved["result"] is None
    assert calls() == [("stale", 120, 36)]
    assert data(post(client, goals.ANALYSE, submit(queued))) == saved
    choice = {"version": saved["version"], "decision": "accept"}
    error(post(client, path(queued) + "/decisions", choice), 409, "STATE_CONFLICT")
    assert not run()


@pytest.mark.parametrize(
    "reason,status,code",
    [
        ("revoke", 403, "CONSENT_REQUIRED"),
        ("resolve", 409, "SOURCE_CHANGED"),
        ("config", 503, "AI_DISABLED"),
        ("disabled", 503, "AI_DISABLED"),
    ],
)
def test_hidden_candidate_cannot_be_read_replayed_or_accepted(
    client, queued, run, reason, status, code
):
    original = goals.analysis_key(client)
    request = dict(json=submit(queued), headers=original)
    assert data(client.post(goals.ANALYSE, **request), 202) == job(client, queued)
    assert run(success)
    done = job(client, queued)
    assert done["result"] == ANSWER
    invalidate(client, queued, reason)
    hidden = job(client, queued)
    assert hidden["result"] is None and hidden["error_code"] == code
    assert data(client.post(goals.ANALYSE, **request)) == hidden
    choice = {"version": done["version"], "decision": "accept"}
    error(post(client, path(queued) + "/decisions", choice), status, code)
    if reason == "revoke":
        permit(client)
        assert job(client, queued)["result"] is None
    assert not run()


def test_other_learner_cannot_read_submit_or_decide(
    client, queued, run, other_learner, temporary_learner
):
    assert run(success)
    original = job(client, queued)
    old_token = client.headers["X-CSRF-Token"]
    login(client, other_learner)
    permit(client)
    error(client.get(path(queued)), 404, "NOT_FOUND")
    error(post(client, goals.ANALYSE, submit(queued)), 404, "NOT_FOUND")
    decision = {"version": original["version"], "decision": "reject"}
    error(post(client, path(queued) + "/decisions", decision), 404, "NOT_FOUND")
    error(client.get(path(queued), headers={"X-CSRF-Token": old_token}), 403, "CSRF_INVALID")
    login(client, temporary_learner)
    assert job(client, queued) == original and original["result"] == ANSWER


def test_two_workers_one_send_across_app_instances(
    client, queued, run, calls, reopened, temporary_learner
):
    reopened.app.state.review_enabled = True
    login(reopened, temporary_learner)
    assert job(reopened, queued)["status"] == "queued"
    ready = Barrier(2, timeout=5)
    sent = []

    def reviewer(value, before_post):
        before_post()
        sent.append(value.description)
        return REPLY

    def claim(app):
        ready.wait()
        return run(reviewer, app=app)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, [client.app, reopened.app])) == [False, True]
    assert sent == [TEXT] and calls() == [("succeeded", 120, 36)]
    assert job(client, queued) == job(reopened, queued)
    assert job(reopened, queued)["result"] == ANSWER


@pytest.mark.parametrize("sent", [False, True])
def test_restart_fences_interrupted_worker_before_and_after_send(
    client, queued, run, calls, reopened, temporary_learner, admin, sent
):
    # Simulate a stalled worker resuming after a fresh process recovered its job.
    events = []

    def stalled(_, before_post):
        if sent:
            before_post()
            events.append("sent")
        with admin.begin() as db:
            expired = db.execute(
                text("""UPDATE review_jobs SET started_at=now()-interval '5 minutes'
                        WHERE user_id=:uid AND id=:job AND status='running'"""),
                {"uid": temporary_learner.id, "job": queued["job_id"]},
            )
            assert expired.rowcount == 1
        assert run(app=reopened.app)
        events.append("recovered")
        if not sent:
            before_post()
            pytest.fail("失效的领取者仍能发送")
        return REPLY

    assert run(stalled) and not run(app=reopened.app)
    assert events == (["sent", "recovered"] if sent else ["recovered"])
    saved = job(client, queued)
    assert saved["status"] == ("needs_review" if sent else "failed")
    assert saved["error_code"] == "WORKER_INTERRUPTED" and saved["result"] is None
    assert [row.state for row in calls()] == ["uncertain" if sent else "cancelled"]


def test_confirmed_not_sent_after_final_check_releases_reservation(client, queued, run, calls):
    def unsent(_, before_post):
        before_post()
        raise ProviderFailure("AI_NOT_SENT")

    assert run(unsent)
    saved = job(client, queued)
    assert saved["status"] == "failed" and saved["error_code"] == "AI_NOT_SENT"
    assert saved["result"] is None and calls() == [("cancelled", None, None)]
    assert not run()


@pytest.mark.parametrize("code", ["AI_TIMEOUT", "AI_UNAVAILABLE"])
def test_uncertain_result_never_resends_or_loses_feedback(
    client, queued, lesson, run, calls, reopened, temporary_learner, code
):
    key = str(uuid4())
    body = submit(queued)
    assert data(post(client, goals.ANALYSE, body, key), 202)["id"] == queued["job_id"]

    def lost(_, before_post):
        before_post()
        raise ProviderFailure(code)

    assert run(lost)
    reopened.app.state.review_enabled = True
    login(reopened, temporary_learner)
    saved = job(reopened, queued)
    assert saved["status"] == "needs_review" and saved["error_code"] == code
    assert saved["result"] is None and saved["decision"] is None
    assert data(post(reopened, goals.ANALYSE, body, key)) == saved
    assert data(post(reopened, goals.ANALYSE, body)) == saved
    assert not run(app=reopened.app) and calls() == [("uncertain", None, None)]
    assert data(reopened.get(f"{ISSUES}/{queued['id']}"))["advice"]
    record = finish(reopened, lesson, "partial", duration_mode="corrected", duration_sec=300)
    assert change(reopened, queued, record_id=record["id"])["job_id"] == queued["job_id"]
    assert not run()


@pytest.mark.parametrize(
    "unsafe",
    [
        {"next_action": "打开 https://example.invalid/lesson"},
        {"possible_cause": "参考 MAT-123 查看答案。"},
        {"check": "   "},
        {"check": "字" * 181},
        {"task_id": "更改任务"},
    ],
    ids=["link", "external-id", "blank", "too-long", "extra-field"],
)
def test_untrusted_output_cannot_be_seen_or_accepted(client, queued, run, calls, unsafe):
    def malicious(_, before_post):
        before_post()
        # Bypass construction-time validation to exercise the worker's output boundary.
        return Reviewed(REPLY.candidate.model_copy(update=unsafe), 120, 36)

    assert run(malicious)
    saved = job(client, queued)
    assert saved["status"] == "failed" and saved["error_code"] == "AI_INVALID_OUTPUT"
    assert saved["result"] is None and calls() == [("invalid", 120, 36)]
    choice = {"version": saved["version"], "decision": "accept"}
    error(post(client, path(queued) + "/decisions", choice), 409, "STATE_CONFLICT")
    assert data(client.get(f"{ISSUES}/{queued['id']}")) == queued and not run()


@pytest.fixture
def dual(client, source, lesson):
    client.app.state.goal_parser = goals.fake_provider(goals.RESPONSE)
    client.app.state.review_enabled = True
    goals.permit(client)
    permit(client)
    return source, report(client, lesson)


def test_goal_permission_change_keeps_queued_review_and_candidate(client, dual, run, calls):
    _, issue = dual
    assert data(goals.permit(client, allowed=False))["items"][1]["allowed"]
    assert job(client, issue)["status"] == "queued"
    assert run(success)
    saved = job(client, issue)
    assert saved["status"] == "succeeded" and saved["result"] == ANSWER
    goals.permit(client)
    assert job(client, issue) == saved and calls() == [("succeeded", 120, 36)]


def test_review_permission_change_keeps_goal_candidate_without_reparsing(client, dual):
    draft, _ = dual
    original = goals.analysis_key(client)
    saved = data(client.post(goals.ANALYSE, json=draft, headers=original))
    assert saved["candidate"] == goals.RESPONSE.candidate.model_dump()
    client.app.state.goal_parser = forbidden
    assert permit(client, False)["items"][0]["allowed"]
    assert data(client.post(goals.ANALYSE, json=draft, headers=original)) == saved
    error(
        client.post(goals.ANALYSE, json=draft, headers={**original, **goals.key()}),
        412,
        "VERSION_MISMATCH",
    )
    assert data(post(client, goals.ANALYSE, draft)) == saved
    permit(client)
    assert data(post(client, goals.ANALYSE, draft)) == saved


@pytest.mark.parametrize("first", ["web", "worker"])
def test_web_and_worker_share_one_slot_and_release_it(client, dual, run, calls, monkeypatch, first):
    draft, issue = dual
    monkeypatch.setattr(analyses, "CALL_LIMIT", 1)
    blocked = []

    def parse(_, before_post):
        before_post()
        blocked.append(run())
        return goals.RESPONSE

    def review(_, before_post):
        before_post()
        blocked.append(post(client, goals.ANALYSE, draft))
        return REPLY

    if first == "web":
        client.app.state.goal_parser = parse
        data(post(client, goals.ANALYSE, draft))
        assert blocked == [False] and not calls() and job(client, issue)["status"] == "queued"
        assert run(success)
    else:
        assert run(review)
        error(blocked[0], 429, "AI_BUSY")
        data(post(client, goals.ANALYSE, draft))
    assert job(client, issue)["result"] == ANSWER and calls() == [("succeeded", 120, 36)]


@pytest.mark.parametrize("code", ["AI_BUDGET_EXHAUSTED", "AI_CALL_BUDGET_EXCEEDED"])
def test_shared_budget_exhaustion_keeps_local_feedback(client, dual, run, calls, monkeypatch, code):
    draft, issue = dual
    limited = GoalProvider()
    if code == "AI_CALL_BUDGET_EXCEEDED":
        monkeypatch.setattr(analyses, "MAX_CALL_TOKENS", 10)
    else:
        limited = GoalProvider(monthly_tokens=10)
    client.app.state.goal_provider = limited
    client.app.state.goal_parser = forbidden
    error(post(client, goals.ANALYSE, draft), 503, code)
    assert run(config=limited) and not calls() and not run(config=limited)
    saved = job(client, issue)
    assert saved["status"] == "failed" and saved["error_code"] == code
    assert data(client.get(f"{ISSUES}/{issue['id']}"))["advice"]
    (pick,) = study.fragment(client, difficulty_id=issue["id"])["items"]
    assert pick["recommendation_id"] == issue["id"]
