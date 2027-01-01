"""Ready activities shared by the workspace, fragment search and session start."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import Connection, text

from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Problem
from app.route_planner import Material, reviewed_chapters


class Activity(BaseModel):
    task_id: UUID
    recommendation_id: UUID | None = None
    topic_id: str
    goal_ids: list[UUID]
    title: str
    material: Material | None
    completion_rule: str
    device: Literal["computer", "any"]
    reason: str
    estimated_min: int | None = Field(gt=0)
    estimate_source: Literal["initial", "user", "unknown", "position", "step"]
    scope_kind: Literal["task", "step"] = "task"
    stop_at: str | None = None
    position: str | None = None


class Fragment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: Literal["fragment"]
    device: Literal["phone", "computer"]
    available_min: int = Field(strict=True, ge=1, le=1440)
    goal_id: UUID | None = None
    task_id: UUID | None = None
    difficulty_id: UUID | None = None
    short_view: StrictBool = False


# Only the pre-route D04 tasks lack a chapter. Never replace a withdrawn selection.
_D04 = {
    "读取表格": ("io", "py.read"),
    "筛选数据": ("subset", "py.select"),
    "写入工作表": ("io", "py.export"),
    "分组汇总": ("statistics", "py.check"),
    "批量导出": ("write-excel", "py.export"),
}

_STEPS = {
    ("dict", "py.dict"): "写出两个同义列名和它们对应的标准列名，核对字典的键和值后停下。",
    ("rename", "py.rename"): "对照改名示例，列出两组原列名与标准列名的映射，运行代码前停下。",
    ("statistics", "py.check"): "对照统计示例，标出门店分组字段和金额汇总字段，核对列名后停下。",
    (
        "v1-mask",
        "py.mask",
    ): "在纸上写出 40、50、60 中哪些值满足大于等于 50，回到电脑再用 loc 核对。",
    ("v1-conditions", "py.conditions"): "给三个门店记录分别标注两个条件的真假，先不运行代码。",
}

_REVIEW = {
    "py.files": "对照文件匹配示例，指出哪些文件是需要跳过的临时文件。",
    "py.read": "对照读表示例，指出工作表名称、表头和行数分别在哪里确认。",
    "py.dict": "把「销售额」和「金额（元）」分别作为字典的键，映射到同一标准列名。",
    "py.rename": "对照改名示例，解释映射字典中哪个是原列名、哪个是新列名。",
    "py.select": "对照示例写出要保留的列名，核对输出列的顺序。",
    "py.concat": "对照合并示例，说明如何按行拼接，以及如何避免重复索引。",
    "py.check": "对照统计示例，说明按门店分组后怎样核对行数和金额合计。",
    "py.export": "对照写表示例，指出输出文件的位置和控制行索引的参数。",
    "py.mask": "用一个等于阈值的例子说明大于和大于等于会保留哪些行。",
    "py.conditions": "对照同一组数据，解释两个条件用且和或会分别留下哪些行。",
}


# Aggregate goals first. A review is separate from the exercise even though its
# record refers to the same task for goal statistics.
_READY = text(f"""
    WITH pilot AS (
        SELECT EXISTS (SELECT FROM s1_rollout WHERE user_id=:uid) AS enrolled
    ), active AS (
        SELECT l.task_id, array_agg(g.public_id ORDER BY g.id) AS goal_ids,
               max(g.priority) AS importance, min(l.ordinal) AS ordinal,
               bool_and(g.template_code IS NULL) AS sample,
               bool_or(NOT coalesce(p.completed,t.state='completed')
                       AND NOT coalesce(p.needs_review,t.needs_review)) AS pending,
               array_agg(g.route_options ORDER BY g.id) AS routes
          FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
          JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
          LEFT JOIN route_nodes n ON (SELECT enrolled FROM pilot)
               AND (n.user_id,n.goal_id,n.task_id)=(l.user_id,l.goal_id,l.task_id)
          LEFT JOIN route_task_progress() p ON p.node_id=n.id
         WHERE l.user_id=:uid AND g.state='active' AND g.deleted_at IS NULL
           AND NOT l.skipped AND NOT l.removed
           AND (n.id IS NULL OR (NOT n.skipped AND NOT n.removed AND n.item_code=t.item_code
               AND EXISTS (SELECT FROM resource_items ri JOIN resources r ON r.code=ri.resource_code
                           WHERE ri.code=n.item_code AND r.version=n.material_version)))
         GROUP BY l.task_id
    ), activities AS MATERIALIZED (
        SELECT t.id AS task_id, CAST(NULL AS uuid) AS recommendation_id, CAST(NULL AS text) AS source_item
          FROM tasks t JOIN active a ON a.task_id=t.id
         WHERE t.user_id=:uid AND (a.pending OR ((SELECT enrolled FROM pilot)
           AND (t.public_id=:requested_task OR EXISTS (
               SELECT FROM study_sessions s WHERE s.user_id=t.user_id AND s.task_id=t.id
                 AND s.recommendation_id IS NULL AND s.state IN ('running','paused')))))
        UNION ALL
        SELECT d.task_id, d.id, origin.item_code FROM difficulties d
          JOIN study_sessions origin
            ON (origin.user_id,origin.task_id,origin.id)=(d.user_id,d.task_id,d.session_id)
         WHERE d.user_id=:uid AND d.category='knowledge' AND d.state='open'
           AND origin.recommendation_id IS NULL AND {VISIBLE_SOURCE}
           AND (NOT (SELECT enrolled FROM pilot) OR NOT d.advice_rejected
                OR EXISTS (SELECT FROM study_sessions s WHERE s.user_id=d.user_id
                           AND s.recommendation_id=d.id AND s.state IN ('running','paused')))
           AND NOT EXISTS (SELECT 1 FROM study_records r
               WHERE r.user_id=d.user_id AND r.deleted_at IS NULL AND r.recommendation_id=d.id AND r.result='completed')
    ), latest AS (
        SELECT DISTINCT ON (task_id,recommendation_id)
               task_id,recommendation_id,occurred_at,result,position,item_code,remaining_min
          FROM study_records WHERE user_id=:uid AND deleted_at IS NULL AND source='session'
         ORDER BY task_id,recommendation_id,occurred_at DESC,id DESC
    )
    SELECT t.public_id AS task_id,t.title,t.topic_code,t.item_code,t.completion_rule,t.reason,
           t.estimated_min,a.goal_ids,a.sample,a.routes,i.recommendation_id,i.source_item,
           r.item_code AS last_item,r.result,r.position,r.remaining_min,
           (SELECT enrolled FROM pilot) AS enrolled,
           (SELECT enrolled FROM pilot) AND r.task_id IS NOT NULL AS s1_record,
           s.state,s.scope_kind,s.stop_at,s.item_code AS session_item,
           s.estimated_min AS session_min,s.position AS session_position,
           ARRAY(SELECT h.item_code FROM study_records h
                  WHERE h.user_id=t.user_id AND h.deleted_at IS NULL AND h.task_id=t.id AND h.recommendation_id IS NULL
                    AND h.scope_kind='step' AND h.result='partial'
                    AND NOT (SELECT enrolled FROM pilot)) AS done_steps
      FROM activities i JOIN active a ON a.task_id=i.task_id
      JOIN tasks t ON t.id=i.task_id AND t.user_id=:uid
      LEFT JOIN latest r ON r.task_id=t.id
           AND r.recommendation_id IS NOT DISTINCT FROM i.recommendation_id
      LEFT JOIN study_sessions s ON (s.user_id,s.task_id)=(t.user_id,t.id)
           AND s.recommendation_id IS NOT DISTINCT FROM i.recommendation_id
           AND s.state IN ('running','paused')
     WHERE (i.recommendation_id IS NULL OR NOT (SELECT enrolled FROM pilot)
            OR :include_optional OR i.recommendation_id=:requested
            OR s.state IS NOT NULL OR EXISTS (
                SELECT FROM plan_entries e JOIN weekly_plans p
                  ON (p.user_id,p.id)=(e.user_id,e.plan_id)
                 WHERE p.user_id=:uid AND p.status='current'
                   AND e.recommendation_id=i.recommendation_id AND e.change<>'unplaced'))
       AND ((SELECT enrolled FROM pilot) OR NOT EXISTS (
        SELECT 1 FROM task_links l JOIN tasks p ON (p.user_id,p.id)=(l.user_id,l.before_id)
         WHERE l.user_id=t.user_id AND l.after_id=t.id AND (p.state<>'completed' OR p.needs_review)
     ))
     ORDER BY i.recommendation_id IS NOT NULL,
              CASE s.state WHEN 'running' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
              r.occurred_at DESC NULLS LAST,a.importance DESC,a.ordinal,t.id,i.recommendation_id
