"""One learner-confirmed record per attempt. Goal joins never multiply time."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    field_validator,
)
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.journal_stats import Progress, progress
from app.knowledge import review_changed_feedback
from app.s1 import member, require_write
from app.week import planning_context
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
Seconds = Annotated[int, Field(strict=True, ge=0, le=86400)]
Minutes = Annotated[int, Field(strict=True, ge=1, le=10080)]
Position = Annotated[str, Field(max_length=240)]
Outcome = Literal["completed", "partial", "unfinished"]
Mode = Literal["measured", "estimated", "corrected"]


def _legacy_client(request: Request) -> bool:
    return (
        request.url.path.startswith("/api/v1/")
        and request.headers.get("X-SkillPath-Compatibility") != "2"
    )


def upgrade_required() -> Problem:
    return Problem(409, "CLIENT_UPGRADE_REQUIRED", "请刷新页面后查看或保存学习记录。")


def check_legacy_write(db: Connection, uid: int, request: Request, *, explicit: bool) -> None:
    # The original journal form supplies "completed" even when the learner did
    # not select a result. Its wire value alone cannot attest to that choice.
    if member(db, uid):
        if not explicit or _legacy_client(request):
            raise upgrade_required()
        require_write(db, uid, "record_only")


def check_legacy_read(request: Request, result: Outcome | None) -> None:
    if result is None and _legacy_client(request):
        raise upgrade_required()


class Record(BaseModel):
    id: UUID
    task_id: UUID | None
    session_id: UUID | None
    recommendation_id: UUID | None
    source: Literal["session", "manual", "journal"]
    item_id: str | None
    topic_ids: list[str]
    goal_ids: list[UUID]
    title: str
    scope_kind: str
    local_day: date
    duration_sec: int | None
    duration_mode: Mode
    position: str | None
    remaining_min: int | None
    result: Outcome | None
    feeling: str | None
    note: str | None
    goal_count: int
    version: int

    @computed_field
    @property
    def etag(self) -> str:
        return f'"record-{self.id}-{self.version}"'


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    duration_sec: Seconds | None = None
    remaining_min: Minutes | None = None
    position: Position | None = None
    note: str | None = Field(default=None, max_length=20000)
    feeling: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None

    @field_validator("position", "feeling", "note")
    @classmethod
    def safe_text(cls, value: str | None) -> str | None:
        if value and "\x00" in value:
            raise ValueError("请检查输入内容。")
        return value


class Day(BaseModel):
    day: date
    duration_sec: int
    record_count: int


class Statistics(BaseModel):
    start_day: date
    end_day: date
    duration_sec: int
    record_count: int
    unknown_count: int
    days: list[Day]


class Analysis(Statistics, Progress):
    fact_rev: str


class Records(BaseModel):
    items: list[Record]


_SCOPE = """
    WHERE r.user_id=:uid AND r.deleted_at IS NULL AND (CAST(:goal AS uuid) IS NULL OR EXISTS (
        SELECT 1 FROM record_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
        WHERE l.user_id=r.user_id AND l.record_id=r.id AND g.public_id=:goal AND g.state<>'trashed'))
