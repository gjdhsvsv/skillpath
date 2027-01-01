"""Privacy-safe owner activity and Shanghai reservation-month totals."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.auth import Admin, Current
from app.http import Database, Problem, Result
from app.service_policy import CATEGORIES

router = APIRouter()
Month = Annotated[str, Query(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]


class Usage(BaseModel):
    month: str
    calls: int
    active: int
    fallback_calls: int
    input_tokens: int
    output_tokens: int
    reserved_tokens: int
    accounted_tokens: int
    unpriced: int
    over_reserve: int
    estimated_cny: Decimal | None
    errors: dict[str, int]


def totals(db: Connection, uid: int | None, month: str | None = None) -> Usage:
    month = month or datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")
    params = {"uid": uid, "month": month}
    # A missing usage pair keeps its reservation even when the remote call has finished.
    # A missing price never implies a zero-cost call. Reconciliation changes
    # uncertain to stale without restoring the failed suggestion.
    scope = """
        FROM ai_calls
        WHERE (CAST(:uid AS bigint) IS NULL OR user_id=:uid)
          AND to_char(created_at AT TIME ZONE 'Asia/Shanghai','YYYY-MM')=:month
    """
    row = (
        db.execute(
            text(
                """
        SELECT count(*) FILTER(WHERE state<>'cancelled') AS calls,
          count(*) FILTER(WHERE state IN ('reserved','running','uncertain')) AS active,
          count(*) FILTER(WHERE state IN ('invalid','uncertain') OR
              (state='stale' AND reconciled_at IS NOT NULL AND error_code IN
                ('AI_TIMEOUT','AI_UNAVAILABLE','WORKER_INTERRUPTED'))) AS fallback_calls,
          coalesce(sum(input_tokens) FILTER(WHERE state<>'cancelled'),0) AS input_tokens,
          coalesce(sum(output_tokens) FILTER(WHERE state<>'cancelled'),0) AS output_tokens,
          coalesce(sum(reserved_tokens) FILTER(WHERE state<>'cancelled' AND
              (input_tokens IS NULL OR output_tokens IS NULL)),0) AS reserved_tokens,
          coalesce(sum(coalesce(input_tokens::numeric+output_tokens,reserved_tokens))
              FILTER(WHERE state<>'cancelled'),0) AS accounted_tokens,
          count(*) FILTER(WHERE state<>'cancelled' AND (input_price IS NULL OR output_price IS NULL
              OR input_tokens IS NULL OR output_tokens IS NULL)) AS unpriced,
          count(*) FILTER(WHERE state<>'cancelled' AND input_tokens::numeric+output_tokens>reserved_tokens) AS over_reserve,
          sum((input_tokens*input_price + output_tokens*output_price)/1000000)
              FILTER(WHERE state<>'cancelled') AS estimated_cny
    """
                + scope
            ),
            params,
        )
        .mappings()
        .one()
    )
    errors = db.execute(
        text(
            """
        SELECT coalesce(error_code,state),count(*)
    """
            + scope
            + """
        AND (error_code IS NOT NULL OR state IN ('cancelled','invalid','stale','uncertain'))
        GROUP BY 1 ORDER BY 1
    """
        ),
        params,
    )
    return Usage.model_validate({**row, "month": month, "errors": dict(errors.tuples().all())})


class Activity(BaseModel):
    id: UUID
    job_id: UUID | None
    public_review: bool
    purpose: str
    category: str
    status: str
    validation: str
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    decision: str | None
    template_version: str | None
    model: str | None
    auth_rev: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cny: Decimal | None
    reconciled: bool


class History(BaseModel):
    items: list[Activity]
    next_cursor: UUID | None
    usage: Usage


@router.get("/me/ai-activity")
def activity(
    request: Request,
    current: Current,
    db: Database,
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Result[History]:
    # Never select input text, suggestions, private source IDs, or provider addresses.
    rows = (
        db.execute(
            text("""
        WITH jobs AS (
            SELECT id, user_id, id AS source_id, 1 AS source_version,purpose,status,public_review,
                   error_code,created_at,started_at,finished_at,decision,auth_rev
              FROM service_drafts WHERE user_id=:uid
            UNION ALL
            SELECT id,user_id,source_id,source_version,'difficulty_review',status,false,
                   error_code,created_at,started_at,finished_at,decision,auth_rev
              FROM review_jobs WHERE user_id=:uid
        ), events AS (
            SELECT coalesce(j.id,c.id) AS id,j.id AS job_id,coalesce(c.purpose,j.purpose) AS purpose,
              coalesce(j.public_review,false) AS public_review,
              coalesce(j.created_at,c.created_at) AS created_at,coalesce(c.started_at,j.started_at) AS started_at,
              coalesce(c.finished_at,j.finished_at) AS finished_at,
              CASE WHEN j.status='needs_review' AND c.reconciled_at IS NOT NULL THEN 'failed'
                ELSE coalesce(j.status,c.state) END AS status,
              CASE WHEN c.state='succeeded' THEN 'valid' WHEN c.state='invalid' THEN 'invalid'
                WHEN c.state='stale' THEN 'stale' ELSE 'unchecked' END AS validation,
              coalesce(j.error_code,c.error_code) AS error_code,j.decision,c.template_version,c.model,
              coalesce(c.auth_rev,j.auth_rev) AS auth_rev,c.input_tokens,c.output_tokens,
              (c.input_tokens*c.input_price+c.output_tokens*c.output_price)/1000000 AS estimated_cny,
              c.reconciled_at IS NOT NULL AS reconciled
            FROM jobs j FULL JOIN (SELECT * FROM ai_calls WHERE user_id=:uid) c
              USING (user_id,purpose,source_id,source_version)
        ), visible AS (
            -- Apply one cutoff to the displayed activity, including job-only rows and cursors.
            SELECT * FROM events WHERE created_at>statement_timestamp()-interval '2160 hours'
        )
        SELECT * FROM visible WHERE CAST(:cursor AS uuid) IS NULL OR (created_at,id) <
            (SELECT created_at,id FROM visible WHERE id=:cursor)
        ORDER BY created_at DESC,id DESC LIMIT :limit
    """),
            {"uid": current.user_id, "cursor": cursor, "limit": limit + 1},
        )
        .mappings()
        .all()
    )
    items = [
        Activity.model_validate({**r, "category": CATEGORIES.get(r["purpose"], "unknown")})
        for r in rows[:limit]
    ]
    return Result(
        data=History(
            items=items,
            next_cursor=items[-1].id if len(rows) > limit else None,
            usage=totals(db, current.user_id),
        ),
        trace_id=request.state.trace_id,
    )


class Pending(BaseModel):
    id: UUID
    purpose: str
    state: str
    created_at: datetime
    reserved_tokens: int
    error_code: str | None


class Report(BaseModel):
    usage: Usage
    global_active: int
    pending: list[Pending]


@router.get("/admin/usage")
def usage(
    request: Request,
    current: Admin,
    db: Database,
    month: Month | None = None,
    account_id: UUID | None = None,
) -> Result[Report]:
    uid = None
    if account_id:
        uid = db.scalar(text("SELECT id FROM users WHERE public_id=:id"), {"id": account_id})
        if uid is None:
            raise Problem(404, "NOT_FOUND", "找不到此账号。")
    count = db.execute(
        text("""
        SELECT count(*) FROM ai_calls WHERE state IN ('reserved','running','uncertain')
    """)
    ).scalar_one()
    # Show unresolved reservations across months, so a timeout cannot silently block the next month.
    pending = db.execute(
        text("""
        SELECT id,purpose,state,created_at,reserved_tokens,error_code FROM ai_calls
         WHERE (CAST(:uid AS bigint) IS NULL OR user_id=:uid)
           AND reconciled_at IS NULL AND
           (state='uncertain' OR (state IN ('invalid','succeeded','stale') AND
              (input_tokens IS NULL OR output_tokens IS NULL)))
        ORDER BY (state='uncertain') DESC,created_at,id LIMIT 50
    """),
        {"uid": uid},
    ).mappings()
    report = Report(
        usage=totals(db, uid, month),
        global_active=count,
        pending=[Pending.model_validate(r) for r in pending],
    )
    return Result(data=report, trace_id=request.state.trace_id)
