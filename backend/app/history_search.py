"""Search live, owner-scoped facts before pagination, without persisting private queries."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.auth import Current
from app.browsing import _VISIBLE, pilot
from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Database, Problem, Result

router = APIRouter(dependencies=[Depends(pilot, scope="function")])
Kind = Literal[
    "all",
    "record",
    "note",
    "journal",
    "difficulty",
    "exercise",
    "solution",
    "correction",
    "bookmark",
    "outcome",
    "use",
    "browse",
    "goal",
    "topic",
    "resource",
]


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    q: str = Field(default="", max_length=200)
    goal_id: UUID | None = None
    topic_id: str | None = Field(default=None, min_length=1, max_length=120)
    start: date | None = None
    end: date | None = None
    kind: Kind = "all"
    page: int = Field(default=1, strict=True, ge=1, le=1000000)
    item: str | None = Field(default=None, pattern=r"^[a-z]+~[^~\s]{1,180}$")
    facets: bool = False


# Stable public IDs, document kind and explicit goal/topic links. Do not infer an
# old material from today's route. Deleted source text never enters a search row.
_DOCUMENTS = f"""
WITH active_goals AS MATERIALIZED (
    SELECT * FROM goals WHERE user_id=:uid AND state<>'trashed' AND deleted_at IS NULL
), active_topics AS (
    SELECT t.code,t.name,t.description FROM topics t JOIN learning_domains d ON d.code=t.domain_id
    WHERE t.active AND d.active
), records AS MATERIALIZED (
    SELECT r.*,coalesce(r.title,t.title,'学习记录') AS caption,
        ARRAY(SELECT g.public_id FROM record_goals l JOIN active_goals g ON l.goal_id=g.id
          WHERE l.user_id=:uid AND l.record_id=r.id ORDER BY g.id) AS gids,
        ARRAY(SELECT rt.topic_code FROM record_topics rt JOIN active_topics x ON x.code=rt.topic_code
          WHERE rt.user_id=:uid AND rt.record_id=r.id) AS codes
    FROM study_records r LEFT JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
    WHERE r.user_id=:uid AND r.deleted_at IS NULL
), linked_journals AS (
    SELECT j.journal_id,r.public_id,r.gids,r.codes,r.history_material,r.item_code,r.route_node_id,
           (SELECT g.public_id FROM active_goals g WHERE g.id=r.route_goal_id) AS node_goal
    FROM journal_records j
    JOIN records r ON r.id=j.record_id WHERE j.user_id=:uid
), relevant_materials AS (
    SELECT m.code,m.title,m.author,m.source FROM resources m
    WHERE (m.owner_id=:uid OR m.owner_id IS NULL) AND m.status='published'
      AND m.checked_on IS NOT NULL
), visible_events AS ({_VISIBLE}),
docs(source,identity,kind,title,body,day,at_time,goals,topics,extra) AS (
    SELECT 'record',r.public_id::text,'record',r.caption,
           concat_ws(chr(10),r.note,r.position,r.feeling),r.local_day,r.occurred_at,r.gids,r.codes,
           jsonb_build_object('note',coalesce(btrim(r.note)<>'',false),'seconds',r.duration_sec,
             'duration_mode',r.duration_mode,
             'material',r.history_material,'item_id',r.item_code,'node_id',r.route_node_id,
             'node_goal',(SELECT g.public_id FROM active_goals g WHERE g.id=r.route_goal_id))
    FROM records r
    UNION ALL
    SELECT 'journal',j.id::text,j.kind,coalesce(j.title,CASE j.kind WHEN 'summary' THEN '学习总结'
               WHEN 'note' THEN '学习笔记' ELSE '学习日志' END),
           j.body,j.local_day,j.created_at,
           ARRAY(SELECT DISTINCT unnest(l.gids) FROM linked_journals l WHERE l.journal_id=j.id),
           ARRAY(SELECT DISTINCT unnest(l.codes) FROM linked_journals l WHERE l.journal_id=j.id),
           jsonb_build_object('records', ARRAY(SELECT l.public_id FROM linked_journals l WHERE l.journal_id=j.id
                                                ORDER BY l.public_id)) ||
           coalesce((SELECT jsonb_build_object('material',l.history_material,'item_id',l.item_code,
                    'node_id',l.route_node_id,'node_goal',l.node_goal)
             FROM linked_journals l WHERE l.journal_id=j.id AND
                 (SELECT count(*) FROM linked_journals a WHERE a.journal_id=j.id)=1),'{{}}'::jsonb)
    FROM journals j WHERE j.user_id=:uid AND j.deleted_at IS NULL
    UNION ALL
    SELECT 'node',m.id::text,m.kind,
           concat_ws(' · ',n.title,CASE m.exercise_code WHEN '01' THEN '01 对齐表头'
            WHEN '02' THEN '02 列换了顺序' WHEN '03' THEN '03 换成销售额' WHEN '04' THEN '04 追加丙店' END),
           concat_ws(chr(10),CASE WHEN m.kind='exercise' AND m.exercise_code<>'step' THEN
               CASE n.topic_code
                 WHEN 'py.files' THEN '这次要读哪几份工作簿？'
                 WHEN 'py.read' THEN '工作簿里一共有几笔销售？'
                 WHEN 'py.dict' THEN '怎样让几种写法指向同一个字段？'
                 WHEN 'py.rename' THEN '为什么合计只有 200 元？'
                 WHEN 'py.select' THEN '表头一样，顺序不同怎么办？'
                 WHEN 'py.concat' THEN '怎样把每家店的明细接在一起？'
                 WHEN 'py.check' THEN '合计对了，门店也对吗？'
                 WHEN 'py.export' THEN '再运行一遍，会把结果也加进去吗？' END END,m.body),
           (m.created_at AT TIME ZONE :zone)::date,m.created_at,ARRAY[g.public_id],ARRAY[n.topic_code],
           jsonb_build_object('material',m.history_material,'node_id',n.id,'node_goal',g.public_id,
             'exercise',m.exercise_code,'edition',m.edition,'record',r.public_id)
    FROM node_notes m JOIN active_goals g ON m.goal_id=g.id
    JOIN route_nodes n ON (n.user_id,n.goal_id,n.id)=(m.user_id,m.goal_id,m.node_id)
    LEFT JOIN records r ON r.id=m.record_id
    WHERE m.user_id=:uid AND m.deleted_at IS NULL AND NOT n.removed
    UNION ALL
    SELECT 'difficulty',d.id::text,'difficulty',coalesce(t.title,r.caption,'学习问题'),
           concat_ws(chr(10),d.description,d.resolution,
            (SELECT string_agg(concat_ws(' · ',a.action,a.result),chr(10) ORDER BY a.created_at,a.id)
                FROM difficulty_actions a WHERE a.user_id=:uid AND a.difficulty_id=d.id)),
           coalesce(r.local_day,(d.created_at AT TIME ZONE :zone)::date),d.created_at,
           coalesce(r.gids,ARRAY(SELECT g.public_id FROM task_goals l JOIN active_goals g ON l.goal_id=g.id
                     WHERE l.user_id=:uid AND l.task_id=d.task_id AND NOT l.removed)),
           array_remove(array_append(coalesce(r.codes,ARRAY[]::text[]),coalesce(d.topic_code,t.topic_code)),NULL),
           jsonb_build_object('material',r.history_material,'item_id',coalesce(d.item_code,r.item_code),
             'record',r.public_id,'node_id',r.route_node_id,
             'node_goal',(SELECT g.public_id FROM active_goals g WHERE g.id=r.route_goal_id))
    FROM difficulties d LEFT JOIN tasks t ON (t.user_id,t.id)=(d.user_id,d.task_id)
    LEFT JOIN records r ON r.id=d.record_id OR (d.record_id IS NULL AND r.session_id=d.session_id)
    WHERE d.user_id=:uid AND {VISIBLE_SOURCE} AND (d.record_id IS NULL OR r.id IS NOT NULL)
    UNION ALL
    SELECT 'outcome',o.id::text,'outcome',o.title,concat_ws(chr(10),o.description,o.url,o.checklist,o.script_location),
           o.local_day,o.created_at,array_remove(ARRAY[g.public_id],NULL),o.topic_ids,
           jsonb_build_object('goal_state',g.state)
    FROM outcomes o LEFT JOIN active_goals g ON g.id=o.goal_id
    WHERE o.user_id=:uid AND o.deleted_at IS NULL AND (o.goal_id IS NULL OR g.id IS NOT NULL)
    UNION ALL
    SELECT 'use',u.id::text,'use',concat_ws(' · ',g.title,'再次使用'),
           concat_ws(chr(10),u.text,u.url,u.checklist,u.script_location),
           u.local_day,u.created_at,ARRAY[g.public_id],coalesce(o.topic_ids,ARRAY[]::text[]),
           jsonb_build_object('outcome',o.id)
    FROM goal_uses u JOIN active_goals g ON g.id=u.goal_id
    LEFT JOIN outcomes o ON o.user_id=:uid AND o.id=u.outcome_id AND o.goal_id=u.goal_id AND o.deleted_at IS NULL
    WHERE u.user_id=:uid AND u.deleted_at IS NULL
    UNION ALL
    SELECT 'browse',e.id::text,'browse',v.title,m.title,
           (e.opened_at AT TIME ZONE :zone)::date,e.opened_at,array_remove(ARRAY[g.public_id],NULL),
           ARRAY(SELECT l.topic_code FROM item_topics l JOIN active_topics t ON t.code=l.topic_code
                 WHERE l.item_code=e.item_code),
           jsonb_build_object('resource_id',m.code,'item_id',e.item_code,
               'origin',e.origin,'expires_at',e.expires_at,'version',e.material_version)
    FROM visible_events v JOIN browsing_events e ON e.user_id=:uid AND e.id=v.id
    JOIN resource_items i ON i.code=e.item_code JOIN relevant_materials m ON m.code=i.resource_code
    LEFT JOIN active_goals g ON e.goal_id=g.id
    WHERE e.goal_id IS NULL OR g.id IS NOT NULL
    UNION ALL
    SELECT 'goal',g.public_id::text,'goal',g.title,g.criteria,
           (g.created_at AT TIME ZONE :zone)::date,g.created_at,ARRAY[g.public_id],
           ARRAY(SELECT n.topic_code FROM route_nodes n WHERE n.user_id=:uid AND n.goal_id=g.id AND NOT n.removed),
           jsonb_build_object('goal_state',g.state)
    FROM active_goals g WHERE :catalog
    UNION ALL
    SELECT 'topic',t.code,'topic',t.name,t.description,NULL,NULL,ARRAY[]::uuid[],ARRAY[t.code],NULL
    FROM active_topics t WHERE :catalog
    UNION ALL
    SELECT 'resource',m.code,'resource',m.title,concat_ws(chr(10),m.author,m.source,
            (SELECT string_agg(concat_ws(' · ',i.title,i.location),chr(10) ORDER BY i.position)
                FROM resource_items i WHERE i.resource_code=m.code AND i.active)),
           NULL,NULL,
           ARRAY(SELECT DISTINCT g.public_id FROM route_nodes n JOIN active_goals g ON g.id=n.goal_id
              JOIN resource_items i ON i.code=n.item_code AND i.active
              WHERE n.user_id=:uid AND NOT n.removed AND i.resource_code=m.code),
           ARRAY(SELECT DISTINCT it.topic_code FROM item_topics it JOIN resource_items i ON i.code=it.item_code
               JOIN active_topics t ON t.code=it.topic_code WHERE i.resource_code=m.code AND i.active),NULL
    FROM relevant_materials m WHERE :catalog
), eligible AS MATERIALIZED (
    SELECT d.*,source||'~'||identity AS key
    FROM docs d
    WHERE (CAST(:goal AS uuid) IS NULL OR :goal=ANY(goals))
      AND (CAST(:start AS date) IS NULL OR d.day>=:start)
      AND (CAST(:end AS date) IS NULL OR d.day<=:end)
      AND (:kind='all' OR :kind=kind OR (:kind='journal' AND source='journal')
           OR (:kind='note' AND (kind IN ('solution','method','correction') OR extra->>'note'='true'))
           OR (:kind='bookmark' AND kind='exercise')
           OR (:kind='solution' AND kind='method'))
      AND (:q='' OR strpos(lower(concat_ws(' ',title,body,extra->'material'->>'resource_title',
                       extra->'material'->>'title',extra->'material'->>'location')),lower(:q))>0)
), matching AS MATERIALIZED (
    SELECT * FROM eligible d WHERE (CAST(:topic AS text) IS NULL OR :topic=ANY(d.topics))
        AND (CAST(:item AS text) IS NULL OR d.key=:item)
), totals AS (SELECT count(*) AS total FROM matching)
"""

# Date, goals and a non-empty query are applied before slicing. A deleted last
# page falls back to its immediate predecessor, never to a broader scope.
_RESULTS = """
SELECT total,
       least(:page,greatest(1,ceil(total/20.0)))::int AS page,
       statement_timestamp() AS checked_at,
       (SELECT min(CAST(extra->>'expires_at' AS timestamptz)) FROM eligible WHERE source='browse') AS expires,
       coalesce((
         SELECT jsonb_agg(to_jsonb(c)) FROM (
            SELECT key,identity AS id,source,kind,title,day,at_time,goals,topics,extra,
              CASE WHEN :detail AND source='record' THEN (
                SELECT jsonb_agg(jsonb_build_object('key',a.source||'~'||a.identity,
                  'kind',a.kind,'title',a.title,'day',a.day) ORDER BY a.day,a.identity)
                FROM docs a WHERE (a.extra->>'record'=matching.identity OR
                  jsonb_exists(a.extra->'records',matching.identity))
                AND (CAST(:goal AS uuid) IS NULL OR :goal=ANY(a.goals))
              ) END AS related,
              CASE WHEN :detail THEN body
                   ELSE substring(body FROM greatest(1,strpos(lower(body),lower(:q))-36) FOR 200) END AS body
            FROM matching ORDER BY day DESC NULLS LAST,at_time DESC NULLS LAST,key
            LIMIT 20 OFFSET (SELECT (least(:page,greatest(1,ceil(total/20.0)))-1)*20 FROM totals)
         ) c
       ),'[]'::jsonb) AS items,
       CASE WHEN :facets THEN (
         SELECT jsonb_object_agg(code,counts) FROM (
           SELECT code,jsonb_build_object(
              'total',count(*),'record',count(*) FILTER (WHERE kind='record'),
              'note',count(*) FILTER (WHERE kind IN ('note','solution','method','correction') OR extra->>'note'='true'),
              'bookmark',count(*) FILTER (WHERE kind IN ('bookmark','exercise')),
              'outcome',count(*) FILTER (WHERE kind='outcome')) AS counts
           FROM eligible CROSS JOIN LATERAL (SELECT DISTINCT unnest(topics) AS code) t
           WHERE source NOT IN ('goal','resource','topic') AND code IS NOT NULL GROUP BY code
         ) counts
       ) END AS facets
