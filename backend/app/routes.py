"""Confirm the plan the learner saw. Later reads use persisted tasks, never a new ranking."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from sqlalchemy import Connection, text

from app.auth import Current
from app.goals import Goal, Preview, owned_goal, preview_of
from app.http import Database, Problem, Result
from app.route_planner import RouteOptions, RoutePlan, Step, plan_route, reviewed_chapters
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
    if goal.state != "pending" or not goal.template_id:
        raise stale()
    options = body.model_dump(include=set(RouteOptions.model_fields), exclude_unset=True)
    return goal.model_copy(update={"options": goal.options.model_copy(update=options)})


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
        if not goal.template_id:
            raise Problem(422, "INVALID_REFERENCE", "该样例没有月报路线。")
        plan = plan_route(db, goal.options)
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
    return Result(data=preview_of(db, with_options(goal, body)), trace_id=request.state.trace_id)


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
            if step.material is None:
                raise Problem(409, "MATERIAL_GAP", "还有步骤缺少合适材料，请调整选材条件。")
            tid = db.execute(
                text("""
                INSERT INTO tasks (user_id,title,estimated_min,state,topic_code,item_code,
                                   device,completion_rule,reason)
                VALUES (:uid,:title,:minutes,'pending',:topic,:item,:device,:rule,:reason)
                RETURNING id
            """),
                {
                    "uid": uid,
                    "title": step.title,
                    "minutes": step.minutes,
                    "topic": step.topic_id,
                    "item": step.material.item_id,
                    "device": step.device,
                    "rule": step.completion_rule,
                    "reason": step.reason,
                },
            ).scalar_one()
            task_ids[step.topic_id] = tid
            db.execute(
                text("""
                INSERT INTO task_goals (user_id,task_id,goal_id,stage_id,ordinal)
                VALUES (:uid,:tid,:gid,:sid,:ordinal)
            """),
                {"uid": uid, "tid": tid, "gid": gid, "sid": stage_id, "ordinal": len(task_ids)},
            )
    if plan.dependencies:
        db.execute(
            text("""
            INSERT INTO task_links (user_id,before_id,after_id)
            VALUES (:uid,:before_id,:after_id)
        """),
            [
                {"uid": uid, "before_id": task_ids[before], "after_id": task_ids[after]}
                for before, after in plan.dependencies
            ],
        )


def saved_route(db: Connection, uid: int, gid: int, goal_id: UUID) -> SavedRoute:
    chapters = reviewed_chapters(db)
    rows = db.execute(
        text("""
        SELECT s.ordinal, s.title, s.milestone, s.primary_resource_code,
               t.public_id AS task_id, t.topic_code, t.item_code, t.title AS step_title,
               t.estimated_min, t.device, t.completion_rule, t.reason, t.state
          FROM stages s
          LEFT JOIN task_goals l ON (l.user_id,l.goal_id,l.stage_id)=(s.user_id,s.goal_id,s.id)
          LEFT JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
         WHERE s.user_id=:uid AND s.goal_id=:gid
         ORDER BY s.ordinal,l.ordinal
    """),
        {"uid": uid, "gid": gid},
    )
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
            if chapter and chapter.guidance != row.completion_rule:
                chapter = None
            if chapter and chapter.resource_id == row.primary_resource_code:
                stages[row.ordinal].primary_title = chapter.resource_title
            stages[row.ordinal].steps.append(
                SavedStep(
                    task_id=row.task_id,
                    topic_id=row.topic_code,
                    state=row.state,
                    title=row.step_title,
                    minutes=row.estimated_min,
                    device=row.device,
                    completion_rule=row.completion_rule if chapter else "请重新核对练习要求。",
                    reason=row.reason if chapter else "原章节已不可用，请重新选材。",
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
    write = begin_write(request, response, db, uid, body)
    gid, goal = owned_goal(db, uid, goal_id, lock=True)
    if not write.replay:
        edited = with_options(goal, body)
        preview = preview_of(db, edited)
        if preview.input_revision != body.input_revision or not preview.plan:
            raise stale()
        if preview.plan.gaps:
            raise Problem(409, "MATERIAL_GAP", "还有步骤缺少合适材料，请调整选材条件。")
        # A new route adds tasks to the learner's weekly planning pool.
        db.execute(
            text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), {"uid": uid}
        )
        persist_plan(db, uid, gid, preview.plan)
        db.execute(
            text("""
            UPDATE goals SET state='active',version=version+1,route_options=:options,input_revision=:rev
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
