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
from app.study_options import Activity, options
from app.study_sessions import Session, open_sessions
from app.week import planning_context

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
    duration_sec: int
    goal_count: int


class Study(BaseModel):
    week_start: date
    duration_sec: int
    record_count: int
    tasks: list[Activity]
    sessions: list[Session]
    difficulties: list[Difficulty]


class Workspace(BaseModel):
    account_id: UUID
    goals: list[GoalSummary]
    recent: RecentRecord | None
    study: Study


@router.get("/workspace")
def workspace(
    request: Request, current: Current, db: Database, query: Annotated[WorkspaceQuery, Query()]
) -> Result[Workspace]:
    params = {"uid": current.user_id, "day": query.day or date.max}
    ctx = planning_context(db, current.user_id)
    week = totals(db, ctx.uid, ctx.monday)
    rows = db.execute(
        text("""
        SELECT g.public_id AS id, g.title, g.criteria, g.state, g.version,
               g.template_code IS NULL AS is_sample,
               count(t.id) AS task_count,
               count(t.id) FILTER (WHERE t.state = 'completed') AS completed_count
          FROM goals g LEFT JOIN task_goals link
            ON (link.user_id, link.goal_id) = (g.user_id, g.id)
          LEFT JOIN tasks t ON (t.user_id, t.id) = (link.user_id, link.task_id)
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
               (SELECT count(*) FROM task_goals
                 WHERE user_id = r.user_id AND task_id = r.task_id) AS goal_count
          FROM study_records r JOIN tasks t ON (t.user_id, t.id) = (r.user_id, r.task_id)
         WHERE r.user_id = :uid AND r.local_day <= :day
         ORDER BY r.occurred_at DESC, r.id DESC LIMIT 1
    """),
            params,
        )
        .mappings()
        .one_or_none()
    )
    data = Workspace(
        account_id=current.session.account.id,
        goals=goals,
        recent=RecentRecord.model_validate(row) if row else None,
        study=Study(
            week_start=ctx.monday,
            duration_sec=week.duration_sec,
            record_count=week.record_count,
            tasks=options(db, ctx.uid) if goals else [],
            sessions=open_sessions(db, ctx.uid),
            difficulties=reports(db, ctx.uid, "open"),
        ),
    )
    return Result(data=data, trace_id=request.state.trace_id)
