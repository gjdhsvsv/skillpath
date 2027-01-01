"""Owner-only profiles. Nothing inferred takes effect without an explicit decision."""

import json
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
    field_validator,
)
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.s1 import member
from app.writes import begin_write, check_version, fingerprint

router = APIRouter(prefix="/me")
Key = Literal["preferred_language", "media_types", "free_only", "session_min"]
Media = Literal["course", "video", "book", "document", "project", "tutorial", "reference"]
Source = Literal["model", "statistics"]
State = Literal["pending", "accepted", "edited", "rejected", "superseded"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Manual(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    background: Short | None = None
    major: Short | None = None
    long_term_goal: Short | None = None
    foundation: Short | None = None
    preferred_language: Literal["zh-CN", "en"] | None = None
    media_types: list[Media] | None = Field(default=None, min_length=1, max_length=7)
    free_only: StrictBool | None = None
    session_min: int | None = Field(default=None, strict=True, ge=1, le=1440)

    @field_validator("media_types")
    @classmethod
    def distinct(cls, values: list[Media] | None) -> list[Media] | None:
        if values and len(values) != len(set(values)):
            raise ValueError("请选择不同的资源形式。")
        return values


class ProfileInput(Manual):
    disabled_inferences: list[Key] = Field(default_factory=list, max_length=4)


class Statistics(BaseModel):
    record_count: int
    total_sec: int
    unknown_count: int
    sample_count: int
    first_day: date | None
    last_day: date | None
    median_sec: int | None


class Preferences(BaseModel):
    exists: bool
    version: int | None
    manual: dict[str, object]
    effective: dict[str, object]
    sources: dict[str, str]
    disabled_inferences: list[Key]


class Profile(Preferences):
    statistics: Statistics


class Basis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Short
    count: int | None = Field(default=None, ge=1)
    first_day: date | None = None
    last_day: date | None = None
    median_sec: int | None = None


class Suggestion(BaseModel):
    id: UUID
    preference_key: Key
    source: Source
    proposed_value: object
    basis: Basis
    scope: str
    state: State
    version: int


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(strict=True, ge=1)
    decision: Literal["accept", "edit", "reject", "delete"]
    value: object = None


class Receipt(BaseModel):
    id: UUID
    decision: str


# Use the same sample for the local summary and the independently authorized
# review. Membership survives a write rollback, including for ungraded sessions.
_SAMPLE = """source='session' AND duration_mode IN ('measured','corrected')
             AND duration_sec BETWEEN 1 AND 86400
             AND (result='completed' OR EXISTS (SELECT FROM s1_rollout WHERE user_id=:uid))"""


def statistics(db: Connection, uid: int) -> Statistics:
    row = (
        db.execute(
            text(f"""
        WITH records AS (
            SELECT local_day,duration_sec,({_SAMPLE}) AS sample
            FROM study_records WHERE user_id=:uid AND deleted_at IS NULL
        )
        SELECT count(*) AS record_count,coalesce(sum(duration_sec),0) AS total_sec,
               count(*) FILTER(WHERE duration_sec IS NULL) AS unknown_count,
               count(*) FILTER(WHERE sample) AS sample_count,
               min(local_day) FILTER(WHERE sample) AS first_day,
               max(local_day) FILTER(WHERE sample) AS last_day,
               percentile_disc(0.5) WITHIN GROUP(ORDER BY duration_sec) FILTER(WHERE sample) AS median_sec
        FROM records
    """),
            {"uid": uid},
        )
        .mappings()
        .one()
    )
    return Statistics.model_validate(row)


def _preferences(db: Connection, uid: int) -> Preferences:
    stored = db.execute(
        text("""
        SELECT manual,disabled_inferences,version FROM learner_profiles WHERE user_id=:uid
    """),
        {"uid": uid},
    ).one_or_none()
    manual = stored.manual if stored else {}
    disabled = stored.disabled_inferences if stored else []
    effective = dict(manual)
    sources = dict.fromkeys(manual, "manual")
    for row in db.execute(
        text("""
        SELECT preference_key,proposed_value,source,state FROM profile_suggestions
        WHERE user_id=:uid AND state IN ('accepted','edited')
    """),
        {"uid": uid},
    ):
        if row.preference_key not in manual and row.preference_key not in disabled:
            effective[row.preference_key] = row.proposed_value
            sources[row.preference_key] = "edited" if row.state == "edited" else row.source
    return Preferences(
        exists=stored is not None,
        version=stored.version if stored else None,
        manual=manual,
        effective=effective,
        sources=sources,
        disabled_inferences=disabled,
    )


def effective_preferences(db: Connection, uid: int) -> dict[str, object]:
    """Selection needs neither the owner's background nor a scan of all records."""
    fields = ("preferred_language", "media_types", "free_only", "session_min", "foundation")
    values = _preferences(db, uid).effective
    return {key: values[key] for key in fields if key in values}


def preferences(db: Connection, uid: int) -> Profile:
    return Profile(**_preferences(db, uid).model_dump(), statistics=statistics(db, uid))


def profile_tag(owner: UUID, value: Profile) -> str | None:
    if not value.exists:
        return None
    tag = fingerprint(value.model_dump(mode="json"))
    return f'"profile-{owner}-{tag}"'


@router.get("/profile")
def get_profile(
    request: Request, response: Response, current: Current, db: Database
) -> Result[Profile]:
    value = preferences(db, current.user_id)
    if tag := profile_tag(current.session.account.id, value):
        response.headers["ETag"] = tag
    return Result(data=value, trace_id=request.state.trace_id)


@router.put("/profile", responses={201: {"description": "首次保存档案"}})
def save_profile(
    body: ProfileInput, request: Request, response: Response, current: Current, db: Database
) -> Result[Profile]:
    lock_current(db, request, current)
    uid = current.user_id
    old = preferences(db, uid)
    check_version(request, profile_tag(current.session.account.id, old), allow_create=True)
    disabled = sorted(set(body.disabled_inferences))
    db.execute(
        text("""
        INSERT INTO learner_profiles(user_id,manual,disabled_inferences)
        VALUES(:uid,CAST(:manual AS jsonb),:disabled)
        ON CONFLICT(user_id) DO UPDATE SET manual=excluded.manual,
            disabled_inferences=excluded.disabled_inferences,version=learner_profiles.version+1
    """),
        {
            "uid": uid,
            "manual": body.model_dump_json(exclude_none=True, exclude={"disabled_inferences"}),
            "disabled": disabled,
        },
    )
    if disabled:
        db.execute(
            text("""
            UPDATE profile_suggestions SET state='superseded',decided_at=clock_timestamp(),version=version+1
            WHERE user_id=:uid AND preference_key=ANY(:disabled) AND state IN ('pending','accepted','edited')
        """),
            {"uid": uid, "disabled": disabled},
        )
        if "session_min" in disabled:
            discard_profile_reviews(db, uid)
    if not old.exists:
        response.status_code = 201
        response.headers["Location"] = request.url.path
    return get_profile(request, response, current, db)


def checked_value(key: Key, value: object) -> object:
    try:
        return Manual.model_validate({key: value}).model_dump(exclude_none=True)[key]
    except (ValidationError, KeyError):
        raise Problem(422, "VALIDATION_FAILED", "请检查更正后的偏好值。") from None


def check_enabled(db: Connection, uid: int, key: Key) -> None:
    if db.scalar(
        text("""
        SELECT :key=ANY(disabled_inferences) FROM learner_profiles WHERE user_id=:uid
    """),
        {"key": key, "uid": uid},
    ):
        raise Problem(409, "STATE_CONFLICT", "已关闭这类推断。")


def discard_profile_reviews(db: Connection, uid: int) -> None:
    """Also usable when replaying a deletion against a backup predating acceptance."""
    # Invalidate a live claim without interrupting its accounting transaction.
    db.execute(
        text("""
        UPDATE service_drafts SET source_text=NULL,candidate=NULL,context_tag='discarded',
               status=CASE WHEN status='running' THEN status ELSE 'stale' END,
               finished_at=CASE WHEN status='queued' THEN clock_timestamp() ELSE finished_at END,
               error_code='SOURCE_CHANGED',version=version+1
         WHERE user_id=:uid AND purpose='profile_review' AND decision IS NULL
           AND status IN ('queued','running','succeeded') AND context_tag<>'discarded'
    """),
        {"uid": uid},
    )


class DurationSummary(BaseModel):
    """The complete allowlist for a profile review request, including its preview."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    sample_count: int = Field(ge=3)
    median_sec: int = Field(ge=1, le=86400)
    lower_min: int = Field(ge=1, le=1440)
    upper_min: int = Field(ge=1, le=1440)


class DurationAdvice(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", hide_input_in_errors=True)
    session_min: int = Field(ge=1, le=1440)
    basis: Literal["lower", "median", "upper"]

    def matches(self, summary: DurationSummary) -> bool:
        return (
            self.session_min
            == {
                "lower": summary.lower_min,
                "median": _minutes(summary.median_sec),
                "upper": summary.upper_min,
            }[self.basis]
        )


@dataclass(frozen=True)
class DurationEvidence:
    summary: DurationSummary
    tag: str
    first_day: date
    last_day: date


def _minutes(seconds: int) -> int:
    return max(1, (seconds + 30) // 60)


def review_evidence(db: Connection, uid: int) -> DurationEvidence:
    """Keep the record revision, date range and profile version on this server."""
    check_enabled(db, uid, "session_min")
    row = db.execute(
        text(f"""
        SELECT count(*) AS samples,min(local_day) AS first_day,max(local_day) AS last_day,
               percentile_disc(ARRAY[0.25,0.5,0.75]::double precision[])
                   WITHIN GROUP (ORDER BY duration_sec) AS quartiles,
               bit_xor(hashtextextended(concat_ws('|',id,version,local_day,duration_sec),0)) AS revision,
               (SELECT version FROM learner_profiles WHERE user_id=:uid) AS profile_version
          FROM study_records
         WHERE user_id=:uid AND deleted_at IS NULL AND {_SAMPLE}
    """),
        {"uid": uid},
    ).one()
    if row.samples < 3:
        message = (
            "至少需要 3 次有效计时或手动修正过用时的学习会话。"
            if member(db, uid)
            else "至少需要 3 次已完成且用时有效的学习会话。"
        )
        raise Problem(409, "INSUFFICIENT_SAMPLES", message)
    lower, median, upper = row.quartiles
    summary = DurationSummary(
        sample_count=row.samples,
        median_sec=median,
        lower_min=_minutes(lower),
        upper_min=_minutes(upper),
    )
    tag = fingerprint([uid, "session_min", row.profile_version, row.revision, summary.model_dump()])
    return DurationEvidence(summary, tag, row.first_day, row.last_day)


def propose(
    db: Connection, uid: int, key: Key, value: object, *, source: Source, basis: Basis, scope: str
) -> UUID:
    """Trusted producers supply only the owner's validated, scoped evidence."""
    if not db.scalar(
        text("SELECT id FROM users WHERE id=:uid AND status='active' FOR NO KEY UPDATE"),
        {"uid": uid},
    ):
        raise Problem(409, "STATE_CONFLICT", "账号已停用。")
    check_enabled(db, uid, key)
    value = checked_value(key, value)
    if not scope.strip() or len(scope) > 120:
        raise Problem(422, "VALIDATION_FAILED", "请说明建议的适用范围。")
    db.execute(
        text("""
        UPDATE profile_suggestions SET state='superseded',version=version+1,decided_at=clock_timestamp()
        WHERE user_id=:uid AND preference_key=:key AND source=:source AND state='pending'
    """),
        {"uid": uid, "key": key, "source": source},
    )
    return db.execute(
        text("""
        INSERT INTO profile_suggestions(user_id,preference_key,source,proposed_value,basis,scope)
        VALUES(:uid,:key,:source,CAST(:value AS jsonb),CAST(:basis AS jsonb),:scope) RETURNING id
    """),
        {
            "uid": uid,
            "key": key,
            "source": source,
            "scope": scope.strip(),
            "value": json.dumps(value),
            "basis": basis.model_dump_json(),
        },
    ).scalar_one()


def suggestion(db: Connection, uid: int, sid: UUID) -> Suggestion:
    row = (
        db.execute(
            text("""
        SELECT * FROM profile_suggestions WHERE user_id=:uid AND id=:sid
    """),
            {"uid": uid, "sid": sid},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这条建议。")
    return Suggestion.model_validate(row)


@router.get("/profile-suggestions")
def suggestions(
    request: Request, current: Current, db: Database, state: State | None = None
) -> Result[list[Suggestion]]:
    rows = db.execute(
        text("""
        SELECT * FROM profile_suggestions WHERE user_id=:uid AND (:state='' OR state=:state)
        ORDER BY created_at DESC,id DESC
    """),
        {"uid": current.user_id, "state": state or ""},
    )
    return Result(
        data=[Suggestion.model_validate(row) for row in rows.mappings()],
        trace_id=request.state.trace_id,
    )


def local_basis(stats: Statistics, *, pilot: bool = False) -> Basis:
    if stats.median_sec is None:
        message = "暂无有效计时的学习会话。" if pilot else "暂无有实际用时的已完成学习会话。"
        raise Problem(409, "STATE_CONFLICT", message)
    description = (
        "按学习会话的计时或修正用时取中位数（偶数取较短的一次），不看学习结果。"
        "排除估算、未计时、零用时及超过一天的记录，四舍五入至分钟，至少 1 分钟。"
        if pilot
        else "按已完成会话的实际用时取中位数（偶数取较短的一次），排除估算、零用时及超过一天的记录，四舍五入至分钟，至少 1 分钟。"
    )
    return Basis(
        description=description,
        count=stats.sample_count,
        first_day=stats.first_day,
        last_day=stats.last_day,
        median_sec=stats.median_sec,
    )


class LocalSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/profile-suggestions", status_code=201)
def suggest_duration(
    request: Request,
    response: Response,
    current: Current,
    db: Database,
    body: LocalSuggestion | None = None,
) -> Result[Suggestion]:
    lock_current(db, request, current)
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    if write.replay:
        sid = UUID(write.replay)
    else:
        stats = statistics(db, uid)
        basis = local_basis(stats, pilot=member(db, uid))
        sid = propose(
            db,
            uid,
            "session_min",
            _minutes(stats.median_sec or 0),
            source="statistics",
            basis=basis,
            scope="选择学习材料时的单次时长偏好",
        )
        write.remember(str(sid))
    return Result(data=suggestion(db, uid, sid), trace_id=request.state.trace_id)


@router.post("/profile-suggestions/{sid}/decisions")
def decide(
    sid: UUID, body: Decision, request: Request, response: Response, current: Current, db: Database
) -> Result[Receipt]:
    if ("value" in body.model_fields_set) != (body.decision == "edit"):
        raise Problem(422, "VALIDATION_FAILED", "仅更正建议时需要提供新值。")
    lock_current(db, request, current)
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    result = Result(data=Receipt(id=sid, decision=body.decision), trace_id=request.state.trace_id)
    if write.replay:
        return result
    _apply_decision(db, uid, sid, body)
    write.remember(str(sid))
    return result


def _apply_decision(db: Connection, uid: int, sid: UUID, body: Decision) -> None:
    item = suggestion(db, uid, sid)
    if item.version != body.version:
        raise Problem(409, "VERSION_MISMATCH", "建议已变化，请刷新后重试。")
    args = {"uid": uid, "sid": sid, "key": item.preference_key}
    if body.decision == "delete":
        db.execute(text("DELETE FROM profile_suggestions WHERE user_id=:uid AND id=:sid"), args)
    else:
        editable = item.state in ("accepted", "edited") and (
            body.decision == "edit" or (body.decision == "reject" and item.source == "model")
        )
        if item.state != "pending" and not editable:
            raise Problem(409, "STATE_CONFLICT", "该建议已处理，请刷新后重试。")
        value = item.proposed_value
        if body.decision != "reject":
            check_enabled(db, uid, item.preference_key)
            if (
                item.source == "statistics"
                and item.state == "pending"
                and item.basis != local_basis(statistics(db, uid), pilot=member(db, uid))
            ):
                raise Problem(409, "STATE_CONFLICT", "统计依据已变化，请重新生成建议。")
            value = checked_value(
                item.preference_key, body.value if body.decision == "edit" else value
            )
            db.execute(
                text("""
                UPDATE profile_suggestions SET state='superseded',version=version+1,decided_at=clock_timestamp()
                WHERE user_id=:uid AND preference_key=:key AND id<>:sid AND state IN ('accepted','edited')
            """),
                args,
            )
        state = {"reject": "rejected", "edit": "edited", "accept": "accepted"}[body.decision]
        db.execute(
            text("""
            UPDATE profile_suggestions SET state=:state,proposed_value=CAST(:value AS jsonb),
                version=version+1,decided_at=clock_timestamp() WHERE user_id=:uid AND id=:sid
        """),
            dict(args, state=state, value=json.dumps(value)),
        )
    if body.decision in ("accept", "edit") or item.state in ("accepted", "edited"):
        db.execute(
            text("""
            INSERT INTO learner_profiles(user_id) VALUES(:uid)
            ON CONFLICT(user_id) DO UPDATE SET version=learner_profiles.version+1
        """),
            args,
        )


def accept_duration(
    db: Connection, uid: int, evidence: DurationEvidence, advice: DurationAdvice
) -> None:
    """The service decision is the owner's confirmation. No second pending copy."""
    if not advice.matches(evidence.summary):
        raise Problem(409, "SOURCE_CHANGED", "建议与统计依据不一致，请重新核对。")
    label = {"lower": "下四分位数", "median": "中位数", "upper": "上四分位数"}[advice.basis]
    summary = evidence.summary
    sample = "学习会话的计时或修正用时" if member(db, uid) else "已完成会话的实际用时"
    sid = propose(
        db,
        uid,
        "session_min",
        advice.session_min,
        source="model",
        basis=Basis(
            description=f"模型从{sample}中选取{label}，四分位区间为 {summary.lower_min} 至 {summary.upper_min} 分钟。已排除估算和无效用时。",
            count=summary.sample_count,
            median_sec=summary.median_sec,
            first_day=evidence.first_day,
            last_day=evidence.last_day,
        ),
        scope="选择学习材料时的单次时长偏好",
    )
    _apply_decision(db, uid, sid, Decision(version=1, decision="accept"))
