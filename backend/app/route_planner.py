"""Read-only route previews from a preset or an explicit set of learning targets."""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from functools import cache
from statistics import fmean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import Connection, text

from app.catalog import Catalog, Code, Stage, Topic
from app.http import Problem
from app.library_store import available_link
from app.profile import Media
from app.s1 import enabled, member
from app.seed import reviewed_payload

STARTING_POINTS = {
    "py.run",
    "py.values",
    "py.text",
    "py.lists",
    "py.branch",
    "py.loop",
    "py.files",
    "py.read",
    "py.dict",
}


class RouteOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    known_topic_ids: list[Code] = Field(default_factory=list, max_length=100)
    target_topic_ids: list[Code] = Field(default_factory=list, max_length=40)
    # Keep the previous default wire form and preview revision on existing routes.
    focus_only: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    chart_sample: Literal["monthly"] | None = Field(default=None, exclude_if=lambda v: v is None)
    required_level: Literal["understood", "applied"] = "applied"
    reuse_confirmed: bool = True
    media_types: list[Media] = Field(default_factory=list, max_length=7)
    excluded_media_types: list[Media] = Field(default_factory=list, max_length=7)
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
    url: str | None
    language: str
    location: str | None = None
    kind: str | None = None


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
    personal: bool = False
    source: str | None = None
    checked_on: str | None = None
    managed: bool = False
    material_version: int = 1
    topic_id: str
    coverage: str
    guidance: str
    minutes: int
    device: str
    cost: Decimal | None
    currency: str | None = None
    position: int
    difficulty: int | None = None

    def material(self) -> Material:
        return Material.model_validate(self.model_dump())

    def allowed_by(self, options: RouteOptions) -> bool:
        if options.excluded_media_types and (
            not self.kind or self.kind in options.excluded_media_types
        ):
            return False
        return (not options.free_only or self.cost == 0) and (
            options.language == "any" or self.language == options.language
        )

    def fits(self, options: RouteOptions) -> bool:
        if not self.allowed_by(options):
            return False
        return self.coverage == "practice" or (
            self.coverage == "concept" and not requires_practice(self.topic_id, options)
        )

    def serves(self, routes: Iterable[dict]) -> bool:
        """Recheck live material metadata for every goal relying on this task."""
        return all(self.fits(RouteOptions.model_validate(route)) for route in routes)


def requires_practice(topic: str, options: RouteOptions) -> bool:
    return options.required_level == "applied" and topic != "py.dict"


def preference_notes(item: _Chapter, options: RouteOptions) -> list[str]:
    """Explain a soft preference without weakening any requested exclusion."""
    notes = []
    if options.language == "any" and options.preferred_language:
        preferred = "中文" if options.preferred_language == "zh-CN" else "英文"
        if item.language == options.preferred_language:
            notes.append(f"符合{preferred}优先。")
        else:
            notes.append(f"你优先看{preferred}，这份材料的语言不匹配，保留它供你选择。")
    if options.media_types:
        notes.append("形式符合偏好。" if item.kind in options.media_types else "形式与偏好不同。")
    if options.session_min:
        minutes = options.session_min
        notes.append(
            f"预计能在 {minutes} 分钟内读完。"
            if item.minutes <= minutes
            else f"比单次 {minutes} 分钟多 {item.minutes - minutes} 分钟，可分开看。"
        )
    return notes


def _topic_evidence(
    db: Connection, uid: int | None, options: RouteOptions
) -> tuple[set[str], set[str]]:
    """Read reusable knowledge and unresolved conflicts from the same snapshot."""
    if uid is None or member(db, uid):
        return set(), set()
    rows = db.execute(
        text("""
        SELECT topic_code,level,needs_review FROM knowledge_status
        WHERE user_id=:uid AND (needs_review OR (:reuse AND level IN ('understood','applied')))
    """),
        {"uid": uid, "reuse": options.reuse_confirmed},
    )
    confirmed: set[str] = set()
    needs_review: set[str] = set()
    for code, level, conflict in rows:
        if conflict:
            needs_review.add(code)
        elif level == "applied" or not requires_practice(code, options):
            confirmed.add(code)
    if options.required_level == "applied":
        confirmed.difference_update(options.target_topic_ids)
    return confirmed, needs_review


