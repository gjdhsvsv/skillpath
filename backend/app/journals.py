"""Save a journal independently of extraction. All materialized activities require a decision."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, computed_field
from sqlalchemy import Connection, text

from app import journal_drafts, journal_outcomes, journal_records
from app.auth import Current, lock_current
from app.history_summary import read_goal
from app.http import Database, Problem, Result
from app.journal_decisions import Applied, Confirm, Preview, PreviewRequest, apply_items, preview
from app.journal_drafts import DraftRef, consume
from app.journal_records import Body, Input, Title, valid_day
from app.week import planning_context
from app.writes import begin_write, check_version, fingerprint

router = APIRouter()
router.include_router(journal_drafts.router)
router.include_router(journal_outcomes.router)
router.include_router(journal_records.router)

Kind = Literal["journal", "note"]
References = Annotated[list[UUID], Field(max_length=100)]


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT (user_id,kind,draft_key,content,base_version),
            UPDATE (content,version,saved_at),DELETE ON working_drafts TO skillpath_app;
        GRANT SELECT,INSERT (user_id,kind,title,body,local_day),
            UPDATE (title,body,local_day,version,deleted_at,extraction,extraction_id)
            ON journals TO skillpath_app;
        GRANT SELECT,INSERT,DELETE ON journal_records TO skillpath_app;
        GRANT SELECT,INSERT ON journal_decisions,record_goals,record_topics TO skillpath_app;
        GRANT SELECT,INSERT (user_id,difficulty_id,action,result) ON difficulty_actions TO skillpath_app;
        GRANT SELECT,INSERT (user_id,kind,title,description,url,origin,topic_ids,goal_id,local_day,archived),
            UPDATE (kind,title,description,url,origin,topic_ids,goal_id,local_day,archived,version,deleted_at)
            ON outcomes TO skillpath_app;
        GRANT UPDATE (deleted_at,note,feeling) ON study_records TO skillpath_app;
        GRANT UPDATE (advice_rejected) ON difficulties TO skillpath_app;
        GRANT SELECT (user_id,topic_code,level,needs_review,review_requested)
            ON knowledge_status TO skillpath_app;
        GRANT SELECT (user_id,topic_code,created_at) ON knowledge_evidence TO skillpath_app;
        GRANT SELECT (code,active) ON learning_domains TO skillpath_app;
    """)
    )


class Create(Input):
    kind: Kind = "journal"
    title: Title | None = None
    body: Body
    local_day: date
    record_ids: References = Field(default_factory=list)
    draft: DraftRef | None = None
    request_analysis: Literal[False] = False


class Changes(Input):
    title: Title | None = None
    body: Body | None = None
    local_day: date | None = None
    record_ids: References | None = None
    draft: DraftRef | None = None


class Summary(BaseModel):
    id: UUID
    title: str | None
    kind: Literal["journal", "note", "summary"]
    local_day: date
    version: int
    source: str
    record_count: int


class Journal(Summary):
    body: str
    record_ids: list[UUID]
    extraction_id: UUID | None

    @computed_field
    @property
    def etag(self) -> str:
        links = fingerprint([str(r) for r in self.record_ids])
        return f'"journal-{self.id}-{self.version}-{links}-{self.extraction_id or ""}"'


class Page(BaseModel):
    items: list[Summary]
    next_cursor: str | None


_LINKS = """
    FROM journals j
    CROSS JOIN LATERAL (
        SELECT ARRAY(SELECT r.public_id FROM journal_records l JOIN study_records r
                     ON (r.user_id,r.id)=(l.user_id,l.record_id)
                     WHERE l.user_id=j.user_id AND l.journal_id=j.id AND r.deleted_at IS NULL
                     ORDER BY r.id) AS record_ids
    ) refs
    WHERE j.user_id=:uid AND j.deleted_at IS NULL
"""


