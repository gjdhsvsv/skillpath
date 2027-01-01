"""Local housekeeping only. Call maintain() in a short transaction, even with AI off."""

from dataclasses import dataclass

from sqlalchemy import Connection, text


@dataclass(frozen=True)
class Maintenance:
    expired_drafts: int
    cancelled_goals: int
    uncertain_goals: int
    cancelled_jobs: int = 0
    uncertain_jobs: int = 0


def recover_goals(db: Connection) -> tuple[int, int]:
    # The transport deadline is 15s. Allow 90s from the most recent phase,
    # including time for the final checks. Never wait for a live writer.
    row = db.execute(
        text("""
        WITH abandoned AS (
            SELECT id FROM ai_calls
             WHERE (purpose='goal_parse' OR (purpose='difficulty_review' AND source_version=0))
               AND state IN ('reserved','running')
               AND coalesce(started_at,created_at) < statement_timestamp()-interval '90 seconds'
             FOR UPDATE SKIP LOCKED
        ), recovered AS (
            UPDATE ai_calls c SET error_code='WORKER_INTERRUPTED',
                state=CASE WHEN state='reserved' AND started_at IS NULL
                           THEN 'cancelled' ELSE 'uncertain' END,
                finished_at=CASE WHEN state='reserved' AND started_at IS NULL
                                 THEN clock_timestamp() END
              FROM abandoned a WHERE c.id=a.id
             RETURNING c.state
        )
        SELECT count(*) FILTER (WHERE state='cancelled') AS cancelled,
               count(*) FILTER (WHERE state='uncertain') AS uncertain FROM recovered
    """)
    ).one()
    return row.cancelled, row.uncertain


def recover_jobs(db: Connection, *, reviews: bool, limit: int | None = None) -> tuple[int, int]:
    """Recover expired claims without consulting the deployment or claiming queued work."""
    if reviews:
        table = "review_jobs"
        match = "c.purpose='difficulty_review' AND c.source_id=j.source_id AND c.source_version=j.source_version"
        clear = ""
    else:
        table = "service_drafts"
        match = "c.purpose=j.purpose AND c.source_id=j.id AND c.source_version=1"
        clear = "source_text=NULL,candidate=NULL,"

    # The job's started_at is the worker lease. Lock both halves together, as a
    # live worker must lock the claim again before sending or publishing a result.
    states = db.scalars(
        text(f"""
        WITH abandoned AS (
            SELECT j.id AS job_id,c.id AS call_id,
                   c.state='reserved' AND c.started_at IS NULL AS unsent
              FROM {table} j JOIN ai_calls c ON c.user_id=j.user_id AND {match}
             WHERE j.status='running' AND c.state IN ('reserved','running')
               AND j.started_at < statement_timestamp()-interval '90 seconds'
             ORDER BY j.started_at,j.id LIMIT :limit
             FOR UPDATE OF j,c SKIP LOCKED
        ), recovered AS (
            UPDATE ai_calls c SET error_code='WORKER_INTERRUPTED',
                   state=CASE WHEN a.unsent THEN 'cancelled' ELSE 'uncertain' END,
                   finished_at=CASE WHEN a.unsent THEN clock_timestamp() END
              FROM abandoned a WHERE c.id=a.call_id
             RETURNING a.job_id,c.state
        )
        UPDATE {table} j SET {clear} version=j.version+1,error_code='WORKER_INTERRUPTED',
               status=CASE WHEN r.state='cancelled' THEN 'failed' ELSE 'needs_review' END,
               finished_at=clock_timestamp()
          FROM recovered r WHERE j.id=r.job_id RETURNING r.state
    """),
        {"limit": limit},
    ).all()
    return states.count("cancelled"), states.count("uncertain")


def expire_drafts(db: Connection) -> int:
    # A running worker still owns settlement. Erase the text at expiry and let its
    # final source check reject the reply without losing any known token usage.
    return db.execute(
        text("""
        WITH expired AS (
            SELECT id FROM service_drafts
             WHERE expires_at<=statement_timestamp()
               AND (status='queued' OR source_text IS NOT NULL OR candidate IS NOT NULL)
             FOR UPDATE SKIP LOCKED
        )
        UPDATE service_drafts d SET source_text=NULL,candidate=NULL,
            status=CASE WHEN status IN ('queued','succeeded') THEN 'stale' ELSE status END,
            error_code='SOURCE_CHANGED',version=version+1,
            finished_at=CASE WHEN status='queued' THEN clock_timestamp() ELSE finished_at END
          FROM expired e WHERE d.id=e.id
    """)
    ).rowcount


def maintain(db: Connection) -> Maintenance:
    """Idempotent. The caller owns commit/rollback. No model settings or credentials."""
    expired = expire_drafts(db)
    db.execute(text("SELECT pg_advisory_xact_lock(71810402)"))
    cancelled, uncertain = recover_goals(db)
    drafts = recover_jobs(db, reviews=False)
    reviews = recover_jobs(db, reviews=True)
    return Maintenance(
        expired, cancelled, uncertain, drafts[0] + reviews[0], drafts[1] + reviews[1]
    )
