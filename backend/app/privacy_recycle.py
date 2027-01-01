"""Owner-scoped recovery. The HTTP and local maintenance paths share the same erasure code."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, text

from app.difficulty_sources import invalidate_reviews
from app.http import Problem

Kind = Literal["goal", "journal", "note", "summary", "record", "outcome", "use"]
# Only these constants can become table names and predicates. Values are always bound.
_TABLES = {
    "goal": ("goals", "public_id"),
    "record": ("study_records", "public_id"),
    "journal": ("journals", "id"),
    "note": ("journals", "id"),
    "summary": ("journals", "id"),
    "outcome": ("outcomes", "id"),
    "use": ("goal_uses", "id"),
}
_LABELS = {
    "goal": "目标",
    "record": "学习记录",
    "journal": "日志",
    "note": "笔记",
    "summary": "总结",
    "outcome": "成果",
    "use": "使用经历",
}
_SCOPE = {
    "goal": "归档会保留历史。移入回收站后停止安排，恢复后需重新预览。彻底删除会清除目标下的使用经历并解除目标关联，独立记录、共享任务、知识判断和成果保留。",
    "record": "移入回收站后不再计入统计。彻底删除会清除对应会话、困难和引用，独立复习记录保留。失去依据的判断需要复核。",
    "journal": "彻底删除会清除原文、编辑草稿、提取候选和日志关联，已确认的学习记录保留。",
    "note": "彻底删除会清除笔记正文和编辑草稿，已确认的学习记录保留。",
    "summary": "彻底删除会清除这份总结，原始学习记录保留。",
    "outcome": "彻底删除会清除成果、历史版本、链接及编辑草稿，解除使用经历的引用。另存的使用说明和其他成果保留。",
    "use": "彻底删除会清除这条使用经历，保留原目标、原成果及单独保存的新成果。",
}


class Item(BaseModel):
    kind: Kind
    id: UUID
    title: str
    version: int
    deleted_at: datetime | None
    expires_at: datetime | None
    expired: bool

    @property
    def etag(self) -> str:
        if self.kind == "goal":
            return f'"{self.id}.{self.version}"'
        prefix = "journal" if self.kind in ("note", "summary") else self.kind
        return f'"{prefix}-{self.id}-{self.version}"'


def missing() -> Problem:
    return Problem(404, "NOT_FOUND", "没有找到这项个人数据。")


def _select(kind: Kind) -> str:
    table, key = _TABLES[kind]
    subtype = f" AND o.kind='{kind}'" if table == "journals" else ""
    fallback = "'未命名" + _LABELS[kind] + "'"
    if kind == "record":
        fallback = """(SELECT t.title FROM tasks t
                        WHERE t.user_id=o.user_id AND t.id=o.task_id), '学习记录'"""
    title = "concat(o.local_day,' 再次使用')" if kind == "use" else f"coalesce(o.title,{fallback})"
    return f"""
        SELECT '{kind}' AS kind,o.{key} AS id,{title} AS title,
               o.version,o.deleted_at,o.deleted_at+interval '720 hours' AS expires_at,
               coalesce(o.deleted_at+interval '720 hours'<=clock_timestamp(),false) AS expired
          FROM {table} o WHERE o.user_id=:uid{subtype}
    """


def find(db: Connection, uid: int, kind: Kind, key: UUID, *, lock: bool = False) -> Item | None:
    column = _TABLES[kind][1]
    sql = _select(kind) + f" AND o.{column}=:key" + (" FOR UPDATE OF o" if lock else "")
    row = db.execute(text(sql), {"uid": uid, "key": key}).mappings().one_or_none()
    return Item.model_validate(row) if row else None


def recycled(
    db: Connection, uid: int, kind: Kind | None, limit: int, offset: int, *, due: bool = False
) -> list[Item]:
    kinds: tuple[Kind, ...] = ("goal", "record", "journal", "note", "summary", "outcome", "use")
    comparison = "<=" if due else ">"
    parts = [
        _select(k) + f" AND o.deleted_at {comparison} statement_timestamp()-interval '720 hours'"
        for k in kinds
        if kind is None or k == kind
    ]
    order = "expires_at" if due else "deleted_at DESC"
    sql = " UNION ALL ".join(parts) + f" ORDER BY {order},kind,id LIMIT :limit OFFSET :offset"
    return [
        Item.model_validate(r)
        for r in db.execute(text(sql), {"uid": uid, "limit": limit, "offset": offset}).mappings()
    ]


_GOAL_COUNTS = """
    WITH links AS (
        SELECT l.task_id FROM task_goals l WHERE l.user_id=:uid AND l.goal_id=o.id AND NOT l.removed
    )
    SELECT (SELECT count(*) FROM links) AS tasks,
        (SELECT count(*) FROM links l WHERE EXISTS (
            SELECT FROM task_goals a JOIN goals g ON (g.user_id,g.id)=(a.user_id,a.goal_id)
            WHERE a.user_id=:uid AND a.task_id=l.task_id AND a.goal_id<>o.id
              AND NOT a.removed AND g.deleted_at IS NULL)) AS shared_tasks,
        (SELECT count(*) FROM record_goals WHERE user_id=:uid AND goal_id=o.id) AS records,
        (SELECT count(*) FROM outcomes WHERE user_id=:uid AND goal_id=o.id) AS outcomes,
        (SELECT count(*) FROM goal_uses WHERE user_id=:uid AND goal_id=o.id) AS uses,
        (SELECT count(*) FROM goal_resources WHERE user_id=:uid AND goal_id=o.id) AS resources,
        (SELECT count(*) FROM practice_drafts WHERE user_id=:uid AND goal_id=o.id
            AND draft_id IS NOT NULL) AS practice_drafts,
        (SELECT count(DISTINCT plan_id) FROM plan_entries
             WHERE user_id=:uid AND task_id IN (SELECT task_id FROM links)) AS plans
