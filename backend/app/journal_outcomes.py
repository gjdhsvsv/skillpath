"""A personal artifact is evidence. It never marks a goal complete."""

from datetime import date
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    TypeAdapter,
    ValidationError,
    computed_field,
    model_validator,
)
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.journal_drafts import DraftRef, consume
from app.journal_records import Body, Input, Title, Topics, active_goals, valid_day, valid_topics
from app.reuse import remember_edition
from app.s1 import enabled, member, require_write
from app.week import planning_context
from app.writes import begin_write, check_version

router = APIRouter(prefix="/outcomes")
Kind = Literal["exam", "project", "milestone"]
Origin = Literal["self", "reference"]
URL = Annotated[str, Field(min_length=1, max_length=2048)]
_url = TypeAdapter(HttpUrl)


class Fields(Input):
    kind: Kind = "project"
    title: Title
    description: Body | None = None
    checklist: Body | None = None
    script_location: str | None = Field(None, min_length=1, max_length=2000)
    url: URL | None = None
    origin: Origin = "self"
    local_day: date | None = None
    goal_id: UUID | None = None
    topic_ids: Topics = Field(default_factory=list)
    archived: bool = Field(False, strict=True)

    @model_validator(mode="after")
    def evidence(self) -> Self:
        if not any([self.description, self.url, self.checklist, self.script_location]):
            raise ValueError("请填写说明、链接、清单或脚本位置。")
        if self.origin == "reference" and not self.url:
            raise ValueError("可核对来源需要链接。")
        if self.url:
            parts = urlsplit(self.url)
            if (
                not parts.hostname
                or parts.username is not None
                or "\\" in self.url
                or any(c.isspace() or ord(c) < 32 for c in self.url)
            ):
                raise ValueError("请提供不含登录信息的网页链接。")
            _url.validate_python(self.url)
        return self


class Create(Fields):
    draft: DraftRef | None = None


class Changes(Input):
    kind: Kind | None = None
    title: Title | None = None
    description: Body | None = None
    checklist: Body | None = None
    script_location: str | None = Field(None, min_length=1, max_length=2000)
    url: URL | None = None
    origin: Origin | None = None
    local_day: date | None = None
    goal_id: UUID | None = None
    topic_ids: Topics | None = None
    archived: bool | None = Field(None, strict=True)
    draft: DraftRef | None = None


class Artifact(Fields):
    id: UUID
    version: int
    goal_title: str | None
    goal_state: str | None
    goal_template: str | None = None

    @computed_field
    @property
    def etag(self) -> str:
        return f'"outcome-{self.id}-{self.version}"'


class Page(BaseModel):
    items: list[Artifact]
    has_more: bool


_QUERY = """
    SELECT o.id,o.version,o.kind,o.title,o.description,o.url,o.origin,o.local_day,o.topic_ids,
           o.checklist,o.script_location,o.archived,g.public_id AS goal_id,g.title AS goal_title,
           g.state AS goal_state,g.template_code AS goal_template
    FROM outcomes o LEFT JOIN goals g ON (g.user_id,g.id)=(o.user_id,o.goal_id) AND g.deleted_at IS NULL
    WHERE o.user_id=:uid AND o.deleted_at IS NULL
"""


def _read(db: Connection, uid: int, oid: UUID) -> Artifact:
    row = (
        db.execute(text(_QUERY + " AND o.id=:id"), {"uid": uid, "id": oid}).mappings().one_or_none()
    )
    if not row:
        raise Problem(404, "NOT_FOUND", "没有找到这份成果。")
    return Artifact.model_validate(row)


