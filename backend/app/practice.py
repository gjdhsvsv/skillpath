"""Voluntary private work. A version is a new note, never a grade or a study event."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy import Connection, text

from app import practice_drafts as drafts
from app import practice_position as positions
from app.auth import Current, lock_current
from app.browsing import Schema, pilot
from app.http import Database, Problem, Result
from app.learning_history import conflict
from app.route_v2 import OwnedNode, missing, owned_node
from app.s1 import enabled, require_write
from app.writes import begin_write

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
_PATH = "/goals/{goal_id}/route/nodes/{node_id}/practice"


class Entry(Schema):
    resume_id: UUID | None = None
    exercise_code: drafts.Code
    kind: Literal["exercise", "solution", "correction", "method"]
    text: str = Field("", max_length=12000)
    previous_id: UUID | None = None
    record_id: UUID | None = None
    draft_version: drafts.Revision | None = None
    draft_epoch: drafts.Epoch | None = None


_ACTIVITIES = """
    SELECT r.id AS internal,r.public_id AS id,r.local_day,coalesce(r.title,t.title) AS title
      FROM study_records r JOIN record_goals g ON g.user_id=r.user_id AND g.record_id=r.id
      LEFT JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
     WHERE r.user_id=:uid AND g.goal_id=:gid AND r.deleted_at IS NULL
       AND (r.route_node_id=:node OR (r.route_node_id IS NULL AND (r.task_id=:task OR EXISTS(
          SELECT 1 FROM record_topics k WHERE k.user_id=:uid AND k.record_id=r.id AND k.topic_code=:topic))))
