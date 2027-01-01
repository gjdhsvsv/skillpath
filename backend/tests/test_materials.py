from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import text

from app.catalog import Catalog, Item
from app.config import ROOT
from app.exercises import build_exercises
from app.goal_candidate import GoalCandidate, GoalInput, local_candidate
from app.seed import insert_catalog


def test_catalog_contains_practical_coverage_and_alternatives():
    pack = Catalog.load()
    assert len(pack.goals) == 1
    assert len(pack.goals[0].stages) == 4
    practical = {(m.topic_code, m.item_code) for m in pack.mappings if m.coverage == "practice"}
    assert {t.code for t in pack.topics} - {topic for topic, _ in practical} == {"py.dict"}
    alternatives = {item for topic, item in practical if topic == "py.export"}
    assert {i.resource_code for i in pack.items if i.code in alternatives} == {
        "pandas-start",
        "pandas-api",
    }
    with pytest.raises(ValidationError, match="url"):
        Item.model_validate_json((ROOT / "data/test/negative-item.json").read_bytes())


def test_bad_references_cycles_and_duplicates_are_rejected():
    pack = Catalog.load()
    data = pack.model_dump()
    data["dependencies"].append(
        {"from_code": "py.export", "to_code": "py.files", "kind": "required"}
    )
    with pytest.raises(ValidationError, match="成环"):
        Catalog.model_validate(data)
    data = pack.model_dump()
    data["items"][0]["resource_code"] = "unlisted"
    with pytest.raises(ValidationError, match="来源"):
        Catalog.model_validate(data)
    data = pack.model_dump()
    data["topics"].append(data["topics"][0])
    with pytest.raises(ValidationError, match="重复"):
        Catalog.model_validate(data)
    data = pack.model_dump()
    data["mappings"][0]["topic_code"] = "py.unknown"
    with pytest.raises(ValidationError, match="未知"):
        Catalog.model_validate(data)
    data = pack.model_dump()
    data["goals"][0]["stages"].reverse()
    with pytest.raises(ValidationError, match="顺序"):
        Catalog.model_validate(data)


def test_seed_is_immutable_at_same_version(admin):
    pack = Catalog.load()
    with admin.connect() as db:
        assert insert_catalog(db, pack) is False
        original = pack.topics[0].name
        pack.topics[0].name = "意外修改"
        with pytest.raises(ValueError, match="覆盖"):
            insert_catalog(db, pack)
        assert (
            db.scalar(
                text("SELECT name FROM topics WHERE code=:code"), {"code": pack.topics[0].code}
            )
            == original
        )


def test_local_goal_is_editable_and_no_private_fields_leave_the_contract():
    goal = Catalog.load().goals[0]
    draft = GoalInput.model_validate_json((ROOT / "data/test/goal.json").read_bytes())
    candidate = local_candidate(draft, goal)
    assert candidate.title == goal.title
    candidate.title = "合并华南地区门店月报"
    assert candidate.title != goal.title
    assert local_candidate(GoalInput(description="想学 Python"), goal).missing
    with pytest.raises(ValidationError):
        GoalInput.model_validate({**draft.model_dump(), "user_id": 2, "logs": []})
    with pytest.raises(ValidationError):
        GoalCandidate.model_validate({**candidate.model_dump(), "confirmed": True})


def read_pack(path):
    result = []
    with ZipFile(path) as archive:
        for name in archive.namelist():
            assert name.endswith(".xlsx") and "/" not in name
            book = load_workbook(BytesIO(archive.read(name)), read_only=True, data_only=True)
            sheet = book["销售明细"]
            header, *rows = sheet.values
            assert len(set(header)) == len(header) == 3
            amount = next(h for h in header if h in {"金额", "金额（元）", "销售额"})
            for row in rows:
                result.append((name, header, row[header.index("门店")], row[header.index(amount)]))
            book.close()
    return result


def test_downloadable_workbooks_include_the_third_store(tmp_path):
    build_exercises(tmp_path)
    assert len(list(tmp_path.iterdir())) == 4
    practice = read_pack(tmp_path / "practice.zip")
    assert [(r[2], r[3]) for r in practice] == [("甲", 120), ("甲", 80), ("乙", 50)]
    assert practice[0][1][-1] == "金额" and practice[-1][1][-1] == "金额（元）"
    assert sum(r[3] for r in practice) == 250
    reorder = read_pack(tmp_path / "reorder.zip")
    rename = read_pack(tmp_path / "rename.zip")
    assert reorder[0][1] == ("日期", "门店", "金额")
    assert reorder[-1][1] == ("金额", "日期", "门店")
    assert rename[-1][1] == ("销售额", "日期", "门店")
    for group in (reorder, rename):
        assert [(r[2], r[3]) for r in group] == [
            ("新甲", 75),
            ("新甲", 25),
            ("新乙", 40),
            ("新乙", 60),
        ]
        assert sum(r[3] for r in group) == 200
    full = rename + read_pack(tmp_path / "extra.zip")
    assert full[-1][0] == "丙店月报.xlsx" and full[-1][2:] == ("丙", 35)
    assert len({row[0] for row in full}) == 3
    assert len(full) == 5 and sum(r[3] for r in full) == 235
