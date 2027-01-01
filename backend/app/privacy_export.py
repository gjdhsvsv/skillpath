"""Build a portable ZIP from a single PostgreSQL statement snapshot, without temporary files."""

import csv
import io
import json
from datetime import date, timedelta
from typing import Literal, Self
from urllib.parse import urlsplit, urlunsplit
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    field_validator,
    model_validator,
)
from sqlalchemy import Connection, text

from app.difficulty_sources import VISIBLE_SOURCE

Category = Literal[
    "profile",
    "goals",
    "routes",
    "tasks",
    "sessions",
    "records",
    "journals",
    "notes",
    "reports",
    "outcomes",
    "uses",
    "knowledge",
    "resources",
    "calendar",
    "difficulties",
    "learning_items",
    "browsing",
    "material_feedback",
]


class Export(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    current_password: SecretStr = Field(min_length=1, max_length=256, repr=False, exclude=True)
    categories: list[Category] = Field(min_length=1, max_length=18)
    start_day: date | None = None
    end_day: date | None = None
    include_conversations: StrictBool = False

    @field_validator("start_day", "end_day", mode="before")
    @classmethod
    def day(cls, value: object) -> object:
        if value is not None and (
            not isinstance(value, str) or len(value) != 10 or value[4:5] != "-"
        ):
            raise ValueError("请使用年、月、日。")
        return value

    @model_validator(mode="after")
    def valid(self) -> Self:
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("请勿重复选择类别。")
        if self.start_day and self.end_day and self.end_day <= self.start_day:
            raise ValueError("结束日必须晚于开始日。")
        return self


# No whole business row is serialized. The projection is the data portability contract.
# The predicates on resource ownership also protect against stale or invalid item links.
_BASE = """
    WITH owner AS (
        SELECT id,public_id,username,timezone FROM users WHERE id=:uid AND status='active'
    ), goals_visible AS (
        SELECT id,public_id,created_at FROM goals WHERE user_id=:uid AND deleted_at IS NULL
    ), records_visible AS (
        SELECT id,public_id,local_day,session_id FROM study_records WHERE user_id=:uid AND deleted_at IS NULL
    ), items_visible AS (
        SELECT i.code,i.resource_code FROM resource_items i JOIN resources m ON m.code=i.resource_code
        WHERE m.owner_id=:uid OR (m.owner_id IS NULL AND m.status='published' AND i.active)
    )
"""


def _period(day: str) -> str:
    return f"""(CAST(:start AS date) IS NULL OR ({day})>=:start)
            AND (CAST(:end AS date) IS NULL OR ({day})<:end)"""


def _local(column: str) -> str:
    return _period(f"({column} AT TIME ZONE (SELECT timezone FROM owner))::date")


def _writing(kind: str) -> str:
    return f"""
        SELECT j.id,j.title,j.local_day,j.body,j.source,
               ARRAY(SELECT r.public_id FROM journal_records a JOIN records_visible r ON r.id=a.record_id
                      WHERE a.user_id=:uid AND a.journal_id=j.id ORDER BY r.public_id) AS record_ids
          FROM journals j WHERE j.user_id=:uid AND j.deleted_at IS NULL AND j.kind='{kind}'
           AND {_period("j.local_day")} ORDER BY j.local_day,j.id
    """


_TASKS = (
    "id",
    "title",
    "state",
    "estimated_min",
    "completed_at",
    "topic_id",
    "item_id",
    "goal_ids",
)
_SESSIONS = (
    "id",
    "task_id",
    "title",
    "state",
    "started_at",
    "ended_at",
    "elapsed_sec",
    "position",
    "item_id",
)
_MANUAL = (
    "background",
    "major",
    "foundation",
    "long_term_goal",
    "preferred_language",
    "media_types",
    "free_only",
    "session_min",
)
# History groups a difficulty with its final activity, even if reported mid-session.
# Keep record_id null when the original link was only to a session.
_DIFFICULTY_DAY = """coalesce(r.local_day,s.local_day,
    (d.created_at AT TIME ZONE (SELECT timezone FROM owner))::date)"""
_QUERIES = {
    "material_feedback": f"""
        SELECT resource_code AS resource_id,resource_version,helpful,created_at
          FROM s1_material_feedback WHERE user_id=:uid AND {_local("created_at")}
          ORDER BY created_at,id
    """,
    "learning_items": f"""
        SELECT a.id,a.kind,g.public_id AS goal_id,a.node_id,n.topic_code AS topic_id,
               a.body AS text,a.at,a.updated_at,CAST(NULL AS text) AS case_id,a.exercise_code,a.edition,
               r.public_id AS record_id,CASE WHEN a.history_material->>'personal'='false' THEN a.history_material END AS history_material
          FROM (
            SELECT id,kind,goal_id,node_id,body,created_at AS at,updated_at,exercise_code,edition,record_id,history_material FROM node_notes
            WHERE user_id=:uid AND deleted_at IS NULL
            UNION ALL
            SELECT id,'position',goal_id,node_id,position,updated_at,updated_at,NULL,NULL,NULL,NULL FROM goal_resumes
            WHERE user_id=:uid AND deleted_at IS NULL
          ) a JOIN goals_visible g ON g.id=a.goal_id
          JOIN route_nodes n ON n.user_id=:uid AND n.id=a.node_id AND NOT n.removed
          LEFT JOIN records_visible r ON r.id=a.record_id
         WHERE {_local("a.at")}
        UNION ALL
        SELECT NULL,'revisit',NULL,NULL,topic_code,NULL,created_at,NULL,NULL,NULL,NULL,NULL,NULL
          FROM s1_topic_marks WHERE user_id=:uid AND {_local("created_at")}
        UNION ALL
        SELECT CAST(f->>'id' AS uuid),'case_favorite',NULL,NULL,NULL,NULL,
               CAST(f->>'at' AS timestamptz),NULL,f->>'code',NULL,NULL,NULL,NULL
          FROM discovery_state d CROSS JOIN LATERAL jsonb_array_elements(d.favorites) f
         WHERE d.user_id=:uid AND {_local("CAST(f->>'at' AS timestamptz)")}
        ORDER BY at,id
    """,
    "browsing": f"""
        SELECT e.id,e.item_code AS item_id,e.material_version,e.opened_at,e.expires_at,
               e.origin,g.public_id AS goal_id
          FROM browsing_events e JOIN items_visible i ON i.code=e.item_code
          JOIN resource_items ri ON ri.code=i.code JOIN resources r ON r.code=i.resource_code
          LEFT JOIN goals_visible g ON g.id=e.goal_id
         WHERE e.user_id=:uid AND e.expires_at>statement_timestamp() AND ri.active AND r.status='published'
           AND r.version=e.material_version AND r.checked_on IS NOT NULL
           AND (e.goal_id IS NULL OR g.id IS NOT NULL)
           AND NOT EXISTS(SELECT FROM browsing_preferences WHERE user_id=:uid AND NOT enabled)
           AND {_local("e.opened_at")} ORDER BY e.opened_at,e.id
    """,
    "profile": """
        SELECT u.public_id AS id,u.username,u.timezone,
               (SELECT coalesce(jsonb_object_agg(field,value),'{}')
                  FROM jsonb_each(p.manual) AS f(field,value) WHERE field=ANY(:fields)) AS manual,
               coalesce(p.disabled_inferences,'{}') AS disabled_inferences,
               coalesce((SELECT jsonb_agg(jsonb_build_object(
                          'field',s.preference_key,'value',s.proposed_value,
                          'source',s.source,'decision',s.state,'decided_at',s.decided_at)
                          ORDER BY s.preference_key)
                   FROM profile_suggestions s WHERE s.user_id=u.id
                     AND s.state IN ('accepted','edited')
                     AND NOT (s.preference_key=ANY(coalesce(p.disabled_inferences,'{}')))
                     AND NOT (coalesce(p.manual,'{}') ? s.preference_key)),'[]') AS confirmed_preferences
          FROM owner u LEFT JOIN learner_profiles p ON p.user_id=u.id
    """,
    "goals": f"""
        SELECT g.public_id AS id,g.title,g.kind,g.state,g.domain_id,g.criteria,g.experience,
               g.priority,g.deadline,g.created_at,g.achieved_at,g.template_code AS template_id
          FROM goals g WHERE g.user_id=:uid AND g.deleted_at IS NULL AND {_local("g.created_at")}
          ORDER BY g.created_at,g.public_id
    """,
    "routes": f"""
        SELECT g.public_id AS goal_id,s.ordinal,s.title,s.milestone,m.code AS resource_id,
            (SELECT jsonb_agg(jsonb_build_object(
                'node_id',n.id,'topic_id',n.topic_code,'ordinal',n.ordinal,'checked',p.completed,
                'decision',n.checked,'needs_review',p.needs_review,'skipped',n.skipped,
                'item_id',i.code,'material_version',n.material_version,
                'history_basis',n.history_basis,'history_ordinal',n.history_ordinal,
                'history_material',CASE WHEN n.history_material->>'personal'='false' THEN n.history_material END,
                'before_ids',ARRAY(SELECT e.before_id FROM route_edges e WHERE e.user_id=:uid
                                   AND e.after_id=n.id ORDER BY e.before_id)) ORDER BY n.ordinal)
               FROM route_nodes n JOIN s1_rollout f ON f.user_id=n.user_id
               JOIN route_task_progress() p ON p.node_id=n.id
               LEFT JOIN items_visible i ON i.code=n.item_code
              WHERE n.user_id=:uid AND n.goal_id=g.id AND n.stage_id=s.id AND NOT n.removed) AS nodes,
            coalesce((SELECT jsonb_agg(jsonb_build_object('id',t.public_id,'ordinal',a.ordinal,
                         'skipped',a.skipped,'topic_id',t.topic_code) ORDER BY a.ordinal,t.public_id)
                        FROM task_goals a JOIN tasks t ON (t.user_id,t.id)=(a.user_id,a.task_id)
                       WHERE a.user_id=:uid AND a.goal_id=g.id AND a.stage_id=s.id AND NOT a.removed),
                       '[]') AS tasks
          FROM goals_visible g JOIN stages s ON s.goal_id=g.id AND s.user_id=:uid
          LEFT JOIN resources m ON m.code=s.primary_resource_code AND
              (m.owner_id=:uid OR (m.owner_id IS NULL AND m.status='published'))
         WHERE {_local("g.created_at")} ORDER BY g.public_id,s.ordinal
    """,
    "tasks": f"""
        SELECT t.public_id AS id,t.title,t.state,t.estimated_min,t.completed_at,
               t.topic_code AS topic_id,i.code AS item_id,l.goal_ids
          FROM tasks t LEFT JOIN items_visible i ON i.code=t.item_code
          CROSS JOIN LATERAL (
            SELECT min(g.created_at) AS started,array_agg(g.public_id ORDER BY g.public_id) AS goal_ids
             FROM task_goals a JOIN goals_visible g ON a.goal_id=g.id
             WHERE a.user_id=:uid AND a.task_id=t.id AND NOT a.removed
          ) l WHERE t.user_id=:uid AND l.started IS NOT NULL
            AND {_local("coalesce(t.completed_at,l.started)")} ORDER BY t.public_id
    """,
    "sessions": f"""
        SELECT s.id,t.public_id AS task_id,s.title,s.state,s.started_at,s.ended_at,s.elapsed_sec,
               s.position,i.code AS item_id,
               CASE WHEN s.history_material->>'personal'='false' THEN s.history_material END AS history_material
          FROM study_sessions s JOIN tasks t ON (t.user_id,t.id)=(s.user_id,s.task_id)
          LEFT JOIN items_visible i ON i.code=s.item_code
         WHERE s.user_id=:uid AND {_local("s.started_at")}
           AND NOT EXISTS (SELECT FROM study_records r WHERE r.user_id=:uid AND r.session_id=s.id
                            AND r.deleted_at IS NOT NULL)
         ORDER BY s.started_at,s.id
    """,
    "records": f"""
        SELECT r.public_id AS id,r.local_day,r.occurred_at,coalesce(r.title,t.title) AS title,
               r.source,r.duration_sec,r.duration_mode,r.position,r.result,r.remaining_min,r.feeling,
               r.note,r.session_id,t.public_id AS task_id,i.code AS item_id,
               CASE WHEN r.history_material->>'personal'='false' THEN r.history_material END AS history_material,
               (SELECT r.route_node_id FROM goals_visible v WHERE v.id=r.route_goal_id) AS node_id,
               ARRAY(SELECT g.public_id FROM record_goals a JOIN goals_visible g ON g.id=a.goal_id
                     WHERE a.user_id=:uid AND a.record_id=r.id ORDER BY g.public_id) AS goal_ids,
               ARRAY(SELECT a.topic_code FROM record_topics a WHERE a.user_id=:uid AND a.record_id=r.id
                     ORDER BY a.topic_code) AS topic_ids
          FROM study_records r LEFT JOIN tasks t ON (t.user_id,t.id)=(r.user_id,r.task_id)
          LEFT JOIN items_visible i ON i.code=r.item_code
         WHERE r.user_id=:uid AND r.deleted_at IS NULL AND {_period("r.local_day")}
         ORDER BY r.occurred_at,r.public_id
    """,
    "journals": _writing("journal"),
    "notes": _writing("note"),
    "reports": _writing("summary"),
    "outcomes": f"""
        SELECT o.id,o.title,o.kind,o.origin,o.local_day,o.topic_ids,o.archived,o.url,
               o.version,o.checklist,o.script_location,o.created_at,
               (SELECT jsonb_agg(CASE WHEN snapshot->>'origin'='reference' THEN snapshot-'description'
                                  ELSE snapshot END ORDER BY version)
                  FROM outcome_editions WHERE user_id=:uid AND outcome_id=o.id AND version<o.version
                    AND {_period("CAST(snapshot->>'local_day' AS date)")}) AS editions,
               CASE WHEN o.origin='self' THEN o.description END AS description,g.public_id AS goal_id
          FROM outcomes o LEFT JOIN goals_visible g ON g.id=o.goal_id
         WHERE o.user_id=:uid AND o.deleted_at IS NULL AND {_period("o.local_day")}
         ORDER BY o.local_day,o.id
    """,
    "uses": f"""
        SELECT u.id,g.public_id AS goal_id,u.local_day,u.created_at,u.text,u.url,u.checklist,u.script_location,
               a.id AS outcome_id, CASE WHEN a.id IS NOT NULL THEN u.outcome_version END AS outcome_version,
               b.id AS new_outcome_id
          FROM goal_uses u JOIN goals_visible g ON g.id=u.goal_id
          LEFT JOIN outcomes a ON (a.user_id,a.id,a.goal_id)=(u.user_id,u.outcome_id,u.goal_id) AND a.deleted_at IS NULL
          LEFT JOIN outcomes b ON (b.user_id,b.id,b.goal_id)=(u.user_id,u.new_outcome_id,u.goal_id) AND b.deleted_at IS NULL
         WHERE u.user_id=:uid AND u.deleted_at IS NULL AND {_period("u.local_day")}
         ORDER BY u.local_day,u.created_at,u.id
    """,
    "knowledge": f"""
        SELECT coalesce(k.topic_code,h.topic_code) AS topic_id,k.level,k.needs_review,
               EXISTS(SELECT FROM s1_rollout WHERE user_id=:uid) AS historical_only,
               k.review_requested,k.updated_at,coalesce(h.evidence,'[]') AS evidence
          FROM (SELECT topic_code,level,needs_review,review_requested,updated_at
                  FROM knowledge_status WHERE user_id=:uid AND {_local("updated_at")}) k
          FULL JOIN (
              SELECT e.topic_code,jsonb_agg(jsonb_build_object('level',e.level,'reason',e.reason,
                  'created_at',e.created_at,'record_ids',ARRAY(SELECT r.public_id FROM records_visible r
                        WHERE r.public_id=ANY(e.evidence_refs) ORDER BY r.public_id))
                  ORDER BY e.created_at,e.id) AS evidence
                FROM knowledge_evidence e WHERE e.user_id=:uid AND {_local("e.created_at")}
               GROUP BY e.topic_code
          ) h ON h.topic_code=k.topic_code ORDER BY topic_id
    """,
    "resources": f"""
        SELECT m.code AS id,m.title,m.kind,m.url,m.author,m.language,
               CASE WHEN m.owner_id IS NULL THEN 'public' ELSE 'private' END AS scope
          FROM resources m WHERE (m.owner_id=:uid OR (m.owner_id IS NULL AND m.status='published' AND (
            EXISTS (SELECT FROM stages a JOIN goals_visible g ON g.id=a.goal_id
                    WHERE a.user_id=:uid AND a.primary_resource_code=m.code)
            OR EXISTS (SELECT FROM items_visible i WHERE i.resource_code=m.code AND (
                EXISTS (SELECT FROM study_records r WHERE r.user_id=:uid AND r.deleted_at IS NULL
                        AND r.item_code=i.code)
                OR EXISTS (SELECT FROM library_positions p WHERE p.user_id=:uid AND p.item_code=i.code)
                OR EXISTS (SELECT FROM tasks t WHERE t.user_id=:uid AND t.item_code=i.code)))
          ))) AND {_period("m.checked_on")} ORDER BY m.code
    """,
    "calendar": f"""
        SELECT p.id,p.week_start,p.version_no,p.status,p.mode,p.available_min,p.scheduled_min,
            coalesce((SELECT jsonb_agg(jsonb_build_object('task_id',t.public_id,'day',a.day,
                'start_min',a.start_min,'minutes',a.minutes,'locked',a.locked,'order',a.list_order)
                ORDER BY a.day,a.start_min,a.list_order,a.entry_id)
               FROM plan_entries a JOIN tasks t ON (t.id,t.user_id)=(a.task_id,a.user_id)
              WHERE a.user_id=:uid AND a.plan_id=p.id),'[]') AS entries
          FROM weekly_plans p WHERE p.user_id=:uid AND p.status IN ('current','history')
           AND {_period("p.week_start")} ORDER BY p.week_start,p.version_no
    """,
    "difficulties": f"""
        SELECT d.id,r.public_id AS record_id,d.category,d.categories,d.description,d.state,
               d.resolution,d.topic_code AS topic_id,d.created_at,{_DIFFICULTY_DAY} AS local_day
          FROM difficulties d LEFT JOIN records_visible r ON r.id=d.record_id
          LEFT JOIN records_visible s ON d.record_id IS NULL AND s.session_id=d.session_id
         WHERE d.user_id=:uid AND (d.record_id IS NULL OR r.id IS NOT NULL) AND {VISIBLE_SOURCE}
           AND {_period(_DIFFICULTY_DAY)} ORDER BY d.created_at,d.id
    """,
}


def _link(value: str | None) -> str | None:
    # Never include embedded credentials, query tokens or fragments in link metadata.
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
            return None
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return None


def _cell(value: object) -> object:
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        or value.startswith(("\r", "\n", "\t"))
    ):
        return "'" + value
    return value


