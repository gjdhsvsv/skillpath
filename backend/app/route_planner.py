"""Read-only route preview for the monthly workbook template."""

from collections import defaultdict
from decimal import Decimal
from functools import cache
from statistics import fmean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from app.catalog import Catalog, Stage, Topic
from app.http import Problem
from app.seed import reviewed_payload

_FOUNDATIONS = {"py.files", "py.read", "py.dict"}


class RouteOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    known_topic_ids: list[str] = Field(default_factory=list)
    language: Literal["any", "zh-CN", "en"] = "any"
    free_only: bool = True
    preferred_language: Literal["zh-CN", "en"] | None = None
    session_min: int | None = Field(default=None, gt=0)
    selected_resources: dict[str, str] = Field(default_factory=dict)


class Pick(BaseModel):
    resource_id: str
    title: str
    reason: str


class Material(BaseModel):
    item_id: str
    resource_id: str
    resource_title: str
    title: str
    url: str
    language: str


class Step(BaseModel):
    topic_id: str
    title: str
    minutes: int
    device: str
    completion_rule: str
    reason: str
    material: Material | None


class StagePlan(BaseModel):
    ordinal: int
    title: str
    milestone: str
    primary: Pick | None
    alternatives: list[Pick]
    steps: list[Step]
    gaps: list[str]
    skipped: list[str]


class RoutePlan(BaseModel):
    stages: list[StagePlan]
    gaps: list[str]
    dependencies: list[tuple[str, str]]


class _Chapter(Material):
    topic_id: str
    coverage: str
    guidance: str
    minutes: int
    device: str
    cost: Decimal
    position: int

    def material(self) -> Material:
        return Material.model_validate(self.model_dump())


@cache
def _reviewed_rows() -> dict[tuple[str, str], tuple[dict, dict, dict]]:
    """Only cache the reviewed local manifest. Publication is checked on every read."""
    pack = reviewed_payload(Catalog.load())
    if pack is None:
        return {}
    resources = {r["code"]: {**r, "status": "published"} for r in pack["resources"]}
    items = {i["code"]: i for i in pack["items"]}
    rows = {}
    for mapping in pack["mappings"]:
        item = items[mapping["item_code"]]
        resource = resources[item["resource_code"]]
        rows[item["code"], mapping["topic_code"]] = (resource, item, mapping)
    return rows


def reviewed_chapters(db: Connection) -> dict[tuple[str, str], _Chapter]:
    expected = _reviewed_rows()
    chapters = {}
    rows = db.execute(
        text("""
        SELECT to_jsonb(r), to_jsonb(i), to_jsonb(m)
          FROM resources r JOIN resource_items i ON i.resource_code = r.code
          JOIN item_topics m ON m.item_code = i.code
         WHERE r.status = 'published'
    """)
    )
    for resource, item, mapping in rows:
        key = (item["code"], mapping["topic_code"])
        if expected.get(key) != (resource, item, mapping):
            continue
        chapters[key] = _Chapter(
            item_id=item["code"],
            topic_id=mapping["topic_code"],
            resource_id=resource["code"],
            resource_title=resource["title"],
            language=resource["language"],
            cost=resource["cost"],
            **item,
            **mapping,
        )
    return chapters


def _ordered_topics(stages: list[Stage], parents: dict[str, set[str]]) -> list[list[str]]:
    """Insert missing prerequisites at first use, preserving template order where possible."""
    order = [code for stage in stages for code in stage.topics]
    index = {code: i for i, code in enumerate(order)}
    done: set[str] = set()
    path: list[str] = []

    def visit(code: str, result: list[str]) -> None:
        if code in done:
            return
        if code in path:
            cycle = [code, *reversed(path[path.index(code) :])]
            raise Problem(422, "DEPENDENCY_CYCLE", "前置关系成环 " + " → ".join(cycle))
        path.append(code)
        for parent in sorted(parents.get(code, ()), key=lambda p: (index.get(p, len(order)), p)):
            visit(parent, result)
        path.pop()
        done.add(code)
        result.append(code)

    groups = []
    for stage in stages:
        group: list[str] = []
        for code in stage.topics:
            visit(code, group)
        groups.append(group)
    return groups


def _score(
    coverage: float,
    difficulty: float,
    quality: float,
    preference: float,
    time_fit: float,
    continuity: float,
) -> float:
    return (
        30 * coverage
        + 25 * difficulty
        + 15 * quality
        + 15 * preference
        + 10 * time_fit
        + 5 * continuity
    )


