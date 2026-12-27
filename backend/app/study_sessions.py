"""Study timer. Closed tabs do not end a segment or create a record."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.auth import Current
from app.http import Database, Problem, Result
from app.plans import advance
from app.records import Minutes, Mode, Outcome, Position, Record, Seconds, read_record
from app.route_planner import Material
from app.study_options import Activity, choose, options
from app.week import Context, planning_context
from app.writes import begin_write

router = APIRouter()


def now_utc() -> datetime:
    return datetime.now(UTC)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Start(Command):
    task_id: UUID | None = None
    recommendation_id: UUID | None = None
    item_id: str | None = None
    stop_at: Position | None = None


class Update(Command):
    version: int = Field(strict=True, ge=1)
    position: Position | None = None


class Transition(Update):
    action: Literal["pause", "resume", "abandon", "position"]
    segment_sec: Seconds | None = None


class Finish(Update):
    result: Outcome
    duration_mode: Mode | None = None
    duration_sec: Seconds | None = None
    remaining_min: Minutes | None = None
    feeling: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=1000)


class Pause(BaseModel):
    start: datetime
    end: datetime | None


class Session(BaseModel):
    id: UUID
    task_id: UUID
    recommendation_id: UUID | None
    state: Literal["running", "paused", "settled", "abandoned"]
    version: int
    scope_kind: Literal["task", "step"]
    estimated_min: int | None
    stop_at: str | None
    position: str | None
    title: str
    completion_rule: str
    material: Material | None
    started_at: datetime
    segment_started_at: datetime | None
    segment_sec: int
    elapsed_sec: int
    pauses: list[Pause]
    record_id: UUID | None


class Sessions(BaseModel):
    items: list[Session]


_QUERY = """
    SELECT s.*,t.public_id AS task_ref,r.public_id AS record_ref
      FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
      LEFT JOIN study_records r ON (s.user_id,s.id)=(r.user_id,r.session_id)
     WHERE s.user_id=:uid
