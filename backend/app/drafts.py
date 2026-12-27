"""Only new-goal drafts are editable in the prototype."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import Connection, text

from app.auth import Current
from app.config import GoalProvider
from app.http import Database, Problem, Result, active_goal_provider
from app.route_planner import RouteOptions
from app.writes import begin_write, check_version

router = APIRouter(prefix="/drafts")
DraftKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


class GoalDraft(RouteOptions):
    analysis_id: UUID | None = None
    mode: Literal["preset", "sentence", "manual"] = "preset"
    description: str = Field("", max_length=1000)
    title: str = Field("", max_length=200)
    criteria: str = Field("", max_length=1000)
    deadline: str | None = Field(None, max_length=10)


class DraftWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: None = None
    content: GoalDraft


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["goal_draft"] = "goal_draft"
    id: UUID


class DraftSummary(BaseModel):
    kind: Literal["goal"] = "goal"
    key: str
    base_version: None = None
    saved_at: datetime


class Draft(DraftSummary):
    content: GoalDraft
    source_ref: Source
    source_version: PositiveInt

    @property
    def etag(self) -> str:
        return f'"{self.source_ref.id}.{self.source_version}"'


class DraftPage(Result[list[DraftSummary]]):
    meta: dict[str, str | bool | None]


def find_draft(db: Connection, uid: int, key: str, *, lock: bool = False) -> Draft | None:
    stmt = """
        SELECT id, draft_key, saved_at, version, content FROM edit_drafts
         WHERE user_id=:uid AND kind='goal' AND draft_key=:key
    """
    row = db.execute(
        text(stmt + (" FOR UPDATE" if lock else "")), {"uid": uid, "key": key}
    ).one_or_none()
    if not row:
        return None
    return Draft(
        key=row.draft_key,
        saved_at=row.saved_at,
        content=row.content,
        source_ref=Source(id=row.id),
        source_version=row.version,
    )


def source_changed() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "草稿已更新或提交，请返回工作台核对最新内容。")


def check_candidate(
    db: Connection, uid: int, analysis_id: UUID, config: GoalProvider | None
) -> tuple[UUID, int]:
    """A displayed suggestion is invalid once the learner withdraws permission."""
    row = db.execute(
        text("""
        SELECT c.source_id, c.source_version FROM ai_calls c
          JOIN users u ON c.user_id=u.id
         WHERE c.id=:id AND c.user_id=:uid AND c.purpose='goal_parse'
           AND c.state='succeeded' AND c.auth_rev=u.goal_rev
           AND u.goal_target=:target AND c.base_url=:base_url AND c.model=:model
           AND u.ai_enabled AND u.allow_goal_parse FOR NO KEY UPDATE OF u
    """),
        {
            "id": analysis_id,
            "uid": uid,
            "target": config.scope if config else None,
            "base_url": config.base_url if config else None,
            "model": config.model if config else None,
        },
    ).one_or_none()
    if not row:
        raise Problem(403, "CONSENT_REQUIRED", "这条 AI 建议已失效，请重新手填或使用预设。")
    return row.source_id, row.source_version


def consume_draft(db: Connection, uid: int, source: Source, version: int) -> UUID | None:
    deleted = db.execute(
        text("""
        DELETE FROM edit_drafts
         WHERE id=:id AND user_id=:uid AND kind='goal' AND version=:version
        RETURNING CAST(content->>'analysis_id' AS uuid) AS analysis_id
    """),
        {"uid": uid, "id": source.id, "version": version},
    ).one_or_none()
    if not deleted:
        raise source_changed()
    return deleted.analysis_id


@router.get("")
def list_drafts(
    request: Request,
    current: Current,
    db: Database,
    kind: Literal["goal"] = "goal",
    cursor: Annotated[str | None, Query(max_length=90)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DraftPage:
    saved = key = None
    if cursor is not None:
        try:
            stamp, identifier = cursor.split("|", 1)
            saved, key = datetime.fromisoformat(stamp), UUID(identifier)
            if saved.tzinfo is None:
                raise ValueError
        except ValueError:
            raise Problem(422, "VALIDATION_FAILED", "请刷新草稿列表。") from None
    rows = db.execute(
        text("""
        SELECT id, draft_key, saved_at FROM edit_drafts
         WHERE user_id=:uid AND kind=:kind
           AND (CAST(:saved AS timestamptz) IS NULL OR
                (saved_at,id) < (CAST(:saved AS timestamptz), CAST(:key AS uuid)))
         ORDER BY saved_at DESC, id DESC LIMIT :amount
    """),
        {"uid": current.user_id, "kind": kind, "saved": saved, "key": key, "amount": limit + 1},
    ).all()
    more = len(rows) > limit
    next_cursor = f"{rows[limit - 1].saved_at.isoformat()}|{rows[limit - 1].id}" if more else None
    return DraftPage(
        data=[DraftSummary(key=row.draft_key, saved_at=row.saved_at) for row in rows[:limit]],
        meta={"has_more": more, "next_cursor": next_cursor},
        trace_id=request.state.trace_id,
    )


@router.get("/goal/{key}")
def get_draft(
    key: DraftKey, request: Request, response: Response, current: Current, db: Database
) -> Result[Draft]:
    draft = find_draft(db, current.user_id, key)
    if not draft:
        raise Problem(404, "NOT_FOUND", "草稿不存在或已提交。")
    response.headers["ETag"] = draft.etag
    return Result(data=draft, trace_id=request.state.trace_id)


@router.put("/goal/{key}")
def save_draft(
    key: DraftKey,
    body: DraftWrite,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Draft]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    candidate_id = body.content.analysis_id
    candidate = (
        check_candidate(db, uid, candidate_id, active_goal_provider(request))
        if candidate_id
        else None
    )
    draft = find_draft(db, uid, key, lock=True)
    if write.replay:
        if not draft or write.replay != draft.etag:
            raise source_changed()
    else:
        check_version(request, draft.etag if draft else None, allow_create=True)
        if candidate and (
            not draft
            or candidate[0] != draft.source_ref.id
            or (draft.content.analysis_id != candidate_id and candidate[1] != draft.source_version)
            or body.content.description != draft.content.description
            or body.content.mode != "manual"
        ):
            raise source_changed()
        params = {"uid": uid, "key": key, "content": Jsonb(body.content.model_dump(mode="json"))}
        if draft:
            db.execute(
                text("""
                UPDATE edit_drafts SET content=:content,version=version+1,saved_at=clock_timestamp(),
                    candidate=NULL
                 WHERE user_id=:uid AND kind='goal' AND draft_key=:key
            """),
                params,
            )
        else:
            created = db.scalar(
                text("""
                INSERT INTO edit_drafts (user_id,kind,draft_key,content)
                VALUES (:uid,'goal',:key,:content)
                ON CONFLICT (user_id,kind,draft_key) DO NOTHING RETURNING id
            """),
                params,
            )
            if not created:
                raise Problem(412, "VERSION_MISMATCH", "此草稿已有新版本，请重新打开。")
        draft = find_draft(db, uid, key)
        assert draft is not None
        write.remember(draft.etag)
    if request.headers.get("if-none-match") == "*":
        response.status_code = 201
        response.headers["Location"] = request.url.path
    response.headers["ETag"] = draft.etag
    return Result(data=draft, trace_id=request.state.trace_id)


@router.delete("/goal/{key}", status_code=204)
def discard_draft(
    key: DraftKey, request: Request, response: Response, current: Current, db: Database
) -> None:
    write = begin_write(request, response, db, current.user_id)
    if write.replay:
        return
    draft = find_draft(db, current.user_id, key, lock=True)
    if not draft:
        raise Problem(404, "NOT_FOUND", "草稿不存在或已提交。")
    check_version(request, draft.etag)
    consume_draft(db, current.user_id, draft.source_ref, draft.source_version)
    write.remember(str(draft.source_ref.id))