"""
_RECORD_COUNTS = """
    SELECT (SELECT count(*) FROM record_goals WHERE user_id=:uid AND record_id=o.id) AS goals,
        (SELECT count(*) FROM practice_drafts WHERE user_id=:uid AND record_id=o.id) AS practice_drafts,
        (SELECT count(*) FROM journal_records WHERE user_id=:uid AND record_id=o.id) AS journals,
        (SELECT count(*) FROM difficulties WHERE user_id=:uid AND
          (record_id=o.id OR session_id=o.session_id)) AS difficulties,
        (SELECT count(*) FROM study_sessions s JOIN difficulties d
           ON d.user_id=s.user_id AND d.id=s.recommendation_id
          WHERE s.user_id=:uid AND (d.record_id=o.id OR d.session_id=o.session_id)
            AND s.state IN ('running','paused')) AS open_sessions,
        (SELECT count(*) FROM knowledge_evidence e WHERE e.user_id=:uid
          AND o.public_id=ANY(e.evidence_refs)) AS evidence,
        (SELECT count(DISTINCT e.topic_code) FROM knowledge_evidence e WHERE e.user_id=:uid
          AND o.public_id=ANY(e.evidence_refs) AND NOT EXISTS(SELECT FROM s1_rollout WHERE user_id=:uid)
          AND NOT EXISTS (
            SELECT FROM study_records v WHERE v.user_id=:uid AND v.id<>o.id
              AND v.deleted_at IS NULL AND v.public_id=ANY(e.evidence_refs))) AS review_topics,
        (SELECT count(*) FROM tasks t WHERE t.user_id=:uid AND t.id=o.task_id AND t.state='completed'
          AND o.source='session' AND o.scope_kind='task' AND o.result='completed'
          AND (NOT EXISTS(SELECT FROM s1_rollout WHERE user_id=:uid)
              OR NOT EXISTS(SELECT FROM route_nodes n WHERE n.user_id=:uid AND n.task_id=t.id)
              OR EXISTS(SELECT FROM route_nodes n WHERE n.user_id=:uid AND n.task_id=t.id
                  AND n.legacy_credit AND n.checked IS NULL AND NOT n.removed))
          AND o.recommendation_id IS NULL AND NOT EXISTS (
             SELECT FROM study_records v WHERE v.user_id=:uid AND v.task_id=t.id
                AND v.id<>o.id AND v.source='session' AND v.scope_kind='task' AND v.result='completed' AND v.recommendation_id IS NULL
                AND v.deleted_at IS NULL)) AS review_tasks
