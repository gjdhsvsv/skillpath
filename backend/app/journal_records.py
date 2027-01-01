"""Independent activities, their references and the shared selectors for personal editors."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.difficulty_sources import invalidate_reviews
from app.http import Database, Problem, Result
from app.records import (
    Outcome,
    Position,
    Record,
    Seconds,
    check_legacy_read,
    check_legacy_write,
    read_record,
)
from app.week import Context, planning_context
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
Code = Annotated[str, Field(min_length=1, max_length=160)]
Topics = Annotated[list[Code], Field(max_length=32)]
Goals = Annotated[list[UUID], Field(max_length=20)]
Title = Annotated[str, Field(min_length=1, max_length=200)]
Body = Annotated[str, Field(min_length=1, max_length=20000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    @field_validator("*", mode="before")
    @classmethod
    def safe_text(cls, value: object) -> object:
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("请检查输入内容。")
        if isinstance(value, list) and any(isinstance(v, str) and "\x00" in v for v in value):
            raise ValueError("请检查输入内容。")
        return value


class ActivityFields(Input):
    local_day: date
    title: Title = "线下学习"
    duration_sec: Seconds | None = None
    task_id: UUID | None = None
    goal_ids: Goals = Field(default_factory=list)
    topic_ids: Topics = Field(default_factory=list)
    item_id: Code | None = None
    position: Position | None = None
    note: Body | None = None
    feeling: str | None = Field(None, max_length=60)


class Activity(ActivityFields):
    # Kept only for legacy clients outside the S1 cohort.
    result: Outcome = "completed"


class RecordOnly(ActivityFields):
    intent: Literal["record_only"]
    result: None = None
    goal_id: UUID | None = None
    node_id: UUID | None = None


class Manual(Activity):
    origin_key: str = Field(pattern=r"^[A-Za-z0-9_:.\-]{1,120}$")


class Choice(BaseModel):
    id: str
    title: str


class GoalChoice(Choice):
    state: str


class Choices(BaseModel):
    today: date
    goals: list[GoalChoice]
    tasks: list[Choice]
    topics: list[Choice]
    materials: list[Choice]


_MATERIALS = """
    FROM resource_items i JOIN resources r ON r.code=i.resource_code
    WHERE i.active AND ((r.owner_id IS NULL AND r.status='published') OR
                         (r.owner_id=:uid AND r.status<>'withdrawn'))