@router.get("")
def listing(
    request: Request,
    current: Current,
    db: Database,
    goal_id: UUID | None = None,
    archived: bool | None = None,
    kind: Kind | None = None,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Result[Page]:
    rows = (
        db.execute(
            text(
                _QUERY
                + """
        AND (CAST(:goal AS uuid) IS NULL OR g.public_id=:goal)
        AND (CAST(:archived AS boolean) IS NULL OR o.archived=:archived)
        AND (CAST(:kind AS text) IS NULL OR o.kind=:kind)
        ORDER BY o.local_day DESC,o.created_at DESC,o.id DESC LIMIT :amount OFFSET :skip
    """
            ),
            {
                "uid": current.user_id,
                "goal": goal_id,
                "archived": archived,
                "kind": kind,
                "amount": limit + 1,
                "skip": (page - 1) * limit,
            },
        )
        .mappings()
        .all()
    )
    value = Page(
        items=[Artifact.model_validate(row) for row in rows[:limit]], has_more=len(rows) > limit
    )
    return Result(data=value, trace_id=request.state.trace_id)


@router.get("/{oid}")
def detail(
    oid: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Artifact]:
    value = _read(db, current.user_id, oid)
    response.headers["ETag"] = value.etag
    return Result(data=value, trace_id=request.state.trace_id)


@router.get("/{oid}/versions")
def versions(oid: UUID, request: Request, current: Current, db: Database) -> Result[dict]:
    uid = current.user_id
    if not member(db, uid):
        raise Problem(404, "NOT_FOUND", "没有找到这份成果。")
    _read(db, uid, oid)
    rows = db.scalars(
        text("""
        SELECT e.snapshot FROM outcome_editions e
          JOIN outcomes o ON (o.user_id,o.id)=(e.user_id,e.outcome_id)
         WHERE o.user_id=:uid AND o.id=:oid AND o.deleted_at IS NULL AND e.version<o.version
         ORDER BY e.version DESC
    """),
        {"uid": uid, "oid": oid},
    ).all()
    return Result(data={"items": rows}, trace_id=request.state.trace_id)


@router.post("", status_code=201)
def create(
    body: Create, request: Request, response: Response, current: Current, db: Database
) -> Result[Artifact]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if write.replay:
        oid = UUID(write.replay)
    else:
        ctx = planning_context(db, uid, write=True)
        if body.checklist or body.script_location:
            require_write(db, uid, "s5_history")
        day = body.local_day or ctx.now.date()
        valid_day(day, ctx.now.date())
        valid_topics(db, body.topic_ids)
        goal = active_goals(db, uid, [body.goal_id])[0] if body.goal_id else None
        consume(db, uid, "outcome", body.draft)
        oid = db.execute(
            text("""
            INSERT INTO outcomes(user_id,goal_id,kind,title,description,url,origin,topic_ids,local_day,archived,checklist,script_location)
            VALUES(:uid,:goal,:kind,:title,:description,:url,:origin,:topic_ids,:day,:archived,:checklist,:script_location)
            RETURNING id
        """),
            {**body.model_dump(exclude={"draft"}), "uid": uid, "goal": goal, "day": day},
        ).scalar_one()
        write.remember(str(oid))
    response.headers["Location"] = f"/api/v1/outcomes/{oid}"
    return detail(oid, request, response, current, db)


@router.patch("/{oid}")
def edit(
    oid: UUID, body: Changes, request: Request, response: Response, current: Current, db: Database
) -> Result[Artifact]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    if not write.replay:
        ctx = planning_context(db, uid, write=True)
        old = _read(db, uid, oid)
        check_version(request, old.etag)
        changes = body.model_dump(exclude_unset=True, exclude={"draft"})
        if "checklist" in changes or "script_location" in changes:
            require_write(db, uid, "s5_history")
        if not changes or ("local_day" in changes and body.local_day is None):
            raise Problem(422, "VALIDATION_FAILED", "请填写要修正的成果内容。")
        try:
            values = Fields.model_validate(
                {**old.model_dump(include=set(Fields.model_fields)), **changes}
            )
        except ValidationError:
            raise Problem(422, "VALIDATION_FAILED", "请核对标题、说明、链接和来源。") from None
        if values.local_day != old.local_day and values.local_day:
            valid_day(values.local_day, ctx.now.date())
        if values.topic_ids != old.topic_ids:
            valid_topics(db, values.topic_ids)
        if values.goal_id and values.goal_id != old.goal_id:
            active_goals(db, uid, [values.goal_id])
        consume(db, uid, "outcome", body.draft, old.version, oid)
        if enabled(db, uid, "s5_history"):
            remember_edition(db, uid, oid)
        db.execute(
            text("""
            UPDATE outcomes SET kind=:kind,title=:title,description=:description,url=:url,
                goal_id=CASE WHEN :relink THEN (SELECT id FROM goals WHERE user_id=:uid AND public_id=:goal_id) ELSE goal_id END,
                checklist=:checklist,script_location=:script_location,
                origin=:origin,topic_ids=:topic_ids,local_day=:local_day,archived=:archived,version=version+1
            WHERE user_id=:uid AND id=:id AND deleted_at IS NULL
        """),
            {**values.model_dump(), "uid": uid, "id": oid, "relink": values.goal_id != old.goal_id},
        )
        write.remember(str(oid))
    return detail(oid, request, response, current, db)


@router.delete("/{oid}", status_code=204)
def remove(oid: UUID, request: Request, response: Response, current: Current, db: Database) -> None:
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    lock_current(db, request, current)
    if write.replay:
        return
    planning_context(db, uid, write=True)
    check_version(request, _read(db, uid, oid).etag)
    db.execute(
        text("""
        UPDATE outcomes SET deleted_at=clock_timestamp(),version=version+1
        WHERE user_id=:uid AND id=:id AND deleted_at IS NULL
    """),
        {"uid": uid, "id": oid},
    )
    write.remember(str(oid))
