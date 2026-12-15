"""L3/L4 report checks via loopback HTTP and temporary, synthetic PoC profiles.

Run with Python's unittest runner or directly. Add --chrome to the direct
invocation for the optional Playwright journeys in the installed Chrome browser.
"""
import sys
import unittest
from datetime import timedelta

if __package__:
    from . import check_phase3_poc as poc
else:
    import check_phase3_poc as poc

from knowledge_tracking import apply_quiz_eligibility, concept_errors

LOW_FIRST = [[2, 3, 4, 5, 6], [8, 6, 4, 2], []]
EMPTY_PAPER = ["", "  ", None]
WRONG_PAPER = [[91], [92], [93]]


def start_pair(case, first=None, topic="K10"):
    immediate = case.start_immediate(topic)
    case.answer(immediate, first if first is not None else poc.K10["immediate"])
    case.now += timedelta(hours=48)
    return immediate, case.start_review(topic)


class ReportActionTest(unittest.TestCase):
    def setUp(self):
        self.case = poc.PhaseThreePocTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_unsubmitted_review_resumes_then_expires_without_zero(self):
        case = self.case
        _, paper = start_pair(case)
        for kind in ("resume", "exhausted"):
            state = case.state()
            report = case.topic_report(state, "K10")
            self.assertEqual(report["recommendation"], {"kind": kind, "basis": None})
            self.assertEqual(report["delayed_evidence"], "missing")
            delayed = report["formal_performance"]["delayed"]
            self.assertEqual((delayed["questions"], delayed["rate"]), (0, None))
            self.assertEqual(report["concept_errors"][0]["attempts"], 3)
            if kind == "resume":
                self.assertEqual(state["quiz_eligibility"]["K10"]["quiz_id"], paper["id"])
                case.now += timedelta(minutes=31)

    def check_zero(self, answers, attempts, errors, omitted, unresolved):
        case = self.case
        first, paper = start_pair(case)
        state = case.answer(paper, answers)["state"]
        report = case.topic_report(state, "K10")
        delayed = report["formal_performance"]["delayed"]
        self.assertEqual((delayed["correct"], delayed["questions"], delayed["rate"]), (0, 3, 0))
        window = case.topic(state, "K10")["formal_evidence"]
        self.assertEqual((window["correct"], window["questions"]), (3, 6))
        concept, = report["concept_errors"]
        self.assertEqual(concept["basis_ids"], [first["id"], paper["id"]])
        for key, value in dict(attempts=attempts, errors=errors, omitted=omitted,
                               needs_review=unresolved).items():
            self.assertEqual(concept[key], value)
            self.assertEqual(sum(day[key] for day in concept["trend"]), value)
        self.assertEqual(concept["signals"], [])
        advice = report["recommendation"]
        self.assertEqual((advice["kind"], advice["error_counts"]), ("review_answers", {}))
        self.assertEqual([item["first_response"] for item in advice["errors"]], answers)

    def test_empty_submission_scores_zero_without_concept_mistakes(self):
        self.check_zero(EMPTY_PAPER, 3, 0, 3, 0)

    def test_three_unmatched_wrong_answers_are_not_omissions(self):
        self.check_zero(WRONG_PAPER, 6, 3, 0, 3)

    def test_chinese_zero_and_numeric_zero_count_as_answers(self):
        case = self.case
        _, paper = start_pair(case, [[7, 4, 7], 6, "零次"], "K09")
        state = case.answer(paper, [[5, 2], 7, 0])["state"]
        report = case.topic_report(state, "K09")
        concept, = report["concept_errors"]
        self.assertEqual((concept["attempts"], concept["errors"], concept["omitted"]), (6, 1, 0))
        self.assertEqual(report["recommendation"]["practice_error"], "for_drops_repeated_value")
        first = report["formal_batches"][0]["items"][-1]
        self.assertEqual((first["first_response"], first["correct"]), ("零次", True))
        self.assertTrue(first["rubric_version"])
        self.assertFalse(first["needs_review"])

    def test_empty_list_and_explicit_empty_sequence_count_as_answers(self):
        case = self.case
        _, paper = start_pair(case)
        state = case.answer(paper, ["", None, "[]"])["state"]
        concept, = case.topic_report(state, "K10")["concept_errors"]
        self.assertEqual((concept["attempts"], concept["errors"], concept["omitted"]), (4, 0, 2))

    def test_legacy_tags_are_not_treated_as_explanatory_signals(self):
        items = [{"concept": {"id": "old"}, "correct": False, "error_tag": tag,
                  "first_response": raw, "signal": {"id": tag}}
                 for tag, raw in [("unclassified", "?"), ("no_response", "")]]
        row = {"id": "old", "date": "2026-11-20", "items": items}
        concept, = concept_errors({"quizzes": {}}, [row])
        self.assertEqual((concept["errors"], concept["omitted"], concept["needs_review"]), (1, 1, 1))
        self.assertEqual(concept["signals"], [])

    def test_improved_review_leads_to_previous_answers_not_empty_plan(self):
        case = self.case
        first, paper = start_pair(case, LOW_FIRST)
        state = case.answer(paper, poc.K10["delayed"])["state"]
        node = case.topic(state, "K10")
        window = node["formal_evidence"]
        self.assertEqual((node["core_state"], window["correct"], window["questions"]), ("learning", 4, 6))
        self.assertEqual(state["quiz_eligibility"]["K10"]["remaining"], 0)
        preview = case.request("POST", "/api/plans/preview", {"topic_ids": ["K10"], "horizon": "week"}, 201)
        self.assertFalse(any(task["topic_id"] == "K10" for task in preview["tasks"]))
        advice = case.topic_report(state, "K10")["recommendation"]
        self.assertEqual((advice["kind"], advice["basis"], advice["review_basis"]),
                         ("consolidate", paper["id"], first["id"]))
        self.assertNotIn("practice_error", advice)
        state = case.answer(case.issue("K10"), [1, 0, 2])["state"]
        self.assertEqual(case.topic(state, "K10")["formal_evidence"], window)

    def test_live_resume_overrides_an_older_suggestion(self):
        for kind in ("practice_error", "consolidate", "review_answers"):
            topic = {"topic_id": "K10", "delayed_evidence": "observed",
                     "recommendation": {"kind": kind, "basis": "prior"}}
            apply_quiz_eligibility({"topics": [topic]}, {"K10": {"action": "resume", "quiz_id": "pending"}})
            self.assertEqual(topic["recommendation"]["kind"], "resume")


