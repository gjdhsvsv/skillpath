"""Study timer. Closed tabs do not end a segment or create a record."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.plans import advance
from app.records import (
    Minutes,
    Mode,
    Outcome,
    Position,
    Record,
    Seconds,
    check_legacy_write,
    read_record,
)
from app.route_planner import Material
from app.s1 import enabled, guard_legacy_learning, member, require_write
from app.study_options import Activity, choose, options
from app.week import Context, planning_context
from app.writes import begin_write

router = APIRouter()


def now_utc() -> datetime:
    return datetime.now(UTC)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Start(Command):
    lesson_timer: bool = Field(default=False, strict=True)
    task_id: UUID | None = None
    recommendation_id: UUID | None = None
    item_id: str | None = None
    stop_at: Position | None = None


class Update(Command):
    version: int = Field(strict=True, ge=1)
    position: Position | None = None


class Transition(Update):
    lesson_timer: bool = Field(default=False, strict=True)
    action: Literal["pause", "hold", "resume", "abandon", "position"]
    segment_sec: Seconds | None = None


class FinishFields(Update):
    duration_mode: Mode | None = None
    duration_sec: Seconds | None = None
    remaining_min: Minutes | None = None
    feeling: str | None = Field(default=None, max_length=60)
    note: str | None = Field(default=None, max_length=1000)


class Finish(FinishFields):
    result: Outcome


class RecordFinish(FinishFields):
    intent: Literal["record_only"]
    result: None = None
    lesson_timer: bool = Field(default=False, strict=True)
    # An interrupted timer can be settled in one transaction. No credit for wall-clock absence.
    segment_sec: Seconds | None = None
    additional_sec: Seconds | None = None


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
    blocking_goal_ids: list[UUID] = Field(default_factory=list)


class Sessions(BaseModel):
    items: list[Session]


_QUERY = """
    SELECT s.*,t.public_id AS task_ref,r.public_id AS record_ref,
      ARRAY(
        SELECT g.public_id FROM task_goals l JOIN goals g
          ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        WHERE (l.user_id,l.task_id)=(s.user_id,s.task_id)
          AND NOT l.skipped AND g.state IN ('active','paused') AND s.state IN ('running','paused')
          AND NOT EXISTS (
            SELECT 1 FROM task_goals v JOIN goals other
              ON (other.user_id,other.id)=(v.user_id,v.goal_id)
            WHERE (v.user_id,v.task_id)=(l.user_id,l.task_id) AND NOT v.skipped
              AND v.goal_id<>l.goal_id AND other.state='active')
      ) AS blocking_goal_ids
      FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
      LEFT JOIN study_records r ON (s.user_id,s.id)=(r.user_id,r.session_id)
     WHERE s.user_id=:uid
