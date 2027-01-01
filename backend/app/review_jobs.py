"""Opt-in background review. The queue contains references, never the learner's text."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.config import GoalProvider
from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Database, Problem, Result, active_goal_provider
from app.model_access import private
from app.review_provider import ReviewCandidate, ReviewInput
from app.service_policy import consent_tag, gate
from app.writes import begin_write, check_version

router = APIRouter()


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["difficulty"]
    id: UUID


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Literal["difficulty_review"]
    source_ref: Source
    source_version: int = Field(strict=True, gt=0)


class Job(BaseModel):
    id: UUID
    source_id: UUID
    source_version: int
    status: Literal[
        "queued", "running", "failed", "needs_review", "stale", "cancelled", "succeeded"
    ]
    version: int
    error_code: str | None
    result: ReviewCandidate | None = None
    decision: Literal["accept", "reject"] | None = None
    chosen_action: str | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(strict=True, gt=0)
    decision: Literal["accept", "reject"]
    next_action: str | None = Field(default=None, min_length=1, max_length=180)


def _config(request: Request) -> GoalProvider | None:
    return active_goal_provider(request) if request.app.state.review_enabled else None


def source(
    db: Connection,
    uid: int,
    did: UUID,
    version: int,
    config: GoalProvider | None,
    *,
    revision: int | None = None,
    form_revision: int | None = None,
    manual_request: Request | None = None,
    target: str | None = None,
    epoch: int | None = None,
    lock: bool = True,
):
    """Return only the fixed lesson context and the explicitly submitted obstacle."""
    if not config or (target and target != config.scope):
        raise Problem(503, "AI_DISABLED", "外部困难分析未开启或配置已变化，仍可使用本机建议。")
    owner = db.execute(
        text(
            """
        SELECT public_id,status,ai_enabled,allow_difficulty_review,auth_rev,review_rev,review_target
        FROM users WHERE id=:uid
    """
            + (" FOR NO KEY UPDATE" if lock else "")
        ),
        {"uid": uid},
    ).one()
    # Match service administration's owner-before-settings lock order. A disabled
    # service still takes precedence over missing consent.
    policy = gate(db, "difficulty_review", epoch, lock=lock)
    if (
        owner.status != "active"
        or not owner.ai_enabled
        or not owner.allow_difficulty_review
        or owner.review_target != config.scope
        or (revision is not None and owner.review_rev != revision)
        or (form_revision is not None and owner.auth_rev != form_revision)
    ):
        raise Problem(403, "CONSENT_REQUIRED", "请核对困难分析授权。")
    row = db.execute(
        text(
            f"""
        SELECT d.source_version,d.category,d.categories,d.state,d.description,d.suggestion,d.chosen_action,
               {VISIBLE_SOURCE} AS visible,
               (SELECT bool_and(g.domain_id='python' AND g.template_code IS NOT DISTINCT FROM 'excel-monthly')
                  FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
                 WHERE l.user_id=d.user_id AND l.task_id=d.task_id
                   AND NOT l.skipped AND NOT l.removed AND g.state NOT IN ('trashed','archived')
               ) AS monthly
          FROM difficulties d WHERE d.user_id=:uid AND d.id=:did
    """
            + (" FOR UPDATE OF d" if lock else "")
        ),
        {"uid": uid, "did": did},
    ).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这条困难。")
    if not row.visible or row.source_version != version or row.state != "open":
        raise Problem(409, "SOURCE_CHANGED", "困难已变化，请核对当前记录。")
    # Older reports have an empty categories array and only a primary category.
    if (
        row.category != "knowledge"
        or set(row.categories) - {"knowledge"}
        or not row.description.strip()
    ):
        raise Problem(422, "VALIDATION_FAILED", "只分析单选知识困难并有具体描述的反馈。")
    if private(row.description):
        raise Problem(422, "PRIVATE_INPUT", "描述可能含隐私或链接，仅保留本机建议。")
    if manual_request is not None:
        check_version(manual_request, consent_tag(owner.public_id, owner.auth_rev, config))
    return (
        owner.review_rev,
        # Missing or mixed task context stays generic. Never use a learner's title.
        ReviewInput(
            topic="Python 合并 Excel 月报" if row.monthly else "自主学习练习",
            description=row.description,
        ),
        row,
        policy,
    )


def enqueue(
    db: Connection,
    request: Request,
    uid: int,
    did: UUID,
    version: int,
    *,
    automatic: bool = False,
    expected_revision: int | None = None,
) -> UUID | None:
    config = _config(request)
    try:
        revision, _, _, policy = source(
            db,
            uid,
            did,
            version,
            config,
            form_revision=expected_revision,
            manual_request=None if automatic else request,
        )
    except Problem:
        if automatic:
            return None
        raise
    assert config is not None
    params = {
        "uid": uid,
        "source": did,
        "v": version,
        "rev": revision,
        "target": config.scope,
        "epoch": policy.epoch,
    }
    # Source is locked. Retrying a save, linking a record, or requesting twice
    # cannot allocate another call for the same input.
    prior = db.execute(
        text("""
        SELECT id,auth_rev,target,service_epoch FROM review_jobs
        WHERE user_id=:uid AND source_id=:source AND source_version=:v
    """),
        params,
    ).one_or_none()
    if prior:
        if (
            prior.auth_rev != revision
            or prior.target != config.scope
            or prior.service_epoch != policy.epoch
        ):
            if automatic:
                return None
            raise Problem(409, "SOURCE_CHANGED", "旧授权下的分析已失效，不会自动重发。")
        return prior.id
    # Restoring the record cannot change this report's immutable description.
    # Only an earlier, definitely unsent attempt can permit a new explicit request.
    if version > 1 and db.scalar(
        text("""
        SELECT 1 FROM ai_calls WHERE user_id=:uid AND purpose='difficulty_review'
           AND source_id=:source AND source_version<:v AND state<>'cancelled' LIMIT 1
    """),
        params,
    ):
        if automatic:
            return None
        raise Problem(409, "SOURCE_CHANGED", "这条困难已有过分析请求，恢复记录后不会重复发送。")
    return db.execute(
        text("""
        INSERT INTO review_jobs(user_id,source_id,source_version,auth_rev,target,service_epoch)
        VALUES(:uid,:source,:v,:rev,:target,:epoch) RETURNING id
    """),
        params,
    ).scalar_one()


def _job(db: Connection, uid: int, jid: UUID, *, lock: bool = False):
    row = db.execute(
        text(
            "SELECT * FROM review_jobs WHERE id=:id AND user_id=:uid"
            + (" FOR UPDATE" if lock else "")
        ),
        {"id": jid, "uid": uid},
    ).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这项后台分析。")
    return row


def verify(db: Connection, row, config: GoalProvider | None, *, lock: bool = True):
    return source(
        db,
        row.user_id,
        row.source_id,
        row.source_version,
        config,
        revision=row.auth_rev,
        target=row.target,
        epoch=row.service_epoch,
        lock=lock,
    )


def invalid_state(problem: Problem) -> str:
    return "cancelled" if problem.code in {"CONSENT_REQUIRED", "AI_DISABLED"} else "stale"


def read_job(db: Connection, request: Request, uid: int, jid: UUID) -> Job:
    row = _job(db, uid, jid)
    result = Job.model_validate(row._mapping)
    try:
        _, _, data, _ = verify(db, row, _config(request), lock=False)
    except Problem as error:
        return result.model_copy(
            update={"status": invalid_state(error), "error_code": error.code, "decision": None}
        )
    if row.status == "succeeded":
        if row.decision == "accept":
            result.chosen_action = data.chosen_action
        elif not row.decision and data.suggestion:
            result.result = ReviewCandidate.model_validate(data.suggestion)
    return result


def submit_review(
    db: Connection, request: Request, response: Response, uid: int, body: ReviewRequest
) -> Result[Job]:
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        jid = UUID(write.replay)
    else:
        jid = enqueue(db, request, uid, body.source_ref.id, body.source_version)
        assert jid is not None
        write.remember(str(jid))
    job = read_job(db, request, uid, jid)
    response.headers["Location"] = f"/api/v1/jobs/{jid}"
    if job.status in ("queued", "running"):
        response.status_code = 202
        response.headers["Retry-After"] = "2"
    return Result(data=job, trace_id=request.state.trace_id)


@router.get("/jobs/{jid}")
def job(
    jid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Job]:
    value = read_job(db, request, current.user_id, jid)
    if value.status in ("queued", "running"):
        response.headers["Retry-After"] = "2"
    return Result(data=value, trace_id=request.state.trace_id)


@router.post("/jobs/{jid}/decisions")
def decide(
    jid: UUID, body: Decision, request: Request, response: Response, current: Current, db: Database
) -> Result[Job]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        row = _job(db, uid, jid, lock=True)
        lock_current(db, request, current)
        _, _, data, _ = verify(db, row, _config(request))
        if (
            body.version != row.version
            or row.status != "succeeded"
            or row.decision
            or not data.suggestion
        ):
            raise Problem(409, "STATE_CONFLICT", "这份建议已变化或已处理，请刷新核对。")
        if body.decision == "reject" and body.next_action is not None:
            raise Problem(422, "VALIDATION_FAILED", "拒绝时不用提供修改内容。")
        action = None
        if body.decision == "accept":
            action = body.next_action or ReviewCandidate.model_validate(data.suggestion).next_action
        params = {
            "uid": uid,
            "did": row.source_id,
            "jid": jid,
            "action": action,
            "decision": body.decision,
        }
        db.execute(
            text("""
            UPDATE difficulties SET chosen_action=:action,suggestion=NULL WHERE user_id=:uid AND id=:did
        """),
            params,
        )
        db.execute(
            text("""
            UPDATE review_jobs SET decision=:decision,version=version+1 WHERE user_id=:uid AND id=:jid
        """),
            params,
        )
        write.remember(str(jid))
    return job(jid, request, response, current, db)
