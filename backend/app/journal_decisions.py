"""Per-source, per-item decisions. A batch is either fully applied or fully rolled back."""

from typing import TYPE_CHECKING, ClassVar, Literal, Self
from uuid import UUID, uuid4, uuid5

from fastapi import Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, computed_field, model_validator
from sqlalchemy import Connection, text

from app.difficulties import Category, Report, save_report
from app.http import Problem
from app.journal_extract import Candidate, ability_hints, activity_day, local_candidates
from app.journal_records import Activity, Input, RecordOnly, add_activity
from app.records import check_legacy_write, read_record
from app.s1 import member
from app.week import Context
from app.writes import fingerprint

if TYPE_CHECKING:
    from app.journals import Journal


class PreviewRequest(Input):
    source_version: int = Field(strict=True, gt=0)
    confirmed: bool = Field(strict=True)
    service_job_id: UUID | None = None
    use_accepted: bool = Field(False, strict=True)


class Decision[T: Activity | RecordOnly](Input):
    entry: ClassVar[type[Activity] | type[RecordOnly]] = Activity
    item_id: UUID
    decision: Literal["create", "link", "ignore"]
    record_id: UUID | None = None
    activity: T | None = None
    difficulty: str | None = Field(None, min_length=1, max_length=600)
    category: Category | None = None

    @model_validator(mode="before")
    @classmethod
    def from_action(cls, value: object) -> object:
        # The public batch format uses action and flat activity fields. Normalize it
        # before fingerprinting so a retry via the editor's nested form is identical.
        if not isinstance(value, dict):
            return value
        item = dict(value)
        if "action" in item and "decision" not in item:
            item["decision"] = item.pop("action")
        elif cls.entry is Activity:
            return value
        if item.get("decision") == "create" and "activity" not in item:
            # The outer item_id is the extraction candidate. Material IDs live inside activity.
            item["activity"] = {
                k: item.pop(k) for k in cls.entry.model_fields if k != "item_id" and k in item
            }
        return item

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.decision == "link") != bool(self.record_id) or (self.decision == "create") != bool(
            self.activity
        ):
            raise ValueError("关联需选择已有记录，新增需填写学习内容。")
        if (self.decision == "ignore" and self.difficulty) or (
            self.category and not self.difficulty
        ):
            raise ValueError("请核对困难内容。")
        return self


class Item(Decision[Activity]):
    pass


class RecordDecision(Decision[RecordOnly]):
    entry: ClassVar[type[Activity] | type[RecordOnly]] = RecordOnly


class Batch(Input):
    source_version: int = Field(strict=True, gt=0)
    extraction_id: UUID


class Confirm(Batch):
    items: list[Item] = Field(min_length=1, max_length=100)


class RecordBatch(Batch):
    items: list[RecordDecision] = Field(min_length=1, max_length=100)


class Done(BaseModel):
    item_id: UUID
    decision: Literal["create", "link", "ignore"]
    record_id: UUID | None


class Preview(BaseModel):
    extraction_id: UUID
    source_version: int
    service_job_id: UUID | None
    ability_hints: list[str]
    items: list[Candidate]
    decisions: list[Done]


class Applied(BaseModel):
    items: list[Done]
    created: list[UUID]
    linked: list[UUID]
    ignored_item_ids: list[UUID]
    added_duration_sec: int

    @computed_field
    @property
    def created_record_ids(self) -> list[UUID]:
        return self.created

    @computed_field
    @property
    def linked_record_ids(self) -> list[UUID]:
        return self.linked


def _stale() -> Problem:
    return Problem(409, "SOURCE_CHANGED", "原文或候选已变更，请重新打开日志核对。")


