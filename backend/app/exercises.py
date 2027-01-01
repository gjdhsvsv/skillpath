"""Generate only learner inputs. Expected results live in the tests."""

from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.config import ROOT

PUBLIC = ROOT / "frontend/public/exercises"


def workbook(
    store: str, amounts: list[int], label: str = "金额", *, reorder: bool = False
) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "销售明细"
    headers = ["日期", "门店", label]
    order = [2, 0, 1] if reorder else [0, 1, 2]
    sheet.append([headers[i] for i in order])
    for day, amount in enumerate(amounts, 1):
        row = [date(2026, 11, day), store, amount]
        sheet.append([row[i] for i in order])
    for index, cell in enumerate(sheet[1], 1):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="14685F")
        sheet.column_dimensions[get_column_letter(index)].width = 18
    sheet.freeze_panes = "A2"
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def build_exercises(directory: Path = PUBLIC, *, include_copies: bool = False) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    first = workbook("新甲", [75, 25])
    packs = {
        "practice": {
            "甲店月报.xlsx": workbook("甲", [120, 80]),
            "乙店月报.xlsx": workbook("乙", [50], "金额（元）"),
        },
        "reorder": {
            "新甲月报.xlsx": first,
            "新乙月报.xlsx": workbook("新乙", [40, 60], reorder=True),
        },
        "rename": {
            "新甲月报.xlsx": first,
            "新乙月报.xlsx": workbook("新乙", [40, 60], "销售额", reorder=True),
        },
        "extra": {"丙店月报.xlsx": workbook("丙", [35])},
    }
    for name, sheets in packs.items():
        with ZipFile(directory / f"{name}.zip", "w", ZIP_DEFLATED) as archive:
            for filename, content in sheets.items():
                archive.writestr(filename, content)
    # The deployment calls build_exercises() with PUBLIC. Keep callers that
    # explicitly request a monthly-only fixture compatible with four archives.
    if include_copies or directory == PUBLIC:
        with ZipFile(directory / "file-copies.zip", "w", ZIP_DEFLATED) as archive:
            for index, name in enumerate(["01_甲", "02_甲", "03_乙", "乙", "04_丙"], 1):
                book = Workbook()
                sheet = book.active
                assert sheet is not None
                sheet.title = "练习副本"
                sheet.append(["副本编号", "原练习文件名"])
                sheet.append([index, f"{name}.xlsx"])
                output = BytesIO()
                book.save(output)
                book.close()
                archive.writestr(f"{name}.xlsx", output.getvalue())