"""
_PERIOD = " AND r.local_day >= :start AND r.local_day < :end"
_RECORD = (
    """
    SELECT r.public_id AS id,t.public_id AS task_id,r.session_id,r.recommendation_id,
           coalesce(r.title,t.title) AS title,r.scope_kind,r.local_day,r.duration_sec,
           r.duration_mode,r.position,r.remaining_min,r.result,r.feeling,r.note,r.version,
           r.source,r.item_code AS item_id,
           ARRAY(SELECT rt.topic_code FROM record_topics rt WHERE rt.user_id=r.user_id
                 AND rt.record_id=r.id ORDER BY rt.topic_code) AS topic_ids,
           links.goal_ids,cardinality(links.goal_ids) AS goal_count
      FROM study_records r LEFT JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
      CROSS JOIN LATERAL (
          SELECT ARRAY(SELECT g.public_id FROM record_goals l
              JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
              WHERE l.user_id=r.user_id AND l.record_id=r.id AND g.state<>'trashed'
              ORDER BY g.id) AS goal_ids
      ) links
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
    rows = (
        db.execute(
            text(
                """
            SELECT r.local_day AS day,coalesce(sum(r.duration_sec),0) AS duration_sec,
                   count(*) AS record_count,count(*) FILTER (WHERE r.duration_sec IS NULL) AS unknown_count
            FROM study_records r
        """
                + _SCOPE
                + _PERIOD
                + " GROUP BY r.local_day ORDER BY r.local_day"
            ),
            {"uid": uid, "goal": goal, "start": start, "end": end},
        )
        .mappings()
        .all()
    )
    days = [Day.model_validate(row) for row in rows]
    return Statistics(
        start_day=start,
        end_day=end,
        days=days,
        duration_sec=sum(d.duration_sec for d in days),
        record_count=sum(d.record_count for d in days),
        unknown_count=sum(r["unknown_count"] for r in rows),
    )


@router.get("/statistics")
def statistics(
    request: Request,
    current: Current,
    db: Database,
    start_day: date | None = None,
    end_day: date | None = None,
    goal_id: UUID | None = None,
) -> Result[Analysis]:
    planning_context(db, current.user_id)
    values = totals(db, current.user_id, start_day, end_day, goal_id)
    if (
        _legacy_client(request)
        and values.record_count
        and db.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM study_records r "
                + _SCOPE
                + _PERIOD
                + " AND r.result IS NULL)"
            ),
            {
                "uid": current.user_id,
                "goal": goal_id,
                "start": values.start_day,
                "end": values.end_day,
            },
        )
    ):
        raise upgrade_required()
    indicators = progress(db, current.user_id, goal_id, values.start_day, values.end_day)
    facts = {**values.model_dump(mode="json"), **indicators.model_dump(mode="json")}
    data = Analysis(**facts, fact_rev=fingerprint(facts))
    return Result(data=data, trace_id=request.state.trace_id)


