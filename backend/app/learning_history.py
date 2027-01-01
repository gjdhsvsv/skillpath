"""Private, goal-local learning state. Nothing here starts a timer or marks progress."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ConfigDict, Field, SecretStr, StrictBool, StrictInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current, verify_password
from app.browsing import Schema, pilot
from app.goals import owned_goal
from app.http import Database, Problem, Result
from app.route_v2 import OwnedNode, missing, owned_node
from app.s1 import enabled, mode, require_write
from app.writes import begin_write

router = APIRouter()
private = APIRouter(dependencies=[Depends(pilot, scope="function")])


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT,DELETE,UPDATE(node_id,position,version,updated_at,deleted_at)
            ON goal_resumes TO skillpath_app;
        GRANT SELECT,INSERT,DELETE,UPDATE(version,deleted_at,body,updated_at) ON node_notes TO skillpath_app;
    """)
    )


@router.get("/me/learning-mode")
def learning_mode(request: Request, db: Database, current: Current) -> Result[dict]:
    return Result(
        data=mode(db, current.user_id) or {"member": False, "features": []},
        trace_id=request.state.trace_id,
    )


class Position(Schema):
    node_id: UUID
    position: str = Field("", max_length=2000)
    position_version: StrictInt = Field(ge=0)
    route_version: StrictInt = Field(gt=0)


class Note(Schema):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=12000)


class Bookmark(Schema):
    text: str = Field("", max_length=500)


def conflict() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "内容已变化，请刷新后确认。")


def _resume(db: Connection, uid: int, goal_id: UUID) -> dict:
    gid, _ = owned_goal(db, uid, goal_id)
    r = db.execute(
        text("""
        SELECT p.id,p.position,p.node_id,p.version,p.updated_at,n.removed,p.deleted_at
        FROM goal_resumes p JOIN route_nodes n ON n.id=p.node_id AND n.user_id=p.user_id
        WHERE p.user_id=:uid AND p.goal_id=:gid
          AND (p.deleted_at IS NULL OR p.deleted_at+interval '720 hours'>statement_timestamp())
    """),
        {"uid": uid, "gid": gid},
    ).first()
    if not r:
        return {"goal_id": goal_id, "node_id": None, "position_version": 0}
    if r.deleted_at:
        return {"goal_id": goal_id, "node_id": None, "position_version": 0, "in_trash": True}
    if r.removed:
        return {
            "goal_id": goal_id,
            "node_id": None,
            "position_version": r.version,
            "unavailable": True,
        }
    n = owned_node(db, uid, goal_id, r.node_id)
    note = (
        db.execute(
            text("""
        SELECT id,body AS text FROM node_notes WHERE user_id=:uid AND node_id=:node
            AND kind='note' AND deleted_at IS NULL
            ORDER BY coalesce(updated_at,created_at) DESC,id DESC LIMIT 1
    """),
            {"uid": uid, "node": n.id},
        )
        .mappings()
        .first()
    )
    return {
        "id": r.id,
        "goal_id": goal_id,
        "node_id": r.node_id,
        "topic_id": n.topic_code,
        "position": r.position,
        "position_version": r.version,
        "updated_at": r.updated_at,
        "checked": n.checked,
        "note": dict(note) if note else None,
        "material": n.material,
    }


@private.get("/goals/{goal_id}/resume")
def resume(goal_id: UUID, db: Database, current: Current, request: Request) -> Result[dict]:
    return Result(data=_resume(db, current.user_id, goal_id), trace_id=request.state.trace_id)


