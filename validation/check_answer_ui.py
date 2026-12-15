"""Test material-only prerequisites and non-scoring format prompts over loopback."""
import json
from playwright.sync_api import sync_playwright, expect
from check_feedback_http import FeedbackHTTPTest
from check_learning_ui import button, fits, issue, start, visit, require


def exercise(page, case):
    page.goto(case.base)
    visit(page, "settings")
    expect(page.locator('label:has(input[name=scope][value=K13])')).to_contain_text("仅材料")
    visit(page, "path")
    for key, note in [("K13", "仅有学习材料"), ("K14", "前置 K13 定义函数 暂无测验")]:
        page.locator(f'.gl-item[data-value={key}]').click()
        drawer = page.locator("#drawerBody")
        expect(drawer).to_contain_text(note)
        expect(drawer.locator("a[href^=https]")).to_have_count(1)
        expect(drawer.locator("[data-action=topic-quiz]")).to_have_count(0)
        fits(page)
        page.keyboard.press("Escape")
    preview = case.preview("K14")
    require(any(item["knowledge_id"] == "K14" and "K13" in item["reason"]
                for item in preview["backlog"]), "K13 needs independent assessment")
    require(case.node(case.state(), "K13")["score"] is None, "Browsing must not create a score")
    visit(page, "home")
    start(page, "for循环")
    button(page, "开始今日测验").click()
    issue(page, "K09-I@v1")
    fields = page.locator('form[data-form="submit-quiz"] input[type=text]')
    for index, value in enumerate(["［７；４，７］", "６", "0次或1次"]):
        fields.nth(index).fill(value)
    sends = []
    page.on("request", lambda r: sends.append(r) if "/submit" in r.url else None)
    button(page, "提交作答").click()
    expect(page.locator("#modalBody")).to_contain_text("第 3 题")
    expect(page.locator("#modalBody")).not_to_contain_text("标准答案")
    button(page.locator("#dialog"), "取消").click()
    expect(fields.nth(2)).to_have_value("0次或1次")
    require(not sends, "No grade request while checking format")
    fields.nth(2).fill("零次")
    with page.expect_response("**/api/quizzes/*/submit?view=home") as response:
        button(page, "提交作答").click()
    expect(page.locator(".result-score")).to_have_text("3 / 3")
    rows = response.value.json()["results"]
    require([r["first_response"] for r in rows] == ["［７；４，７］", "６", "零次"]
            and all(r["rubric_version"] == "v2" for r in rows), "Retain literal responses")
    expect(page.locator("#view")).to_contain_text("本档案此前未发过，站外接触未知")
    fits(page)


if __name__ == "__main__":
    case = FeedbackHTTPTest()
    try:
        case.open_profile(admitted=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai",
                                    reduced_motion="reduce", viewport={"width": 360, "height": 900})
            page.set_default_timeout(5000)
            try:
                exercise(page, case)
                print(json.dumps({"chrome": browser.version, "synthetic": True, "G1": True, "R1": True}))
            finally:
                browser.close()
    finally:
        case.doCleanups()
