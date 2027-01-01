"""Explicitly saved exploration is independent of a goal, a route and passive history."""

import json
import math
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt, model_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.browsing import pilot
from app.goal_candidate import PRESET_CODES
from app.http import Database, Problem, Result
from app.route_planner import (
    RouteOptions,
    plan_route,
    preset_templates,
    preset_topic_ids,
    required_parents,
    reviewed_chapters,
)
from app.s1 import enabled, require_write
from app.writes import begin_write, fingerprint

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
LOCAL_DEMOS = ("excel-monthly", "file-organize", "python-basics")
EXAMPLES = ("case-match", "case-group", "case-rename")
FAVORITES = (*PRESET_CODES, *EXAMPLES)
_RESERVED = {"__proto__", "prototype", "constructor", "user_id", "password", "csrf_token", "token"}
_MAX_INT = 2**53 - 1


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT,UPDATE(version,dismissed,favorites,draft,draft_id,updated_at)
            ON discovery_state TO skillpath_app
    """)
    )


def _valid(value: JsonValue, depth: int = 1) -> bool:
    if depth > 8:
        return False
    if isinstance(value, dict):
        return len(value) <= 80 and all(
            re.fullmatch(r"[a-zA-Z0-9_.:-]{1,80}", k)
            and k.lower() not in _RESERVED
            and _valid(v, depth + 1)
            for k, v in value.items()
        )
    if isinstance(value, list):
        return len(value) <= 128 and all(_valid(v, depth + 1) for v in value)
    if isinstance(value, str):
        return len(value) <= 4000 and "\x00" not in value
    if isinstance(value, int | float):
        return abs(value) <= _MAX_INT and math.isfinite(value)
    return value is None


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: StrictInt = Field(ge=0, lt=_MAX_INT)
    dismissed: StrictBool | None = None
    favorites: list[str] | None = Field(None, max_length=len(FAVORITES))
    draft: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def check_state(self):
        keys = self.model_fields_set - {"version"}
        if not keys or any(getattr(self, k) is None for k in keys - {"draft"}):
            raise ValueError("请选择要保存的内容。")
        entries = self.favorites or []
        if len(entries) != len(set(entries)) or set(entries).difference(FAVORITES):
            raise ValueError("请核对收藏的案例。")
        if self.draft is not None:
            if not self.draft or not _valid(self.draft):
                raise ValueError("请核对探索草稿的格式。")
            raw = json.dumps(self.draft, ensure_ascii=False, separators=(",", ":"))
            if len(raw.encode("utf-8")) > 32768:
                raise ValueError("草稿较长，请缩短后再保存。")
        return self


class State(BaseModel):
    version: int
    dismissed: bool
    favorites: list[str]
    draft: dict[str, JsonValue] | None
    available_templates: list[str]
    writable: bool


class PresetComparison(BaseModel):
    """Only the same options the planner accepts. No learner text or goal IDs."""

    model_config = ConfigDict(extra="forbid")
    routes: dict[str, RouteOptions] = Field(min_length=1, max_length=len(PRESET_CODES))

    @model_validator(mode="after")
    def validate_presets(self):
        if self.routes.keys() - set(PRESET_CODES) or any(
            o.target_topic_ids or o.focus_only or len(o.selected_resources) > 12
            for o in self.routes.values()
        ):
            raise ValueError("请单独选择现有的路线预设。")
        return self


def _compare_preset(db: Connection, uid: int, code: str, options: RouteOptions) -> dict:
    # Keep hard restrictions when an earlier hand-picked chapter is no
    # longer eligible. The client asks before applying the proposed removals.
    removed = []
    try:
        plan = plan_route(db, options, uid, template_id=code)
    except Problem as exc:
        if not options.selected_resources or exc.code != "INVALID_REFERENCE":
            raise
        automatic = options.model_copy(update={"selected_resources": {}})
        plan = plan_route(db, automatic, uid, template_id=code)
        retained = {}
        # Personal books can be eligible only with an explicit selection.
        # Test the user's choices, never infer eligibility from the automatic list.
        for stage, resource in options.selected_resources.items():
            trial = {**retained, stage: resource}
            try:
                plan = plan_route(
                    db,
                    options.model_copy(update={"selected_resources": trial}),
                    uid,
                    template_id=code,
                )
                retained = trial
            except Problem as trial_error:
                if trial_error.code != "INVALID_REFERENCE":
                    raise
                removed.append(stage)
    return {
        "steps": [
            {
                "topic_id": step.topic_id,
                "title": step.title,
                "language": step.material.language if step.material else None,
            }
            for part in plan.stages
            for step in part.steps
        ],
        "removed": removed,
    }


@router.post("/discovery/preset-coverage")
def compare_presets(
    body: PresetComparison, request: Request, current: Current, db: Database
) -> Result[dict]:
    """Read-only, owner-scoped summaries, with no official route or preview receipt."""
    uid = current.user_id
    routes: dict[str, dict | None] = {}
    for code, options in body.routes.items():
        try:
            routes[code] = _compare_preset(db, uid, code, options)
        except Problem as exc:
            if exc.code not in {"INVALID_REFERENCE", "DEPENDENCY_CYCLE"}:
                raise
            # A missing topic, a disabled domain or invalid scope is *unknown*,
            # not a route with zero gaps. Keep the other comparisons available.
            routes[code] = None
    return Result(
        data={
            "s4_learning": enabled(db, uid, "s4_learning"),
            "writable": enabled(db, uid, "discovery_v2"),
            "routes": routes,
        },
        trace_id=request.state.trace_id,
    )


def available_templates(db: Connection, uid: int) -> list[str]:
    """A local example can be tried without a published course. Other cards need coverage."""
    active = set(
        db.scalars(
            text("""
        SELECT t.code FROM topics t JOIN learning_domains d ON t.domain_id=d.code
        WHERE d.code='python' AND t.active AND d.active
    """)
        )
    )
    parents = required_parents(db)
    options = RouteOptions()
    chapters = reviewed_chapters(db, uid, topic_ids=sorted(active))
    covered = {chapter.topic_id for chapter in chapters.values() if chapter.fits(options)}
    available = []
    for code, template in preset_templates(db).items():
        try:
            topics = set(preset_topic_ids(template.stages, parents))
        except Problem as exc:
            if exc.code != "DEPENDENCY_CYCLE":
                raise
            continue
        if topics and topics <= active and (code in LOCAL_DEMOS or topics <= covered):
            available.append(code)
    return available


def _state(db: Connection, uid: int):
    return db.execute(
        text("""
        SELECT version,dismissed,favorites,draft,draft_id FROM discovery_state WHERE user_id=:uid
    """),
        {"uid": uid},
    ).one_or_none()


def _view(db: Connection, uid: int) -> State:
    row = _state(db, uid)
    return State(
        version=row.version if row else 0,
        dismissed=row.dismissed if row else False,
        favorites=[e["code"] for e in row.favorites] if row else [],
        draft=row.draft if row else None,
        available_templates=available_templates(db, uid),
        writable=enabled(db, uid, "discovery_v2"),
    )


@router.get("/me/discovery")
def read(request: Request, current: Current, db: Database) -> Result[State]:
    return Result(data=_view(db, current.user_id), trace_id=request.state.trace_id)


@router.put("/me/discovery")
def update(
    body: Change, request: Request, response: Response, current: Current, db: Database
) -> Result[State]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        # Return today's projection. An old receipt cannot resurrect a deleted favorite or draft.
        return read(request, current, db)
    require_write(db, uid, "discovery_v2")
    old = _state(db, uid)
    if body.version != (old.version if old else 0):
        raise Problem(409, "VERSION_MISMATCH", "另一窗口已更新探索内容，请重新读取后再保存。")
    dismissed = old.dismissed if old else False
    draft = old.draft if old else None
    draft_id = old.draft_id if old else None
    favorites = old.favorites if old else []
    if body.favorites is not None:
        previous = {e["code"]: e for e in favorites}
        created = db.scalar(text("SELECT clock_timestamp()::text"))
        favorites = [
            previous.get(code) or {"id": str(uuid4()), "code": code, "at": created}
            for code in body.favorites
        ]
    # JSON distinguishes booleans and numbers, even though Python True == 1.
    if "draft" in body.model_fields_set and fingerprint(body.draft) != fingerprint(draft):
        draft = body.draft
        draft_id = uuid4() if draft else None
    db.execute(
        text("""
        INSERT INTO discovery_state(user_id,version,dismissed,favorites,draft,draft_id)
        VALUES(:uid,:version,:dismissed,:favorites,:draft,:draft_id)
        ON CONFLICT (user_id) DO UPDATE SET
            version=excluded.version,dismissed=excluded.dismissed,favorites=excluded.favorites,
            draft=excluded.draft,draft_id=excluded.draft_id,updated_at=clock_timestamp()
    """),
        {
            "uid": uid,
            "version": body.version + 1,
            "dismissed": body.dismissed if body.dismissed is not None else dismissed,
            "favorites": Jsonb(favorites),
            "draft": Jsonb(draft) if draft else None,
            "draft_id": draft_id,
        },
    )
    write.remember(str(body.version + 1))
    return read(request, current, db)


def consume(db: Connection, uid: int, version: int) -> None:
    """Called under the account lock inside the same transaction as explicit goal creation."""
    require_write(db, uid, "discovery_v2")
    if (
        db.scalar(
            text("""
        UPDATE discovery_state SET version=version+1,draft=NULL,draft_id=NULL,
            updated_at=clock_timestamp()
        WHERE user_id=:uid AND version=:version AND draft IS NOT NULL RETURNING version
    """),
            {"uid": uid, "version": version},
        )
        is None
    ):
        raise Problem(409, "SOURCE_CHANGED", "探索草稿已变化或已使用，请重新核对。")