"""


@router.get("/journal-options")
def options(request: Request, current: Current, db: Database) -> Result[Choices]:
    uid = current.user_id
    ctx = planning_context(db, uid)
    goals = db.execute(
        text("""
        SELECT public_id::text AS id,title,state FROM goals
        WHERE user_id=:uid AND state<>'trashed' ORDER BY id
    """),
        {"uid": uid},
    ).mappings()
    tasks = db.execute(
        text("""
        SELECT t.public_id::text AS id,t.title FROM tasks t WHERE t.user_id=:uid AND EXISTS (
            SELECT 1 FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
            WHERE (l.user_id,l.task_id)=(t.user_id,t.id) AND NOT l.skipped AND g.state='active'
        ) ORDER BY t.id
    """),
        {"uid": uid},
    ).mappings()
    topics = db.execute(
        text("""
        SELECT t.code AS id,t.name AS title FROM topics t
        JOIN learning_domains d ON d.code=t.domain_id WHERE d.active AND t.active ORDER BY t.code
    """)
    ).mappings()
    materials = db.execute(
        text(
            "SELECT i.code AS id,r.title || ' · ' || i.title AS title "
            + _MATERIALS
            + " ORDER BY r.owner_id IS NULL,r.title,i.position,i.code"
        ),
        {"uid": uid},
    ).mappings()
    return Result(
        data=Choices(
            today=ctx.now.date(),
            goals=[GoalChoice.model_validate(g) for g in goals],
            tasks=[Choice.model_validate(t) for t in tasks],
            topics=[Choice.model_validate(t) for t in topics],
            materials=[Choice.model_validate(m) for m in materials],
        ),
        trace_id=request.state.trace_id,
    )


def valid_day(day: date, today: date) -> None:
    if day > today or day.year < 2:
        raise Problem(422, "VALIDATION_FAILED", "请选择已经发生的学习日期。")


def valid_topics(db: Connection, codes: list[str]) -> None:
    if not codes:
        return
    found = db.scalar(
        text("""
        SELECT count(*) FROM topics t JOIN learning_domains d ON d.code=t.domain_id
        WHERE t.active AND d.active AND t.code=ANY(CAST(:codes AS text[]))
    """),
        {"codes": codes},
    )
    if found != len(codes):
        raise Problem(422, "INVALID_REFERENCE", "知识点重复或已不可用，请重新选择。")


def valid_item(db: Connection, uid: int, item: str | None) -> None:
    if item and not db.scalar(
        text("SELECT 1 " + _MATERIALS + " AND i.code=:item"),
        {"uid": uid, "item": item},
    ):
        raise Problem(422, "INVALID_REFERENCE", "无法关联这份材料。")


def active_goals(db: Connection, uid: int, ids: list[UUID]) -> list[int]:
    if not ids:
        return []
    rows = db.execute(
        text("""
        SELECT id,state FROM goals WHERE user_id=:uid AND public_id=ANY(CAST(:ids AS uuid[]))
    """),
        {"uid": uid, "ids": ids},
    ).all()
    if len(rows) != len(ids):
        raise Problem(422, "INVALID_REFERENCE", "目标重复或不存在，请重新选择。")
    if any(g.state != "active" for g in rows):
        raise Problem(409, "STATE_CONFLICT", "只能关联正在学习的目标。")
    return [r.id for r in rows]


def add_activity(
    db: Connection,
    ctx: Context,
    body: Activity | RecordOnly,
    source: Literal["manual", "journal"],
    origin: str,
    *,
    quick: bool = False,
) -> UUID:
    uid = ctx.uid
    # Only the explicit lesson shortcut has a server-assigned day. A retry
    # with the same origin must still match if the account clock crossed midnight.
    tag = fingerprint(body.model_dump(mode="json", exclude={"local_day"} if quick else None))
    prior = db.execute(
        text("""
        SELECT public_id,origin_tag,deleted_at FROM study_records
        WHERE user_id=:uid AND origin_key=:origin
    """),
        {"uid": uid, "origin": origin},
    ).one_or_none()
    if prior:
        if prior.deleted_at:
            raise Problem(409, "RECORD_DELETED", "这条记录已移入回收站，请先核对。")
        if prior.origin_tag != tag:
            raise Problem(409, "ORIGIN_CONFLICT", "这次补录已保存，请在学习记录中修正。")
        return prior.public_id
    valid_day(body.local_day, ctx.now.date())
    valid_topics(db, body.topic_ids)
    valid_item(db, uid, body.item_id)
    goal_ids = list(body.goal_ids)
    topics = list(body.topic_ids)
    route_goal = route_node = None
    if isinstance(body, RecordOnly):
        if body.goal_id and body.goal_id not in goal_ids:
            goal_ids.append(body.goal_id)
        if body.node_id:
            from app.route_v2 import owned_node

            if not body.goal_id or body.task_id:
                raise Problem(422, "INVALID_REFERENCE", "请选择步骤所属的目标，不要同时指定任务。")
            node = owned_node(db, uid, body.goal_id, body.node_id, lock=True)
            route_goal, route_node = node.goal_id, node.id
            if node.topic_code and node.topic_code not in topics:
                topics.append(node.topic_code)
    goals = active_goals(db, uid, goal_ids)
    task = None
    if body.task_id:
        task = db.scalar(
            text("""
            SELECT t.id FROM tasks t WHERE t.user_id=:uid AND t.public_id=:task AND EXISTS (
                SELECT 1 FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
                WHERE (l.user_id,l.task_id)=(t.user_id,t.id) AND NOT l.skipped AND g.state='active')
        """),
            {"uid": uid, "task": body.task_id},
        )
        if not task:
            raise Problem(422, "INVALID_REFERENCE", "请选择本人正在学习的目标中的任务。")
    # Never settle a task or session for either kind of unmeasured entry.
    occurred = ctx.now if quick else datetime.combine(body.local_day, ctx.now.timetz())
    row = db.execute(
        text("""
        INSERT INTO study_records(user_id,task_id,title,local_day,occurred_at,duration_sec,
            duration_mode,origin_key,origin_tag,source,item_code,result,position,note,feeling,
            route_goal_id,route_node_id)
        VALUES(:uid,:task,:title,:day,:occurred,:seconds,'corrected',:origin,:tag,:source,
               :item,:result,:position,:note,:feeling,:route_goal,:route_node) RETURNING id,public_id
    """),
        {
            "uid": uid,
            "task": task,
            "title": body.title,
            "day": body.local_day,
            "occurred": occurred,
            "seconds": body.duration_sec,
            "origin": origin,
            "tag": tag,
            "source": source,
            "item": body.item_id,
            "result": body.result,
            "position": body.position,
            "note": body.note,
            "feeling": body.feeling,
            "route_goal": route_goal,
            "route_node": route_node,
        },
    ).one()
    if goals:
        db.execute(
            text("""
            INSERT INTO record_goals(user_id,record_id,goal_id)
            SELECT :uid,:rid,unnest(CAST(:ids AS bigint[])) ON CONFLICT DO NOTHING
        """),
            {"uid": uid, "rid": row.id, "ids": goals},
        )
    if topics:
        db.execute(
            text("""
            INSERT INTO record_topics(user_id,record_id,topic_code)
            SELECT :uid,:rid,unnest(CAST(:codes AS text[])) ON CONFLICT DO NOTHING
        """),
            {"uid": uid, "rid": row.id, "codes": topics},
        )
    return row.public_id


@router.post("/records", status_code=201)
def manual(
    body: Manual, request: Request, response: Response, current: Current, db: Database
) -> Result[Record]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    ctx = planning_context(db, uid, write=True)
    if write.replay:
        rid = UUID(write.replay)
    else:
        check_legacy_write(db, uid, request, explicit="result" in body.model_fields_set)
        rid = add_activity(db, ctx, body, "manual", "manual:" + body.origin_key)
        write.remember(str(rid))
    record = read_record(db, uid, rid)
    response.headers["ETag"] = record.etag
    response.headers["Location"] = f"/api/v1/records/{rid}"
    return Result(data=record, trace_id=request.state.trace_id)


@router.delete("/records/{rid}", status_code=204)
def remove(rid: UUID, request: Request, response: Response, current: Current, db: Database) -> None:
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    lock_current(db, request, current)
    if write.replay:
        return
    planning_context(db, uid, write=True)
    record = read_record(db, uid, rid)
    check_legacy_read(request, record.result)
    check_version(request, record.etag)
    db.execute(
        text("""
        UPDATE study_records SET deleted_at=clock_timestamp(),version=version+1
        WHERE user_id=:uid AND public_id=:rid AND deleted_at IS NULL
    """),
        {"uid": uid, "rid": rid},
    )
    invalidate_reviews(db, uid, rid)
    write.remember(str(rid))