def _service_items(
    db: Connection,
    request: Request,
    uid: int,
    journal: "Journal",
    eid: UUID,
    job_id: UUID,
) -> list[Candidate]:
    # The separate service module owns consent, configuration and approved job results.
    # Save only the reference, never a copy that would survive revocation.
    from app import service_jobs

    job = service_jobs.lookup(db, uid, job_id, lock=True)
    if (
        job.purpose != "journal_extract"
        or job.decision != "accept"
        or job.status != "succeeded"
        or job.source_tag != fingerprint([uid, "journal_extract", journal.body, [], False])
    ):
        raise _stale()
    view = service_jobs.visible(db, request, uid, job_id)
    if not view.result:
        raise _stale()
    return [
        Candidate(
            item_id=uuid5(eid, str(i)),
            title=a["label"],
            local_day=activity_day(a["evidence"], journal.local_day, journal.local_day),
            duration_sec=a["duration_min"] * 60 if a["duration_min"] is not None else None,
            topic_ids=a["topic_codes"],
            difficulty=a["difficulty"],
            evidence=a["evidence"],
        )
        for i, a in enumerate(view.result["activities"])
    ]


def _prior(db: Connection, uid: int, jid: UUID, eid: UUID) -> dict[UUID, tuple[Done, str]]:
    rows = db.execute(
        text("""
        SELECT d.item_id,d.decision,d.decision_tag,r.public_id AS record_id
        FROM journal_decisions d LEFT JOIN study_records r ON (r.user_id,r.id)=(d.user_id,d.record_id)
        WHERE d.user_id=:uid AND d.journal_id=:jid AND d.extraction_id=:eid
    """),
        {"uid": uid, "jid": jid, "eid": eid},
    ).mappings()
    return {r["item_id"]: (Done.model_validate(r), r["decision_tag"]) for r in rows}


def preview(
    db: Connection,
    request: Request,
    uid: int,
    journal: "Journal",
    body: PreviewRequest,
    replay: str | None,
) -> Preview:
    if not body.confirmed:
        raise Problem(403, "CONSENT_REQUIRED", "请先确认是否为本篇日志提取候选。")
    if journal.kind != "journal" or journal.source != "manual":
        raise Problem(409, "INVALID_REFERENCE", "只提取本人写的日志，笔记和自动摘要不参与。")
    if journal.version != body.source_version or (replay and replay != str(journal.extraction_id)):
        raise _stale()
    eid = journal.extraction_id or uuid4()
    old = _prior(db, uid, journal.id, eid)
    saved = db.scalar(
        text("SELECT extraction FROM journals WHERE user_id=:uid AND id=:id"),
        {"uid": uid, "id": journal.id},
    )
    job_id = body.service_job_id
    if body.use_accepted and not job_id:
        job_id = db.scalar(
            text("""
            SELECT id FROM service_drafts WHERE user_id=:uid AND purpose='journal_extract'
            AND source_tag=:tag AND decision='accept' AND status='succeeded'
        """),
            {"uid": uid, "tag": fingerprint([uid, "journal_extract", journal.body, [], False])},
        )
        if not job_id:
            raise Problem(409, "NO_ACCEPTED_JOB", "未找到相同正文的已采纳分析，可在本机提取。")
    service = str(job_id) if job_id else None
    if saved and saved.get("service_job_id") != service:
        if old and not job_id:
            # AI and local activities may split or reorder the same text differently.
            # Keep the original receipts and extraction. These local IDs are never
            # in apply_items' allowlist, even if the AI result is still available.
            items = local_candidates(db, journal.body, journal.local_day)
            for i, item in enumerate(items):
                item.item_id = uuid5(eid, f"local-review:{i}")
            return Preview(
                extraction_id=eid,
                source_version=journal.version,
                service_job_id=None,
                ability_hints=[],
                items=items,
                decisions=[done for done, _ in old.values()],
            )
        if old or replay:
            raise Problem(409, "STATE_CONFLICT", "此版本已有确认记录，请继续使用原候选。")
        saved = None
        eid = uuid4()
    if job_id:
        items = _service_items(db, request, uid, journal, eid, job_id)
    elif saved:
        items = [Candidate.model_validate(a) for a in saved["items"]]
    else:
        items = local_candidates(db, journal.body, journal.local_day)
    if not saved:
        data = {
            "service_job_id": service,
            "items": [] if service else [a.model_dump(mode="json") for a in items],
        }
        db.execute(
            text("""
            UPDATE journals SET extraction_id=:eid,extraction=:data WHERE user_id=:uid AND id=:id
        """),
            {"uid": uid, "id": journal.id, "eid": eid, "data": Jsonb(data)},
        )
    return Preview(
        extraction_id=eid,
        source_version=journal.version,
        service_job_id=job_id,
        ability_hints=ability_hints(journal.body) if not job_id and not member(db, uid) else [],
        items=items,
        decisions=[old[x.item_id][0] for x in items if x.item_id in old],
    )


