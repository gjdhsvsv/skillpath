"""Ungraded activity commands share records, ownership checks and settlement with v1."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.journal_decisions import Applied, Done, RecordBatch, apply_items
from app.journal_records import Input, RecordOnly, Title, add_activity
from app.journals import link_records, read_journal
from app.records import Outcome, Record, read_record, records, statistics
from app.s1 import require_write
from app.study_sessions import RecordFinish, settle
from app.week import planning_context
from app.writes import begin_write

router = APIRouter()
# These are the same owner-scoped reads, including historical outcomes and unknown durations.
router.get("/activities")(records)
router.get("/statistics")(statistics)


def grant(db: Connection) -> None:
    """Existing study_records SELECT and INSERT grants cover the two nullable node columns."""


class ManualEntry(RecordOnly):
    source: Literal["manual"] = "manual"
    origin_key: str = Field(pattern=r"^[A-Za-z0-9_:.\-]{1,120}$")


class QuickEntry(Input):
    """The lesson button sends neither a client date nor a duration."""

    source: Literal["quick"]
    intent: Literal["record_only"]
    origin_key: str = Field(pattern=r"^[A-Za-z0-9_:.\-]{1,120}$")
    title: Title
    goal_id: UUID
    node_id: UUID


class Activity(Record):
    goal_id: UUID | None
    node_id: UUID | None


def activity(db: Connection, uid: int, rid: UUID) -> Activity:
    record = read_record(db, uid, rid)
    # Hide the route association while the owning goal is in the recycle bin.
    route = db.execute(
        text("""
        SELECT g.public_id,r.route_node_id FROM study_records r
        JOIN goals g ON (g.user_id,g.id)=(r.user_id,r.route_goal_id)
        WHERE r.user_id=:uid AND r.public_id=:rid AND r.deleted_at IS NULL AND g.state<>'trashed'
    """),
        {"uid": uid, "rid": rid},
    ).one_or_none()
    return Activity(
        **record.model_dump(exclude={"etag"}),
        goal_id=route.public_id if route else None,
        node_id=route.route_node_id if route else None,
    )


@router.get("/activities/{rid}")
def detail(
    rid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Activity]:
    item = activity(db, current.user_id, rid)
    response.headers["ETag"] = item.etag
    return Result(data=item, trace_id=request.state.trace_id)


@router.post("/activities", status_code=201)
def manual(
    body: ManualEntry | QuickEntry,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Activity]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        rid = UUID(write.replay)
    else:
        require_write(db, uid, "record_only")
        ctx = planning_context(db, uid, write=True)
        if isinstance(body, QuickEntry):
            require_write(db, uid, "lesson_v2")
            entry = RecordOnly(
                intent=body.intent,
                local_day=ctx.now.date(),
                title=body.title,
                feeling=None,
                goal_id=body.goal_id,
                node_id=body.node_id,
            )
            rid = add_activity(db, ctx, entry, "manual", "manual:" + body.origin_key, quick=True)
        else:
            rid = add_activity(db, ctx, body, "manual", "manual:" + body.origin_key)
        write.remember(str(rid))
    response.headers["Location"] = f"/api/v2/activities/{rid}"
    return detail(rid, request, response, current, db)


@router.post("/study-sessions/{sid}/finish", status_code=201)
def finish(
    sid: UUID,
    body: RecordFinish,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Record]:
    return settle(sid, body, request, response, current, db)


class DecisionView(Done):
    id: UUID | None
    source: str | None
    result: Outcome | None
    local_day: date | None
    duration_sec: int | None


class Decisions(BaseModel):
    items: list[DecisionView]
    created: list[UUID]
    linked: list[UUID]
    ignored_item_ids: list[UUID]
    added_duration_sec: int


def _decisions(db: Connection, uid: int, applied: Applied) -> Decisions:
    items = []
    for choice in applied.items:
        if choice.decision != "ignore" and not choice.record_id:
            raise Problem(404, "NOT_FOUND", "关联的学习记录已不可用。")
        item = read_record(db, uid, choice.record_id) if choice.record_id else None
        items.append(
            DecisionView(
                **choice.model_dump(),
                id=choice.record_id,
                source=item.source if item else None,
                result=item.result if item else None,
                local_day=item.local_day if item else None,
                duration_sec=item.duration_sec if item else None,
            )
        )
    return Decisions(
        items=items,
        created=applied.created,
        linked=applied.linked,
        ignored_item_ids=applied.ignored_item_ids,
        added_duration_sec=applied.added_duration_sec,
    )


@router.post("/journals/{jid}/extraction-decisions")
def confirm(
    jid: UUID,
    body: RecordBatch,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Decisions]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        require_write(db, uid, "record_only")
    ctx = planning_context(db, uid, write=True)
    journal = read_journal(db, uid, jid)
    result = apply_items(db, request, ctx, journal, body)
    if not write.replay:
        link_records(db, uid, jid, list(set(result.linked + result.created)))
        write.remember(str(body.extraction_id))
    return Result(data=_decisions(db, uid, result), trace_id=request.state.trace_id)
