"""Live goal progress beside, never inside, immutable calendar reservations."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text


class LoggedTime(BaseModel):
    records: int = 0
    actual_sec: int | None = None
    estimated_sec: int | None = None
    unknown: int = 0


class GoalProgress(BaseModel):
    goal_id: UUID
    title: str
    state: str
    skipped: bool
    mark: Literal["checked", "unchecked", "legacy", "review", "unknown"]
    logged: LoggedTime = Field(default_factory=LoggedTime)


class TaskProgress(BaseModel):
    goals: list[GoalProgress] = Field(default_factory=list)
    logged: LoggedTime = Field(default_factory=LoggedTime)


# Query only a single confirmed plan. A goal added later can share a task today,
# but does not acquire records of activities that predate its membership.
_ITEMS = """
    SELECT e.user_id,e.task_id,e.recommendation_id,coalesce(e.recommendation_id,t.public_id) AS key
      FROM plan_entries e JOIN tasks t ON (t.user_id,t.id)=(e.user_id,e.task_id)
     WHERE e.user_id=:uid AND e.plan_id=:pid
"""
_LINKS = f"""
    WITH items AS ({_ITEMS})
    SELECT i.key,g.public_id AS goal_id,g.title,g.state,l.skipped,
           CASE WHEN i.recommendation_id IS NOT NULL OR p.node_id IS NULL THEN 'unknown'
                WHEN p.needs_review THEN 'review'
                WHEN p.checked IS TRUE THEN 'checked'
                WHEN p.completed THEN 'legacy'
                ELSE 'unchecked' END AS mark
      FROM items i JOIN task_goals l ON (l.user_id,l.task_id)=(i.user_id,i.task_id)
      JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
      LEFT JOIN route_task_progress() p
        ON (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
       AND EXISTS (SELECT FROM s1_rollout WHERE user_id=:uid)
     WHERE NOT l.removed AND g.state<>'trashed' AND g.deleted_at IS NULL
     ORDER BY i.key,g.id
"""
# One row per activity contributes to the personal total (goal_id IS NULL),
# plus one row per actual recorded association. Never infer membership from
# today's links, from a matching title or from a shared knowledge point.
_LOGGED = f"""
    WITH items AS ({_ITEMS})
    SELECT i.key,scope.goal_id,count(*) AS records,
           sum(r.duration_sec) FILTER (WHERE r.duration_mode<>'estimated') AS actual_sec,
           sum(r.duration_sec) FILTER (WHERE r.duration_mode='estimated') AS estimated_sec,
           count(*) FILTER (WHERE r.duration_sec IS NULL) AS unknown
      FROM items i JOIN study_records r ON (r.user_id,r.task_id)=(i.user_id,i.task_id)
       AND r.recommendation_id IS NOT DISTINCT FROM i.recommendation_id
      CROSS JOIN LATERAL (
        SELECT NULL::uuid AS goal_id
        UNION ALL
        SELECT g.public_id FROM record_goals rg
          JOIN goals g ON (g.user_id,g.id)=(rg.user_id,rg.goal_id)
         WHERE rg.user_id=r.user_id AND rg.record_id=r.id AND g.deleted_at IS NULL
           AND g.state<>'trashed'
      ) scope
     WHERE r.deleted_at IS NULL AND r.local_day BETWEEN CAST(:week AS date) AND CAST(:week AS date)+6
     GROUP BY i.key,scope.goal_id
"""


def task_progress(db: Connection, uid: int, plan_id: UUID, week: date) -> dict[UUID, TaskProgress]:
    args = {"uid": uid, "pid": plan_id, "week": week}
    result: dict[UUID, TaskProgress] = {}
    goals: dict[tuple[UUID, UUID], GoalProgress] = {}
    for row in db.execute(text(_LINKS), args).mappings():
        task = result.setdefault(row["key"], TaskProgress())
        goal = GoalProgress.model_validate(row)
        task.goals.append(goal)
        goals[(row["key"], goal.goal_id)] = goal
    for row in db.execute(text(_LOGGED), args).mappings():
        if row["goal_id"] is None:
            result.setdefault(row["key"], TaskProgress()).logged = LoggedTime.model_validate(row)
        elif goal := goals.get((row["key"], row["goal_id"])):
            goal.logged = LoggedTime.model_validate(row)
    return result
