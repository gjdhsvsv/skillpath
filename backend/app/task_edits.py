"""Bounded edits to one confirmed route, preserving other goals and historical facts."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, PositiveInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.catalog import Code
from app.goal_management import Change, result, state_conflict
from app.goals import Goal, owned_goal
from app.http import Database, Problem, Result
from app.plans import advance
from app.route_planner import Step, reviewed_chapters
from app.routes import attach_task
from app.s1 import enabled, guard_legacy_learning, member
from app.study_options import options
from app.week import planning_context
from app.writes import begin_write

router = APIRouter()


class EditTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: PositiveInt
    action: Literal["add", "skip", "restore", "remove", "move"]
    task_id: UUID | None = None
    topic_id: Code | None = None
    item_id: str | None = None
    ordinal: PositiveInt | None = None


def _links(db: Connection, uid: int, gid: int):
    return db.execute(
        text("""
        SELECT l.task_id,t.public_id,t.state,t.title,t.topic_code,t.item_code,t.completion_rule,t.needs_review,
               l.ordinal,l.skipped,l.removed,l.stage_id,
               EXISTS(SELECT FROM task_goals other WHERE other.user_id=:uid AND other.task_id=t.id
                      AND other.goal_id<>:gid AND NOT other.skipped) AS shared
        FROM task_goals l JOIN tasks t ON (l.user_id,l.task_id)=(t.user_id,t.id)
        WHERE l.user_id=:uid AND l.goal_id=:gid ORDER BY l.ordinal,t.id
    """),
        {"uid": uid, "gid": gid},
    ).all()


def _add(db: Connection, uid: int, gid: int, goal: Goal, body: EditTask, links) -> None:
    if body.task_id or not body.topic_id or not body.item_id or body.ordinal:
        raise Problem(422, "VALIDATION_FAILED", "请选择要加入的知识点和章节。")
    chapter = reviewed_chapters(db, uid, item_ids=[body.item_id]).get((body.item_id, body.topic_id))
    if not chapter:
        raise Problem(422, "INVALID_REFERENCE", "该章节已不可用，请重新选择。")
    if not chapter.fits(goal.options):
        raise Problem(422, "MATERIAL_GAP", "该章节不符合目标的语言、费用或练习要求。")
    existing = next(
        (link for link in links if link.topic_code == body.topic_id and not link.removed), None
    )
    pilot = member(db, uid)
    if existing or (
        pilot
        and db.scalar(
            text("""
        SELECT 1 FROM route_nodes WHERE user_id=:uid AND goal_id=:gid
        AND topic_code=:topic AND NOT removed LIMIT 1
    """),
            {"uid": uid, "gid": gid, "topic": body.topic_id},
        )
    ):
        raise state_conflict("路线已有这一知识点。已跳过的练习可以直接恢复。")
    topic = db.scalar(
        text("SELECT name FROM topics WHERE active AND code=:topic AND domain_id=:domain"),
        {"topic": body.topic_id, "domain": goal.domain_id},
    )
    if not topic:
        raise Problem(422, "INVALID_REFERENCE", "请选择本目标所在领域的知识点。")
    parents = []
    for code, name, level in db.execute(
        text("""
        SELECT e.from_code,t.name,CASE WHEN NOT k.needs_review THEN k.level END
        FROM topic_edges e JOIN topics t ON t.code=e.from_code
        LEFT JOIN knowledge_status k ON NOT :pilot AND k.topic_code=t.code AND k.user_id=:uid
        WHERE e.kind='required' AND e.to_code=:topic
    """),
        {"uid": uid, "topic": body.topic_id, "pilot": pilot},
    ):
        link = next((link for link in links if link.topic_code == code and not link.skipped), None)
        if link:
            parents.append(link.task_id)
        elif not pilot and level not in ("understood", "applied"):
            raise state_conflict(f"请先补充或确认前置知识「{name}」。")
    stage = db.scalar(
        text("""
        SELECT id FROM stages WHERE user_id=:uid AND goal_id=:gid ORDER BY ordinal DESC LIMIT 1
    """),
        {"uid": uid, "gid": gid},
    )
    if not stage:
        raise state_conflict("请先确认阶段路线。")
    step = Step(
        topic_id=body.topic_id,
        title=topic,
        device=chapter.device,
        minutes=chapter.minutes,
        completion_rule=chapter.guidance,
        reason="你在本目标中补充的练习。",
        material=chapter.material(),
    )
    tid = attach_task(db, uid, step, parents)
    high = max((link.ordinal for link in links), default=0)
    if pilot:
        high = max(
            high,
            db.scalar(
                text("""
            SELECT coalesce(max(ordinal),0) FROM route_nodes WHERE user_id=:uid AND goal_id=:gid
        """),
                {"uid": uid, "gid": gid},
            )
            or 0,
        )
    db.execute(
        text("""
        INSERT INTO task_goals(user_id,goal_id,task_id,ordinal,stage_id) VALUES(:uid,:gid,:tid,:ordinal,:stage)
        ON CONFLICT(user_id,task_id,goal_id) DO UPDATE
        SET ordinal=EXCLUDED.ordinal,skipped=false,removed=false
    """),
        {
            "uid": uid,
            "gid": gid,
            "tid": tid,
            "stage": stage,
            "ordinal": high + 1,
        },
    )


def _material(db: Connection, uid: int, task, *, restoring: int | None = None):
    if not task.item_code:
        return None
    item = reviewed_chapters(db, uid, item_ids=[task.item_code]).get(
        (task.item_code, task.topic_code)
    )
    if not item or item.guidance != task.completion_rule:
        return None
    if task.state == "pending":
        limits = db.scalars(
            text("""
            SELECT g.route_options FROM task_goals l
            JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
            WHERE l.user_id=:uid AND l.task_id=:tid
              AND (g.state='active' OR CAST(:restoring AS bigint) IS NOT NULL)
              AND (NOT l.skipped OR l.goal_id=:restoring)
        """),
            {"uid": uid, "tid": task.task_id, "restoring": restoring},
        )
        if not item.serves(limits):
            return None
    return item


def _edit(db: Connection, uid: int, gid: int, body: EditTask, links) -> None:
    if (
        body.topic_id
        or body.item_id
        or not body.task_id
        or (body.action == "move") != (body.ordinal is not None)
    ):
        raise Problem(422, "VALIDATION_FAILED", "请核对任务和操作。")
    target = next(
        (link for link in links if link.public_id == body.task_id and not link.removed), None
    )
    if not target:
        raise Problem(404, "NOT_FOUND", "找不到这项任务。")
    # A different goal can finish a shared task while this link is skipped.
    # Restoring the link must not recreate the record or charge the time again.
    explicit_skip = (
        body.action in {"skip", "restore"}
        and enabled(db, uid, "s6_extension")
        and db.scalar(
            text("""SELECT 1 FROM route_nodes n JOIN route_task_progress() p ON p.node_id=n.id
           WHERE n.user_id=:uid AND n.goal_id=:gid AND n.task_id=:tid AND NOT p.needs_review"""),
            {"uid": uid, "gid": gid, "tid": target.task_id},
        )
    )
    if (
        target.state == "completed"
        and not explicit_skip
        and not (body.action == "restore" and target.skipped and not target.needs_review)
    ):
        raise state_conflict("已完成的练习保留在原位置。")
    params = {"uid": uid, "gid": gid, "tid": target.task_id}
    if db.scalar(
        text("""
        SELECT 1 FROM study_sessions WHERE user_id=:uid AND task_id=:tid AND state IN ('running','paused')
    """),
        params,
    ):
        raise state_conflict("这项练习还有未结算的会话，请先结束或放弃。")
    deps = db.execute(
        text("""
        SELECT before_id,after_id FROM task_links WHERE user_id=:uid
        AND (before_id=:tid OR after_id=:tid)
    """),
        params,
    ).all()
    by_id = {link.task_id: link for link in links}
    if body.action == "move":
        dest = next(
            (link for link in links if link.ordinal == body.ordinal and not link.removed), None
        )
        if not dest or dest.stage_id != target.stage_id or dest.state == "completed":
            raise state_conflict("请在同一阶段内与尚未完成的任务交换顺序。")
        order = {link.task_id: link.ordinal for link in links if not link.removed}
        order[target.task_id], order[dest.task_id] = dest.ordinal, target.ordinal
        if member(db, uid):
            # Temporary visits may jump over a gap. A permanent swap must also
            # respect edges whose other endpoint has no executable task yet.
            graph = db.execute(
                text("""
                SELECT a.task_id,a.ordinal,a.title,b.task_id,b.ordinal,b.title
                  FROM route_edges e
                  JOIN route_nodes a ON a.id=e.before_id
                  JOIN route_nodes b ON b.id=e.after_id
                 WHERE e.user_id=:uid AND e.goal_id=:gid AND NOT a.removed AND NOT b.removed
                   AND (a.task_id IN (:tid,:dest) OR b.task_id IN (:tid,:dest))
            """),
                {**params, "dest": dest.task_id},
            )
            for a, before_pos, before_title, b, after_pos, after_title in graph:
                if order.get(a, before_pos) >= order.get(b, after_pos):
                    raise state_conflict(f"「{before_title}」必须在「{after_title}」之前。")
        edges = db.execute(
            text("""
            SELECT before_id,after_id FROM task_links WHERE user_id=:uid
            AND (before_id=:dest OR after_id=:dest)
        """),
            {**params, "dest": dest.task_id},
        ).all()
        for before, after in [*deps, *edges]:
            if before in order and after in order and order[before] >= order[after]:
                raise state_conflict(
                    f"「{by_id[before].title}」必须在「{by_id[after].title}」之前。"
                )
        db.execute(
            text("""
            UPDATE task_goals SET ordinal=CASE WHEN task_id=:tid THEN :new ELSE :old END
             WHERE user_id=:uid AND goal_id=:gid AND task_id IN (:tid,:dest)
        """),
            {**params, "new": dest.ordinal, "old": target.ordinal, "dest": dest.task_id},
        )
        return
    skip = body.action != "restore"
    if skip == target.skipped and body.action != "remove":
        raise state_conflict("任务状态已经变化，请刷新路线。")
    # The graph is advisory for the pilot. Removing a referenced task is
    # still guarded, but a learner may skip a step without skipping its children.
    if body.action in ("skip", "restore") and member(db, uid):
        deps = []
    for before, after in deps:
        if skip and before == target.task_id and after in by_id and not by_id[after].skipped:
            raise state_conflict(f"「{by_id[after].title}」需要这项前置练习，请先调整后续任务。")
        if not skip and after == target.task_id and (before not in by_id or by_id[before].skipped):
            raise state_conflict("请先恢复前置练习。")
    # A lone skipped task must be restorable before it can be re-matched.
    if (
        not skip
        and target.state == "pending"
        and target.shared
        and target.item_code
        and not _material(db, uid, target, restoring=gid)
    ):
        raise state_conflict("共享章节不符合目标限制，请先在关联目标中换用合适的材料，再恢复练习。")
    db.execute(
        text("""
        UPDATE task_goals SET skipped=:skip,removed=:remove
        WHERE user_id=:uid AND goal_id=:gid AND task_id=:tid
    """),
        {**params, "skip": skip, "remove": body.action == "remove"},
    )


def _sync_nodes(db: Connection, uid: int, gid: int) -> None:
    """Keep graph identifiers, explicit choices and notes through v1 link edits."""
    args = {"uid": uid, "gid": gid}
    db.execute(
        text("""
        INSERT INTO route_nodes(user_id,goal_id,task_id,stage_id,ordinal,topic_code,title,
                                item_code,material_version,skipped,removed)
        SELECT l.user_id,l.goal_id,t.id,l.stage_id,l.ordinal,t.topic_code,t.title,t.item_code,
               r.version,l.skipped,l.removed FROM task_goals l
          JOIN route_heads h ON (h.user_id,h.goal_id)=(l.user_id,l.goal_id)
          JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
          LEFT JOIN resource_items i ON i.code=t.item_code
          LEFT JOIN resources r ON r.code=i.resource_code
         WHERE l.user_id=:uid AND l.goal_id=:gid AND l.stage_id IS NOT NULL AND t.topic_code IS NOT NULL
        ON CONFLICT (user_id,goal_id,task_id) DO UPDATE
        SET skipped=EXCLUDED.skipped,removed=EXCLUDED.removed,ordinal=EXCLUDED.ordinal
    """),
        args,
    )
    db.execute(
        text("""
        INSERT INTO route_edges(user_id,goal_id,before_id,after_id)
        SELECT a.user_id,a.goal_id,a.id,b.id FROM route_nodes a
          JOIN task_links e ON (e.user_id,e.before_id)=(a.user_id,a.task_id)
          JOIN route_nodes b ON (b.user_id,b.goal_id,b.task_id)=(a.user_id,a.goal_id,e.after_id)
         WHERE a.user_id=:uid AND a.goal_id=:gid ON CONFLICT DO NOTHING
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE route_heads SET version=version+1 WHERE user_id=:uid AND goal_id=:gid
    """),
        args,
    )


@router.post("/goals/{goal_id}/tasks")
def edit(
    goal_id: UUID,
    body: EditTask,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[Change]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        guard_legacy_learning(db, uid)
        planning_context(db, uid, write=True)
        gid, goal = owned_goal(db, uid, goal_id, lock=True)
        if body.version != goal.version:
            raise Problem(409, "PLAN_STALE", "当前路线已有更新，请核对后再调整。")
        if goal.state != "active":
            raise state_conflict("仅可调整学习中的路线。")
        links = _links(db, uid, gid)
        if body.action == "add":
            _add(db, uid, gid, goal, body, links)
        else:
            _edit(db, uid, gid, body, links)
        if member(db, uid):
            _sync_nodes(db, uid, gid)
        db.execute(
            text("""
            UPDATE goals SET version=version+1,updated_at=now() WHERE user_id=:uid AND id=:gid
        """),
            {"uid": uid, "gid": gid},
        )
        advance(db, uid)
        write.remember(str(goal_id))
    return result(db, uid, goal_id, request, response)


@router.get("/tasks/{task_id}")
def get_task(task_id: UUID, request: Request, current: Current, db: Database) -> Result[dict]:
    uid = current.user_id
    task = db.execute(
        text("""
        SELECT t.id AS task_id,t.public_id AS id,t.title,t.completion_rule,t.state,t.topic_code,t.item_code,
               array_agg(g.public_id ORDER BY g.id) AS goal_ids
          FROM tasks t JOIN task_goals l ON (l.user_id,l.task_id)=(t.user_id,t.id)
          JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
         WHERE t.user_id=:uid AND t.public_id=:key AND NOT l.removed AND g.state<>'trashed'
         GROUP BY t.id
    """),
        {"uid": uid, "key": task_id},
    ).first()
    if not task:
        raise Problem(404, "NOT_FOUND", "找不到这项学习活动。")
    choice = next(
        (a for a in options(db, uid) if a.task_id == task_id and not a.recommendation_id), None
    )
    material = _material(db, uid, task)
    return Result(
        data={
            "id": task.id,
            "title": task.title,
            "completion_rule": task.completion_rule,
            "state": task.state,
            "topic_id": task.topic_code,
            "item_code": task.item_code,
            "goal_ids": task.goal_ids,
            "material": material.material().model_dump() if material else None,
            "position": choice.position if choice else None,
            "remaining_min": choice.estimated_min if choice else None,
            "estimate_source": choice.estimate_source if choice else "unknown",
        },
        trace_id=request.state.trace_id,
    )