"""
_JOURNAL_COUNTS = """
    SELECT (SELECT count(*) FROM journal_records WHERE user_id=:uid AND journal_id=o.id) AS records,
        (SELECT count(*) FROM working_drafts WHERE user_id=:uid AND draft_key=o.id::text
            AND kind IN ('journal','note')) AS drafts
"""
_OUTCOME_COUNTS = """
    SELECT (SELECT count(*) FROM goals WHERE user_id=:uid AND id=o.goal_id) AS goals,
        (SELECT count(*) FROM goal_uses WHERE user_id=:uid AND o.id IN(outcome_id,new_outcome_id)) AS uses,
        (SELECT count(*) FROM outcome_editions WHERE user_id=:uid AND outcome_id=o.id) AS editions,
        (SELECT count(*) FROM working_drafts WHERE user_id=:uid AND kind='outcome'
             AND draft_key=o.id::text) AS drafts
"""


def counts(db: Connection, uid: int, item: Item) -> dict[str, int]:
    table, key = _TABLES[item.kind]
    query = {
        "goals": _GOAL_COUNTS,
        "study_records": _RECORD_COUNTS,
        "journals": _JOURNAL_COUNTS,
        "outcomes": _OUTCOME_COUNTS,
        "goal_uses": """SELECT 1 AS goals,
                         (SELECT count(*) FROM outcomes WHERE user_id=:uid AND deleted_at IS NULL
                            AND id IN(o.outcome_id,o.new_outcome_id)) AS outcomes""",
    }[table]
    result = (
        db.execute(
            text(f"""SELECT c.* FROM {table} o CROSS JOIN LATERAL ({query}) c
                  WHERE o.user_id=:uid AND o.{key}=:key AND o.version=:version"""),
            {"uid": uid, "key": item.id, "version": item.version},
        )
        .mappings()
        .one_or_none()
    )
    if not result:
        raise Problem(409, "SOURCE_CHANGED", "内容已变化，请重新核对。")
    return dict(result)


def impact(db: Connection, uid: int, item: Item) -> dict:
    linked = counts(db, uid, item)
    scope = _SCOPE[item.kind]
    if linked.get("practice_drafts"):
        if item.kind == "goal":
            scope += "彻底删除也会清除本目标下的练习草稿。草稿不在个人导出中，如需保留请先回到练习复制内容。"
        else:
            scope += "练习草稿会保留。彻底删除后需在草稿里解除关联或重新选择记录。"
    return {
        **item.model_dump(),
        "etag": item.etag,
        "counts": linked,
        "impact": scope,
        "retention_days": 30,
        "recoverable": item.deleted_at is not None and not item.expired,
    }


def restored(db: Connection, uid: int, item: Item) -> dict:
    linked = counts(db, uid, item)
    ok = [_LABELS[item.kind]]
    skipped: list[str] = []
    if item.kind == "goal":
        ok.append(f"原路线及仍有效的任务关联，共 {linked['tasks']} 项任务")
        if linked["practice_drafts"]:
            ok.append(f"练习草稿共 {linked['practice_drafts']} 份，可回到相应步骤继续查看。")
        skipped.append("旧周计划不会自动生效，请核对目标状态并重新预览。")
    elif item.kind == "record":
        ok.append("学习统计及有效的记录关联")
        skipped.append("不会重新结算会话或自动改写知识判断，请复核原有依据。")
    elif item.kind == "use":
        ok.append("保留原使用日期和登记时间，不会增加学习时长。")
    elif item.kind == "outcome":
        if not linked["goals"]:
            skipped.append("未关联目标或原目标已清理，成果单独保留。")
    else:
        ok.append(f"保留了 {linked['records']} 条学习记录关联")
    hidden = db.scalar(
        text(
            {
                "goal": """SELECT count(*) FROM record_goals a JOIN goals g
                       ON (a.user_id,a.goal_id)=(g.user_id,g.id)
                   JOIN study_records r ON (a.user_id,a.record_id)=(r.user_id,r.id)
                   WHERE a.user_id=:uid AND g.public_id=:key AND r.deleted_at IS NOT NULL""",
                "record": """SELECT count(*) FROM record_goals a JOIN goals g
                       ON (a.user_id,a.goal_id)=(g.user_id,g.id)
                   JOIN study_records r ON (a.user_id,a.record_id)=(r.user_id,r.id)
                   WHERE a.user_id=:uid AND r.public_id=:key AND g.deleted_at IS NOT NULL""",
                "outcome": """SELECT count(*) FROM outcomes a JOIN goals g
                       ON (a.user_id,a.goal_id)=(g.user_id,g.id)
                   WHERE a.user_id=:uid AND a.id=:key AND g.deleted_at IS NOT NULL""",
                "use": """SELECT count(*) FROM goal_uses u JOIN outcomes o ON o.user_id=u.user_id
                         AND o.id IN(u.outcome_id,u.new_outcome_id)
                         WHERE u.user_id=:uid AND u.id=:key AND o.deleted_at IS NOT NULL""",
            }.get(
                item.kind,
                """SELECT count(*) FROM journal_records a JOIN study_records r
           ON (a.user_id,a.record_id)=(r.user_id,r.id)
        WHERE a.user_id=:uid AND a.journal_id=:key AND r.deleted_at IS NOT NULL""",
            )
        ),
        {"uid": uid, "key": item.id},
    )
    if hidden:
        skipped.append(f"另有 {hidden} 项关联仍在回收站，未一并恢复。")
    return {
        "id": item.id,
        "kind": item.kind,
        "version": item.version,
        "restored": ok,
        "not_restored": skipped,
        "counts": linked,
    }


def restore(db: Connection, uid: int, item: Item) -> Item:
    table, key = _TABLES[item.kind]
    # An active goal must pass through explicit resume and a fresh plan preview.
    extra = ""
    if item.kind == "goal":
        extra = """,state=CASE WHEN state_before_trash IN ('pending','completed','archived')
                    THEN state_before_trash ELSE 'paused' END,
                    state_before_trash=NULL,updated_at=clock_timestamp()"""
    elif table == "journals":
        extra = ",extraction=NULL,extraction_id=NULL"
    elif item.kind == "use":
        if not db.scalar(
            text("""
            SELECT 1 FROM goals g JOIN goal_uses u ON g.id=u.goal_id AND g.user_id=u.user_id
             WHERE u.user_id=:uid AND u.id=:id AND g.deleted_at IS NULL
        """),
            {"uid": uid, "id": item.id},
        ):
            raise Problem(409, "STATE_CONFLICT", "请先恢复原目标。")
    elif item.kind == "record":
        # Also cover records already in the recycle bin before review invalidation.
        invalidate_reviews(db, uid, item.id)
    row = db.execute(
        text(f"""
        UPDATE {table} SET deleted_at=NULL,version=version+1{extra}
        WHERE user_id=:uid AND {key}=:key AND version=:v
          AND deleted_at+interval '720 hours'>clock_timestamp() RETURNING version
    """),
        {"uid": uid, "key": item.id, "v": item.version},
    ).one_or_none()
    if not row:
        raise Problem(409, "RECYCLE_EXPIRED", "已过 30 天恢复期，无法恢复。")
    if item.kind == "record":
        db.execute(
            text("""
            UPDATE tasks t SET needs_review=false FROM study_records r
             WHERE r.user_id=:uid AND r.public_id=:key AND t.user_id=r.user_id
               AND t.id=r.task_id AND r.source='session' AND r.result='completed' AND r.recommendation_id IS NULL
               AND t.needs_review
        """),
            {"uid": uid, "key": item.id},
        )
    return item.model_copy(update={"version": row.version, "deleted_at": None, "expires_at": None})
