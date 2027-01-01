"""Recycle boundaries for difficulty reviews. Only temporary learners and local fakes."""

import sys
from types import SimpleNamespace

import pytest
import test_analyses as goals
import test_plans as plans
import test_review_jobs as reviews
import test_study as study
from sqlalchemy import text
from test_study import API, RECORDS, SESSIONS, data, error, finish, headers, post, start

from app import worker
from app.goal_provider import ProviderFailure

monthly = study.monthly
run = reviews.run
calls = reviews.calls


@pytest.fixture
def attempt(client, monthly):
    client.app.state.review_enabled = True
    reviews.permit(client)
    session = start(client, monthly["py.files"])
    issue = reviews.report(client, session)
    record = finish(client, session, "partial", duration_sec=300)
    assert issue["job_id"] and issue["record_id"] is None
    return issue, record


def remove(client, record):
    path = f"{RECORDS}/{record['id']}"
    tag = headers(etag=client.get(path).headers["etag"])
    assert client.delete(path, headers=tag).status_code == 204
    assert client.delete(path, headers=tag).headers["idempotency-replayed"] == "true"


def restore(client, record):
    data(
        post(
            client,
            f"{API}/recycle-bin/record/{record['id']}/decisions",
            {"decision": "restore", "version": record["version"] + 1},
        )
    )


@pytest.mark.parametrize("phase", ["queued", "connecting", "sent"])
@pytest.mark.parametrize("restore_first", [False, True])
def test_deleted_session_record_invalidates_review(
    client, attempt, run, calls, phase, restore_first
):
    issue, record = attempt
    sent = []

    def recycle():
        remove(client, record)
        if restore_first:
            restore(client, record)

    def reviewer(_, before_post):
        if phase == "connecting":
            recycle()
        before_post()
        sent.append(True)
        if phase == "sent":
            recycle()
        return reviews.REPLY

    if phase == "queued":
        recycle()
        assert run()
    else:
        assert run(reviewer)
    assert sent == ([True] if phase == "sent" else [])
    assert (
        calls()
        == {
            "queued": [],
            "connecting": [("cancelled", None, None)],
            "sent": [("stale", 120, 36)],
        }[phase]
    )
    if not restore_first:
        restore(client, record)
    job = reviews.job(client, issue)
    assert job["status"] == "stale" and job["result"] is None
    saved = data(client.get(f"{reviews.ISSUES}/{issue['id']}"))
    assert saved["source_version"] == issue["source_version"] + 1
    assert saved["job_id"] is None and saved["description"] == issue["description"]
    error(post(client, goals.ANALYSE, reviews.submit(issue)), 409, "SOURCE_CHANGED")
    if phase == "sent":
        error(post(client, goals.ANALYSE, reviews.submit(saved)), 409, "SOURCE_CHANGED")
    assert not run()


def test_ambiguous_send_cannot_be_repeated_after_restore(client, attempt, run, calls):
    issue, record = attempt

    def timeout(_, before_post):
        before_post()
        remove(client, record)
        restore(client, record)
        raise ProviderFailure("AI_TIMEOUT")

    assert run(timeout)
    assert reviews.job(client, issue)["status"] == "stale"
    restored = data(client.get(f"{reviews.ISSUES}/{issue['id']}"))
    error(post(client, goals.ANALYSE, reviews.submit(restored)), 409, "SOURCE_CHANGED")
    assert not run() and calls() == [("uncertain", None, None)]


def test_previously_previewed_review_cannot_be_confirmed_from_trash(client, attempt):
    issue, record = attempt
    ref = {"recommendation_id": issue["id"]}
    body = {**plans.preview_body(plans.calendar(client)), "adjustments": [ref]}
    preview = data(post(client, plans.PREVIEWS, body), 201)
    assert any(item["recommendation_id"] == issue["id"] for item in preview["items"])
    remove(client, record)
    error(post(client, *plans.decision(preview)), 409, "PLAN_STALE")