"""


def segment(row, now: datetime) -> int:
    start = row.segment_started_at
    if row.state == "paused" and row.pauses:
        # A hold or account closure freezes the unchecked segment at the request.
        pause = row.pauses[-1]
        if pending := pause.get("pending_start"):
            start = datetime.fromisoformat(pending)
            now = datetime.fromisoformat(pause["start"])
    return max(0, int((now - start).total_seconds())) if start else 0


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
    seconds = segment(row, now)
    activity = _scope(row, activities)
    return Session.model_validate(
        {
            **row._mapping,
            "task_id": row.task_ref,
            "record_id": row.record_ref,
            "material": activity.material if activity else None,
            "estimated_min": _estimate(row, activity),
            "segment_sec": seconds,
            "elapsed_sec": row.elapsed_sec + (seconds if row.state == "running" else 0),
        }
    )


def _row(db: Connection, uid: int, sid: UUID):
    row = db.execute(text(_QUERY + " AND s.id=:id"), {"uid": uid, "id": sid}).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这次学习。")
    return row


def open_sessions(db: Connection, uid: int, *, workspace: bool = False) -> list[Session]:
    # A paused goal can be closed directly in the lesson. Its paused timer still
    # needs an explicit save or discard, even if no lesson is currently active.
    if workspace and enabled(db, uid, "lesson_v2"):
        workspace = False
    rows = db.execute(
        text(
            _QUERY
            + """
          AND s.state IN ('running','paused')
          AND (NOT :workspace OR s.state='running'
               OR s.pauses -> -1 ->> 'pending_start' IS NOT NULL OR EXISTS (
              SELECT 1 FROM task_goals l JOIN goals g ON (l.user_id,l.goal_id)=(g.user_id,g.id)
              WHERE l.user_id=:uid AND l.task_id=s.task_id AND NOT l.skipped AND g.state='active'))
          ORDER BY (s.state='running') DESC,s.started_at DESC
    """
        ),
        {"uid": uid, "workspace": workspace},
    ).all()
    if not rows:
        return []
    activities = options(db, uid)
    now = now_utc()
    return [_present(r, activities, now) for r in rows]


def require_timer_stopped(db: Connection, uid: int, *, resuming: UUID | None = None) -> None:
    running = db.scalar(
        text("""
        SELECT id FROM study_sessions WHERE user_id=:uid AND (
            state='running' OR (state='paused' AND pauses -> -1 ->> 'pending_start' IS NOT NULL
                AND id IS DISTINCT FROM CAST(:resuming AS uuid)))
    """),
        {"uid": uid, "resuming": resuming},
    )
    if running:
        raise Problem(
            409,
            "SESSION_RUNNING",
            "请先回到工作台核对用时，暂停或结束本次学习后再操作。",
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
    if row.state == "paused":
        return segment(row, now) > 0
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
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    if write.replay:
        response.status_code = 200
        return detail(UUID(write.replay), request, current, db)
    guard_legacy_learning(db, uid)
    if body.lesson_timer:
        require_write(db, uid, "lesson_v2")
        require_write(db, uid, "record_only")
    existing = db.execute(
        text("""
        SELECT s.id,s.item_code FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
        WHERE s.user_id=:uid
        AND s.state IN ('running','paused') AND (
            (t.public_id=:task AND s.recommendation_id IS NULL) OR s.recommendation_id=:review)
    """),
        {"uid": uid, "task": body.task_id, "review": body.recommendation_id},
    ).one_or_none()
    if existing:
        sid = existing.id
        if body.item_id is not None and body.item_id != existing.item_code:
            raise Problem(422, "INVALID_REFERENCE", "材料已变化，请刷新后重新核对。")
        if body.recommendation_id:
            choose(db, uid, None, body.recommendation_id, body.stop_at)
        response.status_code = 200
    else:
        require_timer_stopped(db, uid)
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


def _end_pause(pauses: list[dict], now: datetime) -> None:
    pauses[-1] = {"start": pauses[-1]["start"], "end": now.isoformat()}


def _reconcile(
    row, body: Transition, ctx: Context, now: datetime, login: int
) -> tuple[str, int, list[dict]]:
    """Return state, credited whole seconds, and a log of excluded intervals."""
    pauses = list(row.pauses)
    elapsed = row.elapsed_sec
    passed = segment(row, now)
    if body.action == "hold":
        _check(row.state == "running", "只能停止正在进行的计时。")
        _check("segment_sec" not in body.model_fields_set, "停止计时时请勿提交本段时长。")
        pause = {"start": now.isoformat(), "end": None}
        if passed:
            pause["pending_start"] = row.segment_started_at.isoformat()
        pauses.append(pause)
        return "paused", elapsed, pauses
    if row.state == "paused" and not passed:
        _check(
            body.action == "resume" and body.segment_sec is None,
            "暂停后请直接继续，不需要补计时间。",
        )
        _end_pause(pauses, now)
        return "running", elapsed, pauses
    seconds = body.segment_sec
    if seconds is None and (body.action == "resume" or _needs_check(row, ctx, now, login)):
        raise Problem(
            422,
            "VALIDATION_FAILED",
            "请先核对本段实际学习时间。",
            details={"missing": "segment_sec"},
        )
    count = seconds if seconds is not None else passed
    _check(count <= passed, "实际学习时间不能超过这段经过的时间。")
    resume = body.action == "resume"
    if row.state == "paused" or not resume or count < passed:
        if row.state == "paused":
            # Exclude both uncredited time and the wait for confirmation.
            cut = datetime.fromisoformat(pauses.pop()["pending_start"]) + timedelta(seconds=count)
        else:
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
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        return detail(sid, request, current, db)
    if body.action in {"position", "resume"}:
        guard_legacy_learning(db, uid)
    if body.lesson_timer:
        require_write(db, uid, "lesson_v2")
        require_write(db, uid, "record_only")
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
                _end_pause(pauses, now)
    else:
        if body.action == "resume" and row.state == "paused":
            require_timer_stopped(db, uid, resuming=sid)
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
    db: Connection, row, body: FinishFields, ctx: Context, now: datetime, login: int
) -> tuple[Mode, int]:
    if isinstance(body, RecordFinish) and (
        body.segment_sec is not None or body.additional_sec is not None
    ):
        _check(
            body.lesson_timer
            and body.duration_mode == "corrected"
            and body.duration_sec is None
            and body.additional_sec is not None,
            "分段核对时请单独填写实际补入的用时，不要再提交总时长。",
        )
        passed = segment(row, now)
        _check(
            body.segment_sec is not None or (row.state == "paused" and not passed),
            "请先核对中断前这一段的实际用时。",
        )
        checked = body.segment_sec or 0
        _check(checked <= passed, "中断前的实际用时不能超过该段经过的时间。")
        total = row.elapsed_sec + checked + (body.additional_sec or 0)
        _check(total <= 86400, "请核对本次总用时，最多为 24 小时。")
        return "corrected", total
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
    return settle(sid, body, request, response, current, db)


def settle(
    sid: UUID,
    body: Finish | RecordFinish,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Record]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        rid = UUID(write.replay)
    else:
        if isinstance(body, RecordFinish):
            require_write(db, uid, "record_only")
            if body.lesson_timer:
                require_write(db, uid, "lesson_v2")
        row = _row(db, uid, sid)
        _mutable(row, body.version)
        if body.result == "completed" and not row.recommendation_id and member(db, uid):
            raise Problem(409, "CLIENT_UPGRADE_REQUIRED", "请刷新后分别记录学习与勾选步骤。")
        if isinstance(body, Finish):
            check_legacy_write(db, uid, request, explicit=True)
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
            _end_pause(pauses, now)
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
        if body.result is not None:
            advance(db, uid)
        write.remember(str(rid))
    record = read_record(db, uid, rid)
    response.headers["ETag"] = record.etag
    base = "/api/v2/activities" if isinstance(body, RecordFinish) else "/api/v1/records"
    response.headers["Location"] = f"{base}/{rid}"
    return Result(data=record, trace_id=request.state.trace_id)