"""


def segment(row, now: datetime) -> int:
    return (
        max(0, int((now - row.segment_started_at).total_seconds())) if row.segment_started_at else 0
    )


def _scope(row, activities: list[Activity]) -> Activity | None:
    for item in activities:
        if (
            item.task_id == row.task_ref
            and item.recommendation_id == row.recommendation_id
            and item.material
            and item.material.item_id == row.item_code
            and item.scope_kind == row.scope_kind
            and item.stop_at == row.stop_at
        ):
            return item
    return None


def _estimate(row, activity: Activity | None) -> int | None:
    if row.ended_at or (activity and activity.estimated_min == row.estimated_min):
        return row.estimated_min
    return None


def _present(row, activities: list[Activity], now: datetime) -> Session:
    running = segment(row, now)
    activity = _scope(row, activities)
    return Session.model_validate(
        {
            **row._mapping,
            "task_id": row.task_ref,
            "record_id": row.record_ref,
            "material": activity.material if activity else None,
            "estimated_min": _estimate(row, activity),
            "segment_sec": running,
            "elapsed_sec": row.elapsed_sec + running,
        }
    )


def _row(db: Connection, uid: int, sid: UUID):
    row = db.execute(text(_QUERY + " AND s.id=:id"), {"uid": uid, "id": sid}).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这次学习。")
    return row


def open_sessions(db: Connection, uid: int) -> list[Session]:
    rows = db.execute(
        text(
            _QUERY
            + """
        AND s.state IN ('running','paused') ORDER BY (s.state='running') DESC,s.started_at DESC
    """
        ),
        {"uid": uid},
    ).all()
    if not rows:
        return []
    activities = options(db, uid)
    now = now_utc()
    return [_present(r, activities, now) for r in rows]


def _require_free(db: Connection, uid: int) -> None:
    running = db.scalar(
        text("SELECT id FROM study_sessions WHERE user_id=:uid AND state='running'"), {"uid": uid}
    )
    if running:
        raise Problem(
            409,
            "SESSION_RUNNING",
            "请先核对并暂停正在计时的学习。",
            details={"session_id": str(running)},
        )


def _mutable(row, version: int) -> None:
    if row.state == "settled":
        raise Problem(
            409,
            "SESSION_ALREADY_SETTLED",
            "这次学习已经保存。",
            details={"record_id": str(row.record_ref)},
        )
    if row.state == "abandoned":
        raise Problem(409, "SESSION_ABANDONED", "这次学习已放弃。")
    if row.version != version:
        raise Problem(409, "VERSION_MISMATCH", "另一窗口已更新这次学习，请重新核对。")


def _needs_check(row, ctx: Context, now: datetime, login: int) -> bool:
    return row.state == "running" and (
        row.segment_login_id != login
        or segment(row, now) > 4 * 3600
        or row.segment_started_at.astimezone(ctx.now.tzinfo).date()
        != now.astimezone(ctx.now.tzinfo).date()
    )


@router.get("/study-sessions")
def listing(request: Request, current: Current, db: Database) -> Result[Sessions]:
    return Result(
        data=Sessions(items=open_sessions(db, current.user_id)), trace_id=request.state.trace_id
    )


@router.get("/study-sessions/{sid}")
def detail(sid: UUID, request: Request, current: Current, db: Database) -> Result[Session]:
    row = _row(db, current.user_id, sid)
    return Result(
        data=_present(row, options(db, current.user_id), now_utc()), trace_id=request.state.trace_id
    )


@router.post(
    "/study-sessions", status_code=201, responses={200: {"description": "复用已有学习会话"}}
)
def start(
    body: Start, request: Request, response: Response, current: Current, db: Database
) -> Result[Session]:
    if bool(body.task_id) == bool(body.recommendation_id):
        raise Problem(422, "VALIDATION_FAILED", "请选择一项练习或复习建议。")
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    if write.replay:
        response.status_code = 200
        return detail(UUID(write.replay), request, current, db)
    sid = db.scalar(
        text("""
        SELECT s.id FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
        WHERE s.user_id=:uid
        AND s.state IN ('running','paused') AND (
            (t.public_id=:task AND s.recommendation_id IS NULL) OR s.recommendation_id=:review)
    """),
        {"uid": uid, "task": body.task_id, "review": body.recommendation_id},
    )
    if sid:
        if body.recommendation_id:
            choose(db, uid, None, body.recommendation_id, body.stop_at)
        response.status_code = 200
    else:
        _require_free(db, uid)
        choice = choose(db, uid, body.task_id, body.recommendation_id, body.stop_at)
        item = choice.material.item_id if choice.material else None
        if body.item_id is not None and body.item_id != item:
            raise Problem(422, "INVALID_REFERENCE", "请重新确认学习材料。")
        sid = db.execute(
            text("""
            INSERT INTO study_sessions(user_id,task_id,recommendation_id,item_code,title,completion_rule,
               scope_kind,stop_at,estimated_min,position,state,started_at,segment_started_at,segment_login_id)
            SELECT :uid,t.id,:review,:item,:title,:rule,:scope,:stop,:estimate,:position,'running',:now,:now,:login
              FROM tasks t WHERE t.user_id=:uid AND t.public_id=:task RETURNING id
        """),
            {
                "uid": uid,
                "task": choice.task_id,
                "review": choice.recommendation_id,
                "item": item,
                "title": choice.title,
                "rule": choice.completion_rule,
                "scope": choice.scope_kind,
                "stop": choice.stop_at,
                "estimate": choice.estimated_min,
                "position": choice.position,
                "now": now_utc(),
                "login": current.session_id,
            },
        ).scalar_one()
    write.remember(str(sid))
    return detail(sid, request, current, db)


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise Problem(422, "VALIDATION_FAILED", message)


def _reconcile(
    row, body: Transition, ctx: Context, now: datetime, login: int
) -> tuple[str, int, list[dict]]:
    """Return state, credited whole seconds, and a log of excluded intervals."""
    pauses = list(row.pauses)
    elapsed = row.elapsed_sec
    if row.state == "paused":
        _check(
            body.action == "resume" and body.segment_sec is None,
            "暂停后请直接继续，不需要补计时间。",
        )
        pauses[-1]["end"] = now.isoformat()
        return "running", elapsed, pauses
    seconds = body.segment_sec
    if body.action == "resume" or _needs_check(row, ctx, now, login):
        _check(seconds is not None, "请先核对本段实际学习时间。")
    passed = segment(row, now)
    count = seconds if seconds is not None else passed
    _check(count <= passed, "实际学习时间不能超过这段经过的时间。")
    resume = body.action == "resume"
    if not resume or count < passed:
        cut = row.segment_started_at + timedelta(seconds=count) if count < passed else now
        pauses.append({"start": cut.isoformat(), "end": now.isoformat() if resume else None})
    return ("running" if resume else "paused"), elapsed + count, pauses


@router.post("/study-sessions/{sid}/transitions")
def transition(
    sid: UUID,
    body: Transition,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Session]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        return detail(sid, request, current, db)
    row = _row(db, uid, sid)
    _mutable(row, body.version)
    now = now_utc()
    state, elapsed, pauses, started = row.state, row.elapsed_sec, row.pauses, row.segment_started_at
    if body.action in {"position", "abandon"}:
        _check(body.segment_sec is None, "这个操作不修改本段时间。")
        if body.action == "position":
            _check(body.position is not None, "请填写学习位置。")
        else:
            state, started = "abandoned", None
            if row.state == "paused":
                pauses[-1]["end"] = now.isoformat()
    else:
        if body.action == "resume" and row.state == "paused":
            _require_free(db, uid)
        if body.action == "resume" and not _scope(row, options(db, uid)):
            raise Problem(409, "STATE_CONFLICT", "原活动不再适用，可按实际用时保存或放弃。")
        state, elapsed, pauses = _reconcile(row, body, ctx, now, current.session_id)
        started = now if state == "running" else None
    db.execute(
        text("""
        UPDATE study_sessions SET state=:state,elapsed_sec=:elapsed,segment_started_at=:started,
            ended_at=:ended,position=coalesce(:position,position),pauses=:pauses,version=version+1,
            position_edited=position_edited OR CAST(:position AS text) IS NOT NULL,
            segment_login_id=:login
        WHERE user_id=:uid AND id=:sid
    """),
        {
            "uid": uid,
            "sid": sid,
            "state": state,
            "elapsed": elapsed,
            "started": started,
            "ended": now if state == "abandoned" else None,
            "position": body.position,
            "login": current.session_id if body.action == "resume" else row.segment_login_id,
            "pauses": Jsonb(pauses),
        },
    )
    write.remember(str(sid))
    return detail(sid, request, current, db)


def _duration(
    db: Connection, row, body: Finish, ctx: Context, now: datetime, login: int
) -> tuple[Mode, int]:
    mode = body.duration_mode or ("corrected" if body.duration_sec is not None else "measured")
    if mode == "corrected":
        if body.duration_sec is None:
            raise Problem(422, "VALIDATION_FAILED", "请给出修正后的实际时长。")
        return mode, body.duration_sec
    _check(body.duration_sec is None, "指定秒数时请选择手动修正。")
    if mode == "estimated":
        valid = _estimate(row, _scope(row, options(db, ctx.uid)))
        if valid is None:
            raise Problem(422, "VALIDATION_FAILED", "本次范围没有可靠估时，请核对实际用时。")
        return mode, valid * 60
    _check(not _needs_check(row, ctx, now, login), "请先核对实际学习时间。")
    return mode, row.elapsed_sec + segment(row, now)


@router.post("/study-sessions/{sid}/finish", status_code=201)
def finish(
    sid: UUID, body: Finish, request: Request, response: Response, current: Current, db: Database
) -> Result[Record]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        rid = UUID(write.replay)
    else:
        row = _row(db, uid, sid)
        _mutable(row, body.version)
        _check(
            row.scope_kind != "step" or body.result != "completed",
            "短步骤只记录部分进度，原任务仍可继续。",
        )
        _check(
            body.remaining_min is None
            or (body.result == "partial" and row.recommendation_id is None),
            "只为部分完成的原任务记录剩余时间。",
        )
        now = now_utc()
        mode, duration = _duration(db, row, body, ctx, now, current.session_id)
        position = row.position if body.position is None else body.position
        pauses = list(row.pauses)
        if row.state == "paused":
            pauses[-1]["end"] = now.isoformat()
        # Durations are credited exactly once, to the local day of settlement.
        day = ctx.now.date() if ctx.sample else now.astimezone(ctx.now.tzinfo).date()
        params = {
            "uid": uid,
            "sid": sid,
            "tid": row.task_id,
            "review": row.recommendation_id,
            "now": now,
            "day": day,
            "duration": duration,
            "mode": mode,
            "origin": "study:" + str(sid),
            "title": row.title,
            "item": row.item_code,
            "result": body.result,
            "scope": row.scope_kind,
            "position": position,
            "remaining": body.remaining_min,
            "feeling": body.feeling,
            "note": body.note,
            "pauses": Jsonb(pauses),
        }
        rid = db.execute(
            text("""
            INSERT INTO study_records(user_id,task_id,session_id,recommendation_id,occurred_at,
                local_day,duration_sec,duration_mode,origin_key,title,item_code,result,scope_kind,
                position,remaining_min,feeling,note)
            VALUES(:uid,:tid,:sid,:review,:now,:day,:duration,:mode,:origin,:title,:item,
                   :result,:scope,:position,:remaining,:feeling,:note) RETURNING public_id
        """),
            params,
        ).scalar_one()
        db.execute(
            text("""
            UPDATE study_sessions SET state='settled',ended_at=:now,elapsed_sec=:duration,
                segment_started_at=NULL,position=:position,pauses=:pauses,version=version+1
            WHERE user_id=:uid AND id=:sid
        """),
            params,
        )
        if body.result == "completed" and not row.recommendation_id:
            db.execute(
                text("""
                UPDATE tasks SET state='completed',completed_at=:now WHERE user_id=:uid AND id=:tid
            """),
                params,
            )
        advance(db, uid)
        write.remember(str(rid))
    record = read_record(db, uid, rid)
    response.headers["ETag"] = record.etag
    response.headers["Location"] = f"/api/v1/records/{rid}"
    return Result(data=record, trace_id=request.state.trace_id)
