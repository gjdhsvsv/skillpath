"""Time-boxed reads in the home page. Only an explicit command creates an activity."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.activity_v2 import Activity, detail
from app.auth import Current, lock_current
from app.browsing import pilot
from app.http import Database, Problem, Result
from app.route_planner import RouteOptions, reviewed_chapters
from app.s1 import require_write
from app.study_options import _STEPS, Fragment
from app.week import planning_context
from app.writes import begin_write, fingerprint

router = APIRouter(dependencies=[Depends(pilot, scope="function")])

# Avoid using elapsed seconds or a free-text position as a measure of what is left.
# A read-only visit and a standalone short activity do not settle the parent task.
_READY = text("""
    SELECT g.public_id AS goal_id,g.title AS goal_title,g.route_options,g.template_code,
           n.id AS node_id,n.title,n.topic_code,n.item_code,n.material_version,
           h.version AS route_version,t.public_id AS task_id,t.estimated_min,
           t.item_code AS task_item,t.completion_rule,
           a.public_id AS last_id,a.item_code AS last_item,a.remaining_min,
           coalesce(r.node_id=n.id,false) AS current_step,
           EXISTS (SELECT FROM node_notes m WHERE m.user_id=n.user_id AND m.goal_id=n.goal_id
                   AND m.node_id=n.id AND m.kind='note' AND m.deleted_at IS NULL) AS has_memo
    FROM route_nodes n
    JOIN goals g ON (g.user_id,g.id)=(n.user_id,n.goal_id)
    JOIN route_heads h ON (h.user_id,h.goal_id)=(n.user_id,n.goal_id)
    JOIN route_task_progress() p ON p.node_id=n.id
    LEFT JOIN goal_resumes r ON (r.user_id,r.goal_id)=(n.user_id,n.goal_id) AND r.deleted_at IS NULL
    LEFT JOIN tasks t ON (t.user_id,t.id)=(n.user_id,n.task_id)
    LEFT JOIN LATERAL (
        SELECT prior.public_id,prior.item_code,prior.remaining_min FROM study_records prior
        WHERE prior.user_id=n.user_id AND prior.deleted_at IS NULL
          AND (prior.task_id=t.id OR prior.route_node_id=n.id)
          AND prior.recommendation_id IS NULL
          AND (prior.scope_kind='task' OR prior.remaining_min IS NOT NULL)
        ORDER BY prior.occurred_at DESC,prior.id DESC LIMIT 1
    ) a ON true
    WHERE n.user_id=:uid AND g.state='active' AND g.deleted_at IS NULL
      AND NOT n.removed AND NOT n.skipped AND NOT p.completed AND NOT p.needs_review
      AND (CAST(:goal AS uuid) IS NULL OR g.public_id=:goal)
      AND (CAST(:task AS uuid) IS NULL OR t.public_id=:task)
      AND NOT EXISTS (SELECT FROM study_sessions s
          WHERE s.user_id=n.user_id AND s.task_id=t.id AND s.state IN ('running','paused'))
    ORDER BY current_step DESC,r.updated_at DESC NULLS LAST,g.priority DESC,g.id,n.ordinal
