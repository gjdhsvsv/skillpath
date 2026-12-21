"""Browser regression for the real ui/index.html. Requires Playwright Python and Chrome."""
import argparse
import json
from datetime import timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from check_phase3_multi import PASSWORD, local_pilot, require


def button(parent, name):
    return parent.get_by_role("button", name=name, exact=True)


def visit(page, route):
    if page.locator("#burger").is_visible():
        page.locator("#burger").click()
    page.locator(f'.nav-item[data-route="{route}"]').click()
    expect(page.locator(f'.nav-item.active[data-route="{route}"]')).to_have_count(1)


def fits(page):
    # The graph canvas pans inside its own container, never the whole document.
    require(page.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth + 1"),
            "Page overflows at " + str(page.viewport_size) + " " + page.url)


def login(page, name):
    page.locator("#signInUsername").fill(name)
    page.locator("#signInPassword").fill(PASSWORD)
    page.locator("#signIn button[type=submit]").click()
    expect(page.locator("#sessionUsername")).to_have_text(name)


def start(page, name="range边界"):
    study = page.locator("li.task").filter(has_text="学习 · " + name)
    button(study, "开始").press("Enter")
    button(study, "完成").press("Enter")
    expect(study).to_contain_text("已完成")


def issue(page, form):
    page.locator('form[data-form="issue-quiz"] button[type=submit]').click()
    expect(page.locator('form[data-form="submit-quiz"]')).to_contain_text(form)


def answer(page, values, score, resume=False):
    fields = page.locator('form[data-form="submit-quiz"] input[type=text]')
    expect(fields).to_have_count(len(values))
    fields.first.fill(values[0])
    if resume:
        deadline = page.locator(".panel-note").filter(has_text="截止").first.inner_text()
        page.locator("#quizConfidence").select_option("high")
        button(page, "提交作答").click()
        expect(page.locator("#modalBody")).to_contain_text("留空")
        button(page.locator("#dialog"), "取消").press("Enter")
        page.reload()
        expect(fields.first).to_have_value(values[0])
        expect(page.locator("#quizConfidence")).to_have_value("high")
        expect(page.locator(".panel-note").filter(has_text="截止").first).to_have_text(deadline)
    for index in range(1, len(values)):
        fields.nth(index).fill(values[index])
    button(page, "提交作答").press("Enter")
    expect(page.locator(".result-score")).to_have_text(score)


