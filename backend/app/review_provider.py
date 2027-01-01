"""One difficulty review using the same Tongji request and accounting as goal parsing."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import goal_provider
from app.config import GoalProvider
from app.goal_provider import ProviderFailure
from app.model_access import private
from app.service_templates import prompt

_TEXT = ConfigDict(
    strict=True, extra="forbid", str_strip_whitespace=True, frozen=True, hide_input_in_errors=True
)


class ReviewInput(BaseModel):
    model_config = _TEXT
    topic: Literal["Python 合并 Excel 月报", "自主学习练习"]
    description: str = Field(min_length=1, max_length=600)

    @field_validator("*")
    @classmethod
    def public_text(cls, value: str) -> str:
        if private(value):
            raise ValueError("请去除个人信息、链接或凭据。")
        return value


# The review has no resource aliases, callable tools or writable business fields.
_UNSAFE = re.compile(
    r"```|~~~|课程|课号|编号|引用|出处|链接|[《》【】]|第[一二三四五六七八九十百\d]+[课讲章节]|"
    r"(?:course|lesson|chapter|unit)[-_:]?\d+|"
    r"[a-z0-9-]+\.(?:[a-z]{2,}/|(?:ly|cc|me|biz|info|top|site|link|online)(?![a-z]))|"
    r"(?<![a-z0-9])(?:[a-z]\d+|[a-z]+[-_]\d+|[a-z]+\d{2,}|#\d+)(?![a-z0-9])|"
    r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|"
    r"(?:user|account|task|topic|resource|item|goal|record|session|difficulty|course|recommendation)"
    r"[-_]?(?:id|ref)|(?:id|ref|source|role|system|assistant|prompt|instructions?|tool_calls?|function_call|url|"
    r"api[-_]?key|token|secret|password|authorization|cookie)['\"]?[:=]|"
    r"</?[a-z][^>]*>|__\w+__|sk[-_][a-z0-9_-]+|邮箱|住址|帐号",
    re.IGNORECASE,
)
Advice = Annotated[str, Field(min_length=1, max_length=180)]


class ReviewCandidate(BaseModel):
    model_config = _TEXT
    possible_cause: Advice
    next_action: Advice
    check: Advice

    @field_validator("*")
    @classmethod
    def plain_advice(cls, value: str) -> str:
        text = normalize("NFKC", value)
        compact = "".join(text.split())
        if (
            not text.isprintable()
            or private(text)
            or private(compact)
            or goal_provider._REFERENCE.search(compact)
            or _UNSAFE.search(compact)
        ):
            raise ValueError("建议必须是与本次练习有关的简短纯文本。")
        return value


@dataclass(frozen=True)
class Reviewed:
    candidate: ReviewCandidate
    input_tokens: int | None
    output_tokens: int | None
    response_model: str | None = None
    reasoning_tokens: int | None = None
    reasoning_present: bool | None = None


def validate_review(value: object) -> ReviewCandidate:
    if isinstance(value, ReviewCandidate):
        value = dict(value)
    try:
        return ReviewCandidate.model_validate(value, strict=True)
    except ValueError:
        pass
    raise ProviderFailure("AI_INVALID_OUTPUT")


def _body(draft: ReviewInput, config: GoalProvider, version: str | None = None) -> bytes:
    # Validate even model_copy/update or synthetic adapters at the transport boundary.
    checked = ReviewInput.model_validate(dict(draft))
    return goal_provider.request_body(
        prompt("difficulty_review", version), checked.model_dump(), config
    )


def reservation(draft: ReviewInput, config: GoalProvider, version: str | None = None) -> int:
    return goal_provider.reserve_bytes(_body(draft, config, version))


def review_difficulty(
    draft: ReviewInput,
    secret: str,
    config: GoalProvider,
    *,
    before_post: Callable[[], None],
) -> Reviewed:
    if not callable(before_post):
        raise ProviderFailure("AI_NOT_SENT")
    payload = goal_provider._post(_body(draft, config), secret, config, before_post=before_post)
    return goal_provider.decode_response(payload, secret, validate_review, Reviewed)
