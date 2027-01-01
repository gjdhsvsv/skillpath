"""Optional, expiring history. Opening material and recording an opening are separate."""

import hmac
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.http import Database, Problem, Result
from app.route_planner import reviewed_chapters
from app.s1 import enabled, member, require_write
from app.writes import begin_write, fingerprint


def pilot(db: Database, current: Current) -> None:
    if not member(db, current.user_id):
        raise Problem(404, "NOT_FOUND", "找不到该入口。")


router = APIRouter(dependencies=[Depends(pilot, scope="function")])


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT,UPDATE(enabled,retention_days,explicit,preference_version,history_epoch)
            ON browsing_preferences TO skillpath_app;
        GRANT SELECT,INSERT,DELETE,UPDATE(expires_at) ON browsing_events TO skillpath_app
    """)
    )


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class SettingsChange(Schema):
    preference_version: StrictInt = Field(gt=0)
    enabled: StrictBool | None = None
    retention_days: StrictInt | None = None
    history_epoch: StrictInt | None = None
    preview_id: str | None = Field(None, max_length=128)
    confirm: StrictBool = False


class Removal(Schema):
    preference_version: StrictInt = Field(gt=0)
    history_epoch: StrictInt = Field(gt=0)
    scope: Literal["all", "one"]
    event_id: UUID | None = None


class Opening(Schema):
    opening_id: UUID
    item_id: str = Field(min_length=1, max_length=256)
    opened_at: AwareDatetime
    preference_version: StrictInt = Field(gt=0)
    history_epoch: StrictInt = Field(gt=0)
    kind: Literal["opened"]
    context_id: str = Field(max_length=128)
    goal_id: UUID | None = None
    origin: Literal["peek", "external", "unknown"] = "unknown"


def now(db: Connection) -> datetime:
    return db.execute(text("SELECT clock_timestamp()")).scalar_one()


def _supports(request: Request) -> bool:
    return request.headers.get("X-Browsing-Client") == "2"


def _notice(request: Request) -> bool:
    return _supports(request) and request.headers.get("X-Browsing-Notice") == "shown"


def _prefs(db: Connection, uid: int, request: Request) -> dict:
    row = db.execute(
        text("""
        SELECT s.generation,s.write_gate AND 'browse_events'=ANY(s.features) AS gate,
               coalesce(p.enabled,true) AS enabled,coalesce(p.retention_days,14) AS days,
               coalesce(p.preference_version,1) AS version,coalesce(p.history_epoch,1) AS epoch,
               coalesce(p.explicit,false) AS explicit,
               (SELECT count(*) FROM browsing_events e WHERE e.user_id=s.user_id
                  AND e.expires_at>statement_timestamp()) AS retained
        FROM s1_rollout s LEFT JOIN browsing_preferences p USING(user_id) WHERE s.user_id=:uid
    """),
        {"uid": uid},
    ).one()
    return {
        "enabled": row.enabled,
        "retention_days": row.days,
        "source": "explicit" if row.explicit else "default",
        "preference_version": row.version,
        "history_epoch": row.epoch,
        "retained_count": row.retained,
        "notice_shown": _notice(request),
        "can_capture": bool(_notice(request) and row.gate and row.enabled),
        "generation": row.generation,
    }


@router.get("/me/browsing-preferences")
def preferences(db: Database, current: Current, request: Request) -> Result[dict]:
    return Result(data=_prefs(db, current.user_id, request), trace_id=request.state.trace_id)


def _sign(request: Request, fields: list) -> str:
    # The opaque HttpOnly login token binds the permit to this session. No
    # prefetch, URL, query or peek is persisted when producing it.
    token = request.cookies[request.app.state.cookie].encode()
    return hmac.digest(token, fingerprint(fields).encode(), "sha256").hex()


def _stale() -> Problem:
    return Problem(409, "STALE_OPENING", "浏览上下文已失效，本次不会补记。")


def _preview(db: Connection, uid: int, request: Request, p: dict, at: datetime, ttl: int) -> dict:
    rows = db.execute(
        text("""
        SELECT id, opened_at+interval '336 hours'<=:at AS affected FROM browsing_events
        WHERE user_id=:uid AND expires_at>:at ORDER BY id
    """),
        {"uid": uid, "at": at},
    ).all()
    count = sum(1 for x in rows if x.affected)
    args = [
        "shorten",
        uid,
        p["generation"],
        p["preference_version"],
        p["history_epoch"],
        ttl,
        [(str(x.id), x.affected) for x in rows],
    ]
    return {
        "preview_id": f"{ttl}.{_sign(request, args)}",
        "delete_count": count,
        "retained_count": len(rows) - count,
        "history_epoch": p["history_epoch"],
        "preference_version": p["preference_version"],
        "retention_days": 14,
    }


@router.post("/me/browsing-preferences/previews")
def preview(body: SettingsChange, db: Database, current: Current, request: Request) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    p = _prefs(db, uid, request)
    if (
        p["retention_days"] != 30
        or body.retention_days != 14
        or body.preference_version != p["preference_version"]
        or body.history_epoch != p["history_epoch"]
    ):
        raise Problem(409, "PREVIEW_STALE", "请先刷新浏览设置。")
    at = now(db)
    return Result(
        data=_preview(db, uid, request, p, at, int(at.timestamp()) + 300),
        trace_id=request.state.trace_id,
    )


def _ensure(db: Connection, uid: int) -> None:
    db.execute(
        text("INSERT INTO browsing_preferences(user_id) VALUES(:uid) ON CONFLICT DO NOTHING"),
        {"uid": uid},
    )


@router.post("/me/browsing-preferences")
def change_preferences(
    body: SettingsChange, db: Database, current: Current, request: Request, response: Response
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    op = begin_write(request, response, db, uid, body)
    p = _prefs(db, uid, request)
    if op.replay:
        return Result(data={**p, "deleted_count": int(op.replay)}, trace_id=request.state.trace_id)
    if body.retention_days not in (14, 30, None) or (
        body.retention_days is None and body.enabled is None
    ):
        raise Problem(422, "INVALID_RETENTION", "请选择 14 天或 30 天，或调整记录开关。")
    if body.enabled is not False or body.retention_days is not None:
        require_write(db, uid, "browse_events")
    if p["preference_version"] != body.preference_version or body.history_epoch not in (
        None,
        p["history_epoch"],
    ):
        raise Problem(409, "PREVIEW_STALE", "设置已更新，请重试。")
    at = now(db)
    days = body.retention_days or p["retention_days"]
    cut = days < p["retention_days"]
    if cut:
        ttl = (body.preview_id or "").partition(".")[0]
        if (
            not ttl.isascii()
            or not ttl.isdigit()
            or len(ttl) > 12
            or int(ttl) <= at.timestamp()
            or not body.confirm
            or body.history_epoch != p["history_epoch"]
            or _preview(db, uid, request, p, at, int(ttl))["preview_id"] != body.preview_id
        ):
            raise Problem(409, "PREVIEW_STALE", "请重新核对缩短期限的影响。")
    args = {
        "uid": uid,
        "at": at,
        "days": days,
        "on": p["enabled"] if body.enabled is None else body.enabled,
    }
    # Expired under the old policy is terminal, even on extension.
    db.execute(text("DELETE FROM browsing_events WHERE user_id=:uid AND expires_at<=:at"), args)
    deleted = 0
    if days != p["retention_days"]:
        if cut:
            deleted = len(
                db.execute(
                    text("""
                DELETE FROM browsing_events WHERE user_id=:uid AND opened_at+interval '336 hours'<=:at RETURNING id
            """),
                    args,
                ).all()
            )
        db.execute(
            text("""
            UPDATE browsing_events SET expires_at=opened_at+(:days*interval '24 hours') WHERE user_id=:uid
        """),
            args,
        )
    _ensure(db, uid)
    db.execute(
        text("""
        UPDATE browsing_preferences SET enabled=:on,retention_days=:days,explicit=true,
            preference_version=preference_version+1,history_epoch=history_epoch+:bump
        WHERE user_id=:uid
    """),
        {**args, "bump": int(cut)},
    )
    op.remember(str(deleted))
    return Result(
        data={**_prefs(db, uid, request), "deleted_count": deleted}, trace_id=request.state.trace_id
    )


@router.post("/browsing-events/clear")
def clear(
    body: Removal, db: Database, current: Current, request: Request, response: Response
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    op = begin_write(request, response, db, uid, body)
    p = _prefs(db, uid, request)
    if op.replay is not None:
        return Result(
            data={"deleted_count": int(op.replay), "preferences": p},
            trace_id=request.state.trace_id,
        )
    if (body.scope == "one") != (body.event_id is not None):
        raise Problem(422, "VALIDATION_FAILED", "请明确要移除的浏览范围。")
    if (body.preference_version, body.history_epoch) != (
        p["preference_version"],
        p["history_epoch"],
    ):
        raise _stale()
    deleted = (
        db.execute(
            text("""
        DELETE FROM browsing_events WHERE user_id=:uid
          AND (CAST(:id AS uuid) IS NULL OR id=:id) RETURNING expires_at>statement_timestamp()
    """),
            {"uid": uid, "id": body.event_id},
        )
        .scalars()
        .all()
    )
    if body.scope == "one" and not any(deleted):
        raise Problem(404, "NOT_FOUND", "找不到这条浏览记录。")
    _ensure(db, uid)
    db.execute(
        text("UPDATE browsing_preferences SET history_epoch=history_epoch+1 WHERE user_id=:uid"),
        {"uid": uid},
    )
    count = sum(deleted)
    op.remember(str(count))
    return Result(
        data={"deleted_count": count, "preferences": _prefs(db, uid, request)},
        trace_id=request.state.trace_id,
    )


def _window(request: Request) -> str:
    try:
        return str(UUID(request.headers.get("X-Browsing-Window", "")))
    except ValueError:
        raise _stale() from None


def _context(
    request: Request,
    p: dict,
    opening: UUID,
    item: str,
    version: int,
    issued: int,
    goal_id: UUID | None,
    origin: str,
) -> str:
    return _sign(
        request,
        [
            "open",
            _window(request),
            str(opening),
            item,
            version,
            p["generation"],
            p["preference_version"],
            p["history_epoch"],
            issued,
            *([str(goal_id), origin] if goal_id or origin != "unknown" else []),
        ],
    )


def _chapter(db: Connection, uid: int, item_id: str):
    chapter = next(iter(reviewed_chapters(db, uid, item_ids=[item_id]).values()), None)
    if not chapter:
        raise Problem(404, "NOT_FOUND", "该材料不存在或暂不可访问。")
    return chapter


@router.get("/materials/{item_id}")
def peek(
    item_id: str,
    db: Database,
    current: Current,
    request: Request,
    mode: Literal["peek"] = "peek",
    goal_id: UUID | None = None,
    origin: Literal["peek", "external", "unknown"] = "unknown",
) -> Result[dict]:
    uid = current.user_id
    chapter = _chapter(db, uid, item_id)
    data = {
        "item_id": item_id,
        "material_version": chapter.material_version,
        "topic_id": chapter.topic_id,
        "access": "available",
        "material": chapter.material().model_dump(mode="json"),
        "guidance": chapter.guidance,
    }
    p = _prefs(db, uid, request)
    if p["can_capture"] and request.headers.get("X-Browsing-Window"):
        scope = {}
        if enabled(db, uid, "s5_history") and (goal_id or origin != "unknown"):
            if goal_id and not _scope(db, uid, goal_id):
                return Result(data=data, trace_id=request.state.trace_id)
            scope = {"goal_id": goal_id, "origin": origin}
        else:
            goal_id, origin = None, "unknown"
        issued = int(now(db).timestamp() * 1000)
        opening = uuid4()
        tag = _context(
            request, p, opening, item_id, chapter.material_version, issued, goal_id, origin
        )
        data["opening"] = {
            **scope,
            "opening_id": opening,
            "item_id": item_id,
            "kind": "opened",
            "context_id": f"{issued}.{tag}",
            "preference_version": p["preference_version"],
            "history_epoch": p["history_epoch"],
        }
    return Result(data=data, trace_id=request.state.trace_id)


def _scope(db: Connection, uid: int, goal: UUID):
    return db.scalar(
        text("""
        SELECT id FROM goals WHERE user_id=:uid AND public_id=:goal AND deleted_at IS NULL
    """),
        {"uid": uid, "goal": goal},
    )


_VISIBLE = """
    SELECT e.id,e.item_code AS item_id,i.title,'opened' AS kind,e.opened_at,e.expires_at,e.material_version
      FROM browsing_events e JOIN resource_items i ON i.code=e.item_code
      JOIN resources m ON m.code=i.resource_code
     WHERE e.user_id=:uid AND e.expires_at>statement_timestamp() AND i.active
       AND m.status='published' AND m.version=e.material_version AND m.checked_on IS NOT NULL
       AND (m.owner_id IS NULL OR m.owner_id=:uid)
       AND (e.goal_id IS NULL OR EXISTS(SELECT FROM goals g WHERE g.user_id=e.user_id
         AND g.id=e.goal_id AND g.deleted_at IS NULL))
       AND NOT EXISTS(SELECT FROM browsing_preferences p WHERE p.user_id=:uid AND NOT p.enabled)
