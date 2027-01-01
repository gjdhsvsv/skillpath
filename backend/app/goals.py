"""Preview a goal from a preset or an explicit selection before saving any tasks."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import AliasChoices, BaseModel, Field, PositiveInt, StringConstraints, model_validator
from sqlalchemy import Connection, text

from app.auth import Current, lock_current
from app.catalog import Code
from app.discovery_intent import classify
from app.drafts import Source, check_candidate, consume_draft, source_changed
from app.goal_candidate import conflicting_language, match_preset
from app.http import Database, Problem, Result
from app.profile import effective_preferences
from app.route_planner import (
    STARTING_POINTS,
    RouteOptions,
    RoutePlan,
    plan_route,
    preset_templates,
    preset_topic_ids,
    required_parents,
)
from app.s1 import enabled, guard_legacy_learning, member
from app.writes import begin_write, fingerprint

router = APIRouter()
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Criteria = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


GoalKind = Literal["project", "course", "skill"]
Priority = Annotated[int, Field(strict=True, ge=1, le=5)]
Experience = Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)]


class GoalFields(RouteOptions):
    kind: GoalKind = "project"
    domain_id: Code = "python"
    priority: Priority = 3
    experience: Experience = ""
    template_id: Code | None = None
    criteria: Criteria | None = None
    deadline: date | None = None

    def options(self) -> RouteOptions:
        return RouteOptions.model_validate(self.model_dump(include=set(RouteOptions.model_fields)))


class PreviewInput(GoalFields):
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None
    title: Title | None = None


class GoalCreate(GoalFields):
    title: Title
    discovery_version: int | None = Field(default=None, ge=0, strict=True)
    analysis_id: UUID | None = None
    known_topic_ids: list[Code] = Field(
        default_factory=list,
        max_length=100,
        validation_alias=AliasChoices("known_topic_ids", "starting_points"),
    )
    source_ref: Source | None = None
    source_version: PositiveInt | None = None

    @model_validator(mode="after")
    def paired_source(self) -> Self:
        if (self.source_ref is None) != (self.source_version is None):
            raise ValueError("草稿标识和版本必须同时提供。")
        if self.analysis_id and not self.source_ref:
            raise ValueError("采用建议需要提供来源草稿。")
        return self


class GoalInfo(BaseModel):
    title: str
    criteria: str
    kind: GoalKind = "project"
    domain_id: Code = "python"
    priority: Priority = 3
    experience: Experience = ""
    template_id: str | None
    deadline: date | None
    options: RouteOptions


class Goal(GoalInfo):
    id: UUID
    version: int
    state: str
    has_route: bool = False

    @property
    def etag(self) -> str:
        return f'"{self.id}.{self.version}"'


class Preview(BaseModel):
    goal: GoalInfo
    missing: list[str]
    plan: RoutePlan | None
    input_revision: int | None


def goal_row(row) -> Goal:
    return Goal(
        id=row.public_id,
        version=row.version,
        state=row.state,
        has_route=row.has_route,
        title=row.title,
        kind=row.kind,
        priority=row.priority,
        domain_id=row.domain_id,
        experience=row.experience,
        criteria=row.criteria,
        deadline=row.deadline,
        template_id=row.template_code,
        options=RouteOptions.model_validate(row.route_options),
    )


GOAL_SQL = """
    SELECT id, public_id, title, criteria, deadline, template_code, route_options, state, version,
           kind, priority, domain_id, experience,
           EXISTS(SELECT FROM stages s WHERE (s.user_id,s.goal_id)=(goals.user_id,goals.id)) AS has_route
      FROM goals WHERE user_id=:uid AND state<>'trashed'
