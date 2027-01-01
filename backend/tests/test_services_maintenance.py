"""Crash after the claim transaction, then restart with no model adapters."""

import sys

import pytest
import test_review_jobs as reviews
import test_services as suite
import test_services_profile as profiles
from sqlalchemy import text
from test_study import API, data, headers, post

from app import worker
from app.service_maintenance import Maintenance, maintain

offline = suite.offline
ready = suite.ready
operator = suite.operator
d04 = reviews.d04
lesson = reviews.lesson
queued = reviews.queued
run_review = reviews.run


class WorkerExit(BaseException):
    """Simulate losing the process without running the normal exception handler."""


def maintenance_only(settings, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(sys, "argv", ["worker", "--maintenance-only", "--once"])
        patch.setattr(worker.Settings, "load", lambda: settings)
        patch.setattr(worker.Settings, "goal_provider", suite.forbidden)
        for name in (
            "key_loader",
            "configured_adapter",
            "configured_reviewer",
            "run_once",
            "run_service_once",
        ):
            patch.setattr(worker, name, suite.forbidden)
        assert worker.main() == 0


def queue_profile(client):
    preview = profiles.preview_request(client)
    assert data(preview)["sample_count"] >= 3
    data(
        client.post(
            suite.JOBS, json=profiles.REQUEST, headers=headers(etag=preview.headers["etag"])
        ),
        202,
    )


def test_disabled_profile_crashes_cannot_starve_other_purposes(
    admin, client, operator, ready, settings, monkeypatch
):
    suite.allow(client, "profile_review")
    suite.allow(client)
    uid = {"uid": operator.id}

    def crash(draft, before_post):
        assert draft.purpose == "profile_review"
        raise WorkerExit

    for n in range(5):
        profiles.samples(admin, operator.id, (600, 1800, 2100) if n == 0 else (1200,))
        queue_profile(client)
        with pytest.raises(WorkerExit):
            ready(crash)

    switches = data(client.get(suite.ADMIN))["switches"]
    data(suite.configure(client, operator, switches=switches | {"profile_review": False}))
    journal = suite.jobs(client)
    assert not ready()
    assert data(client.get(suite.USAGE))["global_active"] == 5
    with admin.begin() as db:
        for table, column in (("service_drafts", "started_at"), ("ai_calls", "created_at")):
            assert (
                db.execute(
                    text(f"""
                UPDATE {table} SET {column}=now()-interval '5 minutes'
                 WHERE user_id=:uid AND purpose='profile_review'
            """),
                    uid,
                ).rowcount
                == 5
            )

    maintenance_only(settings, monkeypatch)
    assert data(client.get(suite.USAGE))["global_active"] == 0
    assert data(client.get(suite.HISTORY))["usage"]["reserved_tokens"] == 0
    assert suite.result(client, journal)["status"] == "queued"
    with admin.connect() as db:
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM service_drafts d JOIN ai_calls c
              ON c.user_id=d.user_id AND c.source_id=d.id AND c.purpose=d.purpose
             WHERE d.user_id=:uid AND d.purpose='profile_review' AND d.status='failed'
               AND d.error_code='WORKER_INTERRUPTED' AND d.finished_at IS NOT NULL
               AND c.state='cancelled' AND c.finished_at IS NOT NULL
        """),
                uid,
            )
            == 5
        )
    assert ready(suite.success) and not ready()
    assert suite.result(client, journal)["status"] == "succeeded"


@pytest.mark.parametrize("sent", [False, True])
def test_offline_recovery_covers_all_background_purposes_when_globally_disabled(
    admin, client, operator, ready, queued, run_review, settings, monkeypatch, sent
):
    uid = {"uid": operator.id}
    attempts = []

    def crash(_, before_post):
        if sent:
            before_post()
        attempts.append(sent)
        raise WorkerExit

    with pytest.raises(WorkerExit):
        run_review(crash)
    profiles.samples(admin, operator.id)
    suite.allow(client, "profile_review")
    queue_profile(client)
    with pytest.raises(WorkerExit):
        ready(crash)
    for body in (suite.JOURNAL, suite.OUTLINE, suite.COMPARE):
        suite.allow(client, body["purpose"])
        suite.jobs(client, body)
        with pytest.raises(WorkerExit):
            ready(crash)

    data(suite.configure(client, operator, enabled=False))
    with client.app.state.engine.begin() as db:
        assert maintain(db) == Maintenance(0, 0, 0)
    with admin.begin() as db:
        for table in ("review_jobs", "service_drafts"):
            db.execute(
                text(f"""
                UPDATE {table} SET started_at=now()-interval '5 minutes'
                 WHERE user_id=:uid AND status='running'
            """),
                uid,
            )
        db.execute(
            text("""
            UPDATE ai_calls SET created_at=now()-interval '5 minutes',
                   started_at=started_at-interval '5 minutes' WHERE user_id=:uid
        """),
            uid,
        )

    maintenance_only(settings, monkeypatch)
    with client.app.state.engine.begin() as db:
        assert maintain(db) == Maintenance(0, 0, 0)
        rows = db.execute(
            text("""
            SELECT status,error_code,finished_at IS NOT NULL AS ended,
                   source_text IS NULL AND candidate IS NULL AS cleared
              FROM service_drafts WHERE user_id=:uid
            UNION ALL
            SELECT status,error_code,finished_at IS NOT NULL,true
              FROM review_jobs WHERE user_id=:uid AND id=:id
        """),
            {**uid, "id": queued["job_id"]},
        ).all()
        status = "needs_review" if sent else "failed"
        assert rows == [(status, "WORKER_INTERRUPTED", True, True)] * 5
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM ai_calls WHERE user_id=:uid AND state=:state
             AND (finished_at IS NULL)=:pending AND error_code='WORKER_INTERRUPTED'
             AND input_tokens IS NULL AND output_tokens IS NULL
        """),
                {**uid, "state": "uncertain" if sent else "cancelled", "pending": sent},
            )
            == 5
        )
    report = data(client.get(suite.USAGE))
    assert report["global_active"] == len(report["pending"]) == (5 if sent else 0)
    if sent:
        assert {p["purpose"] for p in report["pending"]} == {
            "profile_review",
            "journal_extract",
            "resource_mapping",
            "resource_recommendation",
            "difficulty_review",
        }
        assert all(
            p["state"] == "uncertain" and p["reserved_tokens"] > 0 for p in report["pending"]
        )
        call_id = report["pending"][0]["id"]
        path = f"{API}/admin/ai-calls/{call_id}/settlements"
        data(
            post(
                client,
                path,
                {
                    "current_password": operator.password,
                    "confirmed_ended": True,
                    "input_tokens": 100,
                    "output_tokens": 20,
                },
            )
        )
        maintenance_only(settings, monkeypatch)
        assert data(client.get(suite.USAGE))["global_active"] == 4
    data(suite.configure(client, operator, enabled=True))
    assert not ready() and not run_review()
    assert attempts == [sent] * 5