def confirmed_topics(db: Connection, uid: int | None, options: RouteOptions) -> set[str]:
    """Course switches reuse only confirmed knowledge, never self-declared starting points."""
    if not options.reuse_confirmed:
        return set()
    return _topic_evidence(db, uid, options)[0]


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


def manifest_matches(expected: tuple[dict, dict, dict] | None, *rows: dict) -> bool:
    # New metadata columns are not part of the original human-reviewed manifest.
    return bool(expected) and all(
        all(row.get(k) == value for k, value in reference.items())
        for reference, row in zip(expected or (), rows, strict=True)
    )


def reviewed_chapters(
    db: Connection,
    uid: int | None = None,
    *,
    item_ids: list[str] | None = None,
    topic_ids: list[str] | None = None,
    resource_id: str | None = None,
) -> dict[tuple[str, str], _Chapter]:
    if item_ids == [] or topic_ids == []:
        return {}
    expected = _reviewed_rows()
    strict = uid is not None and enabled(db, uid, "s4_learning")
    chapters = {}
    rows = db.execute(
        text("""
        SELECT to_jsonb(r), to_jsonb(i), to_jsonb(m)
          FROM resources r JOIN resource_items i ON i.resource_code = r.code
          JOIN item_topics m ON m.item_code = i.code
          JOIN topics t ON t.code=m.topic_code
          JOIN learning_domains d ON d.code=t.domain_id
         WHERE r.status='published' AND i.active AND t.active AND d.active
           AND (CAST(:resource AS text) IS NULL OR r.code=:resource)
           AND (CAST(:items AS text[]) IS NULL OR i.code=ANY(:items))
           AND (CAST(:topics AS text[]) IS NULL OR t.code=ANY(:topics))
           AND (r.owner_id IS NULL OR r.owner_id=:uid)
           AND i.minutes IS NOT NULL AND r.checked_on IS NOT NULL
           AND (NOT :strict OR NOT r.library_managed OR r.owner_id=:uid OR EXISTS (
                SELECT FROM material_reviews v WHERE v.state='published' AND v.decided_at IS NOT NULL
                  AND r.code=ANY(v.published_codes)
                  AND ((v.operation='create' AND r.version=1)
                    OR (v.operation='update' AND v.target_id=r.code AND v.base_version=r.version-1))
           ))
    """),
        {
            "uid": uid,
            "items": item_ids,
            "topics": topic_ids,
            "resource": resource_id,
            "strict": strict,
        },
    )
    for resource, item, mapping in rows:
        key = (item["code"], mapping["topic_code"])
        if not resource["library_managed"] and not manifest_matches(
            expected.get(key), resource, item, mapping
        ):
            continue
        link = item["url"] or resource["url"]
        if (link and not available_link(link)) or (strict and not link and not item["location"]):
            continue
        chapters[key] = _Chapter(
            personal=resource["owner_id"] is not None,
            source=resource["source"],
            checked_on=resource["checked_on"],
            managed=resource["library_managed"],
            material_version=resource["version"],
            item_id=item["code"],
            topic_id=mapping["topic_code"],
            resource_id=resource["code"],
            resource_title=resource["title"],
            language=resource["language"] or "未注明",
            cost=resource["cost"],
            currency=resource["currency"],
            kind=resource["kind"],
            difficulty=resource["difficulty"],
            **{**item, "url": link},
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


def aggregate_quality(
    db: Connection, codes: list[str] | None = None, *, pilot: bool = False
) -> dict[str, float]:
    """Keep the two populations separate. Only return scores above the privacy threshold."""
    threshold = db.scalar(text("SELECT group_minimum FROM catalog_revision"))
    if threshold is None or codes == []:
        return {}
    if pilot:
        # Both planning and switching supply only eligible, reviewed chapters.
        # A new edition starts without ratings, even when its code is unchanged.
        contributors = """
          SELECT f.resource_code,f.user_id,avg(f.helpful::int) AS positive
          FROM s1_material_feedback f JOIN users u ON u.id=f.user_id
          JOIN s1_rollout s ON s.user_id=f.user_id
          JOIN resources m ON m.code=f.resource_code AND m.version=f.resource_version
          WHERE u.allow_group_stats AND u.status='active' AND u.role='learner'
            AND m.owner_id IS NULL AND m.status='published' AND m.checked_on IS NOT NULL
            AND (CAST(:codes AS text[]) IS NULL OR f.resource_code=ANY(:codes))
          GROUP BY f.resource_code,f.user_id
        """
    else:
        contributors = """
          SELECT i.resource_code,r.user_id,
                 avg(CASE WHEN r.feeling IN ('基本理解','很顺利') THEN 1.0 ELSE 0.0 END) AS positive
          FROM study_records r JOIN users u ON u.id=r.user_id
          JOIN resource_items i ON i.code=r.item_code
          JOIN resources m ON m.code=i.resource_code
          WHERE u.allow_group_stats AND u.status='active' AND u.role='learner'
            AND NOT EXISTS (SELECT FROM s1_rollout s WHERE s.user_id=r.user_id)
            AND r.deleted_at IS NULL AND r.feeling IN ('基本理解','很顺利','有些困难')
            AND i.active AND m.owner_id IS NULL AND m.status='published'
            AND (CAST(:codes AS text[]) IS NULL OR i.resource_code=ANY(:codes))
          GROUP BY i.resource_code,r.user_id
        """
    rows = db.execute(
        text(f"""
        WITH contributors AS ({contributors})
        SELECT resource_code,avg(positive) FROM contributors
         GROUP BY resource_code HAVING count(*)>=:threshold
    """),
        {"threshold": threshold, "codes": codes},
    )
    return {code: float(score) for code, score in rows}


def _plan_stage(
    ordinal: int,
    stage: Stage,
    topics: list[Topic],
    parents: dict[str, set[str]],
    chapters: list[_Chapter],
    options: RouteOptions,
    confirmed: set[str] | None = None,
    feedback: dict[str, float] | None = None,
    needs_review: set[str] | None = None,
    independent: bool = False,
    explain: bool = False,
) -> StagePlan:
    known = STARTING_POINTS.intersection(options.known_topic_ids) | (confirmed or set())
    # A saved starting point cannot override a newer conflict, even with reuse off.
    if needs_review:
        known.difference_update(needs_review)
    # A self-declared starting point may omit a prerequisite, never the practice
    # explicitly selected as the target of a new goal.
    if options.target_topic_ids and options.required_level == "applied":
        known.difference_update(options.target_topic_ids)
    todo = {t.code: t for t in topics if t.code not in known}
    practice = {code for code in todo if requires_practice(code, options)}
    selected = options.selected_resources.get(str(ordinal))
    preferred = options.preferred_language if options.language == "any" else None
    session = options.session_min

    def item_order(item: _Chapter):
        return (session is not None and item.minutes > session, item.position, item.item_id)

    by_resource: dict[str, dict[str, _Chapter]] = defaultdict(dict)
    for item in sorted(chapters, key=item_order):
        if explain and item.personal and item.resource_id != selected:
            # An owner's own book is available for explicit selection only.
            # Choosing it on one stage never opts in the rest of the route.
            continue
        if item.topic_id in todo and item.fits(options):
            by_resource[item.resource_id].setdefault(item.topic_id, item)

    stage_feedback = {k: v for k, v in (feedback or {}).items() if k in by_resource}

    def rank(code: str):
        covered = by_resource[code]
        items = {item.item_id: item for item in covered.values()}
        language = next(iter(items.values())).language
        level = next(iter(items.values())).difficulty
        difficulty_fit = (
            0.5
            if level is None
            else fmean(max(0.0, 1 - abs(level - todo[t].difficulty) / 4) for t in covered)
        )
        quality = (3 + (1 if practice.intersection(covered) else 0.5)) / 4
        if stage_feedback:
            # Unrated alternatives are neutral, not implicitly rated 100% positive.
            quality = 0.9 * quality + 0.1 * stage_feedback.get(code, 0.5)
        preference: list[float] = []
        if preferred:
            preference.append(float(language == preferred))
        if options.media_types:
            preference.append(float(next(iter(items.values())).kind in options.media_types))
        score = _score(
            len(covered) / len(todo),
            difficulty_fit,
            quality,
            fmean(preference) if preference else 0.5,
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
            reason += (
                ("可另看" if independent else "需补练") + "、".join(missing) + "，见对应步骤。"
            )
        elif practice:
            reason += "含本阶段的练习。" if independent else "包含全部必做练习。"
        if preferred == item.language:
            reason += "符合语言偏好。"
        elif preferred and explain:
            reason += "本材料语言与偏好不同，按可覆盖的步骤提供。"
        if item.kind in options.media_types:
            reason += "符合材料形式偏好。"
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
            reason = (
                "这一项已有章节，可以先看，其他步骤稍后再补选。"
                if independent
                else "此项有对应章节，仍需按顺序补齐本阶段缺少的练习。"
            )
        elif item.resource_id != primary.resource_id:
            reason = f"主材料未覆盖「{topic.name}」，用《{item.title}》补齐。"
        else:
            reason = f"主材料中对应「{topic.name}」的章节。"
        if item and explain:
            reason += "".join(preference_notes(item, options))
        if needs_review and code in needs_review:
            reason = "学习依据有冲突，请先复核。" + reason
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


def plan_route(
    db: Connection,
    options: RouteOptions,
    uid: int | None = None,
    *,
    domain_id: str = "python",
    template_id: str | None = None,
) -> RoutePlan:
    stages, groups, parents, topics = route_scope(db, options, domain_id, template_id)
    if not options.target_topic_ids:
        # Treat the preset's final exercise as an explicit practice target only
        # while planning. The stored preset still has no custom topic selection.
        options = options.model_copy(update={"target_topic_ids": [stages[-1].topics[-1]]})
    confirmed, needs_review = _topic_evidence(db, uid, options)

    chapters = list(reviewed_chapters(db, uid, topic_ids=list(topics)).values())
    independent = uid is not None and member(db, uid)
    explain = uid is not None and enabled(db, uid, "s4_learning")
    feedback = (
        aggregate_quality(
            db, sorted({i.resource_id for i in chapters if i.fits(options)}), pilot=independent
        )
        if uid is not None
        else {}
    )
    plans = [
        _plan_stage(
            i,
            stage,
            [topics[c] for c in group],
            parents,
            chapters,
            options,
            confirmed,
            feedback,
            needs_review=needs_review,
            independent=independent,
            explain=explain,
        )
        for i, (stage, group) in enumerate(zip(stages, groups, strict=True), 1)
    ]
    tasks = {step.topic_id for plan in plans for step in plan.steps}
    dependencies = sorted(
        (before, after) for after in tasks for before in parents.get(after, ()) if before in tasks
    )
    return RoutePlan(
        stages=plans, gaps=[gap for plan in plans for gap in plan.gaps], dependencies=dependencies
    )


def preset_templates(db: Connection, code: str | None = None):
    from pydantic import ValidationError

    from app.catalog import Template
    from app.goal_candidate import PRESET_CODES

    codes = [item for item in PRESET_CODES if code is None or code == item]
    templates: dict[str, Template] = {}
    for row in db.execute(
        text("SELECT code,title,criteria,stages FROM goal_templates WHERE code=ANY(:codes)"),
        {"codes": codes},
    ).mappings():
        try:
            templates[row["code"]] = Template.model_validate(row)
        except ValidationError:
            # An invalid optional pack must not keep the other presets from opening.
            continue
    return {key: templates[key] for key in codes if key in templates}


def required_parents(db: Connection) -> dict[str, set[str]]:
    parents: dict[str, set[str]] = defaultdict(set)
    for before, after in db.execute(
        text("SELECT from_code, to_code FROM topic_edges WHERE kind='required'")
    ):
        parents[after].add(before)
    return parents


def preset_topic_ids(stages: list[Stage], parents: dict[str, set[str]]) -> list[str]:
    return [code for group in _ordered_topics(stages, parents) for code in group]


def route_scope(
    db: Connection, options: RouteOptions, domain_id: str, template_id: str | None
) -> tuple[list[Stage], list[list[str]], dict[str, set[str]], dict[str, Topic]]:
    """Validate the full prerequisite closure before selecting any chapters."""
    if options.chart_sample and template_id != "sales-chart":
        raise Problem(422, "INVALID_REFERENCE", "请只在销售额图表中选择月报练习。")
    if options.focus_only and (
        template_id
        or domain_id != "python"
        or options.target_topic_ids != ["py.rename"]
        or options.known_topic_ids
    ):
        raise Problem(422, "INVALID_REFERENCE", "排错入口只定位统一表头，其他内容请单独选择。")
    if options.focus_only:
        stages = [
            Stage(
                title="排查金额列",
                topics=["py.rename"],
                milestone="核对金额列名和单位，看看两家门店的金额是否回到了同一列。",
            )
        ]
    elif options.target_topic_ids:
        if template_id is not None:
            raise Problem(422, "INVALID_REFERENCE", "请选择知识点或单独使用预设。")
        targets = list(dict.fromkeys(options.target_topic_ids))
        stages = [
            Stage(
                title="按知识点学习",
                topics=targets,
                milestone="能独立完成所选练习并核对结果。"
                if options.required_level == "applied"
                else "用自己的话解释所选概念，举出一个使用场景。",
            )
        ]
    else:
        if domain_id != "python" or options.required_level != "applied":
            raise Problem(422, "INVALID_REFERENCE", "预设要求 Python 实践，请核对目标范围。")
        code = template_id if template_id is not None else "excel-monthly"
        template = preset_templates(db, code).get(code)
        if not template:
            raise Problem(422, "INVALID_REFERENCE", "目标预设已不可用，请重新选择。")
        stages = template.stages
        if code == "sales-chart" and options.chart_sample == "monthly":
            milestones = [
                "先把练习 03 和 04 的五行明细按门店求和。核对新甲、新乙、丙分别为 100、100、35 元。",
                "用零基线绘制柱状图，交换整行顺序后保存并重开 PNG，核对每家店的金额和单位。",
            ]
            stages = [
                stage.model_copy(update={"milestone": milestones[i]})
                if i < len(milestones)
                else stage
                for i, stage in enumerate(stages)
            ]
    if options.selected_resources.keys() - {str(i) for i in range(1, len(stages) + 1)}:
        raise Problem(422, "INVALID_REFERENCE", "请选择路线内的阶段。")

    # A troubleshooting visit is a deliberate single step. It never marks its
    # prerequisites as known or changes their position in other goals.
    parents = {} if options.focus_only else required_parents(db)
    groups = _ordered_topics(stages, parents)
    required = {code for group in groups for code in group}
    topics = {
        row["code"]: Topic.model_validate(row)
        for row in db.execute(
            text("""SELECT t.code,t.name,t.description,t.minutes,t.difficulty
                 FROM topics t JOIN learning_domains d ON d.code=t.domain_id
                 WHERE t.active AND d.active AND t.domain_id=:domain AND t.code=ANY(:needed)"""),
            {"domain": domain_id, "needed": list(required)},
        ).mappings()
    }
    if required - topics.keys() or set(options.known_topic_ids) - (required & STARTING_POINTS):
        raise Problem(422, "INVALID_REFERENCE", "请核对路线中的知识点。")

    return stages, groups, parents, topics
