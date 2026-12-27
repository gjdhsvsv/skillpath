"""One learner-confirmed record per attempt. Goal joins never multiply time."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy import Connection, text

from app.auth import Current
from app.http import Database, Problem, Result
from app.week import planning_context
from app.writes import begin_write, check_version

router = APIRouter()
Seconds = Annotated[int, Field(strict=True, ge=0, le=86400)]
Minutes = Annotated[int, Field(strict=True, ge=1, le=10080)]
Position = Annotated[str, Field(max_length=240)]
Outcome = Literal["completed", "partial", "unfinished"]
Mode = Literal["measured", "estimated", "corrected"]


class Record(BaseModel):
    id: UUID
    task_id: UUID
    session_id: UUID | None
    recommendation_id: UUID | None
    title: str
    scope_kind: str
    local_day: date
    duration_sec: int
    duration_mode: Mode
    position: str | None
    remaining_min: int | None
    result: Outcome
    feeling: str | None
    note: str | None
    goal_count: int
    version: int

    @computed_field
    @property
    def etag(self) -> str:
        return f'"record-{self.id}-{self.version}"'


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_sec: Seconds | None = None
    remaining_min: Minutes | None = None
    position: Position | None = None


class Day(BaseModel):
    day: date
    duration_sec: int
    record_count: int


class Statistics(BaseModel):
    start_day: date
    end_day: date
    duration_sec: int
    record_count: int
    days: list[Day]


class Records(BaseModel):
    items: list[Record]


_SCOPE = """
    WHERE r.user_id=:uid AND (CAST(:goal AS uuid) IS NULL OR EXISTS (
        SELECT 1 FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        WHERE l.user_id=r.user_id AND l.task_id=r.task_id AND g.public_id=:goal))
"""
_PERIOD = " AND r.local_day >= :start AND r.local_day < :end"
_RECORD = (
    """
    SELECT r.public_id AS id,t.public_id AS task_id,r.session_id,r.recommendation_id,
           coalesce(r.title,t.title) AS title,r.scope_kind,r.local_day,r.duration_sec,
           r.duration_mode,r.position,r.remaining_min,r.result,r.feeling,r.note,r.version,
           (SELECT count(*) FROM task_goals l WHERE l.user_id=r.user_id AND l.task_id=r.task_id)
               AS goal_count
      FROM study_records r JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
"""
    + _SCOPE
)


def read_record(db: Connection, uid: int, rid: UUID) -> Record:
    row = (
        db.execute(text(_RECORD + " AND r.public_id=:id"), {"uid": uid, "id": rid, "goal": None})
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "找不到这条学习记录。")
    return Record.model_validate(row)


def _period(db: Connection, uid: int, start: date | None, end: date | None) -> tuple[date, date]:
    start = start or planning_context(db, uid).monday
    if end is None and start <= date.max - timedelta(weeks=1):
        end = start + timedelta(weeks=1)
    if end is None or end <= start:
        raise Problem(422, "VALIDATION_FAILED", "结束日须晚于开始日，且不包含结束日当天。")
    return start, end


def totals(
    db: Connection,
    uid: int,
    start: date | None = None,
    end: date | None = None,
    goal: UUID | None = None,
) -> Statistics:
    start, end = _period(db, uid, start, end)
    rows = db.execute(
        text(
            """
            SELECT r.local_day AS day,sum(r.duration_sec) AS duration_sec,count(*) AS record_count
            FROM study_records r
        """
            + _SCOPE
            + _PERIOD
            + " GROUP BY r.local_day ORDER BY r.local_day"
        ),
        {"uid": uid, "goal": goal, "start": start, "end": end},
    ).mappings()
    days = [Day.model_validate(row) for row in rows]
    return Statistics(
        start_day=start,
        end_day=end,
        days=days,
        duration_sec=sum(d.duration_sec for d in days),
        record_count=sum(d.record_count for d in days),
    )


@router.get("/statistics")
def statistics(
    request: Request,
    current: Current,
    db: Database,
    start_day: date | None = None,
    end_day: date | None = None,
    goal_id: UUID | None = None,
) -> Result[Statistics]:
    values = totals(db, current.user_id, start_day, end_day, goal_id)
    return Result(data=values, trace_id=request.state.trace_id)


@router.get("/records")
def records(
    request: Request,
    current: Current,
    db: Database,
    goal_id: UUID | None = None,
    start_day: date | None = None,
    end_day: date | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> Result[Records]:
    # Recent records also recover a lost settlement response across a week boundary.
    query = _RECORD
    params: dict[str, object] = {"uid": current.user_id, "goal": goal_id, "limit": limit}
    if start_day is not None or end_day is not None:
        params["start"], params["end"] = _period(db, current.user_id, start_day, end_day)
        query += _PERIOD
    rows = db.execute(
        text(query + " ORDER BY r.occurred_at DESC,r.id DESC LIMIT :limit"), params
    ).mappings()
    return Result(
        data=Records(items=[Record.model_validate(row) for row in rows]),
        trace_id=request.state.trace_id,
    )


@router.get("/records/{rid}")
def detail(
    rid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Record]:
    value = read_record(db, current.user_id, rid)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


def _sync_position(db: Connection, uid: int, record: Record, position: str | None) -> None:
    # Match the latest record in the same scope, using the same order as study_options.
    db.execute(
        text("""
            UPDATE study_sessions s SET position=:position, version=s.version+1
             WHERE s.user_id=:uid AND s.state IN ('running','paused')
               AND NOT s.position_edited AND s.position IS NOT DISTINCT FROM :old
               AND :rid = (
                   SELECT r.public_id FROM study_records r
                    WHERE (r.user_id,r.task_id)=(s.user_id,s.task_id)
                      AND r.recommendation_id IS NOT DISTINCT FROM s.recommendation_id
                    ORDER BY r.occurred_at DESC,r.id DESC LIMIT 1
               )
        """),
        {"uid": uid, "rid": record.id, "old": record.position, "position": position},
    )


@router.patch("/records/{rid}")
def correct(
    rid: UUID,
    body: Correction,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Record]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    value = read_record(db, uid, rid)
    if not write.replay:
        check_version(request, value.etag)
        fields = body.model_fields_set
        if not fields or ("duration_sec" in fields and body.duration_sec is None):
            raise Problem(422, "VALIDATION_FAILED", "请给出要修正的内容。")
        if "remaining_min" in fields and (value.result != "partial" or value.recommendation_id):
            raise Problem(422, "VALIDATION_FAILED", "只能为部分完成的原任务填写剩余时间。")
        db.execute(
            text("""
            UPDATE study_records SET duration_sec=coalesce(:duration,duration_sec),
                duration_mode=CASE WHEN CAST(:duration AS integer) IS NULL THEN duration_mode
                                   ELSE 'corrected' END,
                position=:position,remaining_min=:remaining,version=version+1
             WHERE user_id=:uid AND public_id=:rid
        """),
            {
                "uid": uid,
                "rid": rid,
                "duration": body.duration_sec,
                "position": body.position if "position" in fields else value.position,
                "remaining": body.remaining_min
                if "remaining_min" in fields
                else value.remaining_min,
            },
        )
        if "position" in fields and body.position != value.position:
            _sync_position(db, uid, value, body.position)
        write.remember(str(rid))
        value = read_record(db, uid, rid)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)
