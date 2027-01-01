"""V0.1 observer replay. No learner records, model calls or generated files."""

import os
from collections import Counter
from contextlib import closing
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from sqlalchemy import Connection, text

from app.config import ROOT, Settings
from app.exercises import PUBLIC
from app.route_planner import RouteOptions, _score, plan_route, reviewed_chapters

# The first pre-labelled chapter is the fixed control, independent of the rule ranking.
ACCEPTABLE = {"py.read": ("io", "read-excel"), "py.rename": ("rename",), "py.concat": ("concat",)}
CHANGED_HEADERS = {
    ("practice", "乙店月报.xlsx"): ("日期", "门店", "金额（元）"),
    ("reorder", "新乙月报.xlsx"): ("金额", "日期", "门店"),
    ("rename", "新乙月报.xlsx"): ("销售额", "日期", "门店"),
}


def replay_settings() -> Settings:
    path = ROOT / ".env.test"
    if Path(os.path.abspath(os.getenv("SP_ENV_FILE", ""))) != path or path.is_symlink():
        raise ValueError("请显式指定仓库根目录的 .env.test。")
    settings = Settings.load()
    if settings.environment != "test" or settings.database != "skillpath_test":
        raise ValueError("实验仅允许使用 skillpath_test。")
    return settings


def needs_comparison(gap: float, *, needs_details: bool) -> bool:
    """P2 only screens this pair for semantic comparison. It never grants permission."""
    return gap <= 5 and needs_details


def materials(db: Connection) -> None:
    chapters = reviewed_chapters(db)
    if len(chapters) != 11 or len({c.item_id for c in chapters.values()}) != 10:
        raise ValueError("已审核的 10 章、11 条映射不完整，停止对照。")

    route = plan_route(db, RouteOptions(known_topic_ids=["py.files", "py.dict"]))
    for stage, (topic, accepted) in zip(route.stages[:3], ACCEPTABLE.items(), strict=True):
        item = next(t.material for t in stage.steps if t.topic_id == topic)
        if not item or not stage.primary or item.resource_id != stage.primary.resource_id:
            raise ValueError(f"{topic} 缺少主选练习，不能用补充章节代替。")
        print(
            f"P1 {topic} 固定={accepted[0]} 规则={item.item_id} "
            f"相同={item.item_id == accepted[0]} 合格={item.item_id in accepted}"
        )

    # Both reviewed export resources cover the sole practice. Only time fit varies.
    exports = {c.resource_id: c for c in chapters.values() if c.topic_id == "py.export"}
    for minutes, detail in ((15, "排除索引"), (10, "")):
        stage = plan_route(db, RouteOptions(session_min=minutes)).stages[-1]
        if not stage.primary or len(stage.alternatives) != 1 or stage.gaps:
            raise ValueError("写出练习需要两个同范围的合格候选。")
        pair = [exports[p.resource_id] for p in (stage.primary, *stage.alternatives)]
        scores = [_score(1, 0.5, 1, 0.5, float(c.minutes <= minutes), 0.5) for c in pair]
        gap = abs(scores[0] - scores[1])
        # The pre-labelled detail occurs in one exercise description, neither title.
        details = (
            bool(detail)
            and all(detail not in c.title for c in pair)
            and sum(detail in c.guidance for c in pair) == 1
        )
        compare = needs_comparison(gap, needs_details=details)
        print(
            f"P2 {minutes} 分钟 {pair[0].item_id}={scores[0]} {pair[1].item_id}={scores[1]} "
            f"分差={gap} 需读说明={details} 建议比较={compare}"
        )
    print("P2 无授权，沿用规则。模型调用 0 次，收益未验证。")


def read_pack(path: Path) -> list[tuple[str, str, int]]:
    rows = []
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            content = BytesIO(archive.read(entry))
            with closing(load_workbook(content, read_only=True, data_only=True)) as book:
                header, *data = book["销售明细"].values
                expected = CHANGED_HEADERS.get(
                    (path.stem, entry.filename), ("日期", "门店", "金额")
                )
                if header != expected or not data:
                    raise ValueError(f"{path.name} 表头异常。")
                keys = ["金额" if h in ("金额（元）", "销售额") else h for h in header]
                for row in data:
                    rows.append((entry.filename, row[keys.index("门店")], row[keys.index("金额")]))
    return rows


def practice(directory: Path) -> None:
    guided = [
        ("甲店月报.xlsx", "甲", 120),
        ("甲店月报.xlsx", "甲", 80),
        ("乙店月报.xlsx", "乙", 50),
    ]
    transfer = [
        ("新甲月报.xlsx", "新甲", 75),
        ("新甲月报.xlsx", "新甲", 25),
        ("新乙月报.xlsx", "新乙", 40),
        ("新乙月报.xlsx", "新乙", 60),
    ]
    for packs, expected in (
        (("practice",), guided),
        (("reorder",), transfer),
        (("rename",), transfer),
        (("rename", "extra"), [*transfer, ("丙店月报.xlsx", "丙", 35)]),
    ):
        rows = [row for name in packs for row in read_pack(directory / f"{name}.zip")]
        label = "+".join(packs)
        if Counter(rows) != Counter(expected):
            raise ValueError(f"{label} 文件、门店或金额明细不符。")
        total = sum(amount for _, _, amount in rows)
        print(f"P4 {label} 逐行一致，{len(rows)} 行，合计 {total}（参考程序）")


def main() -> None:
    settings = replay_settings()
    engine = settings.engine()
    try:
        with engine.connect() as db:
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            if db.scalar(text("SELECT current_database()")) != settings.database:
                raise ValueError("实验库不符。")
            materials(db)
    finally:
        engine.dispose()
    print("P3 单独执行 docs/v0.1-experiments.md 中的 pytest 用例。")
    practice(PUBLIC)


if __name__ == "__main__":
    main()