"""


def owned_goal(db: Connection, uid: int, key: UUID, *, lock: bool = False) -> tuple[int, Goal]:
    sql = GOAL_SQL + " AND public_id=:key" + (" FOR UPDATE" if lock else "")
    row = db.execute(text(sql), {"uid": uid, "key": key}).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "未找到该学习目标。")
    return row.id, goal_row(row)


def resolve_goal(
    db: Connection, body: PreviewInput | GoalCreate, *, discovery: bool = False
) -> GoalInfo:
    description = body.description if isinstance(body, PreviewInput) else None
    intent = description or body.title or ""
    if not (intent or body.template_id):
        raise Problem(422, "VALIDATION_FAILED", "请输入目标或选择预设。")
    template = None
    options = body.options()
    if body.focus_only and not discovery:
        raise Problem(409, "FEATURE_DISABLED", "当前无法使用局部排错入口，请刷新后重试。")
    if body.target_topic_ids:
        if not body.title or (not body.criteria and not discovery) or body.template_id:
            raise Problem(
                422,
                "VALIDATION_FAILED",
                "自选知识点时，请填写目标名称并取消预设。"
                if discovery
                else "自选知识点时，请填写标题和可核对的完成条件并取消预设。",
            )
    else:
        code = body.template_id
        if code and conflicting_language(body.title or intent):
            raise Problem(422, "INVALID_REFERENCE", "该预设使用 Python，请核对目标语言或解除预设。")
        # A manual edit can explicitly detach a previously suggested preset.
        # Older title-only requests omit the field and still get local matching.
        if discovery and not code and "template_id" not in body.model_fields_set:
            kind, code = classify(intent)
            if kind == "rename":
                options = options.model_copy(
                    update={"target_topic_ids": ["py.rename"], "focus_only": True}
                )
        elif (
            not discovery
            and not code
            and (description or "template_id" not in body.model_fields_set)
        ):
            code = match_preset(intent)
        if code:
            template = preset_templates(db, code).get(code)
            if body.template_id and not template:
                raise Problem(422, "INVALID_REFERENCE", "目标预设已不可用，请重新选择。")
    return GoalInfo(
        title=body.title or (template.title if template else intent[:200]),
        criteria=body.criteria or (template.criteria if template else ""),
        kind=body.kind,
        priority=body.priority,
        domain_id=body.domain_id,
        experience=body.experience,
        deadline=body.deadline,
        template_id=template.code if template else None,
        options=options,
    )


def goal_plan(db: Connection, goal: GoalInfo, uid: int) -> RoutePlan:
    if not (goal.template_id or goal.options.target_topic_ids):
        raise Problem(422, "INVALID_REFERENCE", "请选择目标预设或具体知识点。")
    return plan_route(db, goal.options, uid, domain_id=goal.domain_id, template_id=goal.template_id)


def preview_of(db: Connection, goal: GoalInfo, uid: int) -> Preview:
    plan = goal_plan(db, goal, uid)
    # Pure preview and confirmed goal use the same revision when their content matches.
    fields = goal.model_dump(mode="json", include=set(GoalInfo.model_fields))
    # Fit the opaque revision into a JavaScript safe integer. New goals start at v1.
    version = goal.version if isinstance(goal, Goal) else 1
    # Exposing the existing format label must not invalidate an unchanged older preview.
    # Resource versions and the selected chapters below still protect content changes.
    snapshot = plan.model_dump(mode="json")
    for stage in snapshot["stages"]:
        for step in stage["steps"]:
            if step["material"]:
                step["material"].pop("kind", None)
    inputs = [fields, version, snapshot]
    if member(db, uid):
        # A new approved edition can retain the same title, item id and URL.
        items = [s.material.item_id for stage in plan.stages for s in stage.steps if s.material]
        versions = db.execute(
            text("""
            SELECT i.code,r.version FROM resource_items i JOIN resources r ON r.code=i.resource_code
            WHERE i.code=ANY(:items) AND (r.owner_id IS NULL OR r.owner_id=:uid)
            ORDER BY i.code
        """),
            {"uid": uid, "items": items},
        )
        inputs.append([list(row) for row in versions])
    revision = int(fingerprint(inputs)[:13], 16)
    return Preview(goal=goal, missing=[], plan=plan, input_revision=revision)


@router.get("/domains")
def domains(request: Request, current: Current, db: Database) -> Result[list[dict]]:
    available = db.execute(
        text("""
        SELECT code AS id,title FROM learning_domains WHERE active
        ORDER BY code<>'python',code
    """)
    ).mappings()
    topics: dict[str, list] = {}
    for topic in db.execute(
        text("""
        SELECT code AS id,name,description,domain_id FROM topics WHERE active ORDER BY name,code
    """)
    ).mappings():
        topics.setdefault(topic["domain_id"], []).append(dict(topic))
    presets = []
    active = {topic["id"] for topic in topics.get("python", [])}
    parents = required_parents(db)
    for template in preset_templates(db).values():
        try:
            ids = preset_topic_ids(template.stages, parents)
        except Problem as exc:
            if exc.code != "DEPENDENCY_CYCLE":
                raise
            continue
        if active.issuperset(ids):
            presets.append(
                {
                    "id": template.code,
                    "title": template.title,
                    "criteria": template.criteria,
                    "topic_ids": ids,
                }
            )
    data = []
    defaults = effective_preferences(db, current.user_id)
    for domain in available:
        domain_topics = topics.get(domain["id"], [])
        data.append(
            {
                **domain,
                "presets": presets if domain["id"] == "python" else [],
                "defaults": defaults,
                "starting_points": [t for t in domain_topics if t["id"] in STARTING_POINTS],
                "topics": domain_topics,
            }
        )
    return Result(data=data, trace_id=request.state.trace_id)


@router.post("/goal-previews")
def preview_goal(
    body: PreviewInput, request: Request, current: Current, db: Database
) -> Result[Preview]:
    discovery = enabled(db, current.user_id, "discovery_v2")
    goal = resolve_goal(db, body, discovery=discovery)
    result = (
        preview_of(db, goal, current.user_id)
        if goal.template_id or goal.options.target_topic_ids
        else Preview(
            goal=goal,
            missing=[
                "可先保存这个目标，稍后选择路线或知识点。"
                if discovery
                else "你希望独立完成什么任务？也可以选择预设或手填目标并自选知识点。"
            ],
            plan=None,
            input_revision=None,
        )
    )
    return Result(data=result, trace_id=request.state.trace_id)


def insert_pending(db: Connection, uid: int, info: GoalInfo) -> UUID:
    """Save only the resolved goal. Route confirmation and scheduling are separate."""
    return db.execute(
        text("""
        INSERT INTO goals (user_id,title,criteria,deadline,template_code,route_options,state,
                           kind,priority,domain_id,experience)
        VALUES (:uid,:title,:criteria,:deadline,:code,:options,'pending',
                :kind,:priority,:domain,:experience) RETURNING public_id
    """),
        {
            "uid": uid,
            "title": info.title,
            "criteria": info.criteria,
            "deadline": info.deadline,
            "code": info.template_id,
            "kind": info.kind,
            "priority": info.priority,
            "domain": info.domain_id,
            "experience": info.experience,
            "options": Jsonb(info.options.model_dump(mode="json")),
        },
    ).scalar_one()


@router.post("/goals", status_code=201)
def create_goal(
    body: GoalCreate, request: Request, response: Response, current: Current, db: Database
) -> Result[Goal]:
    uid = current.user_id
    lock_current(db, request, current)
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        _, goal = owned_goal(db, uid, UUID(write.replay))
    else:
        guard_legacy_learning(db, uid)
        discovery = enabled(db, uid, "discovery_v2")
        info = resolve_goal(db, body, discovery=discovery)
        # Verify references before consuming the draft. Missing chapters alone
        # are a legitimate reason to keep a pending goal.
        if info.template_id or info.options.target_topic_ids:
            goal_plan(db, info, uid)
        elif not discovery:
            raise Problem(422, "VALIDATION_FAILED", "请明确选择预设或自选知识点。")
        elif (
            info.options.known_topic_ids
            or info.options.selected_resources
            or info.options.focus_only
        ):
            raise Problem(422, "INVALID_REFERENCE", "请先选择路线，再设置起点或材料。")
        elif not db.scalar(
            text("SELECT 1 FROM learning_domains WHERE code=:code AND active"),
            {"code": info.domain_id},
        ):
            raise Problem(422, "INVALID_REFERENCE", "请选择可用的学习领域。")
        if body.source_ref and body.source_version:
            if (
                body.analysis_id
                and check_candidate(db, uid, body.analysis_id, request)[0] != body.source_ref.id
            ):
                raise source_changed()
            source = consume_draft(db, uid, body.source_ref, body.source_version)
            if source.analysis_id != body.analysis_id or (
                source.mode == "preset" and source.template_id != info.template_id
            ):
                raise source_changed()
        if body.discovery_version is not None:
            from app.discovery import consume

            consume(db, uid, body.discovery_version)
        key = insert_pending(db, uid, info)
        write.remember(str(key))
        _, goal = owned_goal(db, uid, key)
    response.headers["ETag"] = goal.etag
    response.headers["Location"] = f"/api/v1/goals/{goal.id}"
    return Result(data=goal, trace_id=request.state.trace_id)


@router.get("/goals")
def list_goals(request: Request, current: Current, db: Database) -> Result[list[Goal]]:
    rows = db.execute(text(GOAL_SQL + " ORDER BY id"), {"uid": current.user_id})
    return Result(data=[goal_row(row) for row in rows], trace_id=request.state.trace_id)


@router.get("/goals/{goal_id}")
def get_goal(
    goal_id: UUID, request: Request, response: Response, current: Current, db: Database
) -> Result[Goal]:
    _, goal = owned_goal(db, current.user_id, goal_id)
    response.headers["ETag"] = goal.etag
    return Result(data=goal, trace_id=request.state.trace_id)