def chrome_journey(page, case, scenario):
    from playwright.sync_api import expect

    key = "K09" if scenario == "repeat" else "K10"
    first = poc.K09["immediate"] if key == "K09" else LOW_FIRST if scenario == "improved" else None
    initial, paper = start_pair(case, first, key)
    answers = {"blank": EMPTY_PAPER, "wrong": WRONG_PAPER, "improved": poc.K10["delayed"],
               "repeat": [[5, 2], 7, 0]}
    if scenario != "pending":
        case.answer(paper, answers[scenario])
    page.goto(case.base + "/#report")
    topic = page.locator(".formal-topic").filter(has_text=key)
    expect(topic).to_contain_text("掌握窗口最后证据日")
    forecast = page.locator("details").filter(has_text="探索估计，尚未校准，不作为解锁依据")
    expect(forecast).to_have_js_property("open", False)
    if scenario == "pending":
        topic.get_by_role("button", name="继续作答").click()
        expect(page.locator('form[data-form="submit-quiz"]')).to_contain_text("K10-D@v1")
        return
    expect(topic.locator('a[href="#plan"]')).to_have_count(0)
    original = page.locator(f'details[data-batch-id="{paper["id"]}"]')
    original.locator("summary").click()
    expect(original).to_contain_text("本档案此前未发过，站外接触未知")
    expect(original).to_contain_text("评分版本")
    if scenario == "improved":
        expect(topic).to_contain_text("本次全对，累计仍缺达标证据")
        expect(topic).to_contain_text("暂无新题")
        expect(topic).to_contain_text("66.7% · 4 / 6 题")
        earlier = page.locator(f'details[data-batch-id="{initial["id"]}"]')
        earlier.locator("summary").filter(has_text="查看上次错题").click()
        expect(earlier.locator("li").first).to_contain_text("K10-I01")
        topic.get_by_role("button", name="继续练习").click()
        expect(page.locator("#quizTopic")).to_have_value("K10")
        page.locator('form[data-form="issue-quiz"] button[type=submit]').click()
        expect(page.locator('form[data-form="submit-quiz"] fieldset')).to_have_count(3)
    elif scenario == "repeat":
        expect(topic).to_contain_text("每轮都要记录，重复值仍需保留")
        topic.get_by_role("button", name="练习重复元素遍历").click()
        page.locator('form[data-form="issue-quiz"] button[type=submit]').click()
        expect(page.locator('form[data-form="submit-quiz"]')).to_contain_text("K09-P01@v1")
    else:
        blank = scenario == "blank"
        label = "实答 3 · 答错 0 · 漏答 3" if blank else "实答 6 · 答错 3 · 漏答 0"
        expect(page.get_by_role("row").filter(has_text="range 停止边界")).to_contain_text(label)
        expect(original.locator("li").filter(has_text="漏答" if blank else "待复核")).to_have_count(3)
        expect(topic.locator('[data-action="practice-quiz"]')).to_have_count(0)
        expect(page.locator('[data-measurement="delayed"]')).to_contain_text("0 / 3")


def chrome_checks():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            for scenario in ("pending", "blank", "wrong", "improved", "repeat"):
                case = poc.PhaseThreePocTest()
                errors = []
                page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai",
                                        reduced_motion="reduce", viewport={"width": 360, "height": 820})
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.set_default_timeout(6000)
                try:
                    case.setUp()
                    page.route("**/*", lambda route: route.continue_()
                               if route.request.url.startswith(case.base + "/") else route.abort())
                    chrome_journey(page, case, scenario)
                    case.assertFalse(errors)
                    case.assertTrue(page.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
                    print(f"Chrome {browser.version} synthetic {scenario} OK")
                finally:
                    page.close()
                    case.doCleanups()
        finally:
            browser.close()


if __name__ == "__main__":
    if "--chrome" in sys.argv:
        chrome_checks()
    else:
        unittest.main(verbosity=2)
