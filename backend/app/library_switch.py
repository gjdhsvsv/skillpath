"""Compare pending learning requirements with chapters. A preview never changes a route."""

from collections import defaultdict
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import Field
from sqlalchemy import Connection, text

from app.auth import Current, Identity, lock_current
from app.difficulty_sources import VISIBLE_SOURCE
from app.http import Database, Problem, Result
from app.library_models import Code, Input
from app.library_store import conflict, missing
from app.route_planner import (
    RouteOptions,
    aggregate_quality,
    confirmed_topics,
    requires_practice,
    reviewed_chapters,
)
from app.s1 import enabled, member, require_write
from app.study_options import _D04
from app.week import planning_context
from app.weekly_tasks import reservation_problem
from app.writes import begin_write, fingerprint

router = APIRouter()


class Selection(Input):
    goal_id: UUID
    stage: int = Field(ge=0, strict=True)
    lesson_node_id: UUID | None = None
    route_version: int | None = Field(default=None, strict=True, ge=1)
    preferred_item_id: Code | None = None
    preferred_version: int | None = Field(default=None, strict=True, ge=1)
    preferred_language: str | None = Field(default=None, max_length=32)
    free_only: bool = Field(default=False, strict=True)
    session_min: int | None = Field(default=None, strict=True, ge=1, le=1440)
    max_difficulty: int | None = Field(default=None, strict=True, ge=1, le=5)


class Confirm(Selection):
    input_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    start_item_id: Code
    confirm_shared: bool = Field(default=False, strict=True)
    reason: str | None = Field(default=None, max_length=400)


def _goal(db: Connection, uid: int, choice: Selection, *, lock: bool = False):
    goal = db.execute(
        text(
            """
        SELECT id,version,state,route_options,kind,template_code FROM goals
         WHERE user_id=:uid AND public_id=:goal
    """
            + (" FOR UPDATE" if lock else "")
        ),
        {"uid": uid, "goal": choice.goal_id},
    ).one_or_none()
    if not goal:
        raise missing()
    if goal.state != "active":
        raise Problem(409, "STATE_CONFLICT", "只有学习中的目标可以换课。")
    return goal


