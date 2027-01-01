"""One learner calendar for S5 statistics, timeline and search. No competency inference."""

from calendar import monthrange
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.auth import Current
from app.browsing import pilot
from app.http import Database, Problem, Result
from app.week import planning_context

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
Period = Literal["week", "month", "custom"]


def read_scope(
    db: Connection, uid: int, start: date, end: date, goal_id: UUID | None = None
) -> int | None:
    """Resolve a visible public goal in the caller's account. Both dates are inclusive."""
    if start > end or (end - start).days >= 366:
        raise Problem(422, "INVALID_PERIOD", "请按先后顺序选择日期，一次最多查看 366 天。")
    return read_goal(db, uid, goal_id)


def read_goal(db: Connection, uid: int, goal_id: UUID | None) -> int | None:
    if goal_id is None:
        return None
    gid = db.scalar(
        text("""
        SELECT id FROM goals WHERE user_id=:uid AND public_id=:goal
          AND deleted_at IS NULL AND state<>'trashed'
        """),
        {"uid": uid, "goal": goal_id},
    )
    if gid is None:
        raise Problem(404, "NOT_FOUND", "找不到这个目标。")
    return gid


def bounds(
    today: date, period: Period, day: date | None, start: date | None, end: date | None
) -> tuple[date, date]:
    if period == "custom":
        if start is None or end is None or day is not None:
            raise Problem(422, "INVALID_PERIOD", "请选择起止日期。")
        return start, end
    if start is not None or end is not None:
        raise Problem(422, "INVALID_PERIOD", "查看周或月时，请只选其中一天。")
    anchor = day or today
    if period == "month":
        return anchor.replace(day=1), anchor.replace(day=monthrange(anchor.year, anchor.month)[1])
    monday = anchor - timedelta(days=anchor.weekday())
    if monday > date.max - timedelta(days=6):
        raise Problem(422, "INVALID_PERIOD", "这周超出可查范围，请改用自定义日期。")
    return monday, monday + timedelta(days=6)


class Counts(BaseModel):
    record_count: int = 0
    duration_sec: int = 0
    unknown_count: int = 0
    zero_count: int = 0
    active_days: int = 0
    journal_count: int = 0
    note_count: int = 0
    correction_count: int = 0
    bookmark_count: int = 0
    outcome_count: int = 0
    reuse_count: int = 0


class CalendarDay(Counts):
    day: date


class GoalChoice(BaseModel):
    id: UUID
    title: str
    state: str


class Earlier(BaseModel):
    kind: Literal["outcome", "bookmark"]
    key: str
    title: str
    day: date


class Overview(BaseModel):
    period: Period
    today: date
    start: date
    end: date
    goal_id: UUID | None
    goals: list[GoalChoice]
    selected: Counts
    cumulative: Counts
    days: list[CalendarDay]
    earlier: list[Earlier]


# Membership tests instead of joins keep each activity and each journal unique.
# The rows for notes, journals, artifacts and reuse NEVER contribute duration.
# Grouping sets compute the separate cumulative row in the same database snapshot.
_FACTS = text("""
    WITH visible AS (
        SELECT id FROM goals WHERE user_id=:uid AND deleted_at IS NULL AND state<>'trashed'
           AND (CAST(:gid AS bigint) IS NULL OR id=:gid)
    ), activities AS (
        SELECT r.id,r.local_day,r.duration_sec,coalesce(btrim(r.note)<>'',false) AS noted
          FROM study_records r WHERE r.user_id=:uid AND r.deleted_at IS NULL
           AND (CAST(:gid AS bigint) IS NULL OR EXISTS (
                SELECT 1 FROM record_goals rg WHERE rg.user_id=:uid
                 AND rg.record_id=r.id AND rg.goal_id=:gid))
    ), facts(day,kind,seconds,noted) AS (
        SELECT local_day,'record',duration_sec,noted FROM activities
        UNION ALL
        SELECT j.local_day,'journal',NULL,j.kind='note'
          FROM journals j WHERE j.user_id=:uid AND j.deleted_at IS NULL
           AND (CAST(:gid AS bigint) IS NULL OR EXISTS (
                SELECT 1 FROM journal_records jr JOIN activities a ON a.id=jr.record_id
                 WHERE jr.user_id=:uid AND jr.journal_id=j.id))
        UNION ALL
        SELECT (m.created_at AT TIME ZONE :zone)::date,m.kind,NULL,
               m.kind IN ('note','solution','method','correction')
          FROM node_notes m JOIN visible g ON g.id=m.goal_id
          JOIN route_nodes n ON (n.user_id,n.goal_id,n.id)=(m.user_id,m.goal_id,m.node_id)
         WHERE m.user_id=:uid AND m.deleted_at IS NULL AND NOT n.removed
        UNION ALL
        SELECT o.local_day,'outcome',NULL,false FROM outcomes o
         WHERE o.user_id=:uid AND o.deleted_at IS NULL AND (
             (CAST(:gid AS bigint) IS NULL AND o.goal_id IS NULL)
             OR o.goal_id IN (SELECT id FROM visible))
        UNION ALL
        SELECT u.local_day,'use',NULL,false FROM goal_uses u JOIN visible g ON g.id=u.goal_id
         WHERE u.user_id=:uid AND u.deleted_at IS NULL
    )
    SELECT day,
           count(*) FILTER (WHERE kind='record') AS record_count,
           coalesce(sum(seconds),0) AS duration_sec,
           count(*) FILTER (WHERE kind='record' AND seconds IS NULL) AS unknown_count,
           count(*) FILTER (WHERE seconds=0) AS zero_count,
           count(DISTINCT day) FILTER (WHERE kind='record') AS active_days,
           count(*) FILTER (WHERE kind='journal') AS journal_count,
           count(*) FILTER (WHERE noted) AS note_count,
           count(*) FILTER (WHERE kind='correction') AS correction_count,
           count(*) FILTER (WHERE kind IN ('bookmark','exercise')) AS bookmark_count,
           count(*) FILTER (WHERE kind='outcome') AS outcome_count,
           count(*) FILTER (WHERE kind='use') AS reuse_count
      FROM facts GROUP BY GROUPING SETS ((day),())
    HAVING GROUPING(day)=1 OR day BETWEEN :start AND :end
""")