""")


def _estimate(row, item: str) -> tuple[int | None, Literal["initial", "user", "unknown"]]:
    # These chapters require practice. A timer or a free-form position is not a
    # measure of how much practice remains, even if the original estimate is known.
    if getattr(row, "s1_record", False):
        if row.last_item == item and row.remaining_min:
            return row.remaining_min, "user"
        return None, "unknown"
    if row.result is None:
        minutes = 12 if row.recommendation_id else row.estimated_min
        return (minutes, "initial") if minutes else (None, "unknown")
    # A partial step can also carry the learner's estimate for the original task.
    if row.result == "partial" and row.last_item == item and row.remaining_min:
        return row.remaining_min, "user"
    return None, "unknown"


def _choice(row, chapters) -> tuple[Activity, Activity | None] | None:
    """Return the current activity and, only when allowed, a shorter alternative."""
    sample = row.sample and row.topic_code is None and row.item_code is None
    key = _D04.get(row.title) if sample else (row.item_code, row.topic_code)
    chapter = chapters.get(key) if key else None
    if not chapter or (not sample and row.completion_rule != chapter.guidance):
        return None
    if not chapter.serves(row.routes):
        return None
    if row.state and row.session_item != chapter.item_id:
        return None

    review = row.recommendation_id is not None
    if review and row.source_item != chapter.item_id:
        return None
    rule = chapter.guidance
    if review:
        rule = _REVIEW.get(
            chapter.topic_id,
            "重读卡住的段落，用自己的话解释这一步要做什么。写下一个例子和预期结果，回到原练习再验证。",
        )
    if not rule:
        return None
    minutes, source = _estimate(row, chapter.item_id)
    position = row.position if row.last_item == chapter.item_id else None
    if row.state:
        position = row.session_position
        if row.session_min != minutes:
            minutes, source = None, "unknown"
    reason = row.reason or "前置任务已完成，可以按原计划练习。"
    if getattr(row, "enrolled", False):
        # Older route snapshots may contain a system-generated status prompt.
        reason = (row.reason or "").removeprefix(
            "学习依据有冲突，请先复核。"
        ) or "可以从这一步开始。"
    if review:
        reason = "针对这次知识困难，先读示例再回到原练习验证。"
    elif getattr(row, "s1_record", False):
        reason = "可以从上次的位置继续。" if position else "可以继续查看这项练习。"
    elif row.state or row.result:
        reason = "接着上次的练习继续。" if position else "这项练习还没有完成，可以继续。"
    activity = Activity(
        task_id=row.task_id,
        recommendation_id=row.recommendation_id,
        topic_id=chapter.topic_id,
        goal_ids=row.goal_ids,
        title=f"复习「{row.title}」" if review else row.title,
        material=chapter.material(),
        completion_rule=rule,
        device="any" if review else chapter.device,
        reason=reason,
        estimated_min=minutes,
        estimate_source=source,
        position=position,
    )
    stop = _STEPS.get((chapter.item_id, chapter.topic_id))
    step = None
    if stop and not review and chapter.item_id not in row.done_steps:
        step = activity.model_copy(
            update={
                "scope_kind": "step",
                "device": "any",
                "estimated_min": 8,
                "estimate_source": "step",
                "stop_at": stop,
                "completion_rule": stop,
                "reason": "用这段时间先核对示例。完成这一步后，原练习仍可继续。",
            }
        )
    if row.scope_kind == "step":
        if not step or row.stop_at != step.stop_at or row.session_min != step.estimated_min:
            return None
        return step, None
    return activity, None if row.state else step


def _choices(
    db: Connection,
    uid: int,
    *,
    requested: UUID | None = None,
    requested_task: UUID | None = None,
    include_optional: bool = False,
) -> list[tuple[Activity, Activity | None]]:
    # A request for help is not a request for an extra task. Existing sessions
    # and explicitly scheduled reviews remain accessible through their own IDs.
    ready = list(
        db.execute(
            _READY,
            {
                "uid": uid,
                "requested": requested,
                "requested_task": requested_task,
                "include_optional": include_optional,
            },
        )
    )
    wanted = {row.item_code for row in ready if row.item_code}
    if any(row.sample and not row.topic_code for row in ready):
        wanted.update(item for item, _ in _D04.values())
    chapters = reviewed_chapters(db, uid, item_ids=sorted(wanted))
    result = []
    for row in ready:
        choice = _choice(row, chapters)
        if choice:
            result.append(choice)
    return result


def options(db: Connection, uid: int, *, include_optional: bool = False) -> list[Activity]:
    return [activity for activity, _ in _choices(db, uid, include_optional=include_optional)]


def _check_refs(db, uid, task_id, difficulty_id, goal_id=None):
    for key, lookup in (
        (task_id, "SELECT 1 FROM tasks WHERE user_id=:uid AND public_id=:key"),
        (difficulty_id, "SELECT 1 FROM difficulties WHERE user_id=:uid AND id=:key"),
        (goal_id, "SELECT 1 FROM goals WHERE user_id=:uid AND public_id=:key"),
    ):
        if key is not None and not db.scalar(text(lookup), {"uid": uid, "key": key}):
            raise Problem(404, "NOT_FOUND", "找不到相关学习活动。")


def fragments(db: Connection, uid: int, body: Fragment) -> dict:
    _check_refs(db, uid, body.task_id, body.difficulty_id, body.goal_id)
    if body.short_view:
        from app.fragment_activities import cards

        return cards(db, uid, body)
    items = []
    for activity, step in _choices(
        db, uid, requested=body.difficulty_id, requested_task=body.task_id
    ):
        if (
            (body.goal_id and body.goal_id not in activity.goal_ids)
            or (body.task_id and body.task_id != activity.task_id)
            or (body.difficulty_id and body.difficulty_id != activity.recommendation_id)
        ):
            continue
        for candidate in (activity, step):
            if (
                candidate
                and candidate.device in ("any", body.device)
                and candidate.estimated_min is not None
                and candidate.estimated_min <= body.available_min
            ):
                items.append(candidate)
                break
    # Preserve the workspace's continuation order within each group.
    items.sort(key=lambda item: item.recommendation_id is None)
    return {
        "items": [item.model_dump(mode="json") for item in items],
        "gaps": []
        if items
        else [
            f"这台设备上暂时没有能在 {body.available_min} 分钟内完成的活动，可换设备或稍后继续。"
        ],
    }


def choose(
    db: Connection,
    uid: int,
    task_id: UUID | None,
    recommendation_id: UUID | None,
    stop_at: str | None,
) -> Activity:
    """Recheck the learner's selection before creating a new session."""
    if (task_id is None) == (recommendation_id is None) or (
        recommendation_id is not None and stop_at is not None
    ):
        raise Problem(422, "VALIDATION_FAILED", "请选择一项任务或独立复习。")
    for activity, step in _choices(db, uid, requested=recommendation_id, requested_task=task_id):
        if activity.recommendation_id != recommendation_id:
            continue
        if task_id is not None and activity.task_id != task_id:
            continue
        if activity.stop_at == stop_at:
            return activity
        if step and step.stop_at == stop_at:
            return step
        raise Problem(409, "STATE_CONFLICT", "学习范围或停止位置已失效，请重新选择。")
    _check_refs(db, uid, task_id, recommendation_id)
    raise Problem(409, "STATE_CONFLICT", "活动已不可用，请核对前置、进度和材料后重新选择。")