def _csv(columns: tuple[str, ...], rows: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row[k]) for k in columns])
    return stream.getvalue().encode("utf-8-sig")


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


_README = """# SkillPath 个人数据

请妥善保管这个压缩包，其中可能含有你的私人学习内容。
manifest.json 列出格式版本、筛选条件、各类数量和文件路径。数据文件使用 UTF-8 编码。
标识用于关联不同文件。关联对象可能未在本次选择的范围内。空白时长表示未知。
结果为 null 表示未选择完成结果。historical_only 为 true 时，知识判断只保留历史含义。
学习位置、个人收藏、步骤笔记和想再看按保存日导出。浏览按实际打开日，仅导出未停记、未删除、未到期的可见条目。
学习条目中的 case_favorite 为主动收藏的探索案例，case_id 对应案例标识。探索草稿不在导出范围内。

页面所选日期按账号时区计算，包含首尾两天。清单中的 start_day 和 end_day_inclusive 分别表示所选起止日。
为兼容原接口，end_day 保留为不包含的次日上界。没有选择的边界为空。档案为当前快照。
计时记录按本地结算日，补录按指定日。困难按关联记录的学习日，没有记录时按提交日。
目标和路线按目标创建日，任务按完成日或最早关联目标创建日，学习会话按开始日，
计划按周一，资料按核实日，知识判断按更新日，知识依据按记录日，其他学习内容按学习日期筛选。
如果知识点只有历史依据落在所选日期内，当前判断留空。再次使用按本人指定的使用日筛选，另存的新成果按登记日筛选。
任务与学习会话为 CSV。可能触发表格公式的文本加了前置单引号。
日志、笔记及已有总结以 Markdown 保存。其他结构化数据为 JSON。

回收站、草稿、登录凭据、登录会话、后台作业和安全审计均未导出。
草稿包括目标草稿、探索草稿、练习解法与订正草稿及其他编辑草稿。
第三方内容只附引用信息，链接省略查询参数与片段。当前版本没有独立保存的对话。
"""


