"""Owner-only candidate drafts. Only an explicit profile decision applies a preference."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import profile, service_policy
from app.auth import Current, lock_current
from app.config import GoalProvider
from app.http import Database, Problem, Result, active_goal_provider
from app.review_jobs import invalid_state
from app.service_candidates import (
    Context,
    Draft,
    ProfileSubmission,
    Purpose,
    Strict,
    Submission,
    context,
    unsafe,
)
from app.service_policy import Gate, gate
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()


class ServiceJob(BaseModel):
    id: UUID
    purpose: Purpose
    public_review: bool
    status: str
    version: int
    expires_at: datetime
    error_code: str | None
    decision: Literal["accept", "reject"] | None
    result: dict | None = None

    @property
    def etag(self) -> str:
        return f'"service-{self.id}-{self.version}"'


class Decision(Strict):
    version: int = Field(gt=0)
    decision: Literal["accept", "reject"]


class Material(BaseModel):
    item_code: str
    title: str
    resource_title: str
    minutes: int


@router.get("/service-materials")
def materials(request: Request, current: Current, db: Database) -> Result[list[Material]]:
    from app.route_planner import reviewed_chapters

    reviewed = reviewed_chapters(db)
    public = set(
        db.scalars(
            text("""
        SELECT i.code FROM resource_items i JOIN resources r ON r.code=i.resource_code
         WHERE i.active AND r.owner_id IS NULL AND r.status='published'
    """)
        )
    )
    items = {
        code: Material(
            item_code=code,
            title=chapter.title,
            resource_title=chapter.resource_title,
            minutes=chapter.minutes,
        )
        for (code, _), chapter in reviewed.items()
        if code in public
    }
    return Result(data=[items[key] for key in sorted(items)], trace_id=request.state.trace_id)


def changed() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "资料、授权或有效期已变化，请重新核对。")


def _config(request: Request, purpose: str) -> GoalProvider | None:
    config = active_goal_provider(request)
    return config if service_policy.deployed(request, config, purpose) else None


def _authority(
    db: Connection,
    uid: int,
    purpose: str,
    public: bool,
    config: GoalProvider | None,
    *,
    epoch: int | None = None,
    lock: bool = True,
    consent_request: Request | None = None,
) -> tuple[Gate, int]:
    if not config:
        raise Problem(503, "AI_DISABLED", "此用途未启用，仍可手动处理。")
    policy = gate(db, purpose, epoch, lock=lock)
    row = db.execute(
        text("""
        SELECT u.status,u.role,u.ai_enabled,u.public_id,u.auth_rev,p.revision,p.target
          FROM users u LEFT JOIN service_permissions p ON p.user_id=u.id AND p.purpose=:purpose
         WHERE u.id=:uid
    """),
        {"uid": uid, "purpose": purpose},
    ).one_or_none()
    if not row or row.status != "active" or (public and row.role != "admin"):
        raise Problem(403, "FORBIDDEN", "没有这项分析的权限。")
    if not row.ai_enabled or row.target != config.scope:
        raise Problem(403, "CONSENT_REQUIRED", "请在 AI 活动页核对总开关和对应用途的授权。")
    if consent_request is not None:
        # Bind the displayed account, authorization revision and deployment to this
        # submission. Existing jobs keep their purpose-specific revision.
        check_version(
            consent_request, service_policy.consent_tag(row.public_id, row.auth_rev, config)
        )
    return policy, row.revision


def lookup(db: Connection, uid: int, jid: UUID, *, lock: bool = False):
    row = db.execute(
        text(
            """
        SELECT *,expires_at<=clock_timestamp() AS expired FROM service_drafts
         WHERE user_id=:uid AND id=:id
    """
            + (" FOR UPDATE" if lock else "")
        ),
        {"uid": uid, "id": jid},
    ).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这项分析。")
    return row


def _tag(uid: int, purpose: str, content: str, codes: list[str], public: bool) -> str:
    return fingerprint([uid, purpose, content, codes, public])


def _preview_tag(source: Context, epoch: int, revision: int, target: str) -> str:
    return f'"profile-review-{fingerprint([source.tag, epoch, revision, target])}"'


@router.get("/service-profile-preview")
def preview_profile(
    request: Request, response: Response, current: Current, db: Database
) -> Result[profile.DurationSummary]:
    lock_current(db, request, current)
    uid = current.user_id
    config = _config(request, "profile_review")
    policy, revision = _authority(db, uid, "profile_review", False, config, consent_request=request)
    source = context(db, "profile_review", [], uid=uid)
    assert config is not None and source.evidence is not None
    response.headers["ETag"] = _preview_tag(source, policy.epoch, revision, config.scope)
    return Result(data=source.evidence.summary, trace_id=request.state.trace_id)


def _profile_source(uid: int, evidence: profile.DurationEvidence) -> str:
    # A profile edit changes the preview tag but is not new statistical evidence.
    return fingerprint([uid, "profile_review", evidence.summary.model_dump()])


def _checked_advice(
    evidence: profile.DurationEvidence, candidate: object
) -> profile.DurationAdvice:
    try:
        advice = profile.DurationAdvice.model_validate(candidate)
    except ValueError:
        raise changed() from None
    if not advice.matches(evidence.summary):
        raise changed()
    return advice


def verify(
    db: Connection, row, config: GoalProvider | None, *, lock: bool = True
) -> tuple[Gate, Context]:
    policy, revision = _authority(
        db, row.user_id, row.purpose, row.public_review, config, epoch=row.service_epoch, lock=lock
    )
    if not config or revision != row.auth_rev or row.target != config.scope:
        raise Problem(403, "CONSENT_REQUIRED", "授权已变化，旧建议已失效。")
    if row.expired:
        raise changed()
    source = context(db, row.purpose, row.item_codes, uid=row.user_id)
    if source.tag != row.context_tag:
        raise changed()
    if source.evidence and (
        row.source_text is not None
        or row.public_review
        or row.source_tag != _profile_source(row.user_id, source.evidence)
    ):
        raise changed()
    return policy, source


def prepare(db: Connection, row, config: GoalProvider | None, version: str | None = None) -> Draft:
    policy, source = verify(db, row, config)
    if source.evidence:
        return Draft(row.purpose, "", source, version or policy.template)
    if not row.source_text or row.source_tag != _tag(
        row.user_id, row.purpose, row.source_text, row.item_codes, row.public_review
    ):
        raise changed()
    return Draft(
        row.purpose, row.source_text, source.for_input(row.source_text), version or policy.template
    )


def _submit(
    db: Connection, request: Request, uid: int, body: Submission | ProfileSubmission
) -> UUID:
    config = _config(request, body.purpose)
    public = isinstance(body, Submission) and body.public_review
    codes = body.item_codes if isinstance(body, Submission) else []
    # Profile submissions already use If-Match for the authorized statistics preview.
    policy, revision = _authority(
        db,
        uid,
        body.purpose,
        public,
        config,
        consent_request=request if isinstance(body, Submission) else None,
    )
    assert config is not None
    if isinstance(body, Submission) and unsafe(body.text):
        raise Problem(422, "PRIVATE_INPUT", "内容可能含隐私、链接或凭据。请删减或手动填写。")
    source = context(db, body.purpose, codes, uid=uid)
    if isinstance(body, ProfileSubmission):
        assert source.evidence
        check_version(request, _preview_tag(source, policy.epoch, revision, config.scope))
        content = None
        tag = _profile_source(uid, source.evidence)
    else:
        content = body.text
        tag = _tag(uid, body.purpose, content, codes, public)
    # Keep the catalog tag independent from private text, which is erased after the call.
    draft = Draft(body.purpose, content or "", source.for_input(content or ""), policy.template)
    draft.body(config)
    params = {
        "uid": uid,
        "purpose": body.purpose,
        "content": content,
        "codes": codes,
        "tag": tag,
        "context": source.tag,
        "public": public,
        "rev": revision,
        "target": config.scope,
        "epoch": policy.epoch,
    }
    previous = db.execute(
        text("""
        SELECT d.id,d.status,d.decision,d.auth_rev,d.service_epoch,d.context_tag,d.expires_at<=clock_timestamp() AS expired,
               c.state AS call_state
          FROM service_drafts d LEFT JOIN ai_calls c ON c.user_id=d.user_id AND c.purpose=d.purpose
             AND c.source_id=d.id AND c.source_version=1
         WHERE d.user_id=:uid AND d.purpose=:purpose AND d.source_tag=:tag FOR UPDATE OF d
    """),
        params,
    ).one_or_none()
    if not previous:
        return db.execute(
            text("""
            INSERT INTO service_drafts(user_id,purpose,source_tag,source_text,item_codes,context_tag,
                public_review,auth_rev,target,service_epoch)
            VALUES(:uid,:purpose,:tag,:content,:codes,:context,:public,:rev,:target,:epoch)
            RETURNING id
        """),
            params,
        ).scalar_one()
    if source.evidence and previous.decision:
        # Return a receipt only. Never reconstruct a deleted or rejected preference.
        return previous.id
    # Only a new explicit request may requeue an attempt that demonstrably never left.
    if previous.status in ("cancelled", "failed", "stale") and previous.call_state in (
        None,
        "cancelled",
    ):
        # A new authorization or context retires the old polling URL.
        return db.execute(
            text("""
            UPDATE service_drafts SET auth_rev=:rev,target=:target,service_epoch=:epoch,
                context_tag=:context,source_text=:content,status='queued',version=version+1,
                error_code=NULL,created_at=clock_timestamp(),started_at=NULL,finished_at=NULL,
                expires_at=clock_timestamp()+interval '24 hours'
            WHERE id=:id AND user_id=:uid RETURNING id
        """),
            {**params, "id": previous.id},
        ).scalar_one()
    if (
        previous.auth_rev != revision
        or previous.service_epoch != policy.epoch
        or previous.context_tag != source.tag
        or previous.expired
    ):
        raise changed()
    return previous.id


def visible(db: Connection, request: Request, uid: int, jid: UUID) -> ServiceJob:
    row = lookup(db, uid, jid)
    value = ServiceJob.model_validate(row._mapping)
    if row.purpose == "profile_review" and row.decision:
        return value
    if row.status in ("queued", "running", "succeeded"):
        try:
            _, source = verify(db, row, _config(request, row.purpose), lock=False)
            if source.evidence and row.status == "succeeded":
                _checked_advice(source.evidence, row.candidate)
        except Problem as error:
            value.status = invalid_state(error)
            value.error_code = error.code
            value.decision = None
        else:
            if row.status == "succeeded" and row.decision != "reject":
                value.result = row.candidate
                if source.evidence and row.candidate:
                    value.result = {
                        **row.candidate,
                        "statistics": source.evidence.summary.model_dump(),
                    }
    return value


@router.get("/service-jobs/{jid}")
def read_job(
    jid: UUID,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[ServiceJob]:
    value = visible(db, request, current.user_id, jid)
    response.headers["ETag"] = value.etag
    if value.status in ("queued", "running"):
        response.headers["Retry-After"] = "2"
    return Result(data=value, trace_id=request.state.trace_id)


@router.post("/service-jobs")
def submit(
    body: Submission | ProfileSubmission,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[ServiceJob]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if write.replay:
        jid = UUID(write.replay)
    else:
        jid = _submit(db, request, uid, body)
        write.remember(str(jid))
    result = read_job(jid, request, response, current, db)
    response.headers["Location"] = f"/api/v1/service-jobs/{jid}"
    if result.data.status in ("queued", "running"):
        response.status_code = 202
    return result


@router.post("/service-jobs/{jid}/decisions")
def decide(
    jid: UUID, body: Decision, request: Request, response: Response, current: Current, db: Database
) -> Result[ServiceJob]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if not write.replay:
        row = lookup(db, uid, jid, lock=True)
        check_version(request, ServiceJob.model_validate(row._mapping).etag)
        _, source = verify(db, row, _config(request, row.purpose))
        if (
            row.version != body.version
            or row.status != "succeeded"
            or row.decision
            or not row.candidate
        ):
            raise Problem(409, "STATE_CONFLICT", "候选已处理或已失效，请刷新。")
        if source.evidence and body.decision == "accept":
            advice = _checked_advice(source.evidence, row.candidate)
            profile.accept_duration(db, uid, source.evidence, advice)
        db.execute(
            text("""
            UPDATE service_drafts SET version=version+1,decision=:choice,
                candidate=CASE WHEN :reject OR purpose='profile_review' THEN NULL ELSE candidate END
             WHERE id=:id AND user_id=:uid
        """),
            {"id": jid, "uid": uid, "choice": body.decision, "reject": body.decision == "reject"},
        )
        if row.public_review:
            db.execute(
                text("""
                INSERT INTO service_events(actor_id,action,detail) VALUES(:uid,'mapping_review',:detail)
            """),
                {"uid": uid, "detail": Jsonb({"job_id": str(jid), "decision": body.decision})},
            )
        write.remember(str(jid))
    return read_job(jid, request, response, current, db)
