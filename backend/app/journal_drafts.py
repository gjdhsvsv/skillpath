"""Versioned personal working copies. A new copy at a reused key gets a new identity."""

import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, JsonValue, computed_field, field_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.writes import begin_write, check_version

router = APIRouter(prefix="/working-drafts")
Kind = Literal["journal", "note", "calendar", "outcome"]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
PathKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
Version = Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]


def _has_auth_fields(value: object) -> bool:
    if isinstance(value, dict):
        reserved = {
            "password",
            "current_password",
            "new_password",
            "csrf_token",
            "authorization",
            "api_key",
            "access_token",
            "refresh_token",
            "cookie",
        }
        return any(k.lower() in reserved or _has_auth_fields(v) for k, v in value.items())
    return isinstance(value, list) and any(_has_auth_fields(v) for v in value)


class Save(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    content: dict[str, JsonValue]
    base_version: Version | None = None

    @field_validator("content")
    @classmethod
    def bounded(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(raw.encode()) > 131072 or "\\u0000" in raw or _has_auth_fields(value):
            raise ValueError("草稿过长或含无效字符。")
        return value


class Brief(BaseModel):
    kind: Kind
    key: str
    saved_at: datetime
    version: int
    base_version: int | None


class Draft(Brief):
    id: UUID
    content: dict[str, JsonValue]

    @computed_field
    @property
    def etag(self) -> str:
        return f'"working-{self.id}-{self.version}"'


class DraftRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: Key
    etag: str = Field(min_length=1, max_length=90)


class Page(Result[list[Brief]]):
    meta: dict[str, str | bool | None]


def _find(db: Connection, uid: int, kind: Kind, key: str, *, lock: bool = False) -> Draft | None:
    row = (
        db.execute(
            text(
                """
            SELECT id,kind,draft_key AS key,saved_at,version,base_version,content
            FROM working_drafts WHERE user_id=:uid AND kind=:kind AND draft_key=:key
        """
                + (" FOR UPDATE" if lock else "")
            ),
            {"uid": uid, "kind": kind, "key": key},
        )
        .mappings()
        .one_or_none()
    )
    return Draft.model_validate(row) if row else None


def _changed() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "草稿或正式内容已变化，请核对后再提交。")


def consume(
    db: Connection,
    uid: int,
    kind: Kind,
    ref: DraftRef | None,
    base: int | None = None,
    object_id: UUID | None = None,
    *,
    base_etag: str | None = None,
) -> None:
    """Call in the same transaction as the formal save, after checking its own ETag."""
    if not ref:
        return
    draft = _find(db, uid, kind, ref.key, lock=True)
    if not draft or draft.etag != ref.etag or draft.base_version != base:
        raise _changed()
    if object_id and str(object_id) != ref.key:
        raise _changed()
    # A journal's visible links and extraction may change without a new body version.
    # A legacy copy without its original ETag remains readable but cannot replace those links.
    if base_etag is not None and draft.content.get("base_etag") != base_etag:
        raise _changed()
    db.execute(
        text("DELETE FROM working_drafts WHERE user_id=:uid AND id=:id"),
        {"uid": uid, "id": draft.id},
    )


@router.get("")
def listing(
    request: Request,
    current: Current,
    db: Database,
    kind: Kind | None = None,
    cursor: Annotated[str | None, Query(max_length=90)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page:
    saved = identifier = None
    if cursor is not None:
        try:
            stamp, key = cursor.split("|", 1)
            saved, identifier = datetime.fromisoformat(stamp), UUID(key)
            if saved.tzinfo is None:
                raise ValueError
        except ValueError:
            raise Problem(422, "VALIDATION_FAILED", "请刷新草稿列表。") from None
    rows = (
        db.execute(
            text("""
        SELECT id,kind,draft_key AS key,saved_at,version,base_version
        FROM working_drafts WHERE user_id=:uid AND (CAST(:kind AS text) IS NULL OR kind=:kind)
          AND (CAST(:saved AS timestamptz) IS NULL OR
               (saved_at,id) < (CAST(:saved AS timestamptz),CAST(:id AS uuid)))
        ORDER BY saved_at DESC,id DESC LIMIT :limit
    """),
            {
                "uid": current.user_id,
                "kind": kind,
                "saved": saved,
                "id": identifier,
                "limit": limit + 1,
            },
        )
        .mappings()
        .all()
    )
    more = len(rows) > limit
    after = f"{rows[limit - 1]['saved_at'].isoformat()}|{rows[limit - 1]['id']}" if more else None
    return Page(
        data=[Brief.model_validate(r) for r in rows[:limit]],
        meta={"has_more": more, "next_cursor": after},
        trace_id=request.state.trace_id,
    )


@router.get("/{kind}/{key}")
def read(
    kind: Kind, key: PathKey, request: Request, response: Response, current: Current, db: Database
) -> Result[Draft]:
    draft = _find(db, current.user_id, kind, key)
    if not draft:
        raise Problem(404, "NOT_FOUND", "没有找到这份未提交草稿。")
    response.headers["ETag"] = draft.etag
    return Result(data=draft, trace_id=request.state.trace_id)


@router.put("/{kind}/{key}")
def save(
    kind: Kind,
    key: PathKey,
    body: Save,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Draft]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    lock_current(db, request, current)
    old = _find(db, uid, kind, key, lock=True)
    if write.replay:
        if not old or old.etag != write.replay:
            raise _changed()
        draft = old
    else:
        check_version(request, old.etag if old else None, allow_create=True)
        if old and old.base_version != body.base_version:
            raise _changed()
        if (
            old
            and kind in ("journal", "note")
            and old.base_version is not None
            and old.content.get("base_etag") != body.content.get("base_etag")
        ):
            raise _changed()
        params = {
            "uid": uid,
            "kind": kind,
            "key": key,
            "base": body.base_version,
            "content": Jsonb(body.content),
        }
        if old:
            db.execute(
                text("""
                UPDATE working_drafts SET content=:content,version=version+1,saved_at=clock_timestamp()
                WHERE user_id=:uid AND kind=:kind AND draft_key=:key
            """),
                params,
            )
        elif not db.scalar(
            text("""
            INSERT INTO working_drafts(user_id,kind,draft_key,base_version,content)
            VALUES(:uid,:kind,:key,:base,:content)
            ON CONFLICT (user_id,kind,draft_key) DO NOTHING RETURNING id
        """),
            params,
        ):
            raise Problem(412, "VERSION_MISMATCH", "另一窗口已保存，请先核对草稿。")
        draft = _find(db, uid, kind, key)
        assert draft is not None
        write.remember(draft.etag)
    if request.headers.get("if-none-match") == "*":
        response.status_code = 201
        response.headers["Location"] = request.url.path
    response.headers["ETag"] = draft.etag
    return Result(data=draft, trace_id=request.state.trace_id)


@router.delete("/{kind}/{key}", status_code=204)
def discard(
    kind: Kind, key: PathKey, request: Request, response: Response, current: Current, db: Database
) -> None:
    uid = current.user_id
    write = begin_write(request, response, db, uid)
    lock_current(db, request, current)
    if write.replay:
        return
    old = _find(db, uid, kind, key, lock=True)
    if not old:
        raise Problem(404, "NOT_FOUND", "这份草稿已不存在。")
    check_version(request, old.etag)
    db.execute(
        text("DELETE FROM working_drafts WHERE user_id=:uid AND id=:id"), {"uid": uid, "id": old.id}
    )
    write.remember(str(old.id))
