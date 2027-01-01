"""Only allow grounded, typed suggestions. Provider aliases never become database keys."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text

from app import goal_provider
from app.config import GoalProvider, Settings
from app.goal_provider import ProviderFailure
from app.http import Problem
from app.journal_extract import _duration
from app.model_access import key_loader, private
from app.profile import DurationAdvice, DurationEvidence, review_evidence
from app.route_planner import reviewed_chapters
from app.service_policy import FLAGS
from app.service_templates import prompt
from app.writes import fingerprint

TextPurpose = Literal["journal_extract", "resource_mapping", "resource_recommendation"]
Purpose = Literal[TextPurpose, "profile_review"]
Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$")]
_UNSAFE = re.compile(
    r"(?i)</?[a-z][^>]*>|(?:https?|file|data|ftp|javascript|mailto):|www\.|//|"
    r"(?:tool_calls?|role|system|prompt|instructions?|function_call|url|[a-z]+_id)['\"]?[:=]|"
    r"(?<![a-z0-9])(?:py\.[\w.-]+|[krt]\d+)(?![a-z0-9])|"
    r"[a-z0-9-]+\.[a-z]{2,}/|\[[^\]]*\]\("
)


def unsafe(value: str) -> bool:
    norm = normalize("NFKC", value)
    compact = "".join(norm.split())
    return (
        not compact
        or private(norm)
        or private(compact)
        or bool(_UNSAFE.search(compact))
        or any(not char.isprintable() and char not in "\r\n\t" for char in norm)
    )


def _plain(value: str) -> str:
    if unsafe(value) or not value.isprintable():
        raise ValueError("只接受简短纯文本。")
    return value


Plain = Annotated[str, Field(min_length=1, max_length=180), AfterValidator(_plain)]
Title = Annotated[str, Field(min_length=1, max_length=120), AfterValidator(_plain)]
TopicRef = Annotated[str, Field(pattern=r"^k[1-9][0-9]?$")]


class Strict(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        str_strip_whitespace=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


class Submission(Strict):
    purpose: TextPurpose
    confirmed: bool
    text: str = Field(min_length=1, max_length=3000)
    item_codes: list[Code] = Field(default_factory=list, max_length=5)
    public_review: bool = False

    @model_validator(mode="after")
    def confirm(self):
        compare = self.purpose == "resource_recommendation"
        if (
            not self.confirmed
            or (self.public_review and self.purpose != "resource_mapping")
            or (compare and len(self.item_codes) < 2)
            or (not compare and self.item_codes)
            or len(set(self.item_codes)) != len(self.item_codes)
            or "\x00" in self.text
        ):
            raise ValueError("请核对用途、内容和确认选项。")
        return self


class ProfileSubmission(Strict):
    purpose: Literal["profile_review"]
    confirmed: bool

    @model_validator(mode="after")
    def confirm(self):
        if not self.confirmed:
            raise ValueError("请先核对要发送的本人统计。")
        return self


class Activity(Strict):
    label: Title
    duration_min: int | None = Field(ge=0, le=1440)
    topic_refs: list[TopicRef] = Field(max_length=8)
    difficulty: Annotated[str, Field(min_length=1, max_length=300), AfterValidator(_plain)] | None
    evidence: Plain = Field(max_length=160)


class Journal(Strict):
    activities: list[Activity] = Field(max_length=12)
    questions: list[Plain] = Field(max_length=3)


class Chapter(Strict):
    title: Title
    topic_refs: list[TopicRef] = Field(max_length=8)
    unknown_topics: list[Title] = Field(max_length=5)


class Mapping(Strict):
    chapters: list[Chapter] = Field(max_length=12)
    gaps: list[Plain] = Field(max_length=5)


class Choice(Strict):
    ref: str = Field(pattern=r"^r[1-5]$")
    reason: Plain


class Recommendation(Strict):
    choices: list[Choice] = Field(max_length=5)
    missing_topics: list[Plain] = Field(max_length=5)


type Candidate = Journal | Mapping | Recommendation | DurationAdvice


@dataclass(frozen=True)
class Context:
    topics: dict[str, tuple[str, str]]
    items: dict[str, dict]
    evidence: DurationEvidence | None = None

    @property
    def tag(self) -> str:
        if self.evidence:
            return self.evidence.tag
        return fingerprint([self.topics, self.items])

    def for_input(self, content: str) -> "Context":
        """Prioritize explicit public names without sending the entire catalog."""
        if len(self.topics) <= 32:
            return self
        query = "".join(content.casefold().split())
        ordered = sorted(
            self.topics.values(), key=lambda pair: "".join(pair[1].casefold().split()) not in query
        )
        return Context({f"k{i}": pair for i, pair in enumerate(ordered[:32], 1)}, {})


def context(db: Connection, purpose: str, codes: list[str], *, uid: int | None = None) -> Context:
    if purpose == "profile_review":
        if uid is None or codes:
            raise Problem(409, "SOURCE_CHANGED", "请重新核对本人统计。")
        return Context({}, {}, review_evidence(db, uid))
    # Use the route planner's reviewed allowlist, including its live publication checks.
    if purpose == "resource_recommendation":
        reviewed = reviewed_chapters(db, item_ids=codes)
        public = dict(
            db.execute(
                text("""
            SELECT i.code,r.version FROM resource_items i JOIN resources r ON r.code=i.resource_code
             WHERE i.code=ANY(:codes) AND i.active AND r.owner_id IS NULL AND r.status='published'
        """),
                {"codes": codes},
            )
            .tuples()
            .all()
        )
        items = {}
        for index, code in enumerate(codes, 1):
            matches = [v for (item, _), v in sorted(reviewed.items()) if item == code]
            if not matches or code not in public:
                raise Problem(409, "SOURCE_CHANGED", "材料已变更或尚未审核，请重新选择。")
            first = matches[0]
            items[f"r{index}"] = {
                "item_code": code,
                "title": first.title,
                "minutes": first.minutes,
                "device": first.device,
                "language": first.language,
                "guidance": [m.guidance for m in matches],
                "revision": fingerprint(
                    [public[code], [m.model_dump(mode="json") for m in matches]]
                ),
            }
        return Context({}, items)
    rows = db.execute(
        text("""
        SELECT t.code,t.name FROM topics t JOIN learning_domains d ON d.code=t.domain_id
         WHERE t.active AND d.active ORDER BY t.code
    """)
    )
    topics = {f"k{index}": (row.code, row.name) for index, row in enumerate(rows, 1)}
    return Context(topics, {})


@dataclass(frozen=True)
class Draft:
    purpose: Purpose
    content: str
    context: Context
    version: str

    def payload(self) -> dict:
        if self.purpose == "profile_review":
            if not self.context.evidence or self.content:
                raise Problem(409, "SOURCE_CHANGED", "请重新核对本人统计。")
            return self.context.evidence.summary.model_dump()
        if self.purpose == "resource_recommendation":
            materials = [
                {
                    "ref": ref,
                    **{k: v for k, v in data.items() if k not in ("item_code", "revision")},
                }
                for ref, data in self.context.items.items()
            ]
            return {"need": self.content, "materials": materials}
        return {
            "journal" if self.purpose == "journal_extract" else "outline": self.content,
            "topics": [
                {"ref": ref, "name": name} for ref, (_, name) in self.context.topics.items()
            ],
        }

    def body(self, config: GoalProvider) -> bytes:
        data = self.payload()

        # Public titles and guidance are untrusted as well.
        def check(value: object) -> bool:
            if isinstance(value, dict):
                return all(check(v) for key, v in value.items() if key != "ref")
            if isinstance(value, list):
                return all(check(v) for v in value)
            return not isinstance(value, str) or not unsafe(value)

        if not check(data):
            raise Problem(422, "PRIVATE_INPUT", "资料可能含隐私、链接或凭据，请删减后再试。")
        return goal_provider.request_body(prompt(self.purpose, self.version), data, config)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("候选不符合本次资料。")


def _unique(values: list[str]) -> None:
    _require(len(set(values)) == len(values))


_CLAUSE = re.compile(r"[^，,。！？；;!?\r\n]+")
# Other common ways to qualify a time, in addition to the local parser's exclusions.
_QUALIFIED = re.compile(
    r"总共|共计|总时长|总用时|加起来|合起来|共用|共花|共\s*(?=[\d半一二两三四五六七八九十百])|"
    r"估计|差不多|大致|接近|不到|不满|超过|至少|至多|上下|前后|以内|以上|以下|不足|"
    r"多于|少于|最多|最少|可能|不确定|不清楚|[<>≤≥≈~—–]|"
    r"(?:分钟?|小时|秒钟?)\s*(?:多|到|至|或)|[两一二三四五六七八九]\s*[两一二三四五六七八九]|"
    r"[\d一二两三四五六七八九十百]\s*(?:或|、|到|至|-)\s*[\d半一二两三四五六七八九十百]"
)


def _check_duration(activity: Activity, content: str, spans: list[tuple[int, int]]) -> None:
    evidence = activity.evidence
    left = content.find(evidence)
    _require(left >= 0)
    if activity.duration_min is None:
        return
    # A quote may omit a range endpoint, a qualifier or even the leading digit.
    # Require one unambiguous source clause and the exact same time in the quote.
    _require(content.find(evidence, left + 1) < 0)
    seconds = activity.duration_min * 60
    _require(_duration(normalize("NFKC", evidence)) == seconds)
    quote = evidence.strip("，,。！？；;!?\r\n ")
    left += evidence.index(quote)
    for match in _CLAUSE.finditer(content):
        if match.start() <= left and left + len(quote) <= match.end():
            clause = normalize("NFKC", match.group())
            _require(not content.startswith(("?", "？"), match.end()))
            _require(not _QUALIFIED.search(clause) and _duration(clause) == seconds)
            _require(match.span() not in spans)
            spans.append(match.span())
            return
    raise ValueError("请按原文分句核对时长。")


def validate(draft: Draft, raw: object) -> Candidate:
    """Repeat all checks even for typed objects returned by a local test adapter."""
    try:
        if isinstance(raw, BaseModel):
            raw = dict(raw)
        if draft.purpose == "profile_review":
            advice = DurationAdvice.model_validate(raw)
            evidence = draft.context.evidence
            _require(evidence is not None and advice.matches(evidence.summary))
            return advice
        if draft.purpose == "journal_extract":
            journal = Journal.model_validate(raw)
            _unique([a.evidence for a in journal.activities])
            _require(sum(a.duration_min or 0 for a in journal.activities) <= 1440)
            spans: list[tuple[int, int]] = []
            for activity in journal.activities:
                _unique(activity.topic_refs)
                _require(set(activity.topic_refs) <= draft.context.topics.keys())
                _check_duration(activity, draft.content, spans)
            return journal
        if draft.purpose == "resource_mapping":
            mapping = Mapping.model_validate(raw)
            _unique([c.title for c in mapping.chapters])
            for chapter in mapping.chapters:
                _unique(chapter.topic_refs)
                _unique(chapter.unknown_topics)
                _require(chapter.title in draft.content)
                _require(set(chapter.topic_refs) <= draft.context.topics.keys())
                _require(all(term in draft.content for term in chapter.unknown_topics))
            return mapping
        recommendation = Recommendation.model_validate(raw)
        refs = [c.ref for c in recommendation.choices]
        _unique(refs)
        _require(set(refs) <= draft.context.items.keys())
        _require(bool(refs or recommendation.missing_topics))
        return recommendation
    except (ValueError, TypeError, RecursionError):
        pass
    raise ProviderFailure("AI_INVALID_OUTPUT")


def resolve(candidate: Candidate, source: Context) -> dict:
    """Replace checked aliases with trusted local references. Unknown terms remain text."""
    data = candidate.model_dump()
    for entry in data.get("activities", data.get("chapters", [])):
        refs = entry.pop("topic_refs")
        entry["topic_codes"] = [source.topics[ref][0] for ref in refs]
        entry["topic_names"] = [source.topics[ref][1] for ref in refs]
    for choice in data.get("choices", []):
        item = source.items[choice.pop("ref")]
        choice.update(item_code=item["item_code"], title=item["title"])
    return data


@dataclass(frozen=True)
class Reply:
    candidate: Candidate
    input_tokens: int | None
    output_tokens: int | None
    response_model: str | None = None
    reasoning_tokens: int | None = None
    reasoning_present: bool | None = None


type Adapter = Callable[[Draft, Callable[[], None]], Reply]


def configured_adapter(settings: Settings, config: GoalProvider, purpose: str) -> Adapter | None:
    load_key = key_loader(settings, config, FLAGS[purpose])
    if not load_key:
        return None

    def invoke(draft: Draft, before_post: Callable[[], None]) -> Reply:
        if draft.purpose != purpose or not callable(before_post):
            raise ProviderFailure("AI_NOT_SENT")
        secret = load_key()

        def recheck() -> None:
            if load_key() != secret:
                raise ProviderFailure("AI_NOT_SENT")
            before_post()

        raw = goal_provider._post(draft.body(config), secret, config, before_post=recheck)
        return goal_provider.decode_response(
            raw, secret, lambda value: validate(draft, value), Reply
        )

    return invoke