@router.get("/records")
def records(
    request: Request,
    current: Current,
    db: Database,
    goal_id: UUID | None = None,
    journal_id: UUID | None = None,
    start_day: date | None = None,
    end_day: date | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> Result[Records]:
    # Recent records also recover a lost settlement response across a week boundary.
    query = _RECORD
    params: dict[str, object] = {"uid": current.user_id, "goal": goal_id, "limit": limit}
    if journal_id:
        query += """
            AND EXISTS (SELECT 1 FROM journal_records a
                JOIN journals j ON (j.user_id,j.id)=(a.user_id,a.journal_id)
                WHERE (a.user_id,a.record_id)=(r.user_id,r.id)
                  AND a.journal_id=:journal AND j.deleted_at IS NULL)
        """
        params["journal"] = journal_id
    if start_day is not None or end_day is not None:
        params["start"], params["end"] = _period(db, current.user_id, start_day, end_day)
        query += _PERIOD
    rows = db.execute(
        text(query + " ORDER BY r.occurred_at DESC,r.id DESC LIMIT :limit OFFSET :offset"),
        {**params, "offset": offset},
    ).mappings()
    items = [Record.model_validate(row) for row in rows]
    for item in items:
        check_legacy_read(request, item.result)
    return Result(
        data=Records(items=items),
        trace_id=request.state.trace_id,
    )


@router.get("/records/{rid}")
def detail(
    rid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Record]:
    value = read_record(db, current.user_id, rid)
    check_legacy_read(request, value.result)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


def sync_inherited_position(db: Connection, uid: int, rid: UUID, position: str | None) -> None:
    """Run before changing or purging the record, while its original position is available."""
    # As in study_options, choose the latest session record in the task/review
    # first, then check its chapter. A later soft deletion does not change what
    # the session inherited. Purging breaks the link even if both values
    # are NULL, so an older record cannot become the session's new source.
    db.execute(
        text("""
            UPDATE study_sessions s SET position=:position, version=s.version+1,
                   position_edited=(src.deleted_at IS NOT NULL)
              FROM study_records src
             WHERE src.user_id=:uid AND src.public_id=:rid
               AND (s.user_id,s.task_id,s.item_code)=(src.user_id,src.task_id,src.item_code)
               AND NOT s.position_edited
               AND (
                   (s.state IN ('running','paused') AND s.position IS NOT DISTINCT FROM src.position)
                   -- Abandoned attempts retain their snapshot across corrections.
                   -- Only purge may erase it, even if the source text has since changed.
                   OR (s.state='abandoned' AND src.deleted_at IS NOT NULL AND s.position IS NOT NULL)
               )
               AND src.id = (
                   SELECT r.id FROM study_records r
                   -- Recycle actions use the DB clock. Use the session's first
                   -- creation receipt on that same clock, even after a retry.
                   CROSS JOIN LATERAL (
                       SELECT coalesce(min(k.created_at),s.started_at) AS opened_at
                       FROM request_keys k WHERE k.user_id=s.user_id
                         AND k.operation='POST /api/v1/study-sessions'
                         AND k.result_ref=s.id::text
                   ) receipt
                    WHERE (r.user_id,r.task_id)=(s.user_id,s.task_id)
                      AND r.source='session' AND r.occurred_at<=s.started_at
                      AND (r.deleted_at IS NULL OR r.deleted_at>receipt.opened_at)
                      AND r.recommendation_id IS NOT DISTINCT FROM s.recommendation_id
                      -- Restoring resets deleted_at. After at least two revisions
                      -- check the last successful move/restore before this start.
                      AND (r.version<3 OR (
                          SELECT k.operation LIKE 'DELETE %' FROM request_keys k
                           WHERE k.user_id=r.user_id AND k.created_at<=receipt.opened_at
                             AND lower(k.operation) IN (
                                 'delete /api/v1/records/'||r.public_id,
                                 'post /api/v1/recycle-bin/record/'||r.public_id||'/decisions')
                           ORDER BY k.created_at DESC LIMIT 1
                      ) IS NOT TRUE)
                    ORDER BY r.occurred_at DESC,r.id DESC LIMIT 1
               )
        """),
        {"uid": uid, "rid": rid, "position": position},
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
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    value = read_record(db, uid, rid)
    check_legacy_read(request, value.result)
    if not write.replay:
        check_version(request, value.etag)
        fields = body.model_fields_set
        if not fields or (
            "duration_sec" in fields and body.duration_sec is None and value.source == "session"
        ):
            raise Problem(422, "VALIDATION_FAILED", "请给出要修正的内容。")
        if "remaining_min" in fields and (
            value.result != "partial" or value.recommendation_id or value.source != "session"
        ):
            raise Problem(422, "VALIDATION_FAILED", "只能为部分完成的原任务填写剩余时间。")
        if value.session_id and "position" in fields and body.position != value.position:
            sync_inherited_position(db, uid, rid, body.position)
        db.execute(
            text("""
            UPDATE study_records SET duration_sec=:duration,
                duration_mode=CASE WHEN :changed THEN 'corrected' ELSE duration_mode END,
                position=:position,remaining_min=:remaining,note=:note,feeling=:feeling,version=version+1
             WHERE user_id=:uid AND public_id=:rid AND deleted_at IS NULL
        """),
            {
                "uid": uid,
                "rid": rid,
                "duration": body.duration_sec if "duration_sec" in fields else value.duration_sec,
                "changed": "duration_sec" in fields,
                "note": body.note if "note" in fields else value.note,
                "feeling": body.feeling if "feeling" in fields else value.feeling,
                "position": body.position if "position" in fields else value.position,
                "remaining": body.remaining_min
                if "remaining_min" in fields
                else value.remaining_min,
            },
        )
        if "feeling" in fields and not member(db, uid):
            review_changed_feedback(db, uid, value.topic_ids, value.feeling, body.feeling)
        write.remember(str(rid))
        value = read_record(db, uid, rid)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)
