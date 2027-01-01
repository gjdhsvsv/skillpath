"""Local review after an AI decision, without a database or a provider."""

from datetime import date
from unittest.mock import Mock
from uuid import uuid4, uuid5

import pytest

from app import journal_decisions as decisions
from app.http import Problem
from app.journals import Journal


@pytest.mark.parametrize("choice", ["create", "link", "ignore"])
@pytest.mark.parametrize(
    "body,seconds", [("我复习了20分钟。又练习了8分钟。", [1200, 480]), ("随笔。", [])]
)
def test_partial_ai_review_keeps_receipts_but_cannot_submit_local_rows(
    monkeypatch, choice, body, seconds
):
    eid, job = uuid4(), uuid4()
    record = None if choice == "ignore" else uuid4()
    journal = Journal(
        id=uuid4(),
        title=None,
        kind="journal",
        source="manual",
        local_day=date(2026, 4, 8),
        body=body,
        version=2,
        record_ids=[record] if record else [],
        record_count=int(bool(record)),
        extraction_id=eid,
    )
    receipt = decisions.Done(item_id=uuid5(eid, "0"), decision=choice, record_id=record)
    db = Mock()
    db.scalar.return_value = {"service_job_id": str(job), "items": []}
    db.execute.return_value.mappings.return_value = [
        {**receipt.model_dump(), "decision_tag": "previous"}
    ]
    db.execute.return_value.all.return_value = []  # No topic dictionary needed.
    remote = Mock(side_effect=AssertionError("本机核对不应读取 AI 候选"))
    monkeypatch.setattr(decisions, "_service_items", remote)
    request = decisions.PreviewRequest(confirmed=True, source_version=2, use_accepted=False)
    result = decisions.preview(db, Mock(), 1, journal, request, None)
    assert result == decisions.preview(db, Mock(), 1, journal, request, str(eid))
    assert result.extraction_id == eid and result.service_job_id is None
    assert result.decisions == [receipt] and not result.ability_hints
    assert [item.duration_sec for item in result.items] == seconds
    assert not {item.item_id for item in result.items} & {uuid5(eid, "0"), uuid5(eid, "1")}
    assert all(str(call.args[0]).strip().startswith("SELECT") for call in db.execute.call_args_list)
    remote.assert_not_called()

    if result.items:
        # A client bypassing the UI cannot submit a local row against the original AI job.
        db.execute.return_value.scalar_one.return_value = db.scalar.return_value
        remote.side_effect = None
        remote.return_value = [Mock(item_id=uuid5(eid, str(i))) for i in range(2)]
        command = decisions.Confirm(
            source_version=2,
            extraction_id=eid,
            items=[
                decisions.Item(item_id=result.items[0].item_id, decision="ignore", difficulty=None)
            ],
        )
        with pytest.raises(Problem) as rejected:
            decisions.apply_items(db, Mock(), Mock(uid=1), journal, command)
        assert rejected.value.code == "INVALID_REFERENCE"