def _requirements(
    db: Connection,
    uid: int,
    goal,
    stage: int,
    opts: RouteOptions,
    confirmed: set[str],
    monday: date,
    strict: bool,
) -> list[dict]:
    rows = db.execute(
        text("""
        SELECT t.public_id,t.topic_code,t.title,t.state,t.item_code,t.completion_rule,
            n.material_version, n.id AS node_id, coalesce(progress.completed,false) AS marked,
            CASE WHEN :strict AND (old.owner_id IS NULL OR old.owner_id=:uid)
                 THEN CASE WHEN old.owner_id IS NOT NULL THEN '自备材料'
                           ELSE concat(old.title,' · ',i.title) END END AS old_title,
            ARRAY(SELECT concat(CASE WHEN e.day IS NULL THEN concat(p.week_start,' 当周') ELSE e.day::text END,
                     CASE WHEN e.list_order IS NOT NULL THEN concat('清单第 ',e.list_order,' 项') ELSE '' END,
                     ' · ',e.minutes,' 分钟',
                     CASE WHEN e.locked THEN '（已锁定）' ELSE '' END)
                  FROM plan_entries e JOIN weekly_plans p
                    ON (p.user_id,p.id)=(e.user_id,e.plan_id)
                  WHERE :strict AND e.user_id=:uid AND e.task_id=t.id AND e.recommendation_id IS NULL
                    AND p.status='current' AND p.week_start>=:monday AND e.change<>'unplaced'
                  ORDER BY e.day,e.start_min) AS calendar,
            s.primary_resource_code AS main,
            CASE WHEN n.id IS NOT NULL THEN
                ARRAY(SELECT parent.title FROM route_edges edge
                    JOIN route_nodes parent ON (parent.user_id,parent.goal_id,parent.id)=
                                                (edge.user_id,edge.goal_id,edge.before_id)
                    JOIN route_task_progress() pr ON pr.node_id=parent.id
                    WHERE edge.user_id=:uid AND edge.goal_id=:goal AND edge.after_id=n.id
                      AND NOT parent.skipped AND NOT parent.removed AND NOT pr.completed
                    ORDER BY parent.ordinal,parent.id)
            ELSE ARRAY(SELECT p.title FROM task_links a JOIN tasks p
                    ON (a.user_id,a.before_id)=(p.user_id,p.id)
                  WHERE a.user_id=:uid AND a.after_id=t.id
                    AND (p.state<>'completed' OR p.needs_review) ORDER BY p.id) END AS prerequisites,
            (SELECT min(e.minutes) FROM plan_entries e JOIN weekly_plans p
                    ON (p.user_id,p.id)=(e.user_id,e.plan_id)
                  WHERE e.user_id=:uid AND e.task_id=t.id AND e.recommendation_id IS NULL
                    AND p.status='current' AND p.week_start>=:monday AND e.change<>'unplaced') AS reserved,
            ARRAY(SELECT to_char(p.week_start,'YYYY-MM-DD') ||
                    CASE WHEN e.locked THEN '（已锁定，需先解锁）' ELSE '' END
                  FROM plan_entries e JOIN weekly_plans p
                    ON (p.user_id,p.id)=(e.user_id,e.plan_id)
                  WHERE e.user_id=:uid AND e.task_id=t.id AND e.recommendation_id IS NOT NULL
                    AND p.status='current' AND p.week_start>=:monday
                    AND NOT e.completed AND e.change<>'unplaced'
                    AND NOT EXISTS (SELECT FROM study_records r
                        WHERE r.user_id=e.user_id AND r.recommendation_id=e.recommendation_id
                          AND r.result='completed' AND r.deleted_at IS NULL)
                  ORDER BY p.week_start,e.recommendation_id) AS review_weeks,
            EXISTS(SELECT FROM study_records r WHERE r.user_id=:uid AND r.task_id=t.id
                    AND r.recommendation_id IS NULL AND r.source='session' AND r.deleted_at IS NULL) AS practiced,
            ARRAY(SELECT jsonb_build_object('id',g.public_id,'version',g.version,
                    'options',g.route_options,'title',CASE WHEN g.state='trashed' THEN '回收站中的目标' ELSE g.title END)
                  FROM task_goals other JOIN goals g ON (g.user_id,g.id)=(other.user_id,other.goal_id)
                  WHERE other.user_id=:uid AND other.task_id=t.id AND other.goal_id<>:goal
                    AND (NOT other.skipped OR (:isolate AND NOT other.removed)) ORDER BY g.id) AS shared_goals,
            EXISTS(SELECT FROM study_sessions a WHERE a.user_id=:uid AND a.task_id=t.id
                    AND a.state IN ('running','paused')) AS busy
        FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
          LEFT JOIN stages s ON (s.user_id,s.goal_id,s.id)=(l.user_id,l.goal_id,l.stage_id)
          LEFT JOIN resource_items i ON i.code=t.item_code
          LEFT JOIN resources old ON old.code=i.resource_code
          LEFT JOIN route_nodes n ON :pilot AND NOT n.removed AND NOT n.skipped
             AND (n.user_id,n.goal_id,n.task_id)=(l.user_id,l.goal_id,l.task_id)
          LEFT JOIN route_task_progress() progress ON progress.node_id=n.id
        WHERE l.user_id=:uid AND l.goal_id=:goal AND NOT l.skipped AND coalesce(s.ordinal,0)=:stage
        ORDER BY l.ordinal,t.id
    """),
        {
            "uid": uid,
            "goal": goal.id,
            "stage": stage,
            "monday": monday,
            "strict": strict,
            "pilot": member(db, uid),
            "isolate": strict and enabled(db, uid, "s6_extension"),
        },
    ).all()
    if not rows:
        raise missing()
    result = []
    for row in rows:
        sample = not row.item_code and not row.topic_code and not goal.template_code
        item, topic = (
            _D04.get(row.title, (None, None)) if sample else (row.item_code, row.topic_code)
        )
        coverage = "practice" if topic and requires_practice(topic, opts) else "concept"
        result.append(
            {
                "task_id": str(row.public_id),
                "title": row.title,
                "topic_id": topic,
                "old_item": item,
                **(
                    {
                        "old_title": row.old_title,
                        "old_version": row.material_version,
                        "marked": row.marked,
                        "node_id": str(row.node_id) if row.node_id else None,
                        "calendar": row.calendar,
                    }
                    if strict
                    else {}
                ),
                "main": row.main,
                "state": row.state,
                "coverage": coverage,
                "shared": bool(row.shared_goals),
                "shared_goals": [g["title"] for g in row.shared_goals],
                "peers": row.shared_goals,
                "prerequisites": row.prerequisites,
                "reserved": row.reserved,
                "review_weeks": row.review_weeks,
                "practiced": row.practiced,
                "busy": row.busy,
                "known": topic in confirmed,
                "rule": row.completion_rule,
            }
        )
    return result


def _chapter(item) -> dict:
    return {
        "item_id": item.item_id,
        "resource_id": item.resource_id,
        "title": item.title,
        "resource_title": item.resource_title,
        "location": item.location,
        "url": item.url,
        "minutes": item.minutes,
        "topic_id": item.topic_id,
        "coverage": item.coverage,
        "position": item.position,
        "device": item.device,
        "cost": item.cost,
        "currency": item.currency,
        "guidance": item.guidance,
    }