""")

_FIELD_COMPARISON = (
    "甲店用「金额」，有 120、80 两笔。乙店用「金额（元）」，有 50 一笔。"
    "三笔都是人民币，先用同一个列名再相加，结果是 250 元。"
)
_EXAMPLES = {
    "py.rename": "甲店用「金额」，乙店用「金额（元）」，丙店用「销售额」。已确认三店都按元计销售收入。试把乙店和丙店的列名统一到甲店的写法。",
    "py.dict": "要把两种写法统一为「金额」，可以写成 {'金额（元）': '金额', '销售额': '金额'}。先核对单位和含义相同。",
    "py.check": "甲店销售额 120 和 80，乙店 50。按门店分组、对金额求和，得到甲店 200、乙店 50。",
    "py.mask": "列值是 40、50、60。条件是金额大于等于 50，所以 50 和 60 都要保留。",
    "py.conditions": "两项条件是来自甲店和金额达到 50 元。甲店 40、乙店 60 各满足一项，甲店 60 两项都满足。",
}


def remaining(row) -> tuple[int | None, str]:
    if row.last_id is None:
        return (row.estimated_min, "initial") if row.estimated_min else (None, "unknown")
    if row.last_item == row.item_code and row.remaining_min:
        return row.remaining_min, "user"
    return None, "unknown"


def cards(db: Connection, uid: int, body: Fragment) -> dict:
    require_write(db, uid, "s4_learning")
    if body.difficulty_id:
        raise Problem(422, "INVALID_REFERENCE", "这次只按学习路线推荐，请从原入口查看复习。")
    rows = db.execute(_READY, {"uid": uid, "goal": body.goal_id, "task": body.task_id}).all()
    codes = sorted({r.item_code for r in rows if r.item_code})
    chapters = reviewed_chapters(db, uid, item_ids=codes) if codes else {}
    items = []
    for row in rows:
        common = {
            "task_id": str(row.task_id) if row.task_id else None,
            "goal_id": str(row.goal_id),
            "goal_title": row.goal_title,
            "node_id": str(row.node_id),
            "topic_id": row.topic_code,
            "title": row.title,
            "current_step": row.current_step,
            "has_memo": row.has_memo,
            "device": "any",
        }
        if row.topic_code == "py.rename" and body.available_min >= 5:
            # This is a self-contained in-app example. It never links to a missing chapter.
            items.append(
                {
                    **common,
                    "scope_kind": "example",
                    "title": "对照两张表的金额列",
                    "estimated_min": 5,
                    "estimate_source": "example",
                    "reason": "不用电脑，看看为什么只加「金额」会少算 50 元。",
                    "example": _FIELD_COMPARISON,
                    "stop_at": "对照出两个列名的区别就可以停下。不会切换学习位置。",
                }
            )
        item = chapters.get((row.item_code, row.topic_code))
        if (
            not item
            or not row.task_id
            or row.task_item != item.item_id
            or row.material_version != item.material_version
            or row.completion_rule != item.guidance
            or not item.fits(RouteOptions.model_validate(row.route_options))
        ):
            continue
        material = {
            **item.material().model_dump(mode="json"),
            "material_version": item.material_version,
        }
        stop = _STEPS.get((item.item_id, row.topic_code))
        if stop and body.available_min >= 8:
            tag = fingerprint(
                [
                    common["goal_id"],
                    common["node_id"],
                    common["task_id"],
                    row.route_version,
                    row.topic_code,
                    item.item_id,
                    item.material_version,
                    stop,
                    8,
                ]
            )
            items.append(
                {
                    **common,
                    "scope_kind": "step",
                    "estimated_min": 8,
                    "estimate_source": "step",
                    "estimate_tag": tag,
                    "material": material,
                    "reason": "先用这段时间核对示例，原任务仍可继续。",
                    "example": _EXAMPLES[row.topic_code],
                    "stop_at": stop,
                }
            )
        minutes, source = remaining(row)
        if (
            body.device == "computer"
            and minutes is not None
            and 0 < minutes <= body.available_min
            and item.device in ("any", body.device)
        ):
            items.append(
                {
                    **common,
                    "scope_kind": "task",
                    "estimated_min": minutes,
                    "estimate_source": source,
                    "material": material,
                    "device": item.device,
                    "reason": "从上次自报的剩余时间继续。"
                    if source == "user"
                    else "按章节估时，可接着这一步学习。",
                    "stop_at": item.guidance,
                }
            )
    items.sort(
        key=lambda i: (
            i["scope_kind"] != ("task" if body.device == "computer" else "example"),
            not i["current_step"],
            i["scope_kind"] != "step",
        )
    )
    return {
        "items": items,
        "gaps": []
        if items
        else [
            f"暂时没有符合设备和 {body.available_min} 分钟限制的内容。可换时长或直接回到学习位置。"
        ],
    }


class Estimate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: Literal["computer", "phone"]
    available_min: int = Field(strict=True, ge=1, le=1440)
    node_id: UUID
    goal_id: UUID
    task_id: UUID
    estimate_tag: str = Field(pattern="^[0-9a-f]{64}$")
    origin_key: UUID


@router.post("/fragment-activities", status_code=201)
def record_fragment(
    body: Estimate, request: Request, response: Response, current: Current, db: Database
) -> Result[Activity]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        rid = UUID(write.replay)
    else:
        require_write(db, uid, "s4_learning")
        require_write(db, uid, "record_only")
        ctx = planning_context(db, uid, write=True)
        origin = "fragment:" + str(body.origin_key)
        digest = fingerprint(body.model_dump(mode="json"))
        prior = db.execute(
            text("""
            SELECT public_id,origin_tag FROM study_records WHERE user_id=:uid AND origin_key=:origin
        """),
            {"uid": uid, "origin": origin},
        ).one_or_none()
        if prior:
            if prior.origin_tag != digest:
                raise Problem(409, "ORIGIN_CONFLICT", "这次学习已记录，请先核对。")
            rid = prior.public_id
        else:
            query = Fragment(
                scene="fragment",
                short_view=True,
                device=body.device,
                available_min=body.available_min,
                task_id=body.task_id,
                goal_id=body.goal_id,
            )
            selected = next(
                (
                    item
                    for item in cards(db, uid, query)["items"]
                    if item.get("estimate_tag") == body.estimate_tag
                    and item["node_id"] == str(body.node_id)
                ),
                None,
            )
            if not selected:
                raise Problem(
                    409,
                    "FRAGMENT_STALE",
                    "材料、步骤或可用时长已变化。请重新选择，不会使用旧估时。",
                )
            rid = db.scalar(
                text("""
                INSERT INTO study_records(user_id,task_id,title,local_day,occurred_at,duration_sec,
                    duration_mode,origin_key,origin_tag,source,item_code,result,scope_kind,position,
                    route_goal_id,route_node_id)
                SELECT :uid,n.task_id,:title,:day,:at,:seconds,'estimated',:origin,:tag,'manual',
                    n.item_code,NULL,'step',:position,n.goal_id,n.id
                FROM route_nodes n WHERE n.user_id=:uid AND n.id=:node
                RETURNING public_id
            """),
                {
                    "uid": uid,
                    "title": ("小段 · " + selected["title"])[:200],
                    "day": ctx.now.date(),
                    "at": ctx.now,
                    "seconds": selected["estimated_min"] * 60,
                    "origin": origin,
                    "tag": digest,
                    "position": selected["stop_at"],
                    "node": body.node_id,
                },
            )
        write.remember(str(rid))
    response.headers["Location"] = f"/api/v2/activities/{rid}"
    return detail(rid, request, response, current, db)
