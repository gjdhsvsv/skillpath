"""One browser path on 500 synthetic histories. Report timings separately from the HTTP load gate."""
import json
import re
from time import perf_counter
from playwright.sync_api import expect, sync_playwright
from check_learning_ui import login, visit, button, fits, start, issue
from check_mixed_workload import initial_history
from check_phase3_multi import local_pilot, require


def run():
    with local_pilot(1, "screen", initial_history) as (_, clock, base, names), sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai", reduced_motion="reduce",
                                viewport={"width": 1366, "height": 900})
        page.set_default_timeout(6000)
        errors, requests = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url[len(base):]))
        page.goto(base)
        login(page, names[0])
        start(page)
        button(page, "开始今日测验").click()
        issue(page, "K10-I@v1")
        inputs = page.locator('form[data-form=submit-quiz] input[type=text]')
        for i, v in enumerate(["2,3,4,5", "8,6,4", "[]"]):
            inputs.nth(i).fill(v)
        require(not any(r.endswith("/api/state") or "view=screen" in r for r in requests), "Eager full fetch")
        begin = perf_counter()
        with page.expect_response("**/api/quizzes/*/submit?view=home") as sent:
            button(page, "提交作答").click()
        link = page.get_by_role("link", name="查看月报")
        expect(link).to_be_visible()
        expect(page.locator(".result-score")).to_have_text("3 / 3")
        submit_ms = (perf_counter() - begin) * 1000
        require("report" not in sent.value.json()["state"], "Large submit payload")
        begin = perf_counter()
        with page.expect_response("**/api/state?view=screen") as read:
            link.click()
        expect(page.locator(".formal-topic").filter(has_text="K10")).to_contain_text("3 / 3")
        expect(page.locator(".report-process-grid")).to_contain_text(re.compile(r"10\s*项"))
        report_ms = (perf_counter() - begin) * 1000
        require(all("evidence_timeline" not in t for t in read.value.json()["topics"]), "Full history in screen")
        visit(page, "path")
        page.locator('.node[data-value=K10]').press("Enter")
        expect(page.locator("#nodeHistory li")).to_have_count(20)
        page.locator('[data-action="history-more"]').click()
        expect(page.locator("#nodeHistory li")).to_have_count(40)
        page.keyboard.press("Escape")
        for route in ["report", "account", "quiz", "journal", "plan", "settings", "path", "home"]:
            visit(page, route)
            fits(page)
        require(not errors and "/api/state" not in requests, f"Browser errors or full requests: {errors}")
        result = dict(source="single local synthetic browser path", chrome=browser.version,
                      histories=500, topics=24, plan_days=31, submit_to_result_ms=round(submit_ms, 2),
                      open_report_to_stats_ms=round(report_ms, 2), history_first_page=20, history_after_click=40)
        browser.close()
        return result


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