def _compare(
    db: Connection, uid: int, goal, choice: Selection, code: str | None, monday: date
) -> dict:
    opts = RouteOptions.model_validate(goal.route_options)
    pilot = member(db, uid)
    strict = pilot and enabled(db, uid, "s4_learning")
    isolate = strict and enabled(db, uid, "s6_extension")
    if (
        choice.lesson_node_id
        or choice.route_version
        or choice.preferred_item_id
        or choice.preferred_version
    ):
        require_write(db, uid, "s4_learning")
        if not choice.preferred_item_id or not choice.preferred_version:
            raise conflict()
        if not code or not db.scalar(
            text("""
            SELECT 1 FROM route_nodes n JOIN route_heads h USING(user_id,goal_id)
             JOIN stages s ON (s.user_id,s.goal_id,s.id)=(n.user_id,n.goal_id,n.stage_id)
            WHERE n.user_id=:uid AND n.goal_id=:goal AND n.id=:node AND s.ordinal=:stage
              AND NOT n.removed AND NOT n.skipped AND h.version=:version
        """),
            {
                "uid": uid,
                "goal": goal.id,
                "node": choice.lesson_node_id,
                "stage": choice.stage,
                "version": choice.route_version,
            },
        ):
            raise conflict()
    confirmed = confirmed_topics(db, uid, opts)
    tasks = _requirements(db, uid, goal, choice.stage, opts, confirmed, monday, strict)
    todo = [t for t in tasks if t["state"] != "completed" and not t.get("marked")]
    topics = sorted({t["topic_id"] for t in todo if t["topic_id"]})
    session = choice.session_min or opts.session_min
    preferred = choice.preferred_language or opts.preferred_language
    free = choice.free_only or opts.free_only
    language = opts.language
    target = tasks[0]["main"] or opts.selected_resources.get(str(choice.stage))
    # An old chapter may also be reused as a supplement. Apply goal constraints first.
    available = reviewed_chapters(db, uid, topic_ids=topics)
    chapters = {
        key: item
        for key, item in available.items()
        if item.allowed_by(opts)
        and (not choice.free_only or item.cost == 0)
        and (
            not choice.max_difficulty
            or (item.difficulty and item.difficulty <= choice.max_difficulty)
        )
    }
    if choice.stage == 0:
        # Pre-route sample tasks have no real stage. Do not invent an ordinal in RouteOptions.
        target = db.scalar(
            text("""
            SELECT new_resource FROM library_changes
             WHERE user_id=:uid AND goal_id=:goal AND ordinal=0
             ORDER BY created_at DESC,id DESC LIMIT 1
        """),
            {"uid": uid, "goal": goal.id},
        )
    source_ids = {i.resource_id for i in chapters.values()}
    source_ids.update(rid for rid in (target, code) if rid)
    sources = {
        r.code: r
        for r in db.execute(
            text("""
        SELECT code,title,status,kind,version,language,cost,currency,difficulty,owner_id IS NOT NULL AS personal
        FROM resources WHERE code=ANY(:codes)
          AND (owner_id IS NULL OR owner_id=:uid) AND status<>'preview'
    """),
            {"uid": uid, "codes": sorted(source_ids)},
        )
    }
    required = {(t["topic_id"], t["coverage"]) for t in todo}
    unknown = {(t["topic_id"], t["coverage"]) for t in todo if not t["known"]}
    practice = {key for key in required if key[1] == "practice"}
    by_resource: dict[str, dict[tuple, list]] = defaultdict(lambda: defaultdict(list))
    for item in sorted(
        chapters.values(),
        key=lambda c: (
            c.item_id != choice.preferred_item_id,
            bool(session and c.minutes > session),
            c.position,
            c.item_id,
            c.topic_id,
        ),
    ):
        if item.resource_id not in sources:
            continue
        for coverage in ("concept", "practice") if item.coverage == "practice" else ("concept",):
            key = (item.topic_id, coverage)
            if key in required:
                by_resource[item.resource_id][key].append(item)

    feedback = aggregate_quality(db, sorted(by_resource), pilot=pilot)

    def rank(rid: str):
        matches = by_resource[rid]
        covered = matches.keys()
        within = sum(
            bool(session and any(i.minutes <= session for i in v)) for v in matches.values()
        )
        return (
            not practice <= covered,
            -len(practice & covered),
            -len(unknown & covered),
            -len(covered),
            sources[rid].language != preferred if preferred else False,
            sources[rid].kind not in opts.media_types,
            -within,
            rid != target,
            -feedback.get(rid, 0.5),
            rid,
        )

    ranked = sorted(by_resource, key=rank)
    supplements = {}
    for rid in ranked:
        if strict and sources[rid].personal and rid != code:
            continue
        for key, items in by_resource[rid].items():
            supplements.setdefault(key, items[0])
    cards = []
    for rid in ranked:
        matched = by_resource[rid]
        labels = [t["title"] for t in todo if (t["topic_id"], t["coverage"]) not in matched]
        why = f"覆盖 {len(matched)}/{len(required)} 项要求"
        if practice and pilot:
            why += "，含本阶段的练习" if practice <= matched.keys() else "，部分练习可另选材料"
        elif practice:
            why += "，含全部必做实践" if practice <= matched.keys() else "，需要补充实践"
        if not pilot and unknown and required != unknown:
            why += f"，覆盖 {len(unknown & matched.keys())} 项尚未掌握的内容"
        if preferred and preferred == sources[rid].language:
            why += "，符合语言偏好"
        elif preferred and strict:
            why += "，语言与偏好不同"
        if strict and sources[rid].personal:
            why += "，自备资料仅供本人选用"
        if sources[rid].kind in opts.media_types:
            why += "，符合材料形式偏好"
        if session:
            why += f"，{sum(any(i.minutes <= session for i in v) for v in matched.values())} 项可在 {session} 分钟内学习"
        cards.append(
            {
                **dict(sources[rid]._mapping),
                "reason": why + "。",
                "gaps": labels,
                "supplements": [
                    _chapter(item) for key, item in supplements.items() if key not in matched
                ],
                "chapters": [_chapter(i) for group in matched.values() for i in group],
            }
        )
    result: dict[str, Any] = {
        "goal_id": str(choice.goal_id),
        "stage": choice.stage,
        "goal_version": goal.version,
        "current": dict(sources[target]._mapping) if target in sources else None,
        "items": cards,
        "free_only": free,
        "language": language,
        "gaps": [t["title"] for t in todo if (t["topic_id"], t["coverage"]) not in supplements],
        "remaining": len(todo),
    }
    if code is None:
        return result
    if code not in sources or sources[code].status != "published":
        raise missing()
    if code not in by_resource:
        raise Problem(422, "INVALID_REFERENCE", "该材料不满足目标限制或未覆盖本阶段待学要求。")
    primary = by_resource[code]
    if choice.preferred_item_id and not any(
        t.get("node_id") == str(choice.lesson_node_id)
        and any(
            i.item_id == choice.preferred_item_id and i.material_version == choice.preferred_version
            for i in primary.get((t["topic_id"], t["coverage"]), [])
        )
        for t in todo
    ):
        raise conflict()
    updates = []
    blocked = []
    starts = {}
    uncovered = []
    peer_revision = fingerprint([t["peers"] for t in todo])
    for task in todo:
        key = (task["topic_id"], task["coverage"])
        peers = [g["options"] for g in task.pop("peers")]
        # With a stable local node, changing this chapter can detach just this
        # practice. The other learner-owned routes retain the shared original.
        split = bool(isolate and task["shared"] and task.get("node_id") and not task["busy"])
        if split:
            peers = []
        old = chapters.get((task["old_item"], task["topic_id"]))
        if old and (
            (task["rule"] and old.guidance != task["rule"])
            or not old.fits(opts)
            or not old.serves(peers)
            or (task.get("old_version") and old.material_version != task["old_version"])
        ):
            old = None
        # Preserve a working shared chapter. If it has disappeared, allow one
        # explicitly approved replacement that satisfies every linked goal.
        repair = task["shared"] and not old and not task["busy"] and not isolate
        keep = task["busy"] or (task["shared"] and not repair and not split)
        options = [] if keep else [i for i in primary.get(key, []) if i.serves(peers)]
        if keep and not old:
            blocked.append(task["title"] + "的原章节已失效，请先处理未结束的会话。")
        if options:
            chosen = options[0]
            for item in options:
                start = starts.setdefault(
                    item.item_id,
                    {
                        **_chapter(item),
                        "known": task["known"],
                        "focus_topic_ids": [],
                        "prerequisites": task["prerequisites"],
                    },
                )
                if not task["prerequisites"]:
                    start["prerequisites"] = []
                start["known"] = start["known"] and task["known"]
                if not task["known"] and item.topic_id not in start["focus_topic_ids"]:
                    start["focus_topic_ids"].append(item.topic_id)
        else:
            chosen = old
            if not keep and (not old or key not in by_resource.get(old.resource_id, {})):
                chosen = next(
                    (
                        i
                        for rid in ranked
                        if not strict or not sources[rid].personal or rid == code
                        for i in by_resource[rid].get(key, [])
                        if i.serves(peers)
                    ),
                    None,
                )
        if key not in primary or (repair and not options):
            uncovered.append(
                {
                    "title": task["title"],
                    "previously_covered": old is not None,
                    "supplement": _chapter(chosen) if chosen else None,
                }
            )
        if not chosen and not keep:
            blocked.append(
                task["title"]
                + (
                    "没有同时满足共享目标限制的章节。"
                    if repair
                    else "没有可接续的章节，请先补充资料。"
                )
            )
        warnings = {}
        if not split and (task["reserved"] or task["review_weeks"]):
            for candidate in options or ([chosen] if chosen else []):
                if candidate.item_id == task["old_item"] and (not strict or old):
                    continue
                problem = (
                    reservation_problem(
                        None if task["practiced"] else candidate.minutes, task["reserved"]
                    )
                    if task["reserved"]
                    else None
                )
                if task["review_weeks"]:
                    affected = "、".join(task["review_weeks"])
                    note = f"{affected} 起的周计划含原章节的补学，换课后需重新安排"
                    problem = f"{problem}。{note}" if problem else note
                if problem:
                    warnings[candidate.item_id] = problem
        updates.append(
            {
                **task,
                "repair_shared": repair,
                "separate": split,
                "option_ids": [item.item_id for item in options],
                "schedule_warnings": warnings,
                "chapter": _chapter(chosen) if chosen else None,
                "change": bool(
                    chosen and (chosen.item_id != task["old_item"] or (strict and not old))
                ),
            }
        )
    # A short later chapter must not hide an earlier gap. Known prerequisites may
    # have been omitted from the original route or completed in a previous course.
    choices = sorted(starts.values(), key=lambda i: (i["position"], i["item_id"]))
    suggested = min(choices, key=lambda i: (bool(i["prerequisites"]), i["known"]), default=None)
    if choice.preferred_item_id:
        suggested = next((i for i in choices if i["item_id"] == choice.preferred_item_id), None)
        if not suggested:
            blocked.append("当前步骤正在计时或与别的目标共用，无法在这里改换。")
    familiar = reviewed_chapters(db, uid, resource_id=code, topic_ids=sorted(confirmed))
    if not choices:
        blocked.append("没有可替换的独立任务。共享任务及未结束的会话保留原章。")
    result.update(
        target_id=code,
        requirements=updates,
        choices=choices,
        suggested_start=suggested["item_id"] if suggested else None,
        familiar=[
            {"item_id": i.item_id, "position": i.position, "topic_id": i.topic_id}
            for i in sorted(familiar.values(), key=lambda i: (i.position, i.item_id, i.topic_id))
        ],
        blocked=blocked,
        uncovered=uncovered,
    )
    result["input_revision"] = fingerprint(jsonable_encoder([result, tasks, peer_revision]))
    return result