def read_journal(db: Connection, uid: int, jid: UUID) -> Journal:
    row = (
        db.execute(
            text(
                """
        SELECT j.id,j.kind,j.title,j.body,j.local_day,j.source,j.version,j.extraction_id,
               refs.record_ids,cardinality(refs.record_ids) AS record_count
    """
                + _LINKS
                + " AND j.id=:id"
            ),
            {"uid": uid, "id": jid},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "没有找到这篇日志或笔记。")
    return Journal.model_validate(row)


def link_records(db: Connection, uid: int, jid: UUID, ids: list[UUID]) -> None:
    if not ids:
        return
    rows = (
        db.execute(
            text("""
        SELECT id FROM study_records WHERE user_id=:uid AND deleted_at IS NULL
        AND public_id=ANY(CAST(:ids AS uuid[]))
    """),
            {"uid": uid, "ids": ids},
        )
        .scalars()
        .all()
    )
    if len(rows) != len(ids):
        raise Problem(422, "INVALID_REFERENCE", "请检查关联记录是否重复或已不可用。")
    db.execute(
        text("""
        INSERT INTO journal_records(user_id,journal_id,record_id)
        SELECT :uid,:jid,unnest(CAST(:ids AS bigint[])) ON CONFLICT DO NOTHING
    """),
        {"uid": uid, "jid": jid, "ids": rows},
    )


@router.get("/journals")
def listing(
    request: Request,
    current: Current,
    db: Database,
    kind: Kind | None = None,
    goal_id: UUID | None = None,
    start_day: date | None = None,
    end_day: date | None = None,
    cursor: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Result[Page]:
    if start_day and end_day and start_day >= end_day:
        raise Problem(422, "VALIDATION_FAILED", "结束日须晚于开始日。")
    gid = read_goal(db, current.user_id, goal_id)
    last_day = last_id = None
    if cursor is not None:
        try:
            stamp, key = cursor.split("|", 1)
            last_day, last_id = date.fromisoformat(stamp), UUID(key)
        except ValueError:
            raise Problem(422, "VALIDATION_FAILED", "请刷新日志列表。") from None
    rows = (
        db.execute(
            text(
                """
        SELECT j.id,j.kind,j.title,j.local_day,j.source,j.version,
               cardinality(refs.record_ids) AS record_count
    """
                + _LINKS
                + """
        AND (CAST(:kind AS text) IS NULL OR j.kind=:kind)
        AND (CAST(:start AS date) IS NULL OR j.local_day>=:start)
        AND (CAST(:end AS date) IS NULL OR j.local_day<:end)
        AND (CAST(:gid AS bigint) IS NULL OR EXISTS (
            SELECT 1 FROM journal_records jr
              JOIN study_records r ON (r.user_id,r.id)=(jr.user_id,jr.record_id)
              JOIN record_goals rg ON (rg.user_id,rg.record_id)=(r.user_id,r.id)
             WHERE jr.user_id=:uid AND jr.journal_id=j.id
               AND r.deleted_at IS NULL AND rg.goal_id=:gid))
        AND (CAST(:day AS date) IS NULL OR (j.local_day,j.id)<(CAST(:day AS date),CAST(:id AS uuid)))
        ORDER BY j.local_day DESC,j.id DESC LIMIT :amount
    """
            ),
            {
                "uid": current.user_id,
                "kind": kind,
                "gid": gid,
                "start": start_day,
                "end": end_day,
                "day": last_day,
                "id": last_id,
                "amount": limit + 1,
            },
        )
        .mappings()
        .all()
    )
    items = [Summary.model_validate(r) for r in rows[:limit]]
    after = f"{items[-1].local_day}|{items[-1].id}" if len(rows) > limit else None
    return Result(data=Page(items=items, next_cursor=after), trace_id=request.state.trace_id)


@router.get("/journals/{jid}")
def detail(
    jid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Journal]:
    value = read_journal(db, current.user_id, jid)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


@router.post("/journals", status_code=201)
def create(
    body: Create, request: Request, response: Response, current: Current, db: Database
) -> Result[Journal]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if write.replay:
        jid = UUID(write.replay)
    else:
        ctx = planning_context(db, uid, write=True)
        valid_day(body.local_day, ctx.now.date())
        consume(db, uid, body.kind, body.draft)
        jid = db.execute(
            text("""
            INSERT INTO journals(user_id,kind,local_day,title,body)
            VALUES(:uid,:kind,:day,:title,:body) RETURNING id
        """),
            {
                "uid": uid,
                "kind": body.kind,
                "day": body.local_day,
                "title": body.title,
                "body": body.body,
            },
        ).scalar_one()
        link_records(db, uid, jid, body.record_ids)
        write.remember(str(jid))
    response.headers["Location"] = f"/api/v1/journals/{jid}"
    return detail(jid, request, response, current, db)


@router.patch("/journals/{jid}")
def edit(
    jid: UUID, body: Changes, request: Request, response: Response, current: Current, db: Database
) -> Result[Journal]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if not write.replay:
        ctx = planning_context(db, uid, write=True)
        old = read_journal(db, uid, jid)
        check_version(request, old.etag)
        if old.kind == "summary" or old.source == "generated":
            raise Problem(409, "STATE_CONFLICT", "自动摘要只供查看。")
        fields = body.model_fields_set - {"draft"}
        if not fields or any(getattr(body, key) is None for key in fields - {"title"}):
            raise Problem(422, "VALIDATION_FAILED", "请核对要更改的内容。")
        if body.local_day and body.local_day != old.local_day:
            valid_day(body.local_day, ctx.now.date())
        consume(db, uid, old.kind, body.draft, old.version, jid, base_etag=old.etag)
        db.execute(
            text("""
            UPDATE journals SET body=:body,local_day=:day,title=:title,version=version+1,
                  extraction=NULL,extraction_id=NULL WHERE user_id=:uid AND id=:id AND deleted_at IS NULL
        """),
            {
                "uid": uid,
                "id": jid,
                "body": body.body or old.body,
                "day": body.local_day or old.local_day,
                "title": body.title if "title" in fields else old.title,
            },
        )
        if body.record_ids is not None:
            db.execute(
                text("DELETE FROM journal_records WHERE user_id=:uid AND journal_id=:id"),
                {"uid": uid, "id": jid},
            )
            link_records(db, uid, jid, body.record_ids)
        write.remember(str(jid))
    return detail(jid, request, response, current, db)


@router.delete("/journals/{jid}", status_code=204)
def remove(jid: UUID, request: Request, response: Response, current: Current, db: Database) -> None:
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    lock_current(db, request, current)
    if write.replay:
        return
    planning_context(db, uid, write=True)
    check_version(request, read_journal(db, uid, jid).etag)
    db.execute(
        text("""
        UPDATE journals SET deleted_at=clock_timestamp(),version=version+1,extraction=NULL,extraction_id=NULL
        WHERE user_id=:uid AND id=:id AND deleted_at IS NULL
    """),
        {"uid": uid, "id": jid},
    )
    write.remember(str(jid))


@router.post("/journals/{jid}/extractions")
def extract(
    jid: UUID,
    body: PreviewRequest,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Preview]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    journal = read_journal(db, uid, jid)
    value = preview(db, request, uid, journal, body, write.replay)
    if not write.replay:
        write.remember(str(value.extraction_id))
    return Result(data=value, trace_id=request.state.trace_id)


@router.post("/journals/{jid}/extraction-decisions")
def confirm(
    jid: UUID, body: Confirm, request: Request, response: Response, current: Current, db: Database
) -> Result[Applied]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    ctx = planning_context(db, uid, write=True)
    journal = read_journal(db, uid, jid)
    result = apply_items(db, request, ctx, journal, body)
    if not write.replay:
        link_records(db, uid, jid, list(set(result.linked + result.created)))
        write.remember(str(body.extraction_id))
    return Result(data=result, trace_id=request.state.trace_id)