@private.put("/goals/{goal_id}/resume")
def change_position(
    goal_id: UUID,
    body: Position,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    n = owned_node(db, uid, goal_id, body.node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    if not op.replay:
        require_write(db, uid, "resume_v2")
        if n.goal_state != "active" or n.route_version != body.route_version or n.skipped:
            raise conflict()
        args = {
            "uid": uid,
            "gid": n.goal_id,
            "node": n.id,
            "pos": body.position.strip(),
            "version": body.position_version,
        }
        # Replacing an explicitly trashed position needs an explicit decision
        # first. A stale browser must never revive a trashed resume.
        if body.position_version:
            row = db.execute(
                text("""
                UPDATE goal_resumes SET node_id=:node,position=:pos,version=version+1,updated_at=clock_timestamp()
                WHERE user_id=:uid AND goal_id=:gid AND version=:version AND deleted_at IS NULL
                RETURNING id,version
            """),
                args,
            ).first()
        else:
            # The scheduled sweep may lag behind the 30-day recovery window.
            db.execute(
                text("""
                DELETE FROM goal_resumes WHERE user_id=:uid AND goal_id=:gid
                 AND deleted_at+interval '720 hours'<=statement_timestamp()
            """),
                args,
            )
            row = db.execute(
                text("""
                INSERT INTO goal_resumes(user_id,goal_id,node_id,position) VALUES(:uid,:gid,:node,:pos)
                ON CONFLICT(user_id,goal_id) DO NOTHING RETURNING id,version
            """),
                args,
            ).first()
        if not row:
            raise conflict()
        op.remember(f"{row.id}:{row.version}")
    value = _resume(db, uid, goal_id)
    if op.replay and op.replay != f"{value.get('id')}:{value['position_version']}":
        raise conflict()
    return Result(data=value, trace_id=request.state.trace_id)


_NODE = "/goals/{goal_id}/route/nodes/{node_id}"


class Memo(Schema):
    note_id: UUID | None
    version: StrictInt = Field(ge=0)
    text: str = Field(min_length=1, max_length=12000)


def _memo(db: Connection, uid: int, goal_id: UUID, node: OwnedNode) -> dict:
    # The editable memo is exactly the note already shown by S1 resume. Never
    # combine older notes, change a bookmark or represent a deletion as an edit.
    row = db.execute(
        text("""
        SELECT id,body,version,created_at,coalesce(updated_at,created_at) AS updated_at FROM node_notes
        WHERE user_id=:uid AND goal_id=:gid AND node_id=:node
          AND kind='note' AND deleted_at IS NULL
        ORDER BY coalesce(updated_at,created_at) DESC,id DESC LIMIT 1
    """),
        {"uid": uid, "gid": node.goal_id, "node": node.id},
    ).first()
    return {
        "goal_id": goal_id,
        "node_id": node.id,
        "id": row.id if row else None,
        "version": row.version if row else 0,
        "text": row.body if row else "",
        "created_at": row.created_at if row else None,
        "updated_at": row.updated_at if row else None,
        "writable": enabled(db, uid, "lesson_v2") and enabled(db, uid, "resume_v2"),
    }


@private.get(_NODE + "/memo")
def read_memo(
    goal_id: UUID, node_id: UUID, db: Database, current: Current, request: Request
) -> Result[dict]:
    uid = current.user_id
    node = owned_node(db, uid, goal_id, node_id)
    return Result(data=_memo(db, uid, goal_id, node), trace_id=request.state.trace_id)


@private.put(_NODE + "/memo")
def write_memo(
    goal_id: UUID,
    node_id: UUID,
    body: Memo,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    # Append, trash, restore, purge and this edit all take the same owner lock.
    # Checking the latest ID as well as its version also fences two first saves.
    lock_current(db, request, current)
    node = owned_node(db, uid, goal_id, node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    before = _memo(db, uid, goal_id, node)
    if op.replay:
        if op.replay != f"{before['id']}:{before['version']}":
            raise conflict()
        return Result(data=before, trace_id=request.state.trace_id)
    if not before["writable"]:
        raise Problem(409, "FEATURE_DISABLED", "当前仅可查看，未保存此次更改。")
    if not body.text.strip() or "\x00" in body.text:
        raise Problem(422, "VALIDATION_FAILED", "请输入备忘正文，删除笔记请前往个人数据管理。")
    if (body.note_id, body.version) != (before["id"], before["version"]):
        raise conflict()
    args = {
        "uid": uid,
        "gid": node.goal_id,
        "node": node_id,
        "text": body.text,
        "id": body.note_id,
        "version": body.version,
    }
    if not body.note_id:
        db.execute(
            text("""
                INSERT INTO node_notes(user_id,goal_id,node_id,kind,body)
                VALUES(:uid,:gid,:node,'note',:text)
            """),
            args,
        )
    elif before["text"] != body.text:
        updated = db.execute(
            text("""
                UPDATE node_notes SET body=:text,version=version+1,updated_at=clock_timestamp()
                 WHERE user_id=:uid AND goal_id=:gid AND node_id=:node AND kind='note'
                   AND id=:id AND version=:version AND deleted_at IS NULL
            """),
            args,
        )
        if updated.rowcount != 1:
            raise conflict()
    after = _memo(db, uid, goal_id, node)
    op.remember(f"{after['id']}:{after['version']}")
    return Result(data=after, trace_id=request.state.trace_id)


def _note(db: Connection, uid: int, node_id: UUID, key: UUID, kind: str) -> dict:
    item = (
        db.execute(
            text("""
        SELECT id,node_id,body AS text,kind,version,created_at,coalesce(updated_at,created_at) AS updated_at
        FROM node_notes
        WHERE user_id=:uid AND node_id=:node AND id=:id AND kind=:kind AND deleted_at IS NULL
    """),
            {"uid": uid, "node": node_id, "id": key, "kind": kind},
        )
        .mappings()
        .first()
    )
    if not item:
        raise missing()
    return dict(item)


@private.get(_NODE + "/notes/{note_id}")
def read_note(
    goal_id: UUID, node_id: UUID, note_id: UUID, db: Database, current: Current, request: Request
) -> Result[dict]:
    owned_node(db, current.user_id, goal_id, node_id)
    return Result(
        data=_note(db, current.user_id, node_id, note_id, "note"), trace_id=request.state.trace_id
    )


def _append(
    goal_id: UUID,
    node_id: UUID,
    kind: str,
    body: Note | Bookmark,
    db: Connection,
    current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    n = owned_node(db, uid, goal_id, node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    if op.replay:
        key = UUID(op.replay)
    else:
        require_write(db, uid, "resume_v2")
        key = db.scalar(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,body)
            VALUES(:uid,:gid,:node,:kind,:body) ON CONFLICT DO NOTHING RETURNING id
        """),
            {"uid": uid, "gid": n.goal_id, "node": node_id, "kind": kind, "body": body.text},
        )
        if not key:
            raise conflict()
        op.remember(str(key))
    return Result(data=_note(db, uid, node_id, key, kind), trace_id=request.state.trace_id)


@private.post(_NODE + "/notes", status_code=201)
def save_note(
    goal_id: UUID,
    node_id: UUID,
    body: Note,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    return _append(goal_id, node_id, "note", body, db, current, request, response)


@private.post(_NODE + "/bookmarks", status_code=201)
def bookmark(
    goal_id: UUID,
    node_id: UUID,
    body: Bookmark,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    return _append(goal_id, node_id, "bookmark", body, db, current, request, response)


@private.get("/me/learning-items")
def items(
    db: Database,
    current: Current,
    request: Request,
    goal_id: UUID | None = None,
    trash: bool = False,
    q: str = Query("", max_length=200),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
) -> Result[dict]:
    uid = current.user_id
    gid = owned_goal(db, uid, goal_id)[0] if goal_id else None
    rows = (
        db.execute(
            text("""
        WITH entries AS (
          SELECT id,user_id,goal_id,node_id,kind,body,created_at,version,deleted_at,
                 coalesce(updated_at,created_at) AS updated_at,exercise_code,edition
            FROM node_notes WHERE user_id=:uid
          UNION ALL
          SELECT id,user_id,goal_id,node_id,'position',position,updated_at,version,deleted_at,updated_at,NULL,NULL
            FROM goal_resumes WHERE user_id=:uid
        )
        SELECT a.id,g.public_id AS goal_id,g.title AS goal_title,a.node_id,n.title AS node_title,
               a.kind,a.body AS text,a.created_at,a.updated_at,a.version,a.deleted_at,
               a.deleted_at+interval '720 hours' AS expires_at,a.exercise_code,a.edition
          FROM entries a JOIN goals g ON (a.user_id,a.goal_id)=(g.user_id,g.id)
          JOIN route_nodes n ON (a.user_id,a.node_id)=(n.user_id,n.id)
         WHERE a.user_id=:uid AND g.deleted_at IS NULL AND NOT n.removed
           AND (CAST(:gid AS bigint) IS NULL OR a.goal_id=:gid)
           AND (a.deleted_at IS NOT NULL)=:trash
           AND (a.deleted_at IS NULL OR a.deleted_at+interval '720 hours'>statement_timestamp())
           AND position(lower(:word) in lower(a.body||' '||n.title))>0
         ORDER BY a.updated_at DESC,a.id DESC LIMIT :limit OFFSET :offset
    """),
            {
                "uid": uid,
                "gid": gid,
                "word": q.strip(),
                "trash": trash,
                "limit": limit + 1,
                "offset": offset,
            },
        )
        .mappings()
        .all()
    )
    return Result(
        data={"items": [dict(row) for row in rows[:limit]], "has_more": len(rows) > limit},
        trace_id=request.state.trace_id,
    )


class Decision(Schema):
    kind: Literal["note", "bookmark", "position", "exercise", "solution", "correction", "method"]
    version: StrictInt = Field(gt=0)
    action: Literal["trash", "restore", "purge"]
    confirm: StrictBool = False
    current_password: SecretStr | None = Field(None, exclude=True, repr=False, max_length=256)


@private.post("/me/learning-items/{item_id}/decisions")
def decide(
    item_id: UUID,
    body: Decision,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    table = "goal_resumes" if body.kind == "position" else "node_notes"
    match = "" if body.kind == "position" else " AND a.kind=:kind"
    args = {"id": item_id, "uid": uid, "kind": body.kind}
    op = begin_write(request, response, db, uid, body)
    if body.action == "purge":
        if not body.current_password or not body.confirm:
            raise Problem(422, "CONFIRM_REQUIRED", "请确认并验证密码后再永久删除。")
        verify_password(db, uid, body.current_password)
    row = db.execute(
        text(f"""
        SELECT a.node_id,a.deleted_at,a.version,a.deleted_at+interval '720 hours'<=clock_timestamp() AS expired
        FROM {table} a JOIN goals g ON g.id=a.goal_id AND g.user_id=a.user_id
        JOIN route_nodes n ON n.id=a.node_id AND n.user_id=a.user_id
        WHERE a.user_id=:uid AND a.id=:id {match} AND g.deleted_at IS NULL AND NOT n.removed
        FOR UPDATE OF a
    """),
        args,
    ).first()
    if not row and not (op.replay and body.action == "purge"):
        raise missing()
    if not op.replay:
        if (
            not row
            or row.version != body.version
            or (row.deleted_at is None) != (body.action == "trash")
        ):
            raise conflict()
        if body.action == "purge":
            db.execute(text(f"DELETE FROM {table} WHERE user_id=:uid AND id=:id"), args)
        else:
            if body.action == "restore":
                practice = body.kind in ("exercise", "solution", "correction", "method")
                require_write(db, uid, "s4_learning" if practice else "resume_v2")
                if body.kind == "exercise" and db.scalar(
                    text("""
                    SELECT 1 FROM node_notes a JOIN node_notes b
                      USING(user_id,node_id,exercise_code)
                    WHERE a.id=:id AND a.user_id=:uid AND b.kind='exercise' AND b.deleted_at IS NULL
                """),
                    args,
                ):
                    raise conflict()
                if row.expired or (
                    body.kind == "bookmark"
                    and db.scalar(
                        text("""
                    SELECT 1 FROM node_notes WHERE user_id=:uid AND node_id=:node AND kind='bookmark'
                        AND deleted_at IS NULL
                """),
                        {**args, "node": row.node_id},
                    )
                ):
                    raise conflict()
            db.execute(
                text(f"""
                UPDATE {table} SET deleted_at=CASE WHEN :trash THEN clock_timestamp() ELSE NULL END,
                                   version=version+1
                WHERE user_id=:uid AND id=:id
            """),
                {**args, "trash": body.action == "trash"},
            )
        op.remember(str(item_id))
    return Result(data={"id": item_id, "action": body.action}, trace_id=request.state.trace_id)


router.include_router(private)