def _preview(
    body: Selection,
    code: str | None,
    current: Identity,
    request: Request,
    response: Response,
    db: Connection,
) -> Result[dict]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    ctx = planning_context(db, uid)
    comparison = _compare(db, uid, _goal(db, uid, body), body, code, ctx.monday)
    tag = fingerprint(jsonable_encoder(comparison))
    if write.replay and write.replay != tag:
        raise conflict()
    if not write.replay:
        write.remember(tag)
    return Result(data=comparison, trace_id=request.state.trace_id)


@router.post("/library/recommendations")
def recommendations(
    body: Selection, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    return _preview(body, None, current, request, response, db)


@router.post("/resources/{code}/replacement-previews")
def compare(
    code: str, body: Selection, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    return _preview(body, code, current, request, response, db)


def _sync_peers(db: Connection, uid: int, gid: int, repaired: list[UUID]) -> None:
    """Refresh only stages that lost a shared chapter. Never rewrite completed evidence."""
    if not repaired:
        return
    affected = db.execute(
        text("""
        SELECT DISTINCT l.goal_id,l.stage_id FROM task_goals l
        JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
        WHERE l.user_id=:uid AND l.goal_id<>:gid AND NOT l.skipped AND t.public_id=ANY(:tasks)
    """),
        {"uid": uid, "gid": gid, "tasks": repaired},
    ).all()
    for peer, stage in affected:
        params = {"uid": uid, "gid": peer, "stage": stage}
        rows = db.execute(
            text("""
            SELECT s.ordinal,s.primary_resource_code,g.route_options,t.item_code,t.topic_code,
                   t.completion_rule
            FROM stages s JOIN goals g ON (s.user_id,s.goal_id)=(g.user_id,g.id)
            JOIN task_goals l ON (l.user_id,l.goal_id,l.stage_id)=(s.user_id,s.goal_id,s.id)
            JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
            WHERE s.user_id=:uid AND s.goal_id=:gid AND s.id=:stage
              AND NOT l.skipped AND t.state='pending'
        """),
            params,
        ).all()
        # Replacing a supplement must not discard another goal's working primary.
        clear_pin = False
        if rows:
            chapters = reviewed_chapters(
                db, uid, item_ids=[r.item_code for r in rows if r.item_code]
            )
            used = {
                chapter.resource_id
                for row in rows
                if (chapter := chapters.get((row.item_code, row.topic_code)))
                and chapter.guidance == row.completion_rule
                and chapter.serves([row.route_options])
            }
            if rows[0].primary_resource_code not in used:
                clear_pin = True
                db.execute(
                    text("""
                    UPDATE stages SET primary_resource_code=:primary
                    WHERE user_id=:uid AND goal_id=:gid AND id=:stage
                """),
                    {**params, "primary": next(iter(used)) if len(used) == 1 else None},
                )
        db.execute(
            text("""
            UPDATE goals SET version=version+1,updated_at=clock_timestamp(),input_revision=NULL,
              route_options=CASE WHEN :clear_pin THEN route_options #- ARRAY['selected_resources',:key]
                                 ELSE route_options END
            WHERE user_id=:uid AND id=:gid
        """),
            {**params, "key": str(rows[0].ordinal if rows else 0), "clear_pin": clear_pin},
        )


def _separate(db: Connection, uid: int, gid: int, task: dict) -> UUID:
    """Detach this exact task link. All original records, estimates and reservations stay put."""
    args = {"uid": uid, "gid": gid, "node": UUID(task["node_id"]), "task": UUID(task["task_id"])}
    old = db.execute(
        text("""
        SELECT t.id,l.ordinal,l.stage_id FROM tasks t JOIN task_goals l
          ON (l.user_id,l.task_id)=(t.user_id,t.id)
        JOIN route_nodes n ON (n.user_id,n.goal_id,n.task_id)=(l.user_id,l.goal_id,l.task_id)
        WHERE t.user_id=:uid AND t.public_id=:task AND t.state='pending'
          AND l.goal_id=:gid AND n.id=:node AND NOT l.skipped AND NOT n.skipped AND NOT n.removed
          AND NOT EXISTS(SELECT FROM study_sessions a WHERE a.user_id=t.user_id AND a.task_id=t.id
                         AND a.state IN ('running','paused'))
        FOR UPDATE OF t,l,n
    """),
        args,
    ).one_or_none()
    if not old:
        raise conflict()
    args.update(old=old.id, ordinal=old.ordinal, stage=old.stage_id)
    fresh = db.execute(
        text("""
        INSERT INTO tasks(user_id,title,estimated_min,state,topic_code,item_code,device,completion_rule,reason)
        SELECT user_id,title,estimated_min,'pending',topic_code,item_code,device,completion_rule,reason
        FROM tasks WHERE user_id=:uid AND id=:old RETURNING id,public_id
    """),
        args,
    ).one()
    args["new"] = fresh.id
    db.execute(
        text("""
        INSERT INTO task_goals(user_id,task_id,goal_id,stage_id,ordinal)
        VALUES(:uid,:new,:gid,:stage,:ordinal)
    """),
        args,
    )
    db.execute(
        text("""
        UPDATE route_nodes SET task_id=:new WHERE user_id=:uid AND goal_id=:gid AND id=:node
    """),
        args,
    )
    db.execute(
        text("""
        DELETE FROM task_goals WHERE user_id=:uid AND goal_id=:gid AND task_id=:old
    """),
        args,
    )
    # Derive the new prerequisites from this route, including any earlier
    # splits within the same transaction. A sibling's edges remain untouched.
    db.execute(
        text("""
        INSERT INTO task_links(user_id,before_id,after_id)
        SELECT :uid,a.task_id,b.task_id FROM route_edges e JOIN route_nodes a ON a.id=e.before_id
          JOIN route_nodes b ON b.id=e.after_id
          WHERE e.user_id=:uid AND e.goal_id=:gid AND :node IN (a.id,b.id)
            AND NOT a.removed AND NOT b.removed AND a.task_id IS NOT NULL AND b.task_id IS NOT NULL
        ON CONFLICT DO NOTHING
    """),
        args,
    )
    db.execute(
        text("""
        DELETE FROM task_links l WHERE l.user_id=:uid AND l.before_id=:old
          AND EXISTS(SELECT FROM task_links d WHERE d.user_id=l.user_id
                     AND d.before_id=:new AND d.after_id=l.after_id)
          AND NOT EXISTS(SELECT FROM task_goals a JOIN task_goals b USING(user_id,goal_id)
                          WHERE a.user_id=l.user_id AND a.task_id=:old AND b.task_id=l.after_id)
    """),
        args,
    )
    return fresh.public_id


def _apply(db: Connection, uid: int, goal, body: Confirm, code: str, monday: date) -> UUID:
    # Lock the exact editions used for the comparison. Re-read after a concurrent publication.
    db.execute(text("SELECT version FROM catalog_revision FOR SHARE"))
    before = _compare(db, uid, goal, body, code, monday)
    codes = {item["code"] for item in before["items"]}
    if before["current"]:
        codes.add(before["current"]["code"])
    for task in before["requirements"]:
        if task["chapter"]:
            codes.add(task["chapter"]["resource_id"])
    db.execute(
        text("""
        SELECT code FROM resources WHERE code=ANY(:codes) AND (owner_id IS NULL OR owner_id=:uid)
        ORDER BY code FOR SHARE
    """),
        {"uid": uid, "codes": sorted(codes)},
    )
    actual = _compare(db, uid, goal, body, code, monday)
    if (
        before["input_revision"] != actual["input_revision"]
        or body.input_revision != actual["input_revision"]
    ):
        raise conflict()
    if actual["blocked"]:
        raise Problem(409, "STATE_CONFLICT", actual["blocked"][0])
    if any(t["repair_shared"] for t in actual["requirements"]) and (
        not body.confirm_shared or body.lesson_node_id
    ):
        raise Problem(409, "STATE_CONFLICT", "原共享章节已失效，请确认所有关联目标使用新章节。")
    if not any(i["item_id"] == body.start_item_id for i in actual["choices"]):
        raise Problem(422, "INVALID_REFERENCE", "请从本次换课预览中选择起点。")
    if body.preferred_item_id and body.preferred_item_id != body.start_item_id:
        raise conflict()
    main = next(card for card in actual["items"] if card["code"] == code)
    repaired = []
    history = []
    for task in actual["requirements"]:
        item = task["chapter"]
        if (
            not item
            or task["busy"]
            or (task["shared"] and not task["repair_shared"] and not task["separate"])
        ):
            continue
        selected = next(
            (
                i
                for i in main["chapters"]
                if i["item_id"] == body.start_item_id
                and i["item_id"] in task["option_ids"]
                and i["topic_id"] == task["topic_id"]
                and (i["coverage"] == task["coverage"] or i["coverage"] == "practice")
            ),
            item,
        )
        if selected["item_id"] == task["old_item"] and not task["change"]:
            continue
        local_task = (
            _separate(db, uid, goal.id, task) if task["separate"] else UUID(task["task_id"])
        )
        if body.lesson_node_id:
            previous = task["old_title"] or "原章已不可用"
            version = task["old_version"]
            source = next(
                card for card in actual["items"] if card["code"] == selected["resource_id"]
            )
            fresh = "自备材料" if source["personal"] else f"{source['title']} · {selected['title']}"
            history.append(
                f"{previous}{f'（v{version}）' if version else ''} → {fresh}（v{source['version']}）"
            )
        # This is the chapter's initial duration. A prior study record makes the
        # remaining estimate unknown across chapters in study_options and weekly_tasks.
        updated = db.execute(
            text("""
            UPDATE tasks t SET item_code=:item,topic_code=:topic,device=:device,
              estimated_min=:minutes,completion_rule=:rule,reason=:why
            WHERE user_id=:uid AND public_id=:task AND state='pending'
              AND (:repair OR NOT EXISTS(SELECT FROM task_goals l WHERE l.task_id=t.id AND l.user_id=t.user_id
                               AND l.goal_id<>:goal AND NOT l.skipped))
              AND NOT EXISTS(SELECT FROM study_sessions a WHERE a.user_id=t.user_id AND a.task_id=t.id
                             AND a.state IN ('running','paused'))
        """),
            {
                "item": selected["item_id"],
                "minutes": selected["minutes"],
                "topic": task["topic_id"],
                "rule": selected["guidance"],
                "device": selected["device"],
                "task": local_task,
                "repair": task["repair_shared"],
                "uid": uid,
                "goal": goal.id,
                "why": "已按你的选择更换学习材料。"
                if selected["resource_id"] == code
                else "使用补充章节完成练习。",
            },
        )
        if updated.rowcount != 1:
            raise conflict()
        if member(db, uid):
            # Change only nodes actually linked to this task. Leave historical
            # positions and notes bound to their stable node IDs.
            db.execute(
                text("""
                UPDATE route_nodes n SET item_code=t.item_code,material_version=r.version
                FROM tasks t JOIN resource_items i ON i.code=t.item_code
                             JOIN resources r ON r.code=i.resource_code
                WHERE n.user_id=:uid AND (n.user_id,n.task_id)=(t.user_id,t.id)
                  AND t.public_id=:task AND (n.goal_id=:goal OR :repair)
                  AND NOT n.skipped AND NOT n.removed
            """),
                {
                    "uid": uid,
                    "goal": goal.id,
                    "task": local_task,
                    "repair": task["repair_shared"],
                },
            )
        if task["repair_shared"]:
            repaired.append(UUID(task["task_id"]))
    if body.lesson_node_id and not history:
        raise conflict()
    _sync_peers(db, uid, goal.id, repaired)
    if member(db, uid):
        db.execute(
            text("""
            UPDATE route_heads h SET version=version+1 WHERE h.user_id=:uid AND
              (h.goal_id=:gid OR EXISTS (
                SELECT FROM route_nodes n JOIN tasks t ON (t.user_id,t.id)=(n.user_id,n.task_id)
                WHERE n.user_id=h.user_id AND n.goal_id=h.goal_id AND NOT n.skipped
                AND t.public_id=ANY(:repaired)))
        """),
            {"uid": uid, "gid": goal.id, "repaired": repaired},
        )
    params = {
        "uid": uid,
        "goal": goal.id,
        "ord": body.stage,
        "code": code,
        "key": str(body.stage),
        "start": body.start_item_id,
        "reason": body.reason or ("。".join(history) if history else None),
        "old": actual["current"]["code"] if actual["current"] else None,
        "partial": bool(main["gaps"]),
    }
    db.execute(
        text("""
        UPDATE stages SET primary_resource_code=:code
        WHERE user_id=:uid AND goal_id=:goal AND ordinal=:ord
    """),
        params,
    )
    # The confirmed stage may combine two sources. A fresh route preview takes only
    # standalone primary choices, so do not pin a partial course as a hard preference.
    db.execute(
        text("""
        UPDATE goals SET version=version+1,updated_at=clock_timestamp(),input_revision=NULL,
        route_options=CASE WHEN :ord=0 THEN route_options ELSE jsonb_set(route_options,'{selected_resources}',
            CASE WHEN :partial THEN coalesce(route_options->'selected_resources','{}'::jsonb) - CAST(:key AS text)
            ELSE coalesce(route_options->'selected_resources','{}'::jsonb)
              || jsonb_build_object(CAST(:key AS text),CAST(:code AS text)) END) END
        WHERE user_id=:uid AND id=:goal AND state='active'
    """),
        params,
    )
    db.execute(text("UPDATE planning_state SET revision=revision+1 WHERE user_id=:uid"), params)
    return db.execute(
        text("""
        INSERT INTO library_changes(user_id,goal_id,ordinal,old_resource,new_resource,start_item_code,reason)
          VALUES(:uid,:goal,:ord,:old,:code,:start,:reason) RETURNING id
    """),
        params,
    ).scalar_one()


@router.post("/resources/{code}/replacements", status_code=201)
def replace(
    code: str, body: Confirm, current: Current, request: Request, response: Response, db: Database
) -> Result[dict]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        key = UUID(write.replay)
    else:
        lock_current(db, request, current)
        ctx = planning_context(db, uid, write=True)
        goal = _goal(db, uid, body, lock=True)
        key = _apply(db, uid, goal, body, code, ctx.monday)
        write.remember(str(key))
    row = (
        db.execute(
            text("""
        SELECT c.id,g.public_id AS goal_id,c.ordinal AS stage,c.new_resource AS resource_id,
               c.start_item_code AS start_item_id,c.reason
        FROM library_changes c JOIN goals g ON (g.user_id,g.id)=(c.user_id,c.goal_id)
        WHERE c.user_id=:uid AND c.id=:id
    """),
            {"uid": uid, "id": key},
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise missing()
    return Result(data=dict(row), trace_id=request.state.trace_id)


@router.get("/library/support")
def supplements(
    difficulty_id: UUID, current: Current, request: Request, db: Database
) -> Result[dict]:
    uid = current.user_id
    row = db.execute(
        text(f"""
        SELECT coalesce(d.topic_code,t.topic_code) AS topic,t.title,d.task_id,d.category
        FROM difficulties d LEFT JOIN tasks t ON (t.user_id,t.id)=(d.user_id,d.task_id)
        WHERE d.user_id=:uid AND d.id=:id AND d.state='open' AND {VISIBLE_SOURCE}
    """),
        {"uid": uid, "id": difficulty_id},
    ).one_or_none()
    if not row:
        raise missing()
    topic = row.topic or _D04.get(row.title, (None, None))[1]
    if not topic:
        return Result(data={"items": [], "topic_id": None}, trace_id=request.state.trace_id)
    parents = set(
        db.scalars(
            text("""
        WITH RECURSIVE prior(code) AS (
            SELECT from_code FROM topic_edges WHERE to_code=:topic AND kind='required'
            UNION SELECT e.from_code FROM topic_edges e JOIN prior p ON e.to_code=p.code
                  WHERE e.kind='required'
        ) SELECT code FROM prior
    """),
            {"topic": topic},
        )
    )
    limits = [
        RouteOptions.model_validate(options)
        for options in db.scalars(
            text("""
            SELECT g.route_options FROM task_goals l
            JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
            WHERE l.user_id=:uid AND l.task_id=:task AND NOT l.skipped AND g.state='active'
        """),
            {"uid": uid, "task": row.task_id},
        )
    ] or [RouteOptions()]
    preferred_coverage = {"knowledge": "concept", "practice": "practice"}.get(row.category)
    items = [
        {
            **_chapter(i),
            "prerequisite": i.topic_id in parents,
            "language": i.language,
        }
        for i in reviewed_chapters(db, uid, topic_ids=sorted(parents | {topic})).values()
        if all(i.allowed_by(options) for options in limits)
    ]
    items.sort(
        key=lambda i: (
            i["prerequisite"],
            i["coverage"] != preferred_coverage,
            i["cost"] != 0,
            i["minutes"],
            i["item_id"],
            i["topic_id"],
        )
    )
    return Result(data={"items": items, "topic_id": topic}, trace_id=request.state.trace_id)
