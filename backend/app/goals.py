"""One Python project template, editable before an explicit goal confirmation."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from pydantic import AliasChoices, BaseModel, Field, PositiveInt, StringConstraints, model_validator
from sqlalchemy import Connection, text

from app.auth import Current
from app.catalog import Template
from app.drafts import Source, check_candidate, consume_draft, source_changed
from app.goal_candidate import GoalInput, local_candidate
from app.http import Database, Problem, Result, active_goal_provider
from app.route_planner import RouteOptions, RoutePlan, plan_route
from app.writes import begin_write, fingerprint

router = APIRouter()
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Criteria = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class GoalFields(RouteOptions):
    kind: Literal["project"] = "project"
    domain_id: Literal["python"] = "python"
    template_id: Literal["excel-monthly"] | None = None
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
    analysis_id: UUID | None = None
    known_topic_ids: list[str] = Field(
        default_factory=list, validation_alias=AliasChoices("known_topic_ids", "starting_points")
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
    kind: Literal["project"] = "project"
    domain_id: Literal["python"] = "python"
    template_id: str | None
    deadline: date | None
    options: RouteOptions


class Goal(GoalInfo):
    id: UUID
    version: int
    state: str


class Preview(BaseModel):
    goal: GoalInfo
    missing: list[str]
    plan: RoutePlan | None
    input_revision: int | None


def monthly_template(db: Connection) -> Template:
    row = (
        db.execute(
            text("""
        SELECT code, title, criteria, stages FROM goal_templates WHERE code='excel-monthly'
    """)
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise Problem(503, "SERVICE_UNAVAILABLE", "月报材料尚未初始化。")
    return Template.model_validate(row)


def goal_row(row) -> Goal:
    return Goal(
        id=row.public_id,
        version=row.version,
        state=row.state,
        title=row.title,
        criteria=row.criteria,
        deadline=row.deadline,
        template_id=row.template_code,
        options=RouteOptions.model_validate(row.route_options),
    )


GOAL_SQL = """
    SELECT id, public_id, title, criteria, deadline, template_code, route_options, state, version
      FROM goals WHERE user_id=:uid
"""


def owned_goal(db: Connection, uid: int, key: UUID, *, lock: bool = False) -> tuple[int, Goal]:
    sql = GOAL_SQL + " AND public_id=:key" + (" FOR UPDATE" if lock else "")
    row = db.execute(text(sql), {"uid": uid, "key": key}).one_or_none()
    if not row:
        raise Problem(404, "NOT_FOUND", "未找到该学习目标。")
    return row.id, goal_row(row)


def preview_of(db: Connection, goal: GoalInfo) -> Preview:
    plan = plan_route(db, goal.options)
    # Pure preview and confirmed goal use the same revision when their content matches.
    fields = goal.model_dump(mode="json", include=set(GoalInfo.model_fields))
    # Fit the opaque revision into a JavaScript safe integer. New goals start at v1.
    version = goal.version if isinstance(goal, Goal) else 1
    revision = int(fingerprint([fields, version, plan.model_dump(mode="json")])[:13], 16)
    return Preview(goal=goal, missing=[], plan=plan, input_revision=revision)


@router.get("/domains")
def domains(request: Request, current: Current, db: Database) -> Result[list[dict]]:
    template = monthly_template(db)
    basics = (
        db.execute(
            text("""
        SELECT code AS id,name,description FROM topics
         WHERE code IN ('py.files','py.read','py.dict') ORDER BY code
    """)
        )
        .mappings()
        .all()
    )
    return Result(
        data=[
            {
                "id": "python",
                "title": "Python",
                "presets": [
                    {"id": template.code, "title": template.title, "criteria": template.criteria}
                ],
                "starting_points": [dict(row) for row in basics],
            }
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/goal-previews")
def preview_goal(
    body: PreviewInput, request: Request, current: Current, db: Database
) -> Result[Preview]:
    template = monthly_template(db)
    if not (body.description or body.title or body.template_id):
        raise Problem(422, "VALIDATION_FAILED", "请输入目标或选择月报预设。")
    candidate = local_candidate(
        GoalInput(description=body.description or body.title or template.title), template
    )
    matched = bool(body.template_id) or not candidate.missing
    goal = GoalInfo(
        title=body.title or candidate.title,
        criteria=body.criteria or (template.criteria if matched else ""),
        deadline=body.deadline,
        template_id=template.code if matched else None,
        options=body.options(),
    )
    result = (
        preview_of(db, goal)
        if matched
        else Preview(
            goal=goal,
            missing=["你想用 Python 合并不同门店的 Excel 月报吗？目前仅支持这一练习。"],
            plan=None,
            input_revision=None,
        )
    )
    return Result(data=result, trace_id=request.state.trace_id)


@router.post("/goals", status_code=201)
def create_goal(
    body: GoalCreate, request: Request, response: Response, current: Current, db: Database
) -> Result[Goal]:
    uid = current.user_id
    write = begin_write(request, response, db, uid, body)
    if write.replay:
        _, goal = owned_goal(db, uid, UUID(write.replay))
    else:
        template = monthly_template(db)
        if (
            not body.template_id
            and local_candidate(GoalInput(description=body.title), template).missing
        ):
            raise Problem(422, "VALIDATION_FAILED", "请明确选择合并 Excel 月报的目标。")
        options = body.options()
        # Verify references before consuming the draft. Missing chapters alone
        # are a legitimate reason to keep a pending goal.
        plan_route(db, options)
        if body.source_ref and body.source_version:
            if (
                body.analysis_id
                and check_candidate(db, uid, body.analysis_id, active_goal_provider(request))[0]
                != body.source_ref.id
            ):
                raise source_changed()
            if consume_draft(db, uid, body.source_ref, body.source_version) != body.analysis_id:
                raise source_changed()
        key = db.execute(
            text("""
            INSERT INTO goals (user_id,title,criteria,deadline,template_code,route_options,state)
            VALUES (:uid,:title,:criteria,:deadline,:code,:options,'pending') RETURNING public_id
        """),
            {
                "uid": uid,
                "title": body.title,
                "criteria": body.criteria or template.criteria,
                "deadline": body.deadline,
                "code": template.code,
                "options": Jsonb(options.model_dump(mode="json")),
            },
        ).scalar_one()
        write.remember(str(key))
        _, goal = owned_goal(db, uid, key)
    response.headers["Location"] = f"/api/v1/goals/{goal.id}"
    return Result(data=goal, trace_id=request.state.trace_id)


@router.get("/goals")
def list_goals(request: Request, current: Current, db: Database) -> Result[list[Goal]]:
    rows = db.execute(text(GOAL_SQL + " ORDER BY id"), {"uid": current.user_id})
    return Result(data=[goal_row(row) for row in rows], trace_id=request.state.trace_id)


@router.get("/goals/{goal_id}")
def get_goal(goal_id: UUID, request: Request, current: Current, db: Database) -> Result[Goal]:
    _, goal = owned_goal(db, current.user_id, goal_id)
    return Result(data=goal, trace_id=request.state.trace_id)
