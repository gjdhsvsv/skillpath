"""The period covers activity and evidence. Progress is a snapshot of the current scope."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.http import Problem
from app.s1 import member


class GoalProgress(BaseModel):
    id: UUID
    title: str
    state: str
    task_count: int
    completed_count: int
    needs_review_count: int
    skipped_count: int


class Knowledge(BaseModel):
    unknown: int
    learning: int
    struggling: int
    understood: int
    applied: int
    needs_review: int
    review_requested: int
    evidence_count: int


class Progress(BaseModel):
    task_count: int
    completed_count: int
    needs_review_count: int
    outcome_count: int
    goals: list[GoalProgress]
    knowledge: Knowledge


_SELECTED = """
    WITH selected AS (
        SELECT id,public_id,title,state FROM goals
        WHERE user_id=:uid AND state<>'trashed'
          AND (CAST(:goal AS uuid) IS NULL OR public_id=:goal)
    ),
"""

_GOALS = (
    _SELECTED
    + """
    linked AS (
        SELECT g.id AS goal_id,t.id AS task_id,t.topic_code,l.skipped,t.needs_review,
               (t.state='completed' AND NOT t.needs_review) AS completed
        FROM selected g JOIN task_goals l ON l.goal_id=g.id AND l.user_id=:uid AND NOT l.removed
        JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
    )
"""
)


_S1_GOALS = (
    _SELECTED
    + """
    linked AS (
        SELECT g.id AS goal_id,g.state,t.id AS task_id,l.skipped,
               coalesce(p.needs_review,t.needs_review) AS needs_review,
               coalesce(p.completed,t.state='completed' AND NOT t.needs_review) AS completed
        FROM selected g JOIN task_goals l ON l.goal_id=g.id AND l.user_id=:uid AND NOT l.removed
        JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        LEFT JOIN route_task_progress() p ON (p.user_id,p.goal_id,p.task_id)=(l.user_id,l.goal_id,l.task_id)
    )
"""
)


def progress(db: Connection, uid: int, goal: UUID | None, start: date, end: date) -> Progress:
    params = {"uid": uid, "goal": goal, "start": start, "end": end}
    enrolled = member(db, uid)
    goals = (
        db.execute(
            text(
                (_S1_GOALS if enrolled else _GOALS)
                + """
        SELECT g.public_id AS id,g.title,g.state,
               count(l.task_id) FILTER (WHERE NOT l.skipped) AS task_count,
               count(l.task_id) FILTER (WHERE NOT l.skipped AND l.completed) AS completed_count,
               count(l.task_id) FILTER (WHERE NOT l.skipped AND l.needs_review) AS needs_review_count,
               count(l.task_id) FILTER (WHERE l.skipped) AS skipped_count
        FROM selected g LEFT JOIN linked l ON l.goal_id=g.id
        GROUP BY g.id,g.public_id,g.title,g.state ORDER BY g.id
    """
            ),
            params,
        )
        .mappings()
        .all()
    )
    if goal and not goals:
        raise Problem(404, "NOT_FOUND", "没有找到这个目标。")
    if enrolled:
        # A shared task leaves the active workload only after each applicable goal
        # has checked it. The activity/time query counts the record independently.
        summary = db.execute(
            text(
                _S1_GOALS
                + """
                , per_task AS (
                    SELECT task_id,bool_and(completed) AS done,bool_or(needs_review) AS review
                    FROM linked WHERE NOT skipped AND (CAST(:goal AS uuid) IS NOT NULL OR state='active')
                    GROUP BY task_id
                )
                SELECT count(*) AS task_count,count(*) FILTER (WHERE done) AS completed_count,
                    count(*) FILTER (WHERE review) AS needs_review_count,
                    (SELECT count(*) FROM outcomes o WHERE o.user_id=:uid AND o.deleted_at IS NULL
                        AND (CAST(:goal AS uuid) IS NULL OR o.goal_id IN (SELECT id FROM selected)))
                        AS outcome_count
                FROM per_task
                """
            ),
            params,
        ).one()
        return Progress(
            **summary._mapping,
            goals=[GoalProgress.model_validate(g) for g in goals],
            # Retain the v1 envelope without assigning a level to any topic.
            knowledge=Knowledge.model_validate(dict.fromkeys(Knowledge.model_fields, 0)),
        )
    # One shared task, topic or record has just one contribution to the personal total.
    # Skipped tasks do not count as completions. Their topics can still have prior evidence.
    row = (
        db.execute(
            text(
                _GOALS
                + """
        , visible_outcomes AS (
            SELECT o.topic_ids FROM outcomes o WHERE o.user_id=:uid AND o.deleted_at IS NULL
              AND (CAST(:goal AS uuid) IS NULL OR o.goal_id IN (SELECT id FROM selected))
        ), topics_in_scope AS (
            SELECT topic_code FROM linked WHERE topic_code IS NOT NULL
            UNION SELECT topic_code FROM knowledge_status
                WHERE user_id=:uid AND CAST(:goal AS uuid) IS NULL
            UNION SELECT unnest(topic_ids) FROM visible_outcomes
            UNION SELECT rt.topic_code FROM record_topics rt
                JOIN study_records r ON (r.user_id,r.id)=(rt.user_id,rt.record_id)
                WHERE r.user_id=:uid AND r.deleted_at IS NULL
                  AND (CAST(:goal AS uuid) IS NULL OR EXISTS (
                      SELECT 1 FROM record_goals rg WHERE rg.user_id=:uid AND rg.record_id=r.id
                        AND rg.goal_id IN (SELECT id FROM selected)))
        )
        SELECT count(*) FILTER (WHERE coalesce(k.level,'unknown')='unknown') AS unknown,
               count(*) FILTER (WHERE k.level='learning') AS learning,
               count(*) FILTER (WHERE k.level='struggling') AS struggling,
               count(*) FILTER (WHERE k.level='understood') AS understood,
               count(*) FILTER (WHERE k.level='applied') AS applied,
               count(*) FILTER (WHERE k.needs_review) AS needs_review,
               count(*) FILTER (WHERE k.review_requested) AS review_requested,
               (SELECT count(*) FROM knowledge_evidence e JOIN users u ON u.id=e.user_id
                WHERE e.user_id=:uid AND e.topic_code IN (SELECT topic_code FROM topics_in_scope)
                AND (e.created_at AT TIME ZONE u.timezone)::date >= :start
                AND (e.created_at AT TIME ZONE u.timezone)::date < :end) AS evidence_count,
               (SELECT count(DISTINCT task_id) FROM linked WHERE NOT skipped) AS task_count,
               (SELECT count(DISTINCT task_id) FROM linked WHERE NOT skipped AND completed) AS completed_count,
               (SELECT count(DISTINCT task_id) FROM linked WHERE NOT skipped AND needs_review) AS needs_review_count,
               (SELECT count(*) FROM visible_outcomes) AS outcome_count
        FROM topics_in_scope s LEFT JOIN knowledge_status k
          ON k.user_id=:uid AND k.topic_code=s.topic_code
    """
            ),
            params,
        )
        .mappings()
        .one()
    )
    return Progress(
        task_count=row["task_count"],
        completed_count=row["completed_count"],
        needs_review_count=row["needs_review_count"],
        outcome_count=row["outcome_count"],
        goals=[GoalProgress.model_validate(g) for g in goals],
        knowledge=Knowledge.model_validate(row),
    )
