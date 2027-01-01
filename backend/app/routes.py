"""Confirm the plan the learner saw. Later reads use persisted tasks, never a new ranking."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.goals import Goal, Preview, goal_plan, owned_goal, preview_of
from app.http import Database, Problem, Result
from app.route_planner import RouteOptions, RoutePlan, Step, reviewed_chapters
from app.s1 import guard_legacy_learning, member, require_write
from app.study_options import Fragment, fragments
from app.week import planning_context
from app.writes import begin_write, fingerprint

router = APIRouter()


class Recommend(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: Literal["stage"]
    goal_id: UUID


class RoutePreview(RouteOptions):
    goal_version: PositiveInt


class Confirm(RouteOptions):
    input_revision: int = Field(ge=0, strict=True)


class SavedStep(Step):
    task_id: UUID
    node_id: UUID | None = None
    state: str


class SavedStage(BaseModel):
    ordinal: int
    title: str
    milestone: str
    primary_title: str | None
    steps: list[SavedStep] = Field(default_factory=list)


class SavedRoute(BaseModel):
    goal_id: UUID
    stages: list[SavedStage]


def stale() -> Problem:
    return Problem(409, "PLAN_STALE", "目标、选材或路线已变化，请重新预览。")


def with_options(goal: Goal, body: RoutePreview | Confirm) -> Goal:
    if goal.state != "pending" or not (goal.template_id or goal.options.target_topic_ids):
        raise stale()
    options = body.model_dump(include=set(RouteOptions.model_fields), exclude_unset=True)
    merged = goal.options.model_copy(update=options)
    if (
        merged.target_topic_ids != goal.options.target_topic_ids
        or merged.required_level != goal.options.required_level
        or ("focus_only" in body.model_fields_set and body.focus_only != goal.options.focus_only)
    ):
        raise stale()
    return goal.model_copy(update={"options": merged})


@router.post("/recommendations")
def recommend(
    body: Recommend | Fragment, request: Request, response: Response, current: Current, db: Database
) -> Result[dict]:
    write = begin_write(request, response, db, current.user_id, body)
    if isinstance(body, Fragment):
        planning_context(db, current.user_id)
        data = fragments(db, current.user_id, body)
    else:
        _, goal = owned_goal(db, current.user_id, body.goal_id)
        plan = goal_plan(db, goal, current.user_id)
        data = {
            "items": [stage.model_dump(mode="json", exclude={"steps"}) for stage in plan.stages],
            "gaps": plan.gaps,
        }
    tag = fingerprint(data)
    if write.replay and write.replay != tag:
        raise stale()
    if not write.replay:
        write.remember(tag)
    return Result(data=data, trace_id=request.state.trace_id)


@router.post("/goals/{goal_id}/route-previews")
def preview_route(
    goal_id: UUID, body: RoutePreview, request: Request, current: Current, db: Database
) -> Result[Preview]:
    _, goal = owned_goal(db, current.user_id, goal_id)
    if body.goal_version != goal.version:
        raise stale()
    return Result(
        data=preview_of(db, with_options(goal, body), current.user_id),
        trace_id=request.state.trace_id,
    )


def attach_task(db: Connection, uid: int, step: Step, parents: list[int]) -> int:
    """Only share unfinished exercises with the same material, rule and exact prerequisites."""
    if step.material is None:
        raise Problem(409, "MATERIAL_GAP", "还有步骤缺少合适材料，请调整选材条件。")
    params = {
        "uid": uid,
        "title": step.title,
        "minutes": step.minutes,
        "topic": step.topic_id,
        "item": step.material.item_id,
        "device": step.device,
        "rule": step.completion_rule,
        "reason": step.reason,
        "parents": sorted(parents),
        "pilot": member(db, uid),
    }
    existing = db.scalar(
        text("""
        SELECT t.id FROM tasks t
         WHERE t.user_id=:uid AND t.state='pending' AND t.topic_code=:topic AND t.item_code=:item
           AND t.completion_rule=:rule AND t.device=:device AND t.estimated_min=:minutes
           -- Splitting one goal's chapter can leave different parent tasks on
           -- the same child. Match one active route, never their combined graph.
           AND EXISTS (SELECT 1 FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
             LEFT JOIN route_nodes n ON :pilot AND NOT n.skipped AND NOT n.removed AND
                 (n.user_id,n.goal_id,n.task_id)=(l.user_id,l.goal_id,l.task_id)
             WHERE l.user_id=:uid AND l.task_id=t.id AND NOT l.skipped AND g.state IN ('active','paused')
               AND CASE WHEN n.id IS NOT NULL THEN
                   ARRAY(SELECT p.task_id FROM route_edges e JOIN route_nodes p
                         ON (p.user_id,p.goal_id,p.id)=(e.user_id,e.goal_id,e.before_id)
                         WHERE e.user_id=:uid AND e.goal_id=l.goal_id AND e.after_id=n.id
                           AND p.task_id IS NOT NULL AND NOT p.skipped AND NOT p.removed
                         ORDER BY p.task_id)
                   ELSE ARRAY(SELECT before_id FROM task_links WHERE user_id=:uid AND after_id=t.id
                              ORDER BY before_id) END=CAST(:parents AS bigint[]))
         ORDER BY t.id LIMIT 1
    """),
        params,
    )
    if existing is not None:
        return existing
    tid = db.execute(
        text("""
        INSERT INTO tasks (user_id,title,estimated_min,state,topic_code,item_code,
                           device,completion_rule,reason)
        VALUES (:uid,:title,:minutes,'pending',:topic,:item,:device,:rule,:reason)
        RETURNING id
    """),
        params,
    ).scalar_one()
    if parents:
        db.execute(
            text("""
            INSERT INTO task_links (user_id,before_id,after_id)
            VALUES (:uid,:before_id,:after_id)
        """),
            [{"uid": uid, "before_id": p, "after_id": tid} for p in parents],
        )
    return tid


def persist_plan(db: Connection, uid: int, gid: int, plan: RoutePlan) -> None:
    task_ids: dict[str, int] = {}
    for stage in plan.stages:
        stage_id = db.execute(
            text("""
            INSERT INTO stages(user_id,goal_id,ordinal,title,milestone,primary_resource_code)
            VALUES (:uid,:gid,:ord,:title,:milestone,:code) RETURNING id
        """),
            {
                "uid": uid,
                "gid": gid,
                "ord": stage.ordinal,
                "title": stage.title,
                "milestone": stage.milestone,
                "code": stage.primary.resource_id if stage.primary else None,
            },
        ).scalar_one()
        for step in stage.steps:
            parents = [task_ids[b] for b, a in plan.dependencies if a == step.topic_id]
            tid = attach_task(db, uid, step, parents)
            task_ids[step.topic_id] = tid
            db.execute(
                text("""
                INSERT INTO task_goals (user_id,task_id,goal_id,stage_id,ordinal)
                VALUES (:uid,:tid,:gid,:sid,:ordinal)
            """),
                {"uid": uid, "tid": tid, "gid": gid, "sid": stage_id, "ordinal": len(task_ids)},
            )


def saved_route(db: Connection, uid: int, gid: int, goal_id: UUID) -> SavedRoute:
    pilot = member(db, uid)
    rows = db.execute(
        text("""
        SELECT s.ordinal, s.title, s.milestone, s.primary_resource_code,
               ARRAY(SELECT g.route_options FROM task_goals a
                    JOIN goals g ON (g.user_id,g.id)=(a.user_id,a.goal_id)
                    WHERE a.user_id=t.user_id AND a.task_id=t.id AND NOT a.skipped
                      AND (g.id=:gid OR g.state='active')) AS route_limits,
               t.public_id AS task_id, t.topic_code, t.item_code, t.title AS step_title,
               t.estimated_min, t.device, t.completion_rule, t.reason,
               n.material_version, n.id AS node_id,
               CASE WHEN l.skipped THEN 'skipped'
                    WHEN p.node_id IS NOT NULL THEN
                      CASE WHEN p.needs_review THEN 'review' WHEN p.completed THEN 'completed' ELSE 'pending' END
                    WHEN t.needs_review THEN 'review'
                    ELSE t.state END AS state
          FROM stages s
          LEFT JOIN task_goals l ON (l.user_id,l.goal_id,l.stage_id)=(s.user_id,s.goal_id,s.id) AND NOT l.removed
          LEFT JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
          LEFT JOIN route_task_progress() p ON :pilot AND
              (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
          LEFT JOIN route_nodes n ON n.id=p.node_id
         WHERE s.user_id=:uid AND s.goal_id=:gid
         ORDER BY s.ordinal,l.ordinal
    """),
        {"uid": uid, "gid": gid, "pilot": pilot},
    ).all()
    chapters = reviewed_chapters(db, uid, item_ids=[r.item_code for r in rows if r.item_code])
    stages: dict[int, SavedStage] = {}
    for row in rows:
        if row.ordinal not in stages:
            stages[row.ordinal] = SavedStage(
                ordinal=row.ordinal,
                title=row.title,
                milestone=row.milestone,
                primary_title=None,
            )
        if row.task_id:
            chapter = chapters.get((row.item_code, row.topic_code))
            if chapter and (
                chapter.guidance != row.completion_rule
                or (row.node_id and chapter.material_version != row.material_version)
                or (
                    (row.node_id or row.state == "pending") and not chapter.serves(row.route_limits)
                )
            ):
                chapter = None
            if chapter and chapter.resource_id == row.primary_resource_code:
                stages[row.ordinal].primary_title = chapter.resource_title
            reason = row.reason or ""
            if pilot:
                reason = reason.removeprefix("学习依据有冲突，请先复核。")
            stages[row.ordinal].steps.append(
                SavedStep(
                    task_id=row.task_id,
                    node_id=row.node_id,
                    topic_id=row.topic_code,
                    state=row.state,
                    title=row.step_title,
                    minutes=row.estimated_min,
                    device=row.device,
                    completion_rule=row.completion_rule if chapter else "请重新核对练习要求。",
                    reason=reason if chapter else "原章节已不可用，请重新选材。",
                    material=chapter.material() if chapter else None,
                )
            )
    if not stages:
        raise Problem(404, "NOT_FOUND", "该目标尚未确认路线。")
    return SavedRoute(goal_id=goal_id, stages=list(stages.values()))


@router.post("/goals/{goal_id}/routes", status_code=201)
def confirm_route(
    goal_id: UUID,
    body: Confirm,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[SavedRoute]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    planning_context(db, uid, write=True)
    gid, goal = owned_goal(db, uid, goal_id, lock=True)
    if not write.replay:
        guard_legacy_learning(db, uid)
        edited = with_options(goal, body)
        if edited.options.focus_only:
            require_write(db, uid, "discovery_v2")
        preview = preview_of(db, edited, uid)
        if preview.input_revision != body.input_revision or not preview.plan:
            raise stale()
        if preview.plan.gaps:
            raise Problem(409, "MATERIAL_GAP", "还有步骤缺少合适材料，请调整选材条件。")
        # A new route adds tasks to the learner's weekly planning pool.
        db.execute(
            text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), {"uid": uid}
        )
        if member(db, uid):
            from app.route_v2 import _catalog_lock, persist_graph

            _catalog_lock(
                db,
                uid,
                [
                    s.material.item_id
                    for stage in preview.plan.stages
                    for s in stage.steps
                    if s.material
                ],
            )
            if preview_of(db, edited, uid).input_revision != body.input_revision:
                raise stale()
            persist_graph(db, uid, gid, preview.plan)
        else:
            persist_plan(db, uid, gid, preview.plan)
        db.execute(
            text("""
            UPDATE goals SET state='active',version=version+1,updated_at=now(),route_options=:options,input_revision=:rev
             WHERE user_id=:uid AND id=:gid
        """),
            {
                "uid": uid,
                "gid": gid,
                "options": Jsonb(edited.options.model_dump(mode="json")),
                "rev": body.input_revision,
            },
        )
        write.remember(str(goal_id))
    response.headers["Location"] = f"/api/v1/goals/{goal_id}/route"
    return Result(data=saved_route(db, uid, gid, goal_id), trace_id=request.state.trace_id)


@router.get("/goals/{goal_id}/route")
def read_route(
    goal_id: UUID, request: Request, current: Current, db: Database
) -> Result[SavedRoute]:
    gid, _ = owned_goal(db, current.user_id, goal_id)
    return Result(
        data=saved_route(db, current.user_id, gid, goal_id), trace_id=request.state.trace_id
    )
