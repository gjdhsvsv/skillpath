"""Learning order comes from dated facts, never from today's route or an inferred result."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text

from app.auth import Current
from app.browsing import pilot
from app.history_search import _DOCUMENTS
from app.history_summary import read_scope
from app.http import Database, Result

router = APIRouter(prefix="/history", dependencies=[Depends(pilot, scope="function")])

# Fold only *explicit* links visible in this period, before paging. A journal can
# describe several records. Display its text once, with all linked ids intact.
_EVENTS = """
, links AS (
    SELECT key,extra->>'record' AS rid FROM matching WHERE extra->>'record' IS NOT NULL
    UNION ALL
    SELECT key,jsonb_array_elements_text(extra->'records') FROM matching WHERE source='journal'
), parents AS (
    SELECT DISTINCT ON (l.key) l.key,p.identity AS parent
      FROM links l JOIN matching p ON p.source='record' AND p.identity=l.rid
     ORDER BY l.key,p.day DESC,p.at_time DESC,p.identity
), children AS (
    SELECT p.parent,jsonb_agg(to_jsonb(m) ORDER BY m.at_time,m.key) AS related
      FROM parents p JOIN matching m ON m.key=p.key GROUP BY p.parent
), events AS (
    SELECT m.*,c.related FROM matching m
    LEFT JOIN children c ON m.source='record' AND c.parent=m.identity
    WHERE NOT EXISTS(SELECT FROM parents p WHERE p.key=m.key)
    UNION ALL
    SELECT 'change', c.id::text,'change',concat('第 ',c.ordinal,' 阶段换课'),c.reason,
           (c.created_at AT TIME ZONE :zone)::date,c.created_at,ARRAY[g.public_id],ARRAY[]::text[],
           jsonb_build_object('from',c.old_resource,'to',c.new_resource,'item_id',c.start_item_code),
           'change~'||c.id::text,NULL
      FROM library_changes c JOIN active_goals g ON g.id=c.goal_id
     WHERE c.user_id=:uid AND (CAST(:goal AS uuid) IS NULL OR g.public_id=:goal)
       AND (c.created_at AT TIME ZONE :zone)::date BETWEEN :start AND :end
), numbered AS (
    SELECT e.*, row_number() OVER (ORDER BY day,at_time,key) AS n FROM events e
), page_rows AS (
    SELECT n.*,ARRAY(SELECT g.title FROM active_goals g WHERE g.public_id=ANY(n.goals)
                      ORDER BY g.id) AS goal_titles
    FROM numbered n ORDER BY (CASE WHEN :oldest THEN n.n ELSE -n.n END)
    LIMIT 20 OFFSET :offset
)
SELECT (SELECT count(*) FROM numbered) AS total,
       coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY (CASE WHEN :oldest THEN p.n ELSE -p.n END))
                 FROM page_rows p),'[]') AS items,
       (SELECT min((extra->>'expires_at')::timestamptz) FROM matching
          WHERE source='browse') AS expires_at,clock_timestamp() AS now
"""

_ROUTE = """
    SELECT n.id,n.history_basis AS basis,n.history_ordinal AS original,n.ordinal AS current_order,
           n.topic_code,n.title,g.template_code,n.skipped,n.history_material AS material,n.item_code AS current_item
    FROM route_nodes n JOIN goals g ON g.user_id=n.user_id AND g.id=n.goal_id
    WHERE n.user_id=:uid AND n.goal_id=:gid AND NOT n.removed
      AND g.deleted_at IS NULL AND g.state<>'trashed'
    ORDER BY n.history_basis='added' NULLS LAST,n.history_ordinal,n.ordinal,n.id
"""


@router.get("/timeline")
def timeline(
    request: Request,
    db: Database,
    current: Current,
    start: date,
    end: date,
    goal_id: UUID | None = None,
    page: int = Query(1, ge=1, le=1000000),
    oldest: bool = False,
) -> Result[dict]:
    uid = current.user_id
    gid = read_scope(db, uid, start, end, goal_id)
    params = {
        "uid": uid,
        "zone": db.scalar(text("SELECT timezone FROM users WHERE id=:uid"), {"uid": uid}),
        "goal": goal_id,
        "start": start,
        "end": end,
        "topic": None,
        "item": None,
        "kind": "all",
        "catalog": False,
        "q": "",
        "offset": (page - 1) * 20,
        "oldest": oldest,
    }
    result = dict(db.execute(text(_DOCUMENTS + _EVENTS), params).mappings().one())
    result["route"] = (
        [dict(row) for row in db.execute(text(_ROUTE), {"uid": uid, "gid": gid}).mappings()]
        if gid
        else []
    )
    return Result(data=result, trace_id=request.state.trace_id)