FROM totals
"""


@router.post("/history/search")
def search(body: Search, request: Request, db: Database, current: Current) -> Result[dict]:
    uid = current.user_id
    if body.start and body.end and body.start > body.end:
        raise Problem(422, "INVALID_RANGE", "开始日期不能晚于结束日期，请重新选择。")
    if body.goal_id and not db.scalar(
        text("""
        SELECT 1 FROM goals WHERE user_id=:uid AND public_id=:goal AND state<>'trashed' AND deleted_at IS NULL
    """),
        {"uid": uid, "goal": body.goal_id},
    ):
        raise Problem(404, "NOT_FOUND", "找不到指定目标，请核对筛选条件。")
    if body.topic_id and not db.scalar(
        text("""
        SELECT 1 FROM topics t JOIN learning_domains d ON d.code=t.domain_id
        WHERE t.active AND d.active AND t.code=:t
    """),
        {"t": body.topic_id},
    ):
        raise Problem(404, "NOT_FOUND", "找不到指定知识点，请核对筛选条件。")
    zone = db.scalar(text("SELECT timezone FROM users WHERE id=:uid"), {"uid": uid})
    q = body.q.strip()
    catalog = bool(
        q
        or body.kind in ("goal", "resource", "topic")
        or body.item
        and body.item.split("~")[0] in ("goal", "resource", "topic")
    )
    result = dict(
        db.execute(
            text(_DOCUMENTS + _RESULTS),
            {
                "uid": uid,
                "q": q,
                "goal": body.goal_id,
                "start": body.start,
                "end": body.end,
                "topic": body.topic_id,
                "kind": body.kind,
                "item": body.item,
                "page": body.page,
                "detail": body.item is not None,
                "zone": zone,
                "catalog": catalog,
                "facets": body.facets,
            },
        )
        .mappings()
        .one()
    )
    if body.item and not result["items"]:
        raise Problem(404, "NOT_FOUND", "这条内容已失效或暂不可见。")
    return Result(data=result, trace_id=request.state.trace_id)