def _plan_stage(
    ordinal: int,
    stage: Stage,
    topics: list[Topic],
    parents: dict[str, set[str]],
    chapters: list[_Chapter],
    options: RouteOptions,
) -> StagePlan:
    known = _FOUNDATIONS.intersection(options.known_topic_ids)
    todo = {t.code: t for t in topics if t.code not in known}
    practice = todo.keys() - {"py.dict"}
    selected = options.selected_resources.get(str(ordinal))
    preferred = options.preferred_language if options.language == "any" else None
    session = options.session_min

    def item_order(item: _Chapter):
        return (session is not None and item.minutes > session, item.position, item.item_id)

    by_resource: dict[str, dict[str, _Chapter]] = defaultdict(dict)
    for item in sorted(chapters, key=item_order):
        if item.topic_id not in todo or (options.free_only and item.cost != 0):
            continue
        if options.language != "any" and item.language != options.language:
            continue
        if item.coverage == ("practice" if item.topic_id in practice else "concept"):
            by_resource[item.resource_id].setdefault(item.topic_id, item)

    def rank(code: str):
        covered = by_resource[code]
        items = {item.item_id: item for item in covered.values()}
        language = next(iter(items.values())).language
        # M1 has no material difficulty. Publication verifies source, location and
        # mapping. A concept-only chapter has no explicit evidence of exercises.
        quality = (3 + (1 if practice.intersection(covered) else 0.5)) / 4
        score = _score(
            len(covered) / len(todo),
            0.5,
            quality,
            language == preferred if preferred else 0.5,
            fmean(i.minutes <= session for i in items.values()) if session else 0.5,
            code == selected if selected is not None else 0.5,
        )
        ready = any(todo.keys().isdisjoint(parents.get(t, ())) for t in covered)
        return (-score, not ready, -len(covered), code)

    ranked = sorted(by_resource, key=rank)
    supplements: dict[str, _Chapter] = {}
    for resource in ranked:
        for topic_id, chapter in by_resource[resource].items():
            supplements.setdefault(topic_id, chapter)
    eligible = [code for code in ranked if practice <= by_resource[code].keys()]
    if not eligible and practice <= supplements.keys():
        eligible = [code for code in ranked if practice.intersection(by_resource[code])]
    if selected is not None:
        if selected not in eligible:
            raise Problem(422, "INVALID_REFERENCE", f"请重新选择第 {ordinal} 阶段的主材料。")
        eligible.remove(selected)
        eligible.insert(0, selected)

    def pick(code: str) -> Pick:
        covered = by_resource[code]
        item = next(iter(covered.values()))
        reason = f"覆盖 {len(covered)}/{len(todo)} 项学习要求。"
        missing = [t.name for t in todo.values() if t.code in practice and t.code not in covered]
        if missing:
            reason += "需补练" + "、".join(missing) + "，见对应步骤。"
        elif practice:
            reason += "包含全部必做练习。"
        if preferred == item.language:
            reason += "符合语言偏好。"
        if len(eligible) == 1:
            reason += "暂无合格备选。"
        if selected == code:
            reason = "已按你的选择保留。" + reason
        return Pick(resource_id=code, title=item.resource_title, reason=reason)

    primary = pick(eligible[0]) if eligible else None
    main = by_resource[primary.resource_id] if primary else {}
    steps, gaps = [], []
    for code, topic in todo.items():
        item = main.get(code) or supplements.get(code)
        if item is None:
            need = "练习" if code in practice else "讲解"
            reason = f"「{topic.name}」缺少符合当前条件的已发布{need}章节。"
            gaps.append(reason)
        elif primary is None:
            reason = "此项有对应章节，仍需按顺序补齐本阶段缺少的练习。"
        elif item.resource_id != primary.resource_id:
            reason = f"主材料未覆盖「{topic.name}」，用《{item.title}》补齐。"
        else:
            reason = f"主材料中对应「{topic.name}」的章节。"
        steps.append(
            Step(
                topic_id=code,
                title=topic.name,
                minutes=item.minutes if item else topic.minutes,
                device=item.device if item else ("computer" if code in practice else "any"),
                completion_rule=item.guidance if item else topic.description,
                reason=reason,
                material=item.material() if item else None,
            )
        )

    return StagePlan(
        ordinal=ordinal,
        title=stage.title,
        milestone=stage.milestone,
        primary=primary,
        alternatives=[pick(code) for code in eligible[1:]],
        steps=steps,
        gaps=gaps,
        skipped=[t.name for t in topics if t.code in known],
    )


def plan_route(db: Connection, options: RouteOptions) -> RoutePlan:
    template = db.scalar(text("SELECT stages FROM goal_templates WHERE code='excel-monthly'"))
    if not template:
        raise Problem(422, "INVALID_REFERENCE", "月报路线模板不可用。")
    stages = [Stage.model_validate(row) for row in template]
    if options.selected_resources.keys() - {str(i) for i in range(1, len(stages) + 1)}:
        raise Problem(422, "INVALID_REFERENCE", "请选择路线内的阶段。")

    parents: dict[str, set[str]] = defaultdict(set)
    for before, after in db.execute(
        text("SELECT from_code, to_code FROM topic_edges WHERE kind='required'")
    ):
        parents[after].add(before)
    groups = _ordered_topics(stages, parents)
    required = {code for group in groups for code in group}
    topics = {
        row["code"]: Topic.model_validate(row)
        for row in db.execute(
            text("SELECT code, name, description, minutes, difficulty FROM topics")
        ).mappings()
    }
    if required - topics.keys() or set(options.known_topic_ids) - required:
        raise Problem(422, "INVALID_REFERENCE", "请核对路线中的知识点。")

    chapters = list(reviewed_chapters(db).values())
    plans = [
        _plan_stage(i, stage, [topics[c] for c in group], parents, chapters, options)
        for i, (stage, group) in enumerate(zip(stages, groups, strict=True), 1)
    ]
    tasks = {step.topic_id for plan in plans for step in plan.steps}
    dependencies = sorted(
        (before, after) for after in tasks for before in parents.get(after, ()) if before in tasks
    )
    return RoutePlan(
        stages=plans, gaps=[gap for plan in plans for gap in plan.gaps], dependencies=dependencies
    )
