"""Only new-goal drafts are editable in the prototype."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.catalog import Code
from app.goal_candidate import PRESET_CODES
from app.http import Database, Problem, Result, active_goal_provider
from app.route_planner import RouteOptions, plan_route, route_scope
from app.s1 import guard_legacy_learning, require_write
from app.service_policy import deployed, gate
from app.writes import begin_write, check_version, fingerprint

router = APIRouter(prefix="/drafts")
DraftKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


class GoalDraft(RouteOptions):
    analysis_id: UUID | None = None
    mode: Literal["preset", "sentence", "manual"] = "preset"
    template_id: Code | None = None
    kind: Literal["course", "skill", "project"] = "project"
    domain_id: Code = "python"
    experience: str = Field("", max_length=400)
    priority: int = Field(3, ge=1, le=5, strict=True)
    description: str = Field("", max_length=1000)
    title: str = Field("", max_length=200)
    criteria: str = Field("", max_length=1000)
    deadline: str | None = Field(None, max_length=10)

    @model_validator(mode="after")
    def legacy_preset(self) -> Self:
        if self.mode == "preset" and self.template_id is None:
            self.template_id = PRESET_CODES[0]
        return self


class DraftWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: None = None
    content: GoalDraft


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["goal_draft"] = "goal_draft"
    id: UUID


class DraftLabel(BaseModel):
    code: str
    alias: str | None
    etag: str


def _label(
    did: UUID, version: int, generation: int, alias: str | None, alias_version: int
) -> DraftLabel:
    # A label changes independently of the goal body. It must not bump the
    # source version, invalidate an AI candidate or move an older page.
    tag = fingerprint([str(did), version, generation, alias_version])
    return DraftLabel(code=did.hex[:8].upper(), alias=alias, etag=f'"{tag}"')


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: str = Field(max_length=40, pattern=r"^[^\x00-\x1F\x7F]*$")


class DraftSummary(BaseModel):
    kind: Literal["goal"] = "goal"
    key: str
    base_version: None = None
    saved_at: datetime
    label: DraftLabel | None = Field(default=None, exclude_if=lambda value: value is None)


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
    db: Connection, uid: int, analysis_id: UUID, request: Request
) -> tuple[UUID, int]:
    """A suggestion is scoped to the original user permission and service deployment."""
    config = active_goal_provider(request)
    row = db.execute(
        text("""
        SELECT c.source_id, c.source_version,c.service_epoch FROM ai_calls c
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
    if not deployed(request, config, "goal_parse"):
        raise Problem(503, "AI_DISABLED", "解析服务已停用。可以放弃建议后手动填写。")
    gate(db, "goal_parse", row.service_epoch)
    return row.source_id, row.source_version


def consume_draft(db: Connection, uid: int, source: Source, version: int) -> GoalDraft:
    deleted = db.execute(
        text("""
        DELETE FROM edit_drafts
         WHERE id=:id AND user_id=:uid AND kind='goal' AND version=:version
        RETURNING content
    """),
        {"uid": uid, "id": source.id, "version": version},
    ).one_or_none()
    if not deleted:
        raise source_changed()
    return GoalDraft.model_validate(deleted.content)


@router.get("")
def list_drafts(
    request: Request,
    current: Current,
    db: Database,
    kind: Literal["goal"] = "goal",
    cursor: Annotated[str | None, Query(max_length=90)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    with_labels: bool = False,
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
        SELECT id, draft_key, saved_at, version, draft_alias, draft_alias_version,
               (SELECT generation FROM s1_rollout WHERE user_id=:uid) AS generation
          FROM edit_drafts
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
        data=[
            DraftSummary(
                key=row.draft_key,
                saved_at=row.saved_at,
                label=_label(
                    row.id, row.version, row.generation, row.draft_alias, row.draft_alias_version
                )
                if with_labels and row.generation is not None
                else None,
            )
            for row in rows[:limit]
        ],
        meta={"has_more": more, "next_cursor": next_cursor},
        trace_id=request.state.trace_id,
    )


@router.patch("/goal/{key}/alias")
def rename(
    key: DraftKey,
    body: Rename,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[DraftLabel]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    row = db.execute(
        text("""
        SELECT d.id,d.version,d.draft_alias,d.draft_alias_version,s.generation
          FROM edit_drafts d JOIN s1_rollout s USING (user_id)
         WHERE d.user_id=:uid AND d.kind='goal' AND d.draft_key=:key FOR UPDATE OF d
    """),
        {"uid": uid, "key": key},
    ).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "草稿不存在或已提交。")
    label = _label(row.id, row.version, row.generation, row.draft_alias, row.draft_alias_version)
    if write.replay:
        if write.replay != label.etag:
            raise source_changed()
    else:
        require_write(db, uid, "discovery_v2")
        check_version(request, label.etag)
        alias = body.alias.strip() or None
        if alias != row.draft_alias:
            db.execute(
                text("""
                UPDATE edit_drafts SET draft_alias=:alias,draft_alias_version=draft_alias_version+1
                 WHERE id=:id AND user_id=:uid
            """),
                {"id": row.id, "uid": uid, "alias": alias},
            )
            label = _label(row.id, row.version, row.generation, alias, row.draft_alias_version + 1)
        write.remember(label.etag)
    response.headers["ETag"] = label.etag
    return Result(data=label, trace_id=request.state.trace_id)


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
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    candidate_id = body.content.analysis_id
    candidate = check_candidate(db, uid, candidate_id, request) if candidate_id else None
    draft = find_draft(db, uid, key, lock=True)
    if write.replay:
        if not draft or write.replay != draft.etag:
            raise source_changed()
    else:
        guard_legacy_learning(db, uid)
        check_version(request, draft.etag if draft else None, allow_create=True)
        content = body.content
        if content.mode == "preset":
            if content.selected_resources:
                # A selected primary resource must still be eligible for this stage.
                plan_route(
                    db, content, uid, domain_id=content.domain_id, template_id=content.template_id
                )
            else:
                route_scope(db, content, content.domain_id, content.template_id)
        elif content.template_id is not None:
            raise Problem(422, "INVALID_REFERENCE", "仅使用预设时可指定预设编号。")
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
    lock_current(db, request, current)
    write = begin_write(request, response, db, current.user_id)
    if write.replay:
        return
    draft = find_draft(db, current.user_id, key, lock=True)
    if not draft:
        raise Problem(404, "NOT_FOUND", "草稿不存在或已提交。")
    check_version(request, draft.etag)
    consume_draft(db, current.user_id, draft.source_ref, draft.source_version)
    write.remember(str(draft.source_ref.id))