def test_success_hidden_in_trash_and_not_reactivated(client, attempt, run, calls):
    issue, record = attempt
    did = issue["id"]
    assert run(reviews.success)
    job = reviews.job(client, issue)
    assert job["result"] == reviews.ANSWER
    assert study.fragment(client, difficulty_id=did)["items"]
    assert [r["recommendation_id"] for r in plans.calendar(client)["reviews"]] == [did]
    goal = data(client.get(f"{API}/goals"))[0]
    progress = f"{API}/goals/{goal['id']}/progress"
    context = f"{API}/library/context"
    for path in (progress, context):
        assert [d["id"] for d in data(client.get(path))["difficulties"]] == [did]
    remove(client, record)
    assert not data(client.get(reviews.ISSUES))["items"]
    assert not study.workspace(client)["difficulties"]
    for path in (progress, context):
        assert not data(client.get(path))["difficulties"]
    error(client.get(f"{reviews.ISSUES}/{did}"), 404, "NOT_FOUND")
    assert client.get(f"{API}/library/support", params={"difficulty_id": did}).status_code == 404
    assert reviews.job(client, issue)["result"] is None
    error(post(client, goals.ANALYSE, reviews.submit(issue)), 409, "SOURCE_CHANGED")
    action = {"version": job["version"], "decision": "accept"}
    error(post(client, reviews.path(issue) + "/decisions", action), 409, "SOURCE_CHANGED")
    assert not study.fragment(client, difficulty_id=did)["items"]
    request = {"recommendation_id": did}
    error(post(client, SESSIONS, request), 409, "STATE_CONFLICT")
    cal = plans.calendar(client)
    assert not cal["reviews"]
    body = {**plans.preview_body(cal), "adjustments": [request]}
    error(post(client, plans.PREVIEWS, body), 409, "PLAN_STALE")
    restore(client, record)
    assert reviews.job(client, issue)["result"] is None
    assert study.fragment(client, difficulty_id=did)["items"]
    assert calls() == [("succeeded", 120, 36)] and not run()


def test_record_only_and_unrelated_session_do_not_share_visibility(client, attempt, run, calls):
    independent, _ = attempt
    record = data(
        post(
            client,
            RECORDS,
            {
                "origin_key": "standalone",
                "local_day": plans.calendar(client)["today"],
                "title": "独立阅读",
                "topic_ids": ["py.files"],
            },
        ),
        201,
    )
    issue = data(
        post(
            client,
            reviews.ISSUES,
            {
                "record_id": record["id"],
                "category": "knowledge",
                "description": "如何排除临时文件？",
                "review_auth_rev": data(client.get(goals.CONSENTS))["auth_rev"],
            },
        ),
        201,
    )
    assert issue["session_id"] is None and issue["job_id"]
    remove(client, record)
    assert [d["id"] for d in data(client.get(reviews.ISSUES))["items"]] == [independent["id"]]
    assert run(reviews.success) and run() and not run()
    assert reviews.job(client, independent)["result"] == reviews.ANSWER
    assert reviews.job(client, issue)["status"] == "stale"
    assert calls() == [("succeeded", 120, 36)]


