"""Optional, explicit public-resource feedback, independent of learning outcomes."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictBool, StrictInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.browsing import Schema, pilot
from app.http import Database, Problem, Result
from app.route_planner import reviewed_chapters
from app.s1 import require_write
from app.writes import begin_write, fingerprint

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
PATH = "/materials/{resource_id}/feedback"


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,DELETE,INSERT(user_id,resource_code,resource_version,helpful)
        ON s1_material_feedback TO skillpath_app
    """)
    )


class Choice(Schema):
    helpful: StrictBool | None
    version: StrictInt = Field(ge=0)
    resource_version: StrictInt = Field(gt=0)


def _version(key) -> int:
    return int(fingerprint(str(key))[:13], 16) or 1 if key else 0


def _view(db: Connection, uid: int, resource_id: str) -> dict:
    # A retired version is still removable by its owner. Never return its URL.
    row = db.execute(
        text("""
        SELECT r.version, f.id,f.resource_version,f.helpful,u.allow_group_stats
        FROM users u
        LEFT JOIN resources r ON r.code=:rid AND r.owner_id IS NULL AND r.status='published'
        LEFT JOIN s1_material_feedback f ON f.user_id=u.id AND f.resource_code=:rid
        WHERE u.id=:uid
    """),
        {"uid": uid, "rid": resource_id},
    ).one()
    available = bool(row.version and reviewed_chapters(db, uid, resource_id=resource_id))
    return {
        "available": available,
        "helpful": row.helpful if available and row.resource_version == row.version else None,
        "version": _version(row.id),
        "resource_version": row.version if available else row.resource_version or 0,
        "allowed": row.allow_group_stats,
    }


@router.get(PATH)
def get_feedback(
    resource_id: str, request: Request, current: Current, db: Database
) -> Result[dict]:
    return Result(data=_view(db, current.user_id, resource_id), trace_id=request.state.trace_id)


@router.get("/me/material-feedback")
def mine(request: Request, current: Current, db: Database) -> Result[dict]:
    rows = db.execute(
        text("""
       SELECT f.id,f.resource_code AS resource_id,f.resource_version, f.helpful,
              CASE WHEN r.owner_id IS NULL AND r.status='published' AND r.version=f.resource_version
                   THEN r.title END AS title
       FROM s1_material_feedback f JOIN resources r ON f.resource_code=r.code
       WHERE f.user_id=:uid ORDER BY f.created_at DESC,f.id
    """),
        {"uid": current.user_id},
    ).mappings()
    items = [
        {"version": _version(r["id"]), **{k: v for k, v in r.items() if k != "id"}} for r in rows
    ]
    return Result(data={"items": items}, trace_id=request.state.trace_id)


@router.put(PATH)
def put_feedback(
    resource_id: str,
    body: Choice,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    op = begin_write(request, response, db, uid, body)
    if not op.replay:
        view = _view(db, uid, resource_id)
        if view["version"] != body.version:
            raise Problem(409, "SOURCE_CHANGED", "评价已变化，请刷新后再试。")
        args = {"uid": uid, "rid": resource_id, "ver": body.resource_version, "value": body.helpful}
        if body.helpful is not None:
            require_write(db, uid, "material_feedback")
            if not view["available"]:
                raise Problem(404, "NOT_FOUND", "找不到可评价的公开材料。")
            if view["resource_version"] != body.resource_version:
                raise Problem(409, "SOURCE_CHANGED", "材料已更新，请先核对新版本。")
        elif not body.version:
            raise Problem(404, "NOT_FOUND", "找不到原评价。")
        # Replacing the previous reference writes its erasure to the restore
        # ledger, even for an opposite vote under the same resource version.
        db.execute(
            text("DELETE FROM s1_material_feedback WHERE user_id=:uid AND resource_code=:rid"), args
        )
        if body.helpful is not None:
            key = db.scalar(
                text("""
                INSERT INTO s1_material_feedback(user_id,resource_code,resource_version,helpful)
                SELECT :uid,code,:ver,:value FROM resources
                WHERE code=:rid AND status='published' AND owner_id IS NULL AND version=:ver
                RETURNING id
            """),
                args,
            )
            if not key:
                raise Problem(409, "SOURCE_CHANGED", "材料已更新，请刷新。")
        op.remember("saved" if body.helpful is not None else "removed")
    return get_feedback(resource_id, request, current, db)
