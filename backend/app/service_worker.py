"""Optional draft queue and shared send/settlement protocol for both background paths."""

from collections.abc import Callable
from uuid import UUID

from psycopg.types.json import Jsonb
from sqlalchemy import Connection, Engine, text

from app.analyses import reserve
from app.config import GoalProvider
from app.goal_provider import Parsed, ProviderFailure, reserve_bytes
from app.http import Problem
from app.review_jobs import invalid_state
from app.review_provider import Reviewed
from app.service_candidates import Adapter, Reply, resolve, validate
from app.service_jobs import changed, lookup, prepare
from app.service_maintenance import expire_drafts, recover_jobs


def start_call(db: Connection, call: UUID) -> None:
    if not db.scalar(
        text("""
        UPDATE ai_calls SET state='running',started_at=clock_timestamp()
        WHERE id=:call AND state='reserved' RETURNING id
    """),
        {"call": call},
    ):
        raise ProviderFailure("AI_NOT_SENT")


def settle(
    db: Connection,
    call: UUID,
    sent: bool,
    reply: Parsed | Reviewed | Reply | None,
    error: ProviderFailure | None,
    stale: Problem | None,
) -> tuple[str, str | None]:
    if error:
        if not sent or error.code == "AI_NOT_SENT":
            state, status = "cancelled", "failed"
        elif error.code == "AI_INVALID_OUTPUT":
            state, status = "invalid", "failed"
        else:
            state, status = "uncertain", "needs_review"
    elif stale:
        state, status = "stale", "stale"
    else:
        state, status = "succeeded", "succeeded"
    if stale:
        status = invalid_state(stale)
    job_code = stale.code if stale else error.record_code if error else None
    # Revocation fences the job. The ledger still needs the transport failure
    # when reconciliation changes an uncertain call to stale.
    call_code = job_code
    if sent and error and error.record_code in ("AI_TIMEOUT", "AI_UNAVAILABLE"):
        call_code = error.record_code
    usage = reply or error
    if not db.scalar(
        text("""
        UPDATE ai_calls SET state=:state,error_code=:code,input_tokens=:i,output_tokens=:o,
            response_model=:model,reasoning_tokens=:reasoning,reasoning_present=:thinking,
            finished_at=CASE WHEN CAST(:state AS text)<>'uncertain' THEN clock_timestamp() END
        WHERE id=:call AND state IN ('running','reserved') RETURNING id
    """),
        {
            "call": call,
            "state": state,
            "code": call_code,
            "i": usage.input_tokens if usage else None,
            "o": usage.output_tokens if usage else None,
            "model": reply.response_model if reply else None,
            "reasoning": reply.reasoning_tokens if reply else None,
            "thinking": reply.reasoning_present if reply else None,
        },
    ):
        raise changed()
    return status, job_code


def _finish(
    db: Connection, jid: UUID, status: str, code: str | None, candidate: dict | None = None
) -> None:
    db.execute(
        text("""
        UPDATE service_drafts SET status=:status,version=version+1,error_code=:code,
            finished_at=clock_timestamp(),source_text=NULL,candidate=:candidate
        WHERE id=:id
    """),
        {
            "id": jid,
            "code": code,
            "status": status,
            "candidate": Jsonb(candidate) if status == "succeeded" else None,
        },
    )


def _claimed(db: Connection, original):
    # Always take the same owner -> draft lock order as revocation and confirmation.
    if not db.scalar(
        text("SELECT id FROM users WHERE id=:uid FOR NO KEY UPDATE"), {"uid": original.user_id}
    ):
        return None
    try:
        row = lookup(db, original.user_id, original.id, lock=True)
    except Problem as error:
        if error.code == "NOT_FOUND":  # Purged or retried under a new authorization.
            return None
        raise
    if row.status != "running" or row.started_at != original.started_at:
        return None
    return row


def run_service_once(
    engine: Engine,
    config: GoalProvider,
    adapters: dict[str, Adapter],
    *,
    current_config: Callable[[], GoalProvider | None] | None = None,
) -> bool:
    def active() -> GoalProvider | None:
        try:
            return config if current_config is None or current_config() == config else None
        except (OSError, ValueError):
            return None

    # Release cleanup locks before taking any owner lock for a claim.
    with engine.begin() as db:
        expire_drafts(db)
        if any(recover_jobs(db, reviews=False, limit=1)):
            return True
    if not adapters or active() is None:
        return False
    with engine.begin() as db:
        # Lock the owner first. After waiting, a fresh snapshot selects the next eligible
        # draft, so several workers can claim different jobs for one learner.
        uid = db.scalar(
            text("""
            SELECT u.id FROM service_drafts d JOIN users u ON u.id=d.user_id
            WHERE d.purpose=ANY(:purposes) AND d.status='queued'
            ORDER BY d.created_at,d.id LIMIT 1 FOR NO KEY UPDATE OF u
        """),
            {"purposes": list(adapters)},
        )
        if uid is None:
            return False
        row = db.execute(
            text("""
            SELECT *,expires_at<=clock_timestamp() AS expired FROM service_drafts
             WHERE user_id=:uid AND purpose=ANY(:purposes) AND status='queued'
             ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """),
            {"uid": uid, "purposes": list(adapters)},
        ).one_or_none()
        if not row:
            return False
        jid = row.id
        try:
            draft = prepare(db, row, active())
            call = reserve(
                db,
                {
                    "uid": row.user_id,
                    "source": jid,
                    "v": 1,
                    "rev": row.auth_rev,
                    "base_url": config.base_url,
                    "model": config.model,
                    "purpose": row.purpose,
                    "epoch": row.service_epoch,
                },
                reserve_bytes(draft.body(config)),
                config.monthly_tokens,
            )
        except Problem as e:
            if e.code == "AI_BUSY":
                return False
            failed = e.code in ("AI_BUDGET_EXHAUSTED", "AI_CALL_BUDGET_EXCEEDED", "PRIVATE_INPUT")
            status = "failed" if failed else invalid_state(e)
            _finish(db, jid, status, e.code)
            return True
        claim = db.execute(
            text("""
            UPDATE service_drafts SET status='running',started_at=clock_timestamp(),version=version+1
             WHERE id=:id RETURNING id,user_id,started_at
        """),
            {"id": jid},
        ).one()

    sent = False

    def before_post() -> None:
        nonlocal sent
        if sent:
            raise ProviderFailure("AI_UNAVAILABLE")
        with engine.begin() as db:
            claimed = _claimed(db, claim)
            if not claimed or prepare(db, claimed, active(), draft.version) != draft:
                raise changed()
            start_call(db, call)
        sent = True

    reply = error = candidate = None
    try:
        reply = adapters[draft.purpose](draft, before_post)
        if not sent:
            raise ProviderFailure("AI_NOT_SENT")
        candidate = resolve(validate(draft, reply.candidate), draft.context)
    except Problem as exc:
        error = ProviderFailure(exc.code)
    except ProviderFailure as exc:
        error = exc
    except Exception:
        error = ProviderFailure("AI_UNAVAILABLE" if sent else "AI_NOT_SENT")

    with engine.begin() as db:
        claimed = _claimed(db, claim)
        if not claimed:
            return True
        stale = None
        try:
            if prepare(db, claimed, active(), draft.version) != draft:
                raise changed()
        except Problem as problem:
            stale = problem
        status, code = settle(db, call, sent, reply, error, stale)
        _finish(db, jid, status, code, candidate)
    return True