@pytest.mark.parametrize("locked", ["service_drafts", "ai_calls"])
def test_offline_recovery_skips_either_locked_row_and_keeps_ambiguous_sends(
    admin, client, ready, temporary_learner, locked
):
    suite.allow(client)
    jid = suite.jobs(client)

    def crash(_, before_post):
        raise WorkerExit

    with pytest.raises(WorkerExit):
        ready(crash)
    uid = {"uid": temporary_learner.id}
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE service_drafts SET started_at=now()-interval '5 minutes' WHERE user_id=:uid
        """),
            uid,
        )
        # Even if the state still says reserved, a send timestamp makes release unsafe.
        db.execute(
            text("""
            UPDATE ai_calls SET created_at=now()-interval '5 minutes',
                   started_at=now()-interval '4 minutes' WHERE user_id=:uid
        """),
            uid,
        )
    with admin.begin() as writer:
        writer.execute(text(f"SELECT id FROM {locked} WHERE user_id=:uid FOR UPDATE"), uid).one()
        with client.app.state.engine.begin() as db:
            db.execute(text("SET LOCAL lock_timeout='1s'"))
            assert maintain(db) == Maintenance(0, 0, 0)
    assert suite.result(client, jid)["status"] == "running"
    with client.app.state.engine.begin() as db:
        assert maintain(db) == Maintenance(0, 0, 0, uncertain_jobs=1)
    assert suite.result(client, jid)["status"] == "needs_review"
    assert not ready()


def test_worker_with_no_adapters_cleans_up_without_claiming_queued_work(
    admin, client, ready, settings, temporary_learner, monkeypatch
):
    suite.allow(client)
    stalled = suite.jobs(client)

    def crash(_, before_post):
        raise WorkerExit

    with pytest.raises(WorkerExit):
        ready(crash)
    pending = suite.jobs(client, suite.JOURNAL | {"text": "复习30分钟"})
    with admin.begin() as db:
        db.execute(
            text("""
            UPDATE service_drafts SET started_at=now()-interval '5 minutes'
             WHERE user_id=:uid AND id=:jid AND status='running'
        """),
            {"uid": temporary_learner.id, "jid": stalled},
        )
    with monkeypatch.context() as patch:
        patch.setattr(sys, "argv", ["worker", "--once"])
        patch.setattr(worker.Settings, "load", lambda: settings)
        patch.setattr(worker, "configured_reviewer", lambda *_: None)
        patch.setattr(worker, "configured_adapter", lambda *_: None)
        patch.setattr(worker, "run_once", suite.forbidden)
        patch.setattr(worker, "run_service_once", suite.forbidden)
        assert worker.main() == 0
    assert suite.result(client, stalled)["status"] == "failed"
    assert suite.result(client, pending)["status"] == "queued"
    assert data(client.get(suite.HISTORY))["usage"]["active"] == 0
