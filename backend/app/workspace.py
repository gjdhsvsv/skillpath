from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from app.auth import Current
from app.difficulties import Difficulty, reports
from app.http import Database, Result
from app.records import totals
from app.route_planner import Material, reviewed_chapters
from app.s1 import member
from app.study_options import Activity, options
from app.study_sessions import Session, open_sessions
from app.week import ACTIVE_TASKS, planning_context

router = APIRouter()


class WorkspaceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date | None = None


class GoalSummary(BaseModel):
    id: UUID
    title: str
    criteria: str
    version: int
    state: str
    is_sample: bool
    task_count: int
    completed_count: int


class RecentRecord(BaseModel):
    title: str
    local_day: date
    duration_sec: int | None
    goal_count: int


class TodayTask(BaseModel):
    task_id: UUID
    title: str
    start_min: int | None
    scheduled: bool
    completed: bool


class Study(BaseModel):
    week_start: date
    duration_sec: int
    record_count: int
    today: list[TodayTask]
    tasks: list[Activity]
    sessions: list[Session]
    difficulties: list[Difficulty]


class Workspace(BaseModel):
    account_id: UUID
    goals: list[GoalSummary]
    recent: RecentRecord | None
    study: Study
    starter: Material | None
    demo_videos: bool


def _starter(db: Database, uid: int) -> Material | None:
    # The chapter picker also accepts personal resources. The workspace session list
    # can hide paused attempts whose goals are no longer active.
    if not db.scalar(
        text("""
        SELECT 1 FROM resources
        WHERE code='python-tutorial' AND owner_id IS NULL AND status='published'
          AND NOT EXISTS (SELECT 1 FROM study_sessions
                          WHERE user_id=:uid AND state IN ('running','paused'))
        """),
        {"uid": uid},
    ):
        return None
    chapter = reviewed_chapters(db, uid, item_ids=["v1-run"], topic_ids=["py.run"]).get(
        ("v1-run", "py.run")
    )
    if (
        chapter is None
        or chapter.resource_id != "python-tutorial"
        or not chapter.url
        or not chapter.url.startswith("https://docs.python.org/")
    ):
        return None
    return chapter.material()


@router.get("/workspace")
def workspace(
    request: Request, current: Current, db: Database, query: Annotated[WorkspaceQuery, Query()]
) -> Result[Workspace]:
    pilot = member(db, current.user_id)
    params = {"uid": current.user_id, "day": query.day or date.max, "pilot": pilot}
    ctx = planning_context(db, current.user_id)
    week = totals(db, ctx.uid, ctx.monday)
    rows = db.execute(
        text("""
        SELECT g.public_id AS id, g.title, g.criteria, g.state, g.version,
               g.template_code IS NULL AND NOT (g.route_options ? 'target_topic_ids') AS is_sample,
               count(t.id) AS task_count,
               count(t.id) FILTER (WHERE coalesce(p.completed,t.state='completed' AND NOT t.needs_review))
                 AS completed_count
          FROM goals g LEFT JOIN task_goals link
            ON (link.user_id, link.goal_id) = (g.user_id, g.id) AND NOT link.skipped
          LEFT JOIN tasks t ON (t.user_id, t.id) = (link.user_id, link.task_id)
          LEFT JOIN route_task_progress() p ON :pilot
            AND (p.user_id,p.goal_id,p.task_id)=(link.user_id,link.goal_id,link.task_id)
         WHERE g.user_id = :uid AND g.state IN ('active','pending')
         GROUP BY g.id ORDER BY g.id
    """),
        params,
    ).mappings()
    goals = [GoalSummary.model_validate(row) for row in rows]
    # Read one record first. Goal associations must not multiply its duration.
    row = (
        db.execute(
            text("""
        SELECT coalesce(r.title,t.title) AS title, r.local_day, r.duration_sec,
               (SELECT count(*) FROM record_goals
                 WHERE user_id = r.user_id AND record_id = r.id) AS goal_count
          FROM study_records r LEFT JOIN tasks t ON (t.user_id, t.id) = (r.user_id, r.task_id)
         WHERE r.user_id = :uid AND r.local_day <= :day AND r.deleted_at IS NULL
         ORDER BY r.occurred_at DESC, r.id DESC LIMIT 1
    """),
            params,
        )
        .mappings()
        .one_or_none()
    )
    today = db.execute(
        text(f"""
        SELECT t.public_id AS task_id,t.title,min(e.start_min) AS start_min,
               bool_or(e.task_id IS NOT NULL) AS scheduled,
               bool_and(a.completed) AS completed
        FROM tasks t JOIN ({ACTIVE_TASKS}) a ON a.task_id=t.id
        LEFT JOIN plan_entries e ON (e.user_id,e.task_id)=(t.user_id,t.id)
          AND e.day=:today AND e.recommendation_id IS NULL
          AND EXISTS (SELECT 1 FROM weekly_plans p WHERE p.user_id=:uid AND p.status='current'
                      AND p.id=e.plan_id AND p.week_start=:monday)
        WHERE t.user_id=:uid
          AND (e.task_id IS NOT NULL OR EXISTS (
                SELECT 1 FROM study_records r WHERE r.user_id=:uid AND r.task_id=t.id
                AND r.deleted_at IS NULL AND r.local_day=:today AND r.recommendation_id IS NULL))
        GROUP BY t.id ORDER BY min(e.start_min),t.id
    """),
        {"uid": ctx.uid, "today": ctx.now.date(), "monday": ctx.monday},
    ).mappings()
    sessions = open_sessions(db, ctx.uid, workspace=True)
    data = Workspace(
        account_id=current.session.account.id,
        goals=goals,
        starter=_starter(db, ctx.uid) if not goals and not sessions else None,
        demo_videos=request.app.state.settings.environment in {"demo", "test"},
        recent=RecentRecord.model_validate(row) if row else None,
        study=Study(
            week_start=ctx.monday,
            duration_sec=week.duration_sec,
            record_count=week.record_count,
            today=[TodayTask.model_validate(t) for t in today],
            tasks=options(db, ctx.uid) if goals else [],
            sessions=sessions,
            difficulties=reports(db, ctx.uid, "open"),
        ),
    )
    return Result(data=data, trace_id=request.state.trace_id)