def archive(db: Connection, uid: int, body: Export) -> bytes:
    parts = [
        f"SELECT '{category}' AS category,to_jsonb(entry) AS payload FROM ({_QUERIES[category]}) entry"
        for category in body.categories
    ]
    parts.append(
        "SELECT '_meta',jsonb_build_object('timezone',timezone,'at',statement_timestamp()) FROM owner"
    )
    data: dict[str, list[dict]] = {category: [] for category in body.categories}
    metadata: dict = {}
    for row in db.execute(
        text(_BASE + " UNION ALL ".join(parts)),
        {
            "uid": uid,
            "start": body.start_day,
            "end": body.end_day,
            "fields": list(_MANUAL),
        },
    ):
        if row.category == "_meta":
            metadata = row.payload
        else:
            item = row.payload
            if row.category == "learning_items" and item.get("case_id") is None:
                item.pop("case_id", None)
            if row.category == "learning_items" and item.get("exercise_code") is None:
                item.pop("exercise_code", None)
                item.pop("edition", None)
            for key in (
                ("history_material", "record_id") if row.category == "learning_items" else ()
            ):
                if item.get(key) is None:
                    item.pop(key, None)
            if row.category == "outcomes":
                for edition in item.get("editions") or []:
                    edition["url"] = _link(edition.get("url"))
            if "url" in item:
                item["url"] = _link(item["url"])
            data[row.category].append(item)
    if body.include_conversations:
        data["conversations"] = []
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as package:
        package.writestr("README.md", _README)
        for category, rows in data.items():
            if category in ("tasks", "sessions"):
                package.writestr(
                    category + ".csv", _csv(_TASKS if category == "tasks" else _SESSIONS, rows)
                )
            elif category in ("journals", "notes", "reports"):
                for row in rows:
                    path = f"{category}/{row['local_day']}-{row['id']}.md"
                    title = row["title"] or row["local_day"]
                    package.writestr(
                        path, f"# {title}\n\n{row['local_day']}\n\n{row.pop('body')}\n"
                    )
                    row["path"] = path
                package.writestr(category + "/index.json", _json(rows))
            else:
                package.writestr(
                    category + ".json", _json(rows[0] if category == "profile" else rows)
                )
        package.writestr(
            "manifest.json",
            _json(
                {
                    "format_version": "1.0",
                    "timezone": metadata["timezone"],
                    "generated_at": metadata["at"],
                    "categories": body.categories,
                    "include_conversations": body.include_conversations,
                    "start_day": body.start_day.isoformat() if body.start_day else None,
                    "end_day": body.end_day.isoformat() if body.end_day else None,
                    "end_day_inclusive": (
                        (body.end_day - timedelta(days=1)).isoformat()
                        if body.end_day and body.end_day > date.min
                        else None
                    ),
                    "end_exclusive": True,
                    "counts": {key: len(rows) for key, rows in data.items()},
                    "files": [*package.namelist(), "manifest.json"],
                }
            ),
        )
    return buffer.getvalue()
