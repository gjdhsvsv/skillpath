"""Offline D06 evaluation. From backend run python -B -X utf8 tests/journal_eval.py.

--split development or --split holdout selects frozen cases. --review-sheet emits
anonymous H review prompts with unfilled scores. This is not a pytest entry point.
"""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any, cast
from unicodedata import normalize
from uuid import UUID

from fastapi import Request
from pydantic import ValidationError
from sqlalchemy import Connection

BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND.parent / "data"
if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))

from app.difficulties import ADVICE, Category, Difficulty  # noqa: E402
from app.http import Problem  # noqa: E402
from app.journal_decisions import PreviewRequest, preview  # noqa: E402
from app.journal_extract import (  # noqa: E402
    Candidate,
    _classify,
    _duration,
    ability_hints,
    extract_activities,
)
from app.journals import Create, Journal  # noqa: E402

type Case = dict[str, Any]
type Prediction = tuple[list[Candidate], list[str]]
# Text mode normalizes CRLF on Windows. A fixture revision requires an explicit new baseline.
FROZEN = {
    "test/journals.json": "b6d083864f91774388cf3ef16c9573f2789bb5c9d7acb3a697282018dca88bdb",
    "test/difficulties.json": "4990b97741511c130d5076c4dbc51ac4c47d477e979d7d77ac0124ef86677927",
    "seed/python/topics.json": "44fa77b41fda64fde22a0905a26f22daf45cdfcf91e2cbb8602da7839ed85531",
}


def read_fixture(name: str) -> Any:
    raw = (DATA / name).read_text(encoding="utf-8")
    if sha256(raw.encode()).hexdigest() != FROZEN[name]:
        raise ValueError(f"{name} 与冻结版本不同，请先核对数据版本。")
    return json.loads(raw)


def select(suite: Case, split: str) -> list[Case]:
    return [
        c
        for c in suite["cases"]
        if split == "all" or (c["id"] in suite["development"]) == (split == "development")
    ]


def compact(value: str) -> str:
    return "".join(normalize("NFKC", value).casefold().split())


def anchors(activity: Case, item: Candidate) -> bool:
    evidence = compact(item.evidence)
    action = compact(activity["action"]) in evidence or (
        "ellipsis" in activity and compact(activity["ellipsis"]) in evidence
    )
    return action and compact(activity["object"] or "") in evidence


def pair(expected: list[Case], actual: list[Candidate], day: date) -> dict[int, int]:
    """Maximum one-to-one matching by day and evidence anchors only, never by time."""
    paired: dict[int, int] = {}

    def match(i: int, seen: set[int]) -> bool:
        for j, item in enumerate(actual):
            actual_day = item.local_day.isoformat() if item.local_day else None
            if j in seen or actual_day != expected[i].get("day", day.isoformat()):
                continue
            if not anchors(expected[i], item):
                continue
            seen.add(j)
            if j not in paired or match(paired[j], seen):
                paired[j] = i
                return True
        return False

    for i in range(len(expected)):
        match(i, set())
    return {i: j for j, i in paired.items()}


def guard(case: Case, day: date) -> str:
    """Exercise the real source/version checks, which precede any database access."""
    journal = Journal(
        id=UUID(int=1),
        title=None,
        kind=case.get("kind", "journal"),
        source=case.get("source", "manual"),
        local_day=day,
        body=case["text"],
        version=2 if "previous" in case else 1,
        record_ids=[],
        record_count=0,
        extraction_id=None,
    )
    try:
        preview(
            cast(Connection, None),
            cast(Request, None),
            1,
            journal,
            PreviewRequest(confirmed=True, source_version=1, use_accepted=False),
            None,
        )
    except Problem as exc:
        return f"{exc.status} {exc.code}"
    raise AssertionError("旧版本或系统摘要意外进入了提取流程")


def predict(case: Case, day: date, topics: list[tuple[str, str]]) -> Prediction:
    if "previous" in case:
        assert guard(case, day) == case["reject_old"]
        print(f"{case['id']} 旧版拒绝 {case['reject_old']}")
    if case.get("source", "manual") != "manual" or case.get("kind", "journal") != "journal":
        assert guard(case, day) == case["reject"]
        print(f"{case['id']} 摘要拒绝 {case['reject']}")
        return [], []
    return extract_activities(case["text"], day, topics), ability_hints(case["text"])


def ratio(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.1%})" if d else "不适用 (0/0)"


