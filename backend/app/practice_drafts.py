"""One revision per private exercise slot. Nothing here counts as submitted work."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator
from sqlalchemy import Connection, text

from app.browsing import Schema
from app.http import Problem
from app.route_v2 import OwnedNode, missing

Code = Literal["01", "02", "03", "04", "step"]
Revision = Annotated[StrictInt, Field(ge=0)]
Epoch = Annotated[StrictInt, Field(gt=0)]


class Slot(Schema):
    exercise_code: Code
    version: Revision


class Keep(Slot):
    kind: Literal["solution", "method", "correction"]
    text: str = Field(max_length=12000)
    record_id: UUID | None = None

    @field_validator("text")
    @classmethod
    def original(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("请输入练习内容。")
        return value


class Discard(Slot):
    discard: StrictBool

    @field_validator("discard")
    @classmethod
    def explicit(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请确认放弃输入。")
        return value


class Batch(Schema):
    resume_id: UUID | None = None
    draft_epoch: Epoch
    changes: list[Keep | Discard] = Field(min_length=1, max_length=4)

    @field_validator("changes")
    @classmethod
    def unique(cls, value: list[Keep | Discard]) -> list[Keep | Discard]:
        if len({c.exercise_code for c in value}) != len(value):
            raise ValueError("同一练习组不能重复提交。")
        return value


def read(db: Connection, node: OwnedNode) -> dict:
    # Read the epoch and all revisions in one snapshot. Do not expose an ID
    # from a deleted activity. The learner must resolve that link explicitly.
    rows = (
        db.execute(
            text("""
        SELECT s.generation,d.exercise_code,d.version,d.kind,d.body AS text,d.saved_at,
               r.public_id AS record_id,d.linked AND r.id IS NULL AS record_unavailable
          FROM s1_rollout s LEFT JOIN practice_drafts d ON
               d.user_id=s.user_id AND d.goal_id=:goal AND d.node_id=:node
          LEFT JOIN study_records r ON
               (r.user_id,r.id)=(d.user_id,d.record_id) AND r.deleted_at IS NULL
         WHERE s.user_id=:uid ORDER BY d.exercise_code
    """),
            {"uid": node.user_id, "goal": node.goal_id, "node": node.id},
        )
        .mappings()
        .all()
    )
    if not rows:
        raise missing()
    return {
        "draft_epoch": rows[0]["generation"],
        "draft_versions": {r["exercise_code"]: r["version"] for r in rows if r["exercise_code"]},
        "drafts": [{k: v for k, v in r.items() if k != "generation"} for r in rows if r["kind"]],
    }


def changed() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "草稿或保存权限发生变化，请保留输入，重新读取后再确认。")


def check(snapshot: dict, code: Code, version: int | None, epoch: int | None) -> dict | None:
    old = next((d for d in snapshot["drafts"] if d["exercise_code"] == code), None)
    if version is None and epoch is None:
        if old is not None:
            raise changed()  # No old client can consume or silently skip a draft.
    elif snapshot["draft_epoch"] != epoch or snapshot["draft_versions"].get(code, 0) != version:
        raise changed()
    return old


def write(db: Connection, node: OwnedNode, change: Slot, record: int | None = None) -> None:
    """After locking the account and checking the snapshot, replace or erase one slot."""
    keep = change if isinstance(change, Keep) else None
    version = db.scalar(
        text("""
        INSERT INTO practice_drafts AS d
            (user_id,goal_id,node_id,exercise_code,version,draft_id,saved_at,kind,body,linked,record_id)
        VALUES (:uid,:goal,:node,:code,:version+1,
                CASE WHEN :keep THEN gen_random_uuid() END,
                CASE WHEN :keep THEN clock_timestamp() END,
                :kind,:body,:linked,:rid)
        ON CONFLICT(user_id,node_id,exercise_code) DO UPDATE
           SET version=EXCLUDED.version,kind=EXCLUDED.kind,body=EXCLUDED.body,
               draft_id=CASE WHEN :keep THEN coalesce(d.draft_id, EXCLUDED.draft_id) END,
               saved_at=EXCLUDED.saved_at,linked=EXCLUDED.linked,record_id=EXCLUDED.record_id
         WHERE d.version=:version AND d.goal_id=:goal
        RETURNING version
    """),
        {
            "uid": node.user_id,
            "goal": node.goal_id,
            "node": node.id,
            "code": change.exercise_code,
            "version": change.version,
            "keep": keep is not None,
            "kind": keep.kind if keep else None,
            "body": keep.text if keep else None,
            "linked": record is not None,
            "rid": record,
        },
    )
    if version is None:
        raise changed()
