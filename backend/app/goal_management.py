"""Learner decisions affect future scheduling. Past facts and shared tasks stay intact."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.difficulty_sources import VISIBLE_SOURCE
from app.goals import Criteria, Experience, Goal, Priority, Title, owned_goal
from app.http import Database, Problem, Result
from app.plans import advance
from app.s1 import guard_legacy_learning, member, require_write
from app.week import planning_context
from app.writes import begin_write, check_version

router = APIRouter(prefix="/goals")


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT ON learning_domains,catalog_revision,knowledge_status,knowledge_evidence
            TO skillpath_app;
        GRANT INSERT,UPDATE ON knowledge_status TO skillpath_app;
        GRANT INSERT ON knowledge_evidence TO skillpath_app;
        GRANT UPDATE(title,criteria,deadline,priority,experience,template_code,state_before_trash,
                     deleted_at,updated_at,achieved_at) ON goals TO skillpath_app;
        GRANT UPDATE(skipped,removed,ordinal) ON task_goals TO skillpath_app;
    """)
    )


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title | None = None
    criteria: Criteria | None = None
    deadline: date | None = None
    priority: Priority | None = None
    experience: Experience | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "complete", "archive"]
    version: PositiveInt
    outcome_ids: list[UUID] = Field(default_factory=list, max_length=50)


class Change(BaseModel):
    goal: Goal
    impact: str
    affected_tasks: int


def state_conflict(message: str) -> Problem:
    return Problem(409, "STATE_CONFLICT", message)


def check_timer(db: Connection, uid: int, gid: int, *, leaving: bool = True) -> None:
    # A paused goal can be resumed. A completed or archived goal cannot.
    pending = db.scalar(
        text("""
        SELECT s.state FROM study_sessions s
        JOIN task_goals l ON (s.user_id,s.task_id)=(l.user_id,l.task_id)
        WHERE l.user_id=:uid AND l.goal_id=:gid AND NOT l.skipped
        AND (s.state='running' OR (:leaving AND s.state='paused'))
        AND NOT EXISTS (
            SELECT 1 FROM task_goals v JOIN goals g ON (g.user_id,g.id)=(v.user_id,v.goal_id)
            WHERE v.user_id=:uid AND v.task_id=l.task_id AND NOT v.skipped
              AND v.goal_id<>:gid AND g.state='active')
        ORDER BY s.state='running' DESC LIMIT 1
    """),
        {"uid": uid, "gid": gid, "leaving": leaving},
    )
    if pending and leaving:
        raise state_conflict("还有未结算的学习活动。请先恢复目标，在工作台结束或放弃活动。")
    if pending:
        raise state_conflict("此目标还有正在计时的活动，请先暂停或结束该活动。")


def result(
    db: Connection, uid: int, key: UUID, request: Request, response: Response
) -> Result[Change]:
    gid, goal = owned_goal(db, uid, key)
    pilot = member(db, uid)
    count = (
        db.scalar(
            text("""
        SELECT count(*) FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        LEFT JOIN route_task_progress() p ON :pilot AND
          (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
         WHERE l.user_id=:uid AND l.goal_id=:gid AND NOT coalesce(p.completed,t.state='completed')
           AND NOT l.skipped
    """),
            {"uid": uid, "gid": gid, "pilot": pilot},
        )
        or 0
    )
    response.headers["ETag"] = goal.etag
    impact = {
        "pending": "可继续预览并确认路线。",
        "active": "可按当前可用时间重新预览周计划。已保存的学习位置仍可用。",
        "paused": "已暂停新增安排。其他目标也需要的练习仍可继续。",
        "completed": "已按你的判断记为达成。其他目标、未解决的困难与学习依据均保留。",
        "archived": "已退出日常安排，达成情况和学习历史保留。",
    }[goal.state]
    message = impact + " 原周计划未被改写。"
    if not goal.has_route and not count and pilot and goal.state in ("completed", "archived"):
        message = (
            "已按你的选择记为达成。" if goal.state == "completed" else "已归档，达成状态不变。"
        ) + "未创建路线或日程。"
    return Result(
        data=Change(goal=goal, impact=message, affected_tasks=count),
        trace_id=request.state.trace_id,
    )


@router.patch("/{goal_id}")
def update(
    goal_id: UUID, body: Edit, request: Request, response: Response, current: Current, db: Database
) -> Result[Change]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        guard_legacy_learning(db, uid)
        planning_context(db, uid, write=True)
        gid, goal = owned_goal(db, uid, goal_id, lock=True)
        check_version(request, goal.etag)
        if goal.state not in ("active", "paused", "pending"):
            raise state_conflict("不能直接修改已完成或归档的目标。")
        fields = body.model_dump(exclude_unset=True)
        if not fields or any(value is None and k != "deadline" for k, value in fields.items()):
            raise Problem(422, "VALIDATION_FAILED", "请填写要修改的目标信息。")
        db.execute(
            text("""
            UPDATE goals SET title=:title, criteria=:criteria, priority=:priority, deadline=:deadline,
                   experience=:experience,version=version+1,updated_at=now()
            WHERE user_id=:uid AND id=:gid
        """),
            {**goal.model_dump(), **fields, "uid": uid, "gid": gid},
        )
        advance(db, uid)
        write.remember(str(goal_id))
    return result(db, uid, goal_id, request, response)


_TRANSITIONS = {
    ("active", "pause"): "paused",
    ("paused", "resume"): "active",
    ("active", "complete"): "completed",
    ("paused", "complete"): "completed",
    ("active", "archive"): "archived",
    ("paused", "archive"): "archived",
    ("completed", "archive"): "archived",
}