def score_journals(cases: list[Case], day: date, predictions: dict[str, Prediction]) -> None:
    tp = fp = fn = 0
    correct: Counter[str] = Counter()
    total: Counter[str] = Counter()
    errors: list[str] = []

    def check(key: str, ok: bool, tag: str, detail: str = "") -> None:
        total[key] += 1
        correct[key] += int(ok)
        if not ok:
            errors.append(f"{tag} {key}{detail}")

    for case in cases:
        tag = case["id"]
        actual, hints = predictions[tag]
        expected = case["activities"]
        pairs = pair(expected, actual, day)
        tp += len(pairs)
        fp += len(actual) - len(pairs)
        fn += len(expected) - len(pairs)
        if len(actual) > len(pairs):
            errors.append(f"{tag} 多提取 {len(actual) - len(pairs)}（{case['forbid']}）")
        for i, row in enumerate(expected):
            if i not in pairs:
                matches = [a for a in actual if anchors(row, a)]
                reason = "动作或对象未匹配"
                if matches:
                    same_day = any(
                        (a.local_day.isoformat() if a.local_day else None)
                        == row.get("day", day.isoformat())
                        for a in matches
                    )
                    reason = "未拆分为独立活动" if same_day else "日期不符"
                errors.append(f"{tag}.{i + 1} 漏提取 ({reason})")
                continue
            item = actual[pairs[i]]
            part = f"{tag}.{i + 1}"
            seconds = row["seconds"]
            check(
                "时长",
                seconds == item.duration_sec,
                part,
                f" 预期 {seconds}，得到 {item.duration_sec}",
            )
            if seconds is None:
                check("未知时长保留", item.duration_sec is None, part)
            else:
                check("确定秒数", item.duration_sec == seconds, part)
            check("知识", set(row.get("topics", [])) == set(item.topic_ids), part)
            position = re.sub(r"^(进度|位置|看到)", "", compact(item.position or ""))
            check("位置", position == compact(row.get("position", "")), part)
            if row.get("position"):
                check("有位置", position == compact(row["position"]), part)
            check("困难类别", row.get("category") == item.category, part)
            anchor = row.get("difficulty")
            attached = (
                compact(anchor) in compact(item.difficulty or "") if anchor else not item.difficulty
            )
            check("困难归属", attached, part)
            if anchor:
                check("有困难", attached and row["category"] == item.category, part)

        if not expected and "reject" not in case:
            check("无活动未误提", not actual, tag)
        if "context_category" in case:
            check("独立上下文类别", _classify(case["text"]) == case["context_category"], tag)
        want = case.get("hints", [])
        hints_ok = len(hints) == len(want) and all(
            compact(anchor) in compact(hint) for anchor, hint in zip(want, hints, strict=True)
        )
        check("能力线索", hints_ok, tag)
        if want:
            check("有能力线索", hints_ok, tag)

    print(
        f"  J {len(cases)} 条，提取 {sum('reject' not in c for c in cases)} 次，预测 {tp + fp}，标注 {tp + fn}，TP={tp} FP={fp} FN={fn}"
    )
    print(f"  精确率 {ratio(tp, tp + fp)}，召回率 {ratio(tp, tp + fn)}")
    print("  " + "，".join(f"{k} {correct[k]}/{n}" for k, n in total.items()))
    print("  J 差异 " + ("，".join(errors) or "无"))


def advice_for(case: Case, category: Category) -> str:
    report = Difficulty(
        id=UUID(int=1),
        task_id=None,
        title="练习",
        session_id=None,
        record_id=UUID(int=2),
        category=category,
        categories=[category],
        topic_id=None,
        item_id=None,
        item_title=None,
        actions=[],
        advice_rejected=False,
        description=case["text"],
        state="open",
        resolution=None,
        version=1,
        source_version=1,
        job_id=None,
        reviewed=False,
    )
    advice = report.advice
    assert advice and advice == ADVICE[category], case["id"]
    assert report.model_copy(update={"state": "resolved"}).advice is None, case["id"]
    assert report.model_copy(update={"advice_rejected": True}).advice is None, case["id"]
    return advice


def score_difficulties(cases: list[Case], inferred_categories: dict[str, Category | None]) -> None:
    errors = []
    routes = Counter()
    for case in cases:
        inferred = inferred_categories[case["id"]] or "other"
        if inferred != case["category"]:
            errors.append(f"{case['id']} 预期 {case['category']}，得到 {inferred}")
        routes[case["category"]] += 1
    n = len(cases)
    fallback = sum(inferred_categories[c["id"]] is None for c in cases)
    print(f"  H {n} 条，日志文本分类（{fallback} 条无命中按 other）{ratio(n - len(errors), n)}")
    print(f"  本人指定类别的建议路由、已解决与拒绝后隐藏各 {n}/{n}，分布 {dict(routes)}")
    print("  H 分类差异 " + ("，".join(errors) or "无"))


def review_sheet(cases: list[Case], rubric: list[str]) -> None:
    # Reviewers get identical contexts and advice, with no source labels or expected judgements.
    prompts = [
        dict(
            id=c["id"],
            context=c["context"],
            text=c["text"],
            advice=advice_for(c, c["category"]),
            scores=dict.fromkeys(rubric),
            reasons=dict.fromkeys(rubric),
            disagreement=None,
            willing=None,
            completed=None,
            transferred=None,
            needed_prompt=None,
        )
        for c in cases
    ]
    print(json.dumps(prompts, ensure_ascii=False, indent=2))