@pytest.mark.parametrize("already_sent", [False, True])
def test_legacy_deletion_without_version_bump_is_safe_on_restore(
    client, attempt, run, calls, admin, temporary_learner, already_sent
):
    issue, record = attempt
    issue = reviews.change(client, issue, record_id=record["id"])
    if already_sent:
        assert run(reviews.success)
    # Simulate a row trashed by an older server. Its job still has the same
    # source version and neither the old worker nor the new one has polled it.
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE study_records SET deleted_at=now(),version=version+1
             WHERE user_id=:uid AND public_id=:rid
        """),
            {"uid": temporary_learner.id, "rid": record["id"]},
        )
    job = reviews.job(client, issue)
    assert job["status"] == "stale" and job["result"] is None
    error(post(client, goals.ANALYSE, reviews.submit(issue)), 409, "SOURCE_CHANGED")
    restore(client, record)
    assert run() is (not already_sent)
    assert not run()
    assert reviews.job(client, issue)["status"] == "stale"
    assert calls() == ([("succeeded", 120, 36)] if already_sent else [])
    with admin.connect() as db:
        row = db.execute(
            text("""
            SELECT source_version,suggestion FROM difficulties WHERE user_id=:uid AND id=:id
        """),
            {"uid": temporary_learner.id, "id": issue["id"]},
        ).one()
        assert tuple(row) == (issue["source_version"] + 1, None)


def test_confirmed_personal_action_is_hidden_while_trashed(client, attempt, run, calls):
    issue, record = attempt
    assert run(reviews.success)
    job = reviews.job(client, issue)
    action = {"version": job["version"], "decision": "accept", "next_action": "核对两份文件名"}
    chosen = data(post(client, reviews.path(issue) + "/decisions", action))
    assert chosen["chosen_action"] == action["next_action"]
    remove(client, record)
    hidden = reviews.job(client, issue)
    assert hidden["status"] == "stale" and hidden["chosen_action"] is None
    assert hidden["decision"] is None and hidden["result"] is None
    assert not study.fragment(client, difficulty_id=issue["id"])["items"]
    restore(client, record)
    assert reviews.job(client, issue) == chosen and chosen["result"] is None
    assert not run() and calls() == [("succeeded", 120, 36)]


def test_deleted_source_prevents_resume_but_allows_recording_spent_time(client, attempt):
    issue, record = attempt
    ref = {"recommendation_id": issue["id"]}
    review = data(post(client, SESSIONS, ref), 201)
    paused = study.transition(client, review, "pause")
    remove(client, record)
    error(post(client, SESSIONS, ref), 409, "STATE_CONFLICT")
    url = f"{SESSIONS}/{review['id']}/transitions"
    error(
        post(client, url, {"version": paused["version"], "action": "resume"}), 409, "STATE_CONFLICT"
    )
    spent = finish(client, paused, "partial", duration_mode="corrected", duration_sec=30)
    assert spent["recommendation_id"] == issue["id"] and spent["duration_sec"] == 30


@pytest.mark.parametrize("sent", [False, True])
def test_worker_without_adapters_waits_for_expiry(
    client, attempt, admin, settings, run, calls, monkeypatch, sent
):
    issue, _ = attempt

    def crash(_, before_post):
        if sent:
            before_post()
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(crash)
    active = [("running" if sent else "reserved", None, None)]
    assert calls() == active
    clock = [0]

    def tick(seconds):
        assert seconds == 60
        if clock[0] >= 120:
            raise KeyboardInterrupt
        clock[0] += seconds
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE review_jobs SET started_at=clock_timestamp()-make_interval(secs=>:age)
                 WHERE id=:id AND status='running'
            """),
                {"id": issue["job_id"], "age": clock[0]},
            )
        if clock[0] == 120:
            assert calls() == active

    monkeypatch.setattr(worker.Settings, "load", lambda: settings)
    monkeypatch.setattr(worker, "configured_adapter", lambda *_: None)
    monkeypatch.setattr(worker, "configured_reviewer", lambda *_: None)
    monkeypatch.setattr(worker, "run_once", reviews.forbidden)
    monkeypatch.setattr(worker, "run_service_once", reviews.forbidden)
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=tick))
    monkeypatch.setattr(sys, "argv", ["worker", "--once"])
    assert worker.main() == 0 and clock[0] == 0 and calls() == active
    monkeypatch.setattr(sys, "argv", ["worker"])
    assert worker.main() == 0 and clock[0] == 120
    assert calls() == [("uncertain" if sent else "cancelled", None, None)]
    job = reviews.job(client, issue)
    assert job["error_code"] == "WORKER_INTERRUPTED"
    assert job["status"] == ("needs_review" if sent else "failed")