def scenario(page, base, clock, names, output, app):
    page.goto(base)
    login(page, names[0])
    expect(page.locator("li.task").first).to_be_visible()
    expect(page.locator(".nav-item")).to_have_count(8)
    expect(page.locator(".goal-pct")).to_have_text("0%")
    for width in (1366, 900, 390, 360, 683):
        page.set_viewport_size({"width": width, "height": 824})
        fits(page)
        if output:
            page.screenshot(path=output / f"home-{width}.png")
        if width < 899:
            page.locator("#burger").press("Enter")
            expect(page.locator(".nav-item.active")).to_be_focused()
            page.keyboard.press("Escape")
            expect(page.locator("#burger")).to_be_focused()
    page.set_viewport_size({"width": 900, "height": 824})
    visit(page, "path")
    page.locator("#graphSearch").fill("K10")
    page.locator('.node[data-value="K10"]').press("Enter")
    expect(page.locator("#drTitle")).to_contain_text("K10")
    for key in ("K03", "K09"):
        expect(page.locator(f'#drawerBody [data-value="{key}"]')).to_be_visible()
    expect(page.locator("#nodeHistory")).not_to_contain_text("正在读取")
    page.keyboard.press("Escape")
    page.locator('.node[data-value="K11"]').press("Enter")
    expect(page.locator('#drawerBody [data-action="topic-quiz"]')).to_have_count(0)
    page.keyboard.press("Escape")
    visit(page, "home")
    start(page)
    button(page, "开始今日测验").press("Enter")
    issue(page, "K10-I@v1")
    answer(page, ["2,3,4,5", "8,6,4", "[]"], "3 / 3", True)
    page.get_by_role("link", name="查看月报").click()
    topic = page.locator(".formal-topic").filter(has_text="K10")
    expect(topic).to_contain_text("尚无正式延迟证据")
    clock[0] += timedelta(hours=23, minutes=59)
    page.reload()
    login(page, names[0])  # Eight-hour session has expired in simulated time.
    expect(topic).to_contain_text("最早")
    expect(button(topic, "开始到期复测")).to_have_count(0)
    clock[0] += timedelta(minutes=1)
    page.reload()
    button(topic, "开始到期复测").click()
    issue(page, "K10-D@v1")
    answer(page, ["4,5,6,7,8", "9,6,3,0", "[]"], "1 / 3", True)
    page.get_by_role("link", name="查看月报").click()
    expect(topic).to_contain_text("66.7% · 4 / 6 题")
    practice = button(topic, "练习停止边界")
    expect(practice).to_be_visible()
    details = topic.locator("details").filter(has_text="查看延迟保持原作答")
    details.locator("summary").click()
    expect(details).to_contain_text("K10-D01")
    expect(details.get_by_text("把停止值算进结果", exact=True)).to_have_count(2)
    details.locator("summary").click()
    practice.click()
    issue(page, "K10-P01@v1")
    answer(page, ["12,9,6"], "1 / 1")
    page.get_by_role("link", name="查看月报").click()
    expect(topic).to_contain_text("66.7% · 4 / 6 题")
    for key, count in (("immediate", "3 / 3"), ("delayed", "1 / 3"), ("practice", "1 / 1")):
        expect(page.locator(f'.outcome-card[data-measurement="{key}"]')).to_contain_text(count)
    for width in (1366, 900, 390, 360, 683):
        page.set_viewport_size({"width": width, "height": 824})
        fits(page)
        if output:
            page.screenshot(path=output / f"report-{width}.png", full_page=True)
    page.set_viewport_size({"width": 1366, "height": 824})
    visit(page, "settings")
    page.locator("#weekday1").fill("18:01-19:20")
    page.locator("#stageGoal").fill("检查跨面板草稿")
    with page.expect_response("**/api/goals"):
        button(page, "保存目标").click()
    expect(page.locator("#weekday1")).to_have_value("18:01-19:20")
    visit(page, "home")
    page.locator('a[href="#replan"]').first.click()
    button(page, "生成调整预览").click()
    publish = page.locator('[data-action="publish"]')
    expect(publish).to_be_visible()
    page.locator("#horizon").select_option("day")
    expect(publish).to_be_disabled()
    visit(page, "quiz")
    button(page, "返回测验选择").click()
    page.locator('[data-action="quiz-mode"][data-value="self"]').click()
    page.locator('form[data-form="issue-quiz"] button[type=submit]').click()
    expect(page.locator('form[data-form="submit-quiz"]')).to_be_visible()
    page.locator('form[data-form="submit-quiz"] input[type=radio]').first.check()
    button(page, "退出登录").click()
    login(page, names[1])
    expect(page.locator('form[data-form="issue-quiz"]')).to_be_visible()
    expect(page.locator('form[data-form="submit-quiz"],[data-action="resume-quiz"]')).to_have_count(0)
    visit(page, "report")
    expect(page.locator("#view")).not_to_contain_text("66.7% · 4 / 6 题")
    expect(page.locator('[data-measurement="practice"]')).to_contain_text("0 个有效批次")
    button(page, "退出登录").click()
    page.locator("#signInUsername").wait_for()
    app.invite("pilot-k09", PASSWORD, admitted=True)
    login(page, "pilot-k09")
    visit(page, "home")
    expect(page.locator(".goal-pct")).to_have_text("0%")
    start(page, "for循环")
    button(page, "开始今日测验").click()
    issue(page, "K09-I@v1")
    answer(page, ["7,4,7", "6", "0"], "3 / 3")
    page.get_by_role("link", name="查看月报").click()
    loop = page.locator(".formal-topic").filter(has_text="K09")
    expect(loop).to_contain_text("尚无正式延迟证据")
    clock[0] += timedelta(hours=48)
    page.reload()
    login(page, "pilot-k09")
    button(loop, "开始到期复测").click()
    issue(page, "K09-D@v1")
    answer(page, ["5,2,5", "7", "0"], "3 / 3")
    page.get_by_role("link", name="查看月报").click()
    expect(loop).to_contain_text("100% · 6 / 6 题")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with local_pilot(2, "ui") as (app, clock, base, names), sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(locale="zh-CN", timezone_id="Asia/Shanghai", reduced_motion="reduce")
            page.set_default_timeout(5500)
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            errors, issues = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda r: issues.append(r.url) if r.url.endswith("/api/quizzes") else None)
            try:
                scenario(page, base, clock, names, args.screenshots, app)
            except Exception:
                if args.screenshots:
                    page.screenshot(path=args.screenshots / "error.png")
                raise
            require(not errors and len(issues) == 6, f"Page errors {errors}, issuance count {len(issues)}")
            print(json.dumps({"passed": True, "browser": browser.version, "source": "synthetic",
                              "widths": [1366, 900, 390, 360, 683], "issue_requests": len(issues),
                              "checks": ["home", "keyboard", "path", "draft", "expiry", "23:59", "24:00",
                                         "K10 4/6 + practice 1/1", "settings", "preview", "account switch", "K09 6/6"]}))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