def apply_items(
    db: Connection,
    request: Request,
    ctx: Context,
    journal: "Journal",
    body: Confirm | RecordBatch,
) -> Applied:
    uid, eid = ctx.uid, body.extraction_id
    if (
        journal.version != body.source_version
        or journal.extraction_id != eid
        or journal.kind != "journal"
        or journal.source != "manual"
    ):
        raise _stale()
    saved = db.execute(
        text("""
        SELECT extraction FROM journals WHERE user_id=:uid AND id=:id AND extraction_id=:eid
    """),
        {"uid": uid, "id": journal.id, "eid": eid},
    ).scalar_one()
    if saved.get("service_job_id"):
        candidates = _service_items(db, request, uid, journal, eid, UUID(saved["service_job_id"]))
    else:
        candidates = [Candidate.model_validate(a) for a in saved["items"]]
    allowed = {a.item_id: a for a in candidates}
    ids = {a.item_id for a in body.items}
    if len(ids) != len(body.items) or not ids.issubset(allowed):
        raise Problem(422, "INVALID_REFERENCE", "存在未知或重复的候选，请重新核对。")
    prior = _prior(db, uid, journal.id, eid)
    results: list[Done] = []
    for item in body.items:
        tag = fingerprint(item.model_dump(mode="json"))
        if item.item_id in prior:
            previous, old_tag = prior[item.item_id]
            if old_tag != tag:
                raise Problem(409, "ALREADY_DECIDED", "这一项已处理，请在学习记录中核对。")
            results.append(previous)
            continue
        rid = item.record_id
        if item.activity:
            activity = item.activity
            if isinstance(activity, Activity):
                check_legacy_write(db, uid, request, explicit="result" in activity.model_fields_set)
            if isinstance(activity, RecordOnly) and "title" not in activity.model_fields_set:
                activity = activity.model_copy(update={"title": allowed[item.item_id].title})
            origin = f"journal:{journal.id}:{body.source_version}:{item.item_id}"
            rid = add_activity(db, ctx, activity, "journal", origin)
        elif rid:
            read_record(db, uid, rid)
        if rid and item.difficulty:
            save_report(
                db,
                uid,
                Report(
                    record_id=rid,
                    category=item.category,
                    description=item.difficulty,
                    review_auth_rev=0,
                ),
                journal=True,
            )
        db.execute(
            text("""
            INSERT INTO journal_decisions(user_id,journal_id,source_version,extraction_id,item_id,
                decision,decision_tag,record_id)
            VALUES(:uid,:jid,:version,:eid,:item,:decision,:tag,
                (SELECT id FROM study_records WHERE user_id=:uid AND public_id=:rid))
        """),
            {
                "uid": uid,
                "jid": journal.id,
                "version": body.source_version,
                "eid": eid,
                "item": item.item_id,
                "decision": item.decision,
                "tag": tag,
                "rid": rid,
            },
        )
        results.append(Done(item_id=item.item_id, decision=item.decision, record_id=rid))
    return Applied(
        items=results,
        created=[r.record_id for r in results if r.record_id and r.decision == "create"],
        linked=[r.record_id for r in results if r.record_id and r.decision == "link"],
        ignored_item_ids=[r.item_id for r in results if r.decision == "ignore"],
        added_duration_sec=sum((r.activity.duration_sec or 0) for r in body.items if r.activity),
    )
