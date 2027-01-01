"""Canonical owner-scoped reader used by all three lesson entry points.

A read never moves the learner. Recent peeks, timer state and grades are not
part of the resolver. Position changes are explicit, versioned resume commands.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import Connection, text

from app import practice_position
from app.auth import Current
from app.browsing import pilot
from app.goals import owned_goal
from app.http import Database, Problem, Result
from app.learning_history import _resume
from app.route_v2 import _projection, missing
from app.s1 import enabled

router = APIRouter(dependencies=[Depends(pilot, scope="function")])


def lesson(
    db: Connection,
    uid: int,
    goal_id: UUID,
    step: UUID | None = None,
    task: UUID | None = None,
    *,
    summary: bool = False,
) -> dict:
    if step and task:
        raise Problem(422, "INVALID_REFERENCE", "请只选择一个步骤。")
    gid, goal = owned_goal(db, uid, goal_id)
    route = _projection(db, uid, gid, goal)
    here = _resume(db, uid, goal_id)
    nodes = [n for n in route["nodes"] if not n["skipped"]]
    if not nodes:
        raise missing()
    # The most recent saved mainline wins, even after a chapter is withdrawn.
    main = next((n for n in nodes if n["node_id"] == here["node_id"]), None)
    if step or task:
        current = next(
            (n for n in nodes if n["node_id"] == step or (task and n["task_id"] == task)), None
        )
        if not current:
            raise missing()
    elif main:
        current = main
    elif enabled(db, uid, "discovery_v2"):
        # Discovery confirms the first retained step, including an empty one.
        # Material availability is not permission to choose a different start.
        current = nodes[0]
    else:
        # Older S2 clients expect the first open task with a matched chapter.
        remaining = [n for n in nodes if not n["checked"]]
        current = next((n for n in remaining if n["material"]), None) or (remaining or nodes)[0]
    # Return titles and references only from the authorized route. Unpublished
    # or changed versions never supply an obsolete link.
    facts = db.execute(
        text("""
        SELECT g.achieved_at,(clock_timestamp() AT TIME ZONE u.timezone)::date AS today
        FROM goals g JOIN users u ON g.user_id=u.id WHERE g.user_id=:uid AND g.id=:gid
    """),
        {"uid": uid, "gid": gid},
    ).one()
    result = {
        **route,
        "goal_title": goal.title,
        "criteria": goal.criteria,
        "template_id": goal.template_id,
        **({"chart_sample": goal.options.chart_sample} if goal.options.chart_sample else {}),
        "achieved_at": facts.achieved_at,
        "today": facts.today,
        "resume": here,
        "nodes": nodes,
        "selected": current["node_id"],
    }
    if goal.template_id == "excel-monthly":
        result["practice_position"] = practice_position.read(db, uid, gid, current["node_id"])
        result["available_exercises"] = list(practice_position.AVAILABLE)
    if summary:
        # A resume also carries its own last note. A summary must expose
        # neither that copy nor the route-wide list of note bodies.
        here.pop("note", None)
        result["has_memo"] = db.scalar(
            text("""
            SELECT EXISTS (
                SELECT 1 FROM node_notes WHERE user_id=:uid AND goal_id=:gid
                AND node_id=:node AND kind='note' AND deleted_at IS NULL
            )
        """),
            {"uid": uid, "gid": gid, "node": current["node_id"]},
        )
        return {**result, "notes": []}
    notes = (
        db.execute(
            text("""
        SELECT DISTINCT ON (a.node_id) a.node_id,a.id,a.body AS text,a.created_at,
               coalesce(a.updated_at,a.created_at) AS updated_at
        FROM node_notes a JOIN route_nodes n ON n.id=a.node_id AND n.user_id=a.user_id
        WHERE a.user_id=:uid AND a.goal_id=:gid AND NOT n.removed AND a.kind='note'
              AND a.deleted_at IS NULL
        ORDER BY a.node_id,coalesce(a.updated_at,a.created_at) DESC,a.id DESC
    """),
            {"uid": uid, "gid": gid},
        )
        .mappings()
        .all()
    )
    bookmarks = set(
        db.scalars(
            text("""
        SELECT node_id FROM node_notes WHERE user_id=:uid AND goal_id=:gid
        AND kind='bookmark' AND deleted_at IS NULL
    """),
            {"uid": uid, "gid": gid},
        )
    )
    for node in nodes:
        node["bookmarked"] = node["node_id"] in bookmarks
    return {
        **result,
        "notes": [dict(n) for n in sorted(notes, key=lambda row: row["updated_at"], reverse=True)],
    }


@router.get("/goals/{goal_id}/lesson")
def read_lesson(
    goal_id: UUID,
    db: Database,
    current: Current,
    request: Request,
    step: UUID | None = None,
    task: UUID | None = None,
    summary: bool = False,
) -> Result[dict]:
    return Result(
        data=lesson(db, current.user_id, goal_id, step, task, summary=summary),
        trace_id=request.state.trace_id,
    )


@router.get("/me/next-lesson")
def next_lesson(
    db: Database, current: Current, request: Request, summary: bool = False
) -> Result[dict | None]:
    uid = current.user_id
    # A goal with an explicit position takes priority. No unscoped last-item
    # lookup: two goals may share the same task, material and topic.
    goal_id = db.scalar(
        text("""
        SELECT g.public_id FROM goals g
        JOIN route_heads h ON h.user_id=g.user_id AND h.goal_id=g.id
        LEFT JOIN goal_resumes p ON p.user_id=g.user_id AND p.goal_id=g.id AND p.deleted_at IS NULL
           AND EXISTS(SELECT 1 FROM route_nodes n WHERE n.id=p.node_id AND NOT n.removed AND NOT n.skipped)
        LEFT JOIN practice_positions x ON (x.user_id,x.goal_id,x.node_id)=(p.user_id,p.goal_id,p.node_id)
          AND (x.explicit_code IS NOT NULL OR x.draft_id IS NOT NULL OR EXISTS (
            SELECT FROM node_notes w WHERE w.user_id=x.user_id AND w.id=x.work_id AND w.deleted_at IS NULL))
        WHERE g.user_id=:uid AND g.state='active' AND g.deleted_at IS NULL
           AND EXISTS(SELECT 1 FROM route_nodes n WHERE n.user_id=g.user_id AND n.goal_id=g.id AND NOT n.removed AND NOT n.skipped)
        ORDER BY greatest(p.updated_at,x.chosen_at) DESC NULLS LAST,g.priority DESC,g.id DESC LIMIT 1
    """),
        {"uid": uid},
    )
    return Result(
        data=lesson(db, uid, goal_id, summary=summary) if goal_id else None,
        trace_id=request.state.trace_id,
    )