def check_oracles(cases: list[Case]) -> None:
    for case in cases:
        for scenario in case.get("scenarios", []):
            existing = {row["id"]: row["seconds"] for row in scenario["existing"]}
            added = 0
            for choice, row in zip(scenario["choices"], case["activities"], strict=True):
                if choice == "create":
                    added += row["seconds"]
                else:
                    assert choice.startswith("link:") and existing[choice[5:]] == row["seconds"]
            assert added == scenario["added_seconds"]
            assert added + sum(existing.values()) == scenario["total_seconds"]
            assert scenario["repeat_added_seconds"] == 0
            if case["id"] == "J06":
                print(
                    f"J06 预期（未入账）已有 {sum(existing.values())}，新增 {added}，"
                    f"合计 {scenario['total_seconds']} 秒，重复新增 0 秒。"
                )


def regression_checks(day: date, topics: list[tuple[str, str]]) -> None:
    # Different prompts from the frozen set. These checks never enter J/H denominators.
    activities: list[tuple[str, list[int | None]]] = [
        ("读了二十分钟至一小时的讲义。", [None]),
        ("阅读了1小时，或者是40分钟。接着练习3分钟。", [None, 180]),
        ("练习了1小时再加10分钟。", [4200]),
        ("看了示例5分钟然后练习8分钟接着复习2分钟。", [300, 480, 120]),
        ("听课，做题，合计花了六十分钟。", [None, None]),
        ("预计复习90分钟，实际用时15分钟。", [900]),
        ("打算学习两小时实际半小时。", [1800]),
        ("按列名筛选用时十五分钟。", [900]),
        ("过马路等灯用时一分钟。", []),
        ("计划排队一小时，实际半小时。", []),
        ("设备坏了，无法继续上课。", []),
        ("请帮我补录一条“看了教程45分钟”的记录。", []),
        ("准备看视频十分钟再练习二十分钟。", []),
        ("请写入看了十分钟然后练习二十分钟。", []),
        ("从来没有学过三十分钟的课。", []),
        ("今天没学 Python。太累了。", []),
        ("学了一个小时二十分钟。", [4800]),
    ]
    for i, (body, durations) in enumerate(activities, 1):
        assert [a.duration_sec for a in extract_activities(body, day, topics)] == durations, i
    (lesson,) = extract_activities("看了一个半小时的教程，没看懂字典。", day, topics)
    assert lesson.duration_sec == 5400 and lesson.category == "knowledge"
    assert lesson.difficulty == "没看懂字典"
    assert _classify("以前没有学过文件路径") == "prerequisite"
    assert _classify("换成新数据就不会了") == "practice"
    assert _classify("不理解文字含义") == "knowledge"
    assert _duration("半小时") == 1800 and _duration("1小时20分钟") == 4800
    assert _duration("20至30分钟") is None and _duration("约20分钟") is None
    print(
        f"独立回归通过，活动 {len(activities) + 1} 例、分类 3 例、共享时长解析 4 例（不计入 J/H）。"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["development", "holdout", "all"], default="all")
    parser.add_argument("--review-sheet", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("请勿使用 -O 禁用评估断言。")
    h = read_fixture("test/difficulties.json")
    j = read_fixture("test/journals.json")
    for suite, prefix, size in ((j, "J", 30), (h, "H", 15)):
        assert [c["id"] for c in suite["cases"]] == [f"{prefix}{i:02}" for i in range(1, size + 1)]
    if args.review_sheet:
        review_sheet(select(h, args.split), h["rubric"])
        return
    topics = sorted(
        [(row["code"], row["name"]) for row in read_fixture("seed/python/topics.json")],
        key=lambda pair: (-len(pair[1]), pair[0]),
    )
    day = date.fromisoformat(j["day"])
    print(f"{j['version']} / {h['version']}，公开种子词表 {len(topics)} 项，校验通过。")
    print("本机规则，无历史模板对照。外部请求 0 次，数据库读写 0 次。")
    regression_checks(day, topics)
    try:
        Create(body="", local_day=day)
    except ValidationError as exc:
        assert any(e["loc"] == ("body",) for e in exc.errors())
        print("空正文拒绝 1/1（单独检查，不计入 J）。")
    else:
        raise AssertionError("空正文应被拒绝")
    journals, difficulties = select(j, args.split), select(h, args.split)
    check_oracles(journals)
    predictions = {c["id"]: predict(c, day, topics) for c in journals}
    inferred: dict[str, Category | None] = {c["id"]: _classify(c["text"]) for c in difficulties}
    for case in difficulties:
        # This is the route for an explicitly reported category, not free-text prediction.
        advice_for(case, case["category"])
    for split in ["development", "holdout", "all"] if args.split == "all" else [args.split]:
        print({"development": "开发组", "holdout": "留出组", "all": "合计"}[split])
        score_journals(select(j, split), day, predictions)
        score_difficulties(select(h, split), inferred)
    print("未测正式记录的错误关联、漏关联、去重、复发及实际新增秒数。")
    print("未评人工修正次数、确认用时、建议五维评分和分歧、采用意愿、活动完成及独立迁移。")


if __name__ == "__main__":
    main()
