"""Stable goal-local routes. Task and resource bindings may be absent."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StrictBool
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.catalog import Code
from app.goal_candidate import conflicting_language
from app.goals import Goal, owned_goal, preview_of
from app.http import Database, Problem, Result
from app.lesson_materials import changes, ordered_options
from app.plans import advance
from app.route_planner import RoutePlan, Step, reviewed_chapters
from app.routes import Confirm, RoutePreview, attach_task, stale, with_options
from app.s1 import member, require_write
from app.week import planning_context
from app.writes import begin_write, fingerprint

router = APIRouter(prefix="/goals")


def grant(db: Connection) -> None:
    db.execute(
        text("""
        GRANT SELECT,INSERT ON route_heads,route_nodes,route_edges TO skillpath_app;
        GRANT UPDATE (version) ON route_heads TO skillpath_app;
        GRANT UPDATE (ordinal,item_code,material_version,task_id,checked,skipped,removed)
            ON route_nodes TO skillpath_app;
        GRANT EXECUTE ON FUNCTION route_task_progress() TO skillpath_app;
        GRANT EXECUTE ON FUNCTION history_chapter(bigint,text,bigint) TO skillpath_app;
    """)
    )


class PreviewRoute(RoutePreview):
    template_id: Code | None = None


class ConfirmRoute(Confirm):
    goal_version: PositiveInt
    accept_gaps: StrictBool = False
    template_id: Code | None = None


def _proposed_goal(db: Connection, uid: int, goal: Goal, body: PreviewRoute | ConfirmRoute) -> Goal:
    """Only an unplanned, unscoped goal may acquire its first scope at confirmation."""
    if goal.state != "pending" or goal.has_route:
        raise stale()
    if goal.template_id or goal.options.target_topic_ids:
        if body.template_id and body.template_id != goal.template_id:
            raise stale()
        return with_options(goal, body)
    require_write(db, uid, "discovery_v2")
    if bool(body.template_id) == bool(body.target_topic_ids):
        raise Problem(422, "INVALID_REFERENCE", "请单独选择一条路线或要学习的知识点。")
    if body.template_id and conflicting_language(goal.title):
        raise Problem(422, "INVALID_REFERENCE", "当前预设使用 Python，请核对目标语言。")
    options = goal.options.model_copy(
        update=body.model_dump(include=set(type(goal.options).model_fields), exclude_unset=True)
    )
    return goal.model_copy(update={"template_id": body.template_id, "options": options})


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route_version: PositiveInt
    input_revision: int = Field(ge=0, strict=True)
    item_id: str = Field(min_length=1, max_length=150)


def missing() -> Problem:
    return Problem(404, "NOT_FOUND", "未找到这条路线或步骤。")


def _owner(db: Connection, uid: int, goal_id: UUID, *, lock: bool = False):
    gid, goal = owned_goal(db, uid, goal_id, lock=lock)
    if not member(db, uid):
        raise missing()
    return gid, goal


@dataclass(frozen=True)
class OwnedNode:
    id: UUID
    user_id: int
    goal_id: int
    task_id: int | None
    topic_code: str
    item_code: str | None
    route_id: UUID
    route_version: int
    goal_state: str
    material: dict | None
    checked: bool
    skipped: bool
    material_version: int | None


def _nodes(db: Connection, uid: int, gid: int, goal: Goal):
    # Only serve a live, reviewed chapter under the goal's current hard limits.
    # A retired chapter leaves a node, never an obsolete URL or a replacement guess.
    rows = db.execute(
        text("""
        SELECT n.*,h.id AS route_id,h.version AS route_version,
               s.ordinal AS stage,s.title AS stage_title,t.public_id AS task_key,
               t.completion_rule,t.item_code AS task_item,p.completed,p.needs_review,
               EXISTS (SELECT FROM plan_entries e JOIN weekly_plans w
                   ON (w.user_id,w.id)=(e.user_id,e.plan_id)
                   WHERE e.user_id=n.user_id AND e.task_id=n.task_id AND w.status='current'
                     AND e.change<>'unplaced' AND e.recommendation_id IS NULL) AS scheduled
          FROM route_heads h JOIN route_nodes n USING(user_id,goal_id)
          JOIN stages s ON (s.user_id,s.goal_id,s.id)=(n.user_id,n.goal_id,n.stage_id)
          JOIN route_task_progress() p ON p.node_id=n.id
          LEFT JOIN tasks t ON (t.user_id,t.id)=(n.user_id,n.task_id)
         WHERE n.user_id=:uid AND n.goal_id=:gid AND NOT n.removed
         ORDER BY n.ordinal,n.id
    """),
        {"uid": uid, "gid": gid},
    ).all()
    chapters = reviewed_chapters(db, uid, item_ids=[r.item_code for r in rows if r.item_code])
    for row in rows:
        item = chapters.get((row.item_code, row.topic_code))
        if item and (
            not item.fits(goal.options)
            or item.material_version != row.material_version
            or (
                row.task_id is not None
                and (row.task_item != row.item_code or row.completion_rule != item.guidance)
            )
        ):
            item = None
        material = (
            None
            if not item
            else {**item.material().model_dump(), "material_version": item.material_version}
        )
        yield (
            row,
            OwnedNode(
                id=row.id,
                user_id=uid,
                goal_id=gid,
                task_id=row.task_id,
                topic_code=row.topic_code,
                item_code=item.item_id if item else None,
                route_id=row.route_id,
                route_version=row.route_version,
                goal_state=goal.state,
                material=material,
                checked=row.completed,
                skipped=row.skipped,
                material_version=item.material_version if item else None,
            ),
        )


def owned_node(
    db: Connection, uid: int, goal_id: UUID, node_id: UUID, *, lock: bool = False
) -> OwnedNode:
    gid, goal = _owner(db, uid, goal_id, lock=lock)
    for _, node in _nodes(db, uid, gid, goal):
        if node.id == node_id:
            return node
    raise missing()


def _projection(db: Connection, uid: int, gid: int, goal: Goal) -> dict:
    head = db.execute(
        text("""
        SELECT id,version FROM route_heads WHERE user_id=:uid AND goal_id=:gid
    """),
        {"uid": uid, "gid": gid},
    ).first()
    if not head:
        raise missing()
    nodes = []
    for row, n in _nodes(db, uid, gid, goal):
        nodes.append(
            {
                "node_id": n.id,
                "stage": row.stage,
                "stage_title": row.stage_title,
                "ordinal": row.ordinal,
                "topic_id": n.topic_code,
                "title": row.title,
                "material": n.material,
                "task_id": row.task_key,
                "gap": None if n.material else "NO_ELIGIBLE_MATERIAL",
                "reason": None
                if n.material
                else "暂无符合当前条件的可用章节。可先看其他步骤，或稍后回来补选。",
                "scheduled": row.scheduled,
                "checked": n.checked,
                "decision": row.checked,
                "skipped": n.skipped,
                "needs_review": row.needs_review,
            }
        )
    edges = db.execute(
        text("""
        SELECT e.before_id,e.after_id FROM route_edges e
        JOIN route_nodes n ON n.id=e.before_id JOIN route_nodes m ON m.id=e.after_id
        WHERE e.user_id=:uid AND e.goal_id=:gid AND NOT n.removed AND NOT m.removed
        ORDER BY m.ordinal,n.ordinal,e.before_id,e.after_id
    """),
        {"uid": uid, "gid": gid},
    )
    active = [n for n in nodes if not n["skipped"]]
    return {
        "goal_id": goal.id,
        "goal_version": goal.version,
        "goal_state": goal.state,
        "route_id": head.id,
        "route_version": head.version,
        "nodes": nodes,
        "dependencies": [list(e) for e in edges],
        "schedule_count": sum(n["scheduled"] for n in nodes),
        "completed": sum(n["checked"] for n in active),
        "total": len(active),
    }


@router.get("/{goal_id}/route")
def read_route(goal_id: UUID, request: Request, current: Current, db: Database) -> Result[dict]:
    uid = current.user_id
    gid, goal = _owner(db, uid, goal_id)
    return Result(data=_projection(db, uid, gid, goal), trace_id=request.state.trace_id)


@router.post("/{goal_id}/route-previews")
def preview(
    goal_id: UUID, body: PreviewRoute, request: Request, current: Current, db: Database
) -> Result[dict]:
    uid = current.user_id
    _, goal = _owner(db, uid, goal_id)
    if goal.version != body.goal_version:
        raise stale()
    shown = preview_of(db, _proposed_goal(db, uid, goal, body), uid)
    return Result(data=shown.model_dump(mode="json"), trace_id=request.state.trace_id)


def _bind_task(db: Connection, uid: int, gid: int, node_id: UUID, step: Step, version: int) -> None:
    params = {"uid": uid, "gid": gid, "node": node_id}
    parents = list(
        db.scalars(
            text("""
        SELECT n.task_id FROM route_edges e JOIN route_nodes n ON n.id=e.before_id
         WHERE e.user_id=:uid AND e.goal_id=:gid AND e.after_id=:node
           AND n.task_id IS NOT NULL AND NOT n.skipped AND NOT n.removed
         ORDER BY n.ordinal
    """),
            params,
        )
    )
    tid = attach_task(db, uid, step, parents)
    params.update(tid=tid, version=version)
    db.execute(
        text("""
        INSERT INTO task_goals(user_id,goal_id,task_id,ordinal,stage_id)
        SELECT user_id,goal_id,:tid,ordinal,stage_id FROM route_nodes
         WHERE user_id=:uid AND goal_id=:gid AND id=:node
    """),
        params,
    )
    db.execute(
        text("""
        UPDATE route_nodes SET task_id=:tid,item_code=(SELECT item_code FROM tasks
            WHERE user_id=:uid AND id=:tid),material_version=:version
         WHERE user_id=:uid AND goal_id=:gid AND id=:node
    """),
        params,
    )


def persist_graph(db: Connection, uid: int, gid: int, plan: RoutePlan) -> UUID:
    """Allocate all stable identities and edges before creating executable tasks."""
    order = {
        step.topic_id: i
        for i, step in enumerate(step for stage in plan.stages for step in stage.steps)
    }
    if (
        not order
        or len(order) != sum(len(s.steps) for s in plan.stages)
        or any(
            a not in order or b not in order or order[a] >= order[b] for a, b in plan.dependencies
        )
    ):
        raise Problem(422, "INVALID_REFERENCE", "请核对路线步骤与依赖关系。")
    args = {"uid": uid, "gid": gid}
    rid = db.execute(
        text("""
        INSERT INTO route_heads(user_id,goal_id) VALUES(:uid,:gid) RETURNING id
    """),
        args,
    ).scalar_one()
    nodes = {}
    for stage in plan.stages:
        sid = db.execute(
            text("""
            INSERT INTO stages(user_id,goal_id,ordinal,title,milestone,primary_resource_code)
            VALUES(:uid,:gid,:ordinal,:title,:milestone,:code) RETURNING id
        """),
            {
                **args,
                "ordinal": stage.ordinal,
                "title": stage.title,
                "milestone": stage.milestone,
                "code": stage.primary.resource_id if stage.primary else None,
            },
        ).scalar_one()
        for step in stage.steps:
            nodes[step.topic_id] = db.execute(
                text("""
                INSERT INTO route_nodes(user_id,goal_id,stage_id,ordinal,topic_code,title,
                                        history_basis,history_material)
                VALUES(:uid,:gid,:sid,:ordinal,:topic,:title,'original',:initial) RETURNING id
            """),
                {
                    **args,
                    "sid": sid,
                    "ordinal": order[step.topic_id] + 1,
                    "initial": Jsonb({"item_id": step.material.item_id}) if step.material else None,
                    "topic": step.topic_id,
                    "title": step.title,
                },
            ).scalar_one()
    if plan.dependencies:
        db.execute(
            text("""
            INSERT INTO route_edges(user_id,goal_id,before_id,after_id)
            VALUES(:uid,:gid,:before,:after)
        """),
            [{**args, "before": nodes[a], "after": nodes[b]} for a, b in plan.dependencies],
        )
    items = [step for s in plan.stages for step in s.steps if step.material]
    chapters = reviewed_chapters(
        db, uid, item_ids=[s.material.item_id for s in items if s.material]
    )
    for step in items:
        assert step.material
        item = chapters.get((step.material.item_id, step.topic_id))
        if not item or item.material() != step.material or item.guidance != step.completion_rule:
            raise stale()
        _bind_task(db, uid, gid, nodes[step.topic_id], step, item.material_version)
    return rid


def _catalog_lock(db: Connection, uid: int, items: list[str]) -> None:
    db.execute(text("SELECT version FROM catalog_revision FOR SHARE"))
    if items:
        db.execute(
            text("""
            SELECT r.code FROM resources r JOIN resource_items i ON i.resource_code=r.code
            WHERE i.code=ANY(:items) AND (r.owner_id IS NULL OR r.owner_id=:uid)
            ORDER BY r.code FOR SHARE OF r
        """),
            {"uid": uid, "items": items},
        )


@router.post("/{goal_id}/routes", status_code=201)
def confirm(
    goal_id: UUID,
    body: ConfirmRoute,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    gid, goal = _owner(db, uid, goal_id, lock=True)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        require_write(db, uid, "route_gaps")
        if body.goal_version != goal.version:
            raise stale()
        edited = _proposed_goal(db, uid, goal, body)
        if edited.options.focus_only:
            require_write(db, uid, "discovery_v2")
        shown = preview_of(db, edited, uid)
        if not shown.plan or shown.input_revision != body.input_revision:
            raise stale()
        _catalog_lock(
            db,
            uid,
            [s.material.item_id for stage in shown.plan.stages for s in stage.steps if s.material],
        )
        checked = preview_of(db, edited, uid)
        if checked.input_revision != shown.input_revision:
            raise stale()
        if shown.plan.gaps and not body.accept_gaps:
            raise Problem(409, "MATERIAL_GAP", "部分步骤暂缺资料。请确认是否仍要保留这条路线。")
        rid = persist_graph(db, uid, gid, shown.plan)
        if edited.template_id and not goal.template_id:
            db.execute(
                text("UPDATE goals SET template_code=:code WHERE user_id=:uid AND id=:gid"),
                {"uid": uid, "gid": gid, "code": edited.template_id},
            )
        db.execute(
            text("""
            UPDATE goals SET state='active',version=version+1,updated_at=now(),
                route_options=:options,input_revision=:rev WHERE user_id=:uid AND id=:gid
        """),
            {
                "uid": uid,
                "gid": gid,
                "options": Jsonb(edited.options.model_dump(mode="json")),
                "rev": body.input_revision,
            },
        )
        advance(db, uid)
        write.remember(str(rid))
        _, goal = owned_goal(db, uid, goal_id)
    data = _projection(db, uid, gid, goal)
    if write.replay and str(data["route_id"]) != write.replay:
        raise missing()
    response.headers["Location"] = f"/api/v2/goals/{goal_id}/route"
    return Result(data=data, trace_id=request.state.trace_id)


def _candidates(db: Connection, uid: int, goal: Goal, node: OwnedNode):
    chapters = reviewed_chapters(db, uid, topic_ids=[node.topic_code])
    choices = {
        item.item_id: item for _, item in sorted(chapters.items()) if item.fits(goal.options)
    }
    tag = fingerprint(
        [
            str(goal.id),
            goal.version,
            str(node.id),
            node.route_version,
            [item.model_dump(mode="json") for item in choices.values()],
        ]
    )
    return choices, int(tag[:13], 16)


@router.get("/{goal_id}/route/nodes/{node_id}/materials")
def materials(
    goal_id: UUID, node_id: UUID, request: Request, current: Current, db: Database
) -> Result[dict]:
    uid = current.user_id
    node = owned_node(db, uid, goal_id, node_id)
    _, goal = owned_goal(db, uid, goal_id)
    choices, revision = _candidates(db, uid, goal, node)
    return Result(
        data={
            "route_version": node.route_version,
            "input_revision": revision,
            "items": [
                {**item.material().model_dump(), "material_version": item.material_version}
                for item in choices.values()
            ],
        },
        trace_id=request.state.trace_id,
    )


@router.get("/{goal_id}/route/nodes/{node_id}/options")
def material_options(
    goal_id: UUID, node_id: UUID, request: Request, current: Current, db: Database
) -> Result[dict]:
    uid = current.user_id
    require_write(db, uid, "s4_learning")
    gid, goal = _owner(db, uid, goal_id)
    for row, node in _nodes(db, uid, gid, goal):
        if node.id != node_id or node.skipped or goal.state == "trashed":
            continue
        choices, revision = _candidates(db, uid, goal, node)
        opts = goal.options
        return Result(
            data={
                "node_id": node.id,
                "route_version": node.route_version,
                "input_revision": revision,
                "current": node.item_code,
                "items": ordered_options(list(choices.values()), opts, node.item_code),
                "limits": {
                    "language": opts.language,
                    "free_only": opts.free_only,
                    "excluded_media_types": opts.excluded_media_types,
                },
                "history": changes(db, uid, gid, row.stage),
            },
            trace_id=request.state.trace_id,
        )
    raise missing()


def _advance_route(db: Connection, uid: int, gid: int) -> None:
    params = {"uid": uid, "gid": gid}
    db.execute(
        text("""
        UPDATE route_heads SET version=version+1 WHERE user_id=:uid AND goal_id=:gid
    """),
        params,
    )
    db.execute(
        text("""
        UPDATE goals SET version=version+1,updated_at=now() WHERE user_id=:uid AND id=:gid
    """),
        params,
    )


@router.post("/{goal_id}/route/nodes/{node_id}/material")
def select_material(
    goal_id: UUID,
    node_id: UUID,
    body: Selection,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    node = owned_node(db, uid, goal_id, node_id, lock=True)
    gid, goal = owned_goal(db, uid, goal_id)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        require_write(db, uid, "route_gaps")
        if goal.state != "active" or node.route_version != body.route_version:
            raise stale()
        if node.task_id or node.skipped:
            raise Problem(409, "STATE_CONFLICT", "此处仅用于为未绑定任务的步骤补选资料。")
        _catalog_lock(db, uid, [body.item_id])
        choices, revision = _candidates(db, uid, goal, node)
        if body.input_revision != revision:
            raise stale()
        item = choices.get(body.item_id)
        if not item:
            raise Problem(422, "INVALID_REFERENCE", "请从本次可用材料中选择。")
        title = db.scalar(
            text("SELECT title FROM route_nodes WHERE id=:id AND user_id=:uid"),
            {"id": node_id, "uid": uid},
        )
        step = Step(
            topic_id=node.topic_code,
            title=title,
            minutes=item.minutes,
            device=item.device,
            completion_rule=item.guidance,
            reason="你为这个步骤补选的材料。",
            material=item.material(),
        )
        _bind_task(db, uid, gid, node_id, step, item.material_version)
        _advance_route(db, uid, gid)
        advance(db, uid)
        write.remember(str(node_id))
        _, goal = owned_goal(db, uid, goal_id)
    saved = _projection(db, uid, gid, goal)
    selected = next(n for n in saved["nodes"] if n["node_id"] == node_id)
    if write.replay and (
        write.replay != str(node_id)
        or not selected["material"]
        or selected["material"]["item_id"] != body.item_id
    ):
        raise missing()
    return Result(
        data={**selected, "route_id": saved["route_id"], "route_version": saved["route_version"]},
        trace_id=request.state.trace_id,
    )


class MarkTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal_id: UUID
    node_id: UUID
    route_version: PositiveInt


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checked: StrictBool
    route_version: PositiveInt
    also: list[MarkTarget] = Field(default_factory=list, max_length=20)
    input_revision: int | None = Field(default=None, ge=0, strict=True)
    expected_review: StrictBool | None = None


@router.get("/{goal_id}/route/nodes/{node_id}/mark-options")
def mark_options(
    goal_id: UUID, node_id: UUID, request: Request, current: Current, db: Database
) -> Result[dict]:
    """Offer explicit, goal-local choices only for the exact practice binding."""
    uid = current.user_id
    require_write(db, uid, "s6_extension")
    require_write(db, uid, "task_marks")
    node = owned_node(db, uid, goal_id, node_id)
    if node.goal_state not in ("active", "paused") or node.skipped:
        raise missing()
    peers = db.execute(
        text("""
        SELECT g.public_id AS goal_id,g.title AS goal_title,g.state AS goal_state,
               n.id AS node_id,n.title AS step,h.version AS route_version,p.completed AS checked,
               p.needs_review
          FROM route_nodes a JOIN route_nodes n ON (a.user_id,a.task_id)=(n.user_id,n.task_id)
          JOIN route_heads h ON (h.user_id,h.goal_id)=(n.user_id,n.goal_id)
          JOIN goals g ON (g.user_id,g.id)=(n.user_id,n.goal_id)
          JOIN route_task_progress() p ON p.node_id=n.id
         WHERE a.user_id=:uid AND a.id=:id AND a.goal_id<>n.goal_id AND NOT n.skipped
           AND n.topic_code=a.topic_code AND n.item_code IS NOT DISTINCT FROM a.item_code
           AND n.material_version IS NOT DISTINCT FROM a.material_version
           AND g.deleted_at IS NULL AND g.state IN ('active','paused')
         ORDER BY g.id
    """),
        {"uid": uid, "id": node_id},
    ).mappings()
    return Result(
        data={
            "route_version": node.route_version,
            "checked": node.checked,
            "peers": [dict(row) for row in peers],
        },
        trace_id=request.state.trace_id,
    )


def _mark_targets(
    db: Connection, uid: int, goal_id: UUID, node_id: UUID, body: Mark, *, lock: bool
):
    keys = [
        MarkTarget(goal_id=goal_id, node_id=node_id, route_version=body.route_version),
        *body.also,
    ]
    if len({k.goal_id for k in keys}) != len(keys):
        raise Problem(422, "INVALID_REFERENCE", "请为每个目标只选择一次。")
    nodes = [owned_node(db, uid, k.goal_id, k.node_id, lock=lock) for k in keys]
    binding = nodes[0]
    if len(nodes) > 1 and (
        binding.task_id is None
        or any(
            (n.task_id, n.topic_code, n.item_code, n.material_version)
            != (binding.task_id, binding.topic_code, binding.item_code, binding.material_version)
            for n in nodes
        )
        or db.scalar(
            text("""
            SELECT count(DISTINCT (topic_code,item_code,material_version))
              FROM route_nodes WHERE user_id=:uid AND id=ANY(:ids)
        """),
            {"uid": uid, "ids": [n.id for n in nodes]},
        )
        != 1
    ):
        if body.input_revision is not None:
            raise stale()
        raise Problem(422, "INVALID_REFERENCE", "只可同时勾选同一个实践任务的有效关联。")
    return list(zip(keys, nodes, strict=True))


def _mark_impact(db: Connection, uid: int, targets, checked: bool) -> dict:
    impacts = []
    for key, n in targets:
        if n.route_version != key.route_version:
            raise stale()
        if n.goal_state not in ("active", "paused") or n.skipped:
            raise Problem(409, "STATE_CONFLICT", "只能调整学习中或已暂停目标内未略过的步骤。")
        info = db.execute(
            text("""
            SELECT g.title,g.version,g.state,t.title AS step,p.needs_review,p.checked,
               ARRAY(SELECT jsonb_build_object('day',e.day,'start_min',e.start_min,'list_order',e.list_order,
                                      'minutes',e.minutes,'locked',e.locked,'week',w.week_start,
                                      'version',w.version_no)
                   FROM plan_entries e JOIN weekly_plans w
                   ON (w.user_id,w.id)=(e.user_id,e.plan_id)
                   WHERE e.user_id=t.user_id AND e.task_id=t.task_id AND w.status='current'
                     AND e.change<>'unplaced' AND e.recommendation_id IS NULL
                     ORDER BY w.week_start,e.day,e.start_min) AS schedule
             FROM route_nodes t JOIN goals g ON (g.user_id,g.id)=(t.user_id,t.goal_id)
             JOIN route_task_progress() p ON p.node_id=t.id
             WHERE t.user_id=:uid AND t.id=:id
        """),
            {"uid": uid, "id": n.id},
        ).one()
        impacts.append(
            {
                "goal_id": str(key.goal_id),
                "goal_title": info.title,
                "goal_version": info.version,
                "goal_state": info.state,
                "node_id": str(n.id),
                "step": info.step,
                "route_version": n.route_version,
                "dates": sorted({entry["day"] for entry in info.schedule if entry["day"]}),
                "schedule": info.schedule,
                "needs_review": info.needs_review,
                "decision": info.checked,
                "before": n.checked,
                "after": checked,
            }
        )
    return {
        "targets": impacts,
        "input_revision": int(fingerprint(impacts)[:13], 16),
        "impact": "只调整列出的步骤勾选，既有安排、活动和时长不变。",
    }


@router.post("/{goal_id}/route/nodes/{node_id}/mark-preview")
def preview_mark(
    goal_id: UUID, node_id: UUID, body: Mark, request: Request, current: Current, db: Database
) -> Result[dict]:
    uid = current.user_id
    targets = _mark_targets(db, uid, goal_id, node_id, body, lock=False)
    return Result(
        data=_mark_impact(db, uid, targets, body.checked), trace_id=request.state.trace_id
    )


@router.post("/{goal_id}/route/nodes/{node_id}/mark")
def mark(
    goal_id: UUID,
    node_id: UUID,
    body: Mark,
    request: Request,
    response: Response,
    current: Current,
    db: Database,
) -> Result[dict]:
    uid = current.user_id
    lock_current(db, request, current)
    planning_context(db, uid, write=True)
    targets = _mark_targets(db, uid, goal_id, node_id, body, lock=True)
    write = begin_write(request, response, db, uid, body)
    if not write.replay:
        require_write(db, uid, "task_marks")
        impact = _mark_impact(db, uid, targets, body.checked)
        if (
            body.expected_review is not None
            and body.expected_review != impact["targets"][0]["needs_review"]
        ):
            raise stale()
        if (body.also or body.input_revision is not None) and body.input_revision != impact[
            "input_revision"
        ]:
            raise stale()
        for _, n in targets:
            db.execute(
                text("""
                UPDATE route_nodes SET checked=:check
                 WHERE user_id=:uid AND goal_id=:gid AND id=:node
            """),
                {"uid": uid, "gid": n.goal_id, "node": n.id, "check": body.checked},
            )
            _advance_route(db, uid, n.goal_id)
        advance(db, uid)
        write.remember(str(node_id))
    return Result(
        data={
            "targets": [
                {
                    "goal_id": k.goal_id,
                    "node_id": k.node_id,
                    "checked": body.checked,
                    "route_version": k.route_version + 1,
                }
                for k, _ in targets
            ]
        },
        trace_id=request.state.trace_id,
    )
