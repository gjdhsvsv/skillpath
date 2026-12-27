"""Local, editable draft contract. No network or persistence in M1."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.catalog import Template

DraftText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class GoalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: DraftText
    direction: Literal["python"] | None = None


class GoalCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    criteria: DraftText | None
    missing: list[DraftText]


def local_candidate(draft: GoalInput, monthly: Template) -> GoalCandidate:
    text = draft.description.lower()
    if "合并" in text and ("月报" in text or "excel" in text):
        return GoalCandidate(title=monthly.title, criteria=monthly.criteria, missing=[])
    return GoalCandidate(
        title=draft.description[:200], criteria=None, missing=["你希望独立完成什么任务？"]
    )