@router.post("/{goal_id}/transitions")
def transition(
    goal_id: UUID,
    body: Decision,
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
        if goal.version != body.version:
            raise Problem(409, "PLAN_STALE", "目标已更新，请重新核对。")
        state = _TRANSITIONS.get((goal.state, body.action))
        if goal.state == "pending" and body.action in ("complete", "archive") and member(db, uid):
            require_write(db, uid, "goal_state")
            state = "completed" if body.action == "complete" else "archived"
        if not state:
            raise state_conflict("当前目标状态不支持此操作。")
        if body.outcome_ids:
            valid = db.scalar(
                text("""
                SELECT count(*) FROM outcomes WHERE user_id=:uid AND goal_id=:gid
                 AND deleted_at IS NULL AND id=ANY(:refs)
            """),
                {"uid": uid, "gid": gid, "refs": body.outcome_ids},
            )
            if body.action != "complete" or valid != len(body.outcome_ids):
                raise Problem(422, "INVALID_REFERENCE", "请核对属于本目标的成果。")
        if state != "active":
            check_timer(db, uid, gid, leaving=state != "paused")
        db.execute(
            text("""
            UPDATE goals SET state=:state,version=version+1,updated_at=now(),
              achieved_at=CASE WHEN :state='completed' THEN now() ELSE achieved_at END
             WHERE user_id=:uid AND id=:gid
        """),
            {"uid": uid, "gid": gid, "state": state},
        )
        advance(db, uid)
        write.remember(str(goal_id))
    return result(db, uid, goal_id, request, response)


@router.delete("/{goal_id}", status_code=204, response_class=Response)
def remove(
    goal_id: UUID, request: Request, response: Response, current: Current, db: Database
) -> None:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid)
    if write.replay:
        return
    planning_context(db, uid, write=True)
    gid, goal = owned_goal(db, uid, goal_id, lock=True)
    check_version(request, goal.etag)
    check_timer(db, uid, gid)
    db.execute(
        text("""
        UPDATE goals SET state_before_trash=state,state='trashed',deleted_at=now(),
               version=version+1,updated_at=now() WHERE user_id=:uid AND id=:gid
    """),
        {"uid": uid, "gid": gid},
    )
    advance(db, uid)
    write.remember(str(goal_id))


@router.get("/{goal_id}/progress")
def progress(goal_id: UUID, request: Request, current: Current, db: Database) -> Result[dict]:
    uid = current.user_id
    gid, goal = owned_goal(db, uid, goal_id)
    params = {"uid": uid, "gid": gid, "pilot": member(db, uid)}
    tasks = (
        db.execute(
            text("""
        SELECT t.public_id AS id,p.node_id,t.title,t.topic_code AS topic_id,
               CASE WHEN p.node_id IS NULL THEN t.state WHEN p.completed THEN 'completed'
                    ELSE 'pending' END AS state,l.skipped,
               coalesce(p.needs_review,t.needs_review) AS task_needs_review,
               l.ordinal, s.ordinal AS stage, k.level, k.needs_review,t.estimated_min,
               (SELECT count(*) FROM task_goals a JOIN goals g ON (a.user_id,a.goal_id)=(g.user_id,g.id)
                WHERE a.user_id=:uid AND a.task_id=t.id AND NOT a.skipped
                  AND g.state IN ('active','paused')) AS uses
        FROM task_goals l JOIN tasks t ON (l.user_id,l.task_id)=(t.user_id,t.id)
        LEFT JOIN stages s ON (s.user_id,s.goal_id,s.id)=(l.user_id,l.goal_id,l.stage_id)
        LEFT JOIN knowledge_status k ON NOT :pilot AND (k.user_id,k.topic_code)=(t.user_id,t.topic_code)
        LEFT JOIN route_task_progress() p ON :pilot AND
            (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
        WHERE l.user_id=:uid AND l.goal_id=:gid AND NOT l.removed ORDER BY l.ordinal,t.id
    """),
            params,
        )
        .mappings()
        .all()
    )
    outcomes = (
        db.execute(
            text("""
        SELECT id,title,origin FROM outcomes WHERE user_id=:uid AND goal_id=:gid AND deleted_at IS NULL
        ORDER BY created_at DESC
    """),
            params,
        )
        .mappings()
        .all()
    )
    difficulties = (
        db.execute(
            text(f"""
        SELECT d.id,d.category,d.description FROM difficulties d
        WHERE d.user_id=:uid AND d.state='open' AND {VISIBLE_SOURCE} AND (
            EXISTS (SELECT 1 FROM task_goals l WHERE l.user_id=:uid AND l.goal_id=:gid
                    AND l.task_id=d.task_id AND NOT l.removed)
            OR EXISTS (SELECT 1 FROM record_goals r JOIN study_records f ON f.id=r.record_id
                WHERE r.user_id=:uid AND r.goal_id=:gid AND r.record_id=d.record_id
                AND f.deleted_at IS NULL))
        ORDER BY d.created_at DESC
    """),
            params,
        )
        .mappings()
        .all()
    )
    achieved = db.scalar(
        text("SELECT achieved_at FROM goals WHERE user_id=:uid AND id=:gid"), params
    )
    return Result(
        data={
            "goal": goal.model_dump(mode="json"),
            "achieved_at": achieved,
            "tasks": [dict(t) for t in tasks],
            "outcomes": [dict(o) for o in outcomes],
            "difficulties": [dict(d) for d in difficulties],
            "completed": sum(
                t["state"] == "completed" and not t["task_needs_review"]
                for t in tasks
                if not t["skipped"]
            ),
            "total": sum(not t["skipped"] for t in tasks),
        },
        trace_id=request.state.trace_id,
    )