_EARLIER = text("""
    WITH visible AS (
        SELECT id FROM goals WHERE user_id=:uid AND deleted_at IS NULL AND state<>'trashed'
           AND (CAST(:gid AS bigint) IS NULL OR id=:gid)
    )
    (SELECT 'bookmark' AS kind, 'node~'||m.id AS key, n.title,
            (m.created_at AT TIME ZONE :zone)::date AS day
       FROM node_notes m JOIN visible g ON g.id=m.goal_id
       JOIN route_nodes n ON (n.user_id,n.goal_id,n.id)=(m.user_id,m.goal_id,m.node_id)
      WHERE m.user_id=:uid AND m.deleted_at IS NULL AND NOT n.removed
        AND m.kind IN ('bookmark','exercise') AND (m.created_at AT TIME ZONE :zone)::date<:start
      ORDER BY m.created_at DESC,m.id DESC LIMIT 1)
    UNION ALL
    (SELECT 'outcome','outcome~'||o.id,o.title,o.local_day
       FROM outcomes o WHERE o.user_id=:uid AND o.deleted_at IS NULL AND o.local_day<:start
         AND ((CAST(:gid AS bigint) IS NULL AND o.goal_id IS NULL)
              OR o.goal_id IN (SELECT id FROM visible))
      ORDER BY o.local_day DESC,o.created_at DESC,o.id DESC LIMIT 1)
""")


@router.get("/history/summary")
def summary(
    request: Request,
    current: Current,
    db: Database,
    period: Period | None = None,
    day: date | None = None,
    start: date | None = None,
    end: date | None = None,
    goal_id: UUID | None = None,
) -> Result[Overview]:
    uid = current.user_id
    ctx = planning_context(db, uid)
    today = ctx.now.date()
    period = period or ("custom" if start or end else "week")
    start, end = bounds(today, period, day, start, end)
    gid = read_scope(db, uid, start, end, goal_id)
    goals = db.execute(
        text("""
        SELECT public_id AS id,title,state FROM goals WHERE user_id=:uid
           AND deleted_at IS NULL AND state<>'trashed' ORDER BY state<>'active',id DESC
        """),
        {"uid": uid},
    ).mappings()
    params = {"uid": uid, "zone": str(ctx.now.tzinfo), "gid": gid, "start": start, "end": end}
    data = {row["day"]: Counts.model_validate(row) for row in db.execute(_FACTS, params).mappings()}
    cumulative = data.pop(None)
    selected = Counts(
        **{
            key: sum(getattr(counts, key) for counts in data.values())
            for key in Counts.model_fields
        }
    )
    earlier = []
    if not selected.record_count and (cumulative.bookmark_count or cumulative.outcome_count):
        earlier = [Earlier.model_validate(r) for r in db.execute(_EARLIER, params).mappings()]
    days = []
    for delta in range((end - start).days + 1):
        when = start + timedelta(days=delta)
        days.append(CalendarDay(day=when, **data.get(when, Counts()).model_dump()))
    return Result(
        data=Overview(
            period=period,
            today=today,
            start=start,
            end=end,
            goal_id=goal_id,
            goals=[GoalChoice.model_validate(g) for g in goals],
            selected=selected,
            cumulative=cumulative,
            days=days,
            earlier=earlier,
        ),
        trace_id=request.state.trace_id,
    )