"""


@router.get("/browsing-events")
def recent(db: Database, current: Current, request: Request) -> Result[dict]:
    rows = db.execute(
        text(_VISIBLE + " ORDER BY e.opened_at DESC,e.id DESC"), {"uid": current.user_id}
    )
    return Result(
        data={"items": [dict(r) for r in rows.mappings()]}, trace_id=request.state.trace_id
    )


@router.post("/browsing-events", status_code=201)
def record(
    body: Opening, db: Database, current: Current, request: Request, response: Response
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    p = _prefs(db, uid, request)
    if not _supports(request):
        raise Problem(409, "CLIENT_UPGRADE_REQUIRED", "请更新后再使用浏览记录。")
    if not _notice(request):
        raise Problem(409, "NOTICE_REQUIRED", "当前页面尚未展示浏览设置。")
    if not p["enabled"]:
        raise Problem(403, "HISTORY_DISABLED", "浏览记录已停用。")
    if (body.preference_version, body.history_epoch) != (
        p["preference_version"],
        p["history_epoch"],
    ):
        raise _stale()
    require_write(db, uid, "browse_events")
    chapter = _chapter(db, uid, body.item_id)
    stamp, _, tag = body.context_id.partition(".")
    if not stamp.isascii() or not stamp.isdigit() or len(stamp) > 14:
        raise _stale()
    issued = int(stamp)
    expected = _context(
        request,
        p,
        body.opening_id,
        body.item_id,
        chapter.material_version,
        issued,
        body.goal_id,
        body.origin,
    )
    at = now(db)
    age = at - body.opened_at
    if (
        not hmac.compare_digest(expected.encode(), tag.encode())
        or not 0 <= int(at.timestamp() * 1000) - issued <= 120000
        or not -5 <= age.total_seconds() <= 120
        or body.opened_at.timestamp() * 1000 < issued - 5000
    ):
        raise _stale()
    goal = _scope(db, uid, body.goal_id) if body.goal_id else None
    if body.goal_id and not goal:
        raise _stale()
    if goal or body.origin != "unknown":
        require_write(db, uid, "s5_history")
    op = begin_write(request, response, db, uid, body)
    args = {
        "uid": uid,
        "opening": body.opening_id,
        "gid": goal,
        "origin": body.origin,
        "item": body.item_id,
        "at": body.opened_at,
        "version": chapter.material_version,
        "until": body.opened_at + timedelta(days=p["retention_days"]),
    }
    if not op.replay:
        db.execute(
            text("""
            INSERT INTO browsing_events(user_id,opening_id,item_code,material_version,opened_at,expires_at,goal_id,origin)
            VALUES(:uid,:opening,:item,:version,:at,:until,:gid,:origin) ON CONFLICT(user_id,opening_id) DO NOTHING
        """),
            args,
        )
    row = (
        db.execute(
            text(
                _VISIBLE
                + """
        AND e.opening_id=:opening AND e.item_code=:item AND e.opened_at=:at
    """
            ),
            args,
        )
        .mappings()
        .one_or_none()
    )
    if row is None or (op.replay and op.replay != str(row["id"])):
        raise _stale()
    if not op.replay:
        op.remember(str(row["id"]))
    return Result(data=dict(row), trace_id=request.state.trace_id)