"""


def _monthly(db: Connection, node: OwnedNode) -> bool:
    return (
        db.scalar(
            text("SELECT template_code FROM goals WHERE user_id=:uid AND id=:gid"),
            {"uid": node.user_id, "gid": node.goal_id},
        )
        == "excel-monthly"
    )


def _linked(
    db: Connection, node: OwnedNode, entry: Entry | drafts.Keep, previous: dict | None
) -> int | None:
    record_id = entry.record_id
    if previous and "record_id" not in entry.model_fields_set:
        if previous["record_unavailable"]:
            raise _lost_link()
        record_id = previous["record_id"]
    if record_id is None:
        return None
    require_write(db, node.user_id, "s5_history")
    item = db.scalar(
        text(_ACTIVITIES + " AND r.public_id=:rid"),
        {
            "uid": node.user_id,
            "gid": node.goal_id,
            "node": node.id,
            "topic": node.topic_code,
            "task": node.task_id,
            "rid": record_id,
        },
    )
    if item is None:
        raise missing()
    return item


def _lost_link() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "关联记录已不可用，请先在草稿中解除关联或重新选择。")


def _read(db: Connection, uid: int, node: UUID, item: UUID | None = None) -> list[dict]:
    rows = db.execute(
        text("""
        SELECT id,kind,exercise_code,edition,body AS text,created_at,version,
               (SELECT r.public_id FROM study_records r WHERE r.id=node_notes.record_id
                  AND r.user_id=:uid AND r.deleted_at IS NULL) AS record_id
          FROM node_notes WHERE user_id=:uid AND node_id=:node AND exercise_code IS NOT NULL
            AND deleted_at IS NULL AND (CAST(:item AS uuid) IS NULL OR id=:item)
         ORDER BY exercise_code,edition DESC
    """),
        {"uid": uid, "node": node, "item": item},
    ).mappings()
    return [dict(row) for row in rows]


@router.get(_PATH)
def history(
    goal_id: UUID, node_id: UUID, db: Database, current: Current, request: Request
) -> Result[dict]:
    uid = current.user_id
    node = owned_node(db, uid, goal_id, node_id)
    data = {"items": _read(db, uid, node_id), **drafts.read(db, node)}
    if _monthly(db, node):
        data["practice_position"] = positions.read(db, uid, node.goal_id, node_id)
    if enabled(db, uid, "s5_history"):
        rows = db.execute(
            text(_ACTIVITIES + " ORDER BY r.local_day DESC,r.occurred_at DESC,r.id DESC LIMIT 30"),
            {
                "uid": uid,
                "gid": node.goal_id,
                "node": node_id,
                "task": node.task_id,
                "topic": node.topic_code,
            },
        )
        data["activities"] = [{"id": r.id, "title": r.title, "day": r.local_day} for r in rows]
    return Result(data=data, trace_id=request.state.trace_id)


@router.put(_PATH + "/drafts")
def save_drafts(
    goal_id: UUID,
    node_id: UUID,
    body: drafts.Batch,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    node = owned_node(db, uid, goal_id, node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    snapshot = drafts.read(db, node)
    monthly = _monthly(db, node)
    if op.replay:
        # Never copy the old text into a receipt or restore it on retry.
        if any(
            snapshot["draft_versions"].get(c.exercise_code) != c.version + 1 for c in body.changes
        ):
            raise drafts.changed()
    else:
        kept = None
        for change in body.changes:
            code = change.exercise_code
            if monthly != (code != "step"):
                raise missing()
            old = drafts.check(snapshot, code, change.version, body.draft_epoch)
            linked = None
            if isinstance(change, drafts.Keep):
                require_write(db, uid, "s4_learning")
                if node.skipped or node.goal_state != "active":
                    raise conflict()
                if monthly:
                    positions.require_group(code)
                    kept = code
                linked = _linked(db, node, change, old)
            drafts.write(db, node, change, linked)
        if kept:
            positions.remember(db, node, draft=kept, resume_id=body.resume_id)
        op.remember(str(node.id))
        snapshot = drafts.read(db, node)
    if monthly:
        snapshot["practice_position"] = positions.read(db, uid, node.goal_id, node_id)
    return Result(data=snapshot, trace_id=request.state.trace_id)


@router.post(_PATH, status_code=201)
def add(
    goal_id: UUID,
    node_id: UUID,
    body: Entry,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    node = owned_node(db, uid, goal_id, node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    if op.replay:
        key = UUID(op.replay)
    else:
        require_write(db, uid, "s4_learning")
        if node.skipped or node.goal_state != "active":
            raise conflict()
        args = {"uid": uid, "gid": node.goal_id, "node": node_id, "code": body.exercise_code}
        monthly = _monthly(db, node)
        if monthly != (body.exercise_code != "step"):
            raise missing()
        if monthly:
            positions.require_group(body.exercise_code)
        star = body.kind == "exercise"
        old = None
        # A link is plain private text. Never dereference, embed or evaluate it.
        content = body.text.strip()
        if star:
            if (
                content
                or body.previous_id
                or body.record_id
                or body.draft_version is not None
                or body.draft_epoch is not None
            ):
                raise Problem(422, "INVALID_REFERENCE", "收藏只需选择题目。")
            content = "月报练习 " + body.exercise_code if monthly else "这一步的练习"
        elif not content or "\x00" in content:
            raise Problem(422, "INVALID_REFERENCE", "请写下自己的办法、解法或链接。")
        else:
            old = drafts.check(
                drafts.read(db, node), body.exercise_code, body.draft_version, body.draft_epoch
            )
            if old and old["record_unavailable"]:
                raise _lost_link()
            if body.draft_version is not None:
                content = body.text  # Preserve code indentation on explicit submission too.
            latest = db.scalar(
                text("""
                SELECT id FROM node_notes WHERE user_id=:uid AND node_id=:node AND exercise_code=:code
                    AND edition IS NOT NULL AND deleted_at IS NULL ORDER BY edition DESC LIMIT 1
            """),
                args,
            )
            if latest != body.previous_id:
                raise Problem(409, "SOURCE_CHANGED", "已有其他版本，请重新读取后再保存。")
        linked = _linked(db, node, body, old)
        key = db.scalar(
            text("""
            INSERT INTO node_notes(user_id,goal_id,node_id,kind,exercise_code,edition,body,record_id)
            SELECT :uid,:gid,:node,:kind,:code,
                CASE WHEN :star THEN NULL ELSE coalesce(max(edition),0)+1 END,:body,:record
              FROM node_notes WHERE user_id=:uid AND node_id=:node AND exercise_code=:code
            ON CONFLICT DO NOTHING RETURNING id
        """),
            {**args, "kind": body.kind, "body": content, "star": star, "record": linked},
        )
        if not key:
            raise conflict()
        if body.draft_version is not None:
            drafts.write(
                db, node, drafts.Slot(exercise_code=body.exercise_code, version=body.draft_version)
            )
        if monthly and not star:
            positions.remember(db, node, work=key, resume_id=body.resume_id)
        op.remember(str(key))
    rows = _read(db, uid, node_id, key)
    if not rows:
        raise missing()
    if body.draft_version is not None:
        rows[0]["draft_version"] = body.draft_version + 1
    if body.resume_id is not None and body.exercise_code != "step":
        rows[0]["practice_position"] = positions.read(db, uid, node.goal_id, node_id)
    return Result(data=rows[0], trace_id=request.state.trace_id)


class ContinueGroup(Schema):
    exercise_code: Literal["01", "02", "03", "04"]
    resume_id: UUID
    position_version: drafts.Epoch
    stamp: UUID | None
    draft_epoch: drafts.Epoch


@router.put(_PATH + "/continue")
def continue_group(
    goal_id: UUID,
    node_id: UUID,
    body: ContinueGroup,
    db: Database,
    current: Current,
    request: Request,
    response: Response,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    node = owned_node(db, uid, goal_id, node_id, lock=True)
    op = begin_write(request, response, db, uid, body)
    point = positions.read(db, uid, node.goal_id, node.id)
    if op.replay:
        if str(point["stamp"]) != op.replay:
            raise conflict()
    else:
        for gate in ("s4_learning", "lesson_v2", "resume_v2"):
            require_write(db, uid, gate)
        if not _monthly(db, node):
            raise missing()
        positions.require_group(body.exercise_code)
        if node.skipped or node.goal_state != "active" or point["stamp"] != body.stamp:
            raise conflict()
        current_version = db.scalar(
            text("""
            SELECT p.version FROM goal_resumes p JOIN s1_rollout s USING(user_id)
             WHERE p.user_id=:uid AND p.id=:resume AND p.goal_id=:gid AND p.node_id=:node
               AND p.deleted_at IS NULL AND s.generation=:epoch
        """),
            {
                "uid": uid,
                "resume": body.resume_id,
                "gid": node.goal_id,
                "node": node.id,
                "epoch": body.draft_epoch,
            },
        )
        if current_version != body.position_version:
            raise conflict()
        stamp = positions.remember(db, node, explicit=body.exercise_code, resume_id=body.resume_id)
        if not stamp:
            raise conflict()
        op.remember(str(stamp))
        point = positions.read(db, uid, node.goal_id, node.id)
    return Result(data=point, trace_id=request.state.trace_id)
