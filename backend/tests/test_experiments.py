from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pytest
from sqlalchemy import text

from app import experiments
from app.config import ROOT, Settings
from app.exercises import build_exercises, workbook


@pytest.mark.parametrize("filename", ["", ".env.dev", ".env.demo.v01", "other/.env.test"])
def test_reject_other_paths_before_reading_config(monkeypatch, filename):
    monkeypatch.setenv("SP_ENV_FILE", str(ROOT / filename) if filename else "")
    monkeypatch.setattr(Settings, "load", lambda: pytest.fail("不得打开其他配置"))
    with pytest.raises(ValueError, match=".env.test"):
        experiments.main()


def test_reject_wrong_database_before_connecting(monkeypatch):
    monkeypatch.setenv("SP_ENV_FILE", str(ROOT / ".env.test"))
    monkeypatch.setattr(Settings, "load", lambda: Settings("test", "other", 55434, ROOT, ""))
    monkeypatch.setattr(Settings, "engine", lambda self: pytest.fail("不得连接其他库"))
    with pytest.raises(ValueError, match="skillpath_test"):
        experiments.main()


@pytest.fixture
def packs():
    experiments.replay_settings()
    with TemporaryDirectory() as directory:
        path = Path(directory)
        build_exercises(path)
        yield path


def test_read_only_replay(packs, monkeypatch, capsys):
    original = experiments.materials

    def checked(db):
        assert db.scalar(text("SHOW transaction_read_only")) == "on"
        original(db)

    monkeypatch.setattr(experiments, "materials", checked)
    monkeypatch.setattr(experiments, "PUBLIC", packs)
    experiments.main()
    output = capsys.readouterr().out
    assert "py.read 固定=io 规则=read-excel 相同=False 合格=True" in output
    for topic in ("rename", "concat"):
        assert f"py.{topic} 固定={topic} 规则={topic} 相同=True 合格=True" in output
    assert "write-excel=77.5 io=77.5 分差=0.0 需读说明=True 建议比较=True" in output
    assert "write-excel=77.5 io=67.5 分差=10.0 需读说明=False 建议比较=False" in output
    assert "模型调用 0 次，收益未验证" in output
    assert "practice 逐行一致，3 行，合计 250" in output
    for name in ("reorder", "rename"):
        assert f"{name} 逐行一致，4 行，合计 200" in output
    assert "rename+extra 逐行一致，5 行，合计 235" in output


def test_incomplete_reviewed_catalog_stops_comparison(monkeypatch):
    monkeypatch.setattr(experiments, "reviewed_chapters", lambda db: {})
    with pytest.raises(ValueError, match="停止对照"):
        experiments.main()


def test_close_scores_alone_do_not_trigger_comparison():
    assert not experiments.needs_comparison(0, needs_details=False)
    assert experiments.needs_comparison(5, needs_details=True)
    assert not experiments.needs_comparison(5.01, needs_details=True)


def test_swapped_rows_fail_even_with_correct_totals_per_store(packs):
    with ZipFile(packs / "rename.zip", "w") as archive:
        archive.writestr("新甲月报.xlsx", workbook("新甲", [40, 60]))
        archive.writestr("新乙月报.xlsx", workbook("新乙", [75, 25], "销售额", reorder=True))
    with pytest.raises(ValueError, match="rename .*明细不符"):
        experiments.practice(packs)


def test_renamed_pack_must_really_change_the_amount_header(packs):
    (packs / "rename.zip").write_bytes((packs / "reorder.zip").read_bytes())
    with pytest.raises(ValueError, match="rename.zip 表头异常"):
        experiments.practice(packs)


def test_extra_35_must_belong_to_the_third_store(packs):
    with ZipFile(packs / "extra.zip", "w") as archive:
        archive.writestr("丙店月报.xlsx", workbook("新乙", [35]))
    with pytest.raises(ValueError, match=r"rename\+extra .*明细不符"):
        experiments.practice(packs)
