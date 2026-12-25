"""Browser smoke check for SkillPath 2.0 coach mode. Requires Playwright Python and Chrome."""

import json
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'design'))

from demo_data import SHANGHAI
from demo_server import DemoApp, DemoServer

NOW = datetime(2026, 12, 25, 18, 30, tzinfo=SHANGHAI)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def fits(page):
    require(page.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth + 1"),
            "Page overflows at " + str(page.viewport_size) + " " + page.url)


def scenario(page, base, clock):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base)
    expect(page.locator("li.task").first).to_be_visible()
    require(page.locator(".nav-item").count() == 8, "expected eight navigation items")
    # Complete the K10 study task
    study = page.locator("li.task").filter(has_text="学习 · range边界")
    study.get_by_role("button", name="开始", exact=True).press("Enter")
    study.get_by_role("button", name="完成", exact=True).press("Enter")
    expect(study).to_contain_text("已完成")
    # Issue the formal immediate quiz
    page.get_by_role("button", name="开始今日测验", exact=True).click()
    page.locator('form[data-form="issue-quiz"] button[type=submit]').click()
    expect(page.locator('form[data-form="submit-quiz"]')).to_be_visible()
    expect(page.locator("textarea.code-editor")).to_have_count(3)
    expect(page.locator(".q-code .code-tests").first).to_contain_text("range_list")
    # Run the starter code (should fail) and then a correct solution
    first = page.locator("textarea.code-editor").first
    first.fill("def range_list(start, stop):\n    return list(range(start, stop))\n")
    page.locator('[data-action="coach-run"]').first.click()
    expect(page.locator('[data-run-status]').first).to_contain_text("通过", timeout=10000)
    expect(page.locator(".code-run-output").first).to_contain_text("不记分")
    # Fill wrong code for the remaining questions and submit to trigger remediation
    editors = page.locator("textarea.code-editor")
    for index in range(1, editors.count()):
        editors.nth(index).fill("def f():\n    return []\n")
    page.get_by_role("button", name="提交作答").click()
    expect(page.locator(".result-score")).to_be_visible(timeout=15000)
    expect(page.locator(".coach-feedback")).to_contain_text("逐题反馈与下一步")
    expect(page.locator(".coach-feedback .coach-feedback-item.fail").first).to_be_visible()
    # Start remediation and answer the practice quiz (short items)
    page.locator('[data-action="coach-remediation"]').first.click()
    expect(page.locator('form[data-form="submit-quiz"]')).to_be_visible()
    expect(page.locator("textarea.code-editor")).to_have_count(0)
    fields = page.locator('form[data-form="submit-quiz"] input[type=text]')
    for index in range(fields.count()):
        fields.nth(index).fill("[]")
    page.get_by_role("button", name="提交作答").click()
    dialog = page.locator("#dialog")
    if dialog.is_visible():
        dialog.get_by_role("button", name="仍然提交").click()
    expect(page.locator(".result-score")).to_be_visible(timeout=15000)
    # Graph drawer shows coach sub-skills
    page.locator('.nav-item[data-route="path"]').click()
    page.locator("#graphSearch").fill("K10")
    page.locator('.node[data-value="K10"]').press("Enter")
    expect(page.locator("#drTitle")).to_contain_text("K10")
    expect(page.locator("#drawerBody")).to_contain_text("子技能")
    expect(page.locator("#drawerBody")).to_contain_text("S10.1")
    page.keyboard.press("Escape")
    # Report shows coach panels
    page.locator('.nav-item[data-route="report"]').click()
    expect(page.locator("#view")).to_contain_text("子技能掌握与预测回忆")
    expect(page.locator("#view")).to_contain_text("错因矫正进度")
    expect(page.locator("#view")).to_contain_text("未校准")
    for width in (1366, 900, 390, 360):
        page.set_viewport_size({"width": width, "height": 824})
        fits(page)
    require(not errors, "page errors: " + " | ".join(errors))


def main():
    with tempfile.TemporaryDirectory(prefix="skillpath-coach-ui-") as directory:
        clock = [NOW]
        app = DemoApp(Path(directory) / "coach.sqlite3", lambda: clock[0], coach=True)
        server = DemoServer(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai", reduced_motion="reduce")
                page.set_default_timeout(8000)
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                try:
                    scenario(page, base, clock)
                finally:
                    browser.close()
            print(json.dumps({"passed": True, "source": "synthetic coach profile",
                              "checks": ["code editor", "run visible tests", "feedback", "remediation",
                                         "graph skills", "report panels", "responsive widths"]}, ensure_ascii=False))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
