"""Late authority changes must win even when an editor or HTTP request is already open."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest
import test_analyses as analyses
import test_review_jobs as reviews
from sqlalchemy import event, text
from test_goal_lifecycle import GOALS, confirm
from test_study import SESSIONS, data, login, post, start, transition

source = analyses.source
d04 = reviews.d04
lesson = reviews.lesson
queued = reviews.queued
run = reviews.run


@pytest.mark.parametrize("change", ["deployment", "switch", "epoch"])
@pytest.mark.parametrize("adopted", [False, True])
def test_goal_adoption_rechecks_deployment_and_epoch(client, source, admin, change, adopted):
    client.app.state.goal_parser = analyses.fake_provider(analyses.RESPONSE)
    analyses.permit(client)
    result = data(client.post(analyses.ANALYSE, json=source, headers=analyses.analysis_key(client)))
    draft = client.get(analyses.DRAFT)

    def adopt():
        return client.put(
            analyses.DRAFT,
            headers={**analyses.key(), "If-Match": draft.headers["etag"]},
            json={
                "content": {
                    **data(draft)["content"],
                    "analysis_id": result["analysis_id"],
                    "mode": "manual",
                    "title": "合并 Excel 月报",
                }
            },
        )

    changed = data(adopt()) if adopted else None
    with admin.begin() as db:
        prior = db.execute(
            text("SELECT enabled,epoch FROM service_purposes WHERE purpose='goal_parse'")
        ).one()
        if change == "deployment":
            client.app.state.goal_parser = None
        elif change == "switch":
            db.execute(text("UPDATE service_purposes SET enabled=false WHERE purpose='goal_parse'"))
        else:
            db.execute(text("UPDATE service_purposes SET epoch=epoch+1 WHERE purpose='goal_parse'"))
    try:
        if changed is not None:
            response = post(
                client,
                "/api/v1/goals",
                {
                    "title": "合并 Excel 月报",
                    "template_id": "excel-monthly",
                    "analysis_id": result["analysis_id"],
                    "source_ref": source["source_ref"],
                    "source_version": changed["source_version"],
                },
            )
        else:
            response = adopt()
        analyses.error(response, "AI_DISABLED", 503)
        assert client.get(analyses.DRAFT).is_success
        assert not data(client.get("/api/v1/goals"))
    finally:
        with admin.begin() as db:
            db.execute(
                text(
                    "UPDATE service_purposes SET enabled=:enabled,epoch=:epoch WHERE purpose='goal_parse'"
                ),
                {"enabled": prior.enabled, "epoch": prior.epoch},
            )


@pytest.mark.parametrize("action", ["start", "resume", "finish"])
def test_learner_disabled_while_study_write_waits_for_account_lock(
    client, temporary_learner, admin, action
):
    login(client, temporary_learner)
    _, steps = confirm(client)
    task = steps[0]["task_id"]
    url, body = SESSIONS, {"task_id": task}
    if action != "start":
        s = start(client, task)
        if action == "resume":
            s = transition(client, s, "pause")
            body = {"version": s["version"], "action": "resume"}
            url += f"/{s['id']}/transitions"
        else:
            body = {"version": s["version"], "result": "completed", "duration_sec": 120}
            url += f"/{s['id']}/finish"
    uid = temporary_learner.id
    revoked_write(client, admin, uid, url, body, disable=True)
    with admin.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM study_records WHERE user_id=:uid"), {"uid": uid})
        state = db.scalar(text("SELECT state FROM study_sessions WHERE user_id=:uid"), {"uid": uid})
        assert state == {"start": None, "finish": "running", "resume": "paused"}[action]


@pytest.mark.parametrize("action", ["submit", "accept", "reject"])
def test_stale_session_cannot_submit_or_decide_a_review(
    client, lesson, admin, temporary_learner, action, run
):
    client.app.state.review_enabled = True
    if action == "submit":
        issue = reviews.report(client, lesson)
        reviews.permit(client)
        url, body = analyses.ANALYSE, reviews.submit(issue)
    else:
        reviews.permit(client)
        issue = reviews.report(client, lesson)
        assert run(reviews.success)
        url = reviews.path(issue) + "/decisions"
        body = {"version": reviews.job(client, issue)["version"], "decision": action}
    uid = temporary_learner.id
    revoked_write(client, admin, uid, url, body)
    with admin.connect() as db:
        assert db.scalars(
            text("SELECT decision FROM review_jobs WHERE user_id=:uid"), {"uid": uid}
        ).all() == ([] if action == "submit" else [None])
    assert not run()


@contextmanager
def waiting_on_account(client, admin, uid, operation):
    """Hold the account until the other transaction reaches its row lock."""
    reached = Event()
    engine = client.app.state.engine

    def observe(_conn, _cursor, statement, *_rest):
        if "FROM users WHERE id=" in statement and "FOR NO KEY UPDATE" in statement:
            reached.set()

    event.listen(engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool, admin.begin() as db:
            db.execute(
                text("SELECT id FROM users WHERE id=:uid FOR NO KEY UPDATE"), {"uid": uid}
            ).one()
            pending = pool.submit(operation)
            assert reached.wait(5)
            yield db, pending
    finally:
        event.remove(engine, "before_cursor_execute", observe)


def revoked_write(client, admin, uid, url, body, *, disable=False):
    with waiting_on_account(client, admin, uid, lambda: post(client, url, body)) as (db, request):
        db.execute(
            text("""
                UPDATE users SET session_epoch=session_epoch+1,
                      status=CASE WHEN :disable THEN 'disabled' ELSE status END
                WHERE id=:uid
            """),
            {"uid": uid, "disable": disable},
        )
    analyses.error(request.result(timeout=10), "SESSION_EXPIRED", 401)


def test_login_expires_during_account_lock_wait(client, temporary_learner, admin):
    login(client, temporary_learner)
    uid = temporary_learner.id
    body = {"title": analyses.DESCRIPTION, "template_id": "excel-monthly"}
    with waiting_on_account(client, admin, uid, lambda: post(client, GOALS, body)) as (db, request):
        # Expire after authentication, without changing the session epoch or revoking the cookie.
        db.execute(
            text("UPDATE login_sessions SET expires_at=clock_timestamp() WHERE user_id=:uid"),
            {"uid": uid},
        )
    analyses.error(request.result(timeout=10), "SESSION_EXPIRED", 401)
    with admin.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM goals WHERE user_id=:uid"), {"uid": uid})


def test_review_worker_waits_for_owner_before_locking_settings(
    client, temporary_learner, admin, queued, run
):
    with waiting_on_account(client, admin, temporary_learner.id, lambda: run(reviews.success)) as (
        db,
        worker,
    ):
        # The worker already owns the job. The account holder must still be able
        # to change settings without waiting on a shared lock held by that worker.
        assert not db.scalar(
            text("SELECT 1 FROM review_jobs WHERE id=:jid FOR UPDATE SKIP LOCKED"),
            {"jid": queued["job_id"]},
        )
        db.execute(
            text("""
                SELECT p.epoch FROM service_settings s CROSS JOIN service_purposes p
                WHERE p.purpose='difficulty_review' FOR UPDATE OF s,p NOWAIT
            """)
        ).one()
    assert worker.result(timeout=10)
    assert reviews.job(client, queued)["status"] == "succeeded"
