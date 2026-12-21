"""Run the learner and mixed-report journeys in Chrome, using temporary loopback profiles.

Requires Python Playwright and Chrome. Run from the project root with
py -3 -B validation/check_feedback_ui.py [--screenshots DIRECTORY].
"""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from check_feedback_http import FeedbackHTTPTest, K01
from check_learning_ui import answer, button, fits, issue, require, start, visit
from demo_data import SHANGHAI


def capture(page, directory, name):
    fits(page)
    if directory:
        expect(page.locator('#toast.on')).to_have_count(0)
        page.screenshot(path=directory / (name + '.png'), full_page=True)


def fixed_quiz(page, review=False):
    form = page.locator('form[data-form="issue-quiz"]')
    label = '同题基础复习' if review else '固定题即时测验'
    expect(form).to_contain_text(label)
    with page.expect_response('**/api/quizzes') as issuance:
        form.locator('button[type=submit]').press('Enter')
    response = issuance.value
    data = response.request.post_data_json
    require(response.status == 201 and data['topic_id'] == 'K01' and not data.get('formal'),
            f'Expected fixed K01 issuance, got {response.status} with {data}')
    require(bool(data.get('review')) == review and bool(data.get('task_id')) != review,
            'Expected either the immediate task or an unscheduled due review')
    questions = page.locator('form[data-form="submit-quiz"] fieldset')
    expect(questions).to_have_count(3)
    for index, choice in enumerate(K01):
        questions.nth(index).locator(f'input[type="radio"][value="{choice}"]').check()
    with page.expect_response('**/api/quizzes/*/submit?view=home') as submitted:
        button(page, '提交作答').press('Enter')
    result = submitted.value.json()
    expected = 'delayed' if review else 'immediate'
    require(result['measurement'] == expected, 'Fixed response classified as ' + result['measurement'])
    expect(page.locator('.result-score')).to_have_text('3 / 3')
    expect(page.locator('.result-score').locator('..')).to_contain_text('基础达标（同题）' if review else '学习中')


def learner(page, case, images):
    page.goto(case.base)
    start(page, '输入输出')
    button(page, '开始今日测验').press('Enter')
    fixed_quiz(page)
    visit(page, 'home')
    case.now += timedelta(hours=23, minutes=59)
    page.reload()
    expect(page.locator('#view')).to_contain_text('最早')
    expect(page.locator('#view')).to_contain_text('等待间隔')
    expect(button(page, '开始同题复习')).to_have_count(0)
    capture(page, images, 'k01-wait')
    case.now += timedelta(minutes=1)
    page.reload()
    button(page, '开始同题复习').first.press('Enter')
    fixed_quiz(page, review=True)
    capture(page, images, 'k01-basic')
    page.get_by_role('link', name='查看月报').click()
    delayed = page.locator('[data-measurement="delayed"]')
    expect(delayed.locator('[data-cohort="fixed"]')).to_contain_text('3 / 3')
    expect(delayed.locator('[data-cohort="formal"]')).to_have_count(0)
    expect(delayed).to_contain_text('暂无正式换题')
    require(any(t['topic_id'] == 'K02' and t['type'] == 'study' for t in case.preview('K02')['tasks']),
            'K02 missing after ordinary study plus 24-hour fixed review')


def mixed_report(page, case, images):
    # Prepare real submissions and a published schedule over HTTP, without browser state injection.
    case.immediate('K10')
    case.publish(case.preview('K01', 'day'))
    case.now = case.now.replace(hour=20, minute=10)
    case.immediate('K01')
    case.now += timedelta(days=2)
    page.goto(case.base)
    button(page, '开始同题复习').first.click()
    fixed_quiz(page, review=True)
    visit(page, 'home')
    topic = complete_formal_review(page)
    for key, formal, rate in [('immediate', '3 / 3', '100%'), ('delayed', '1 / 3', '33.3%')]:
        card = page.locator(f'[data-measurement="{key}"]')
        expect(card.locator('[data-cohort="formal"]')).to_contain_text(formal)
        expect(card.locator('[data-cohort="fixed"]')).to_contain_text('3 / 3')
        expect(card.locator('.outcome-value')).to_have_text(rate)
        expect(card).not_to_contain_text('4 / 6')
    for width in (1366, 360):
        page.set_viewport_size({'width': width, 'height': 900})
        capture(page, images, 'mixed-' + str(width))
    case.now = datetime(2026, 12, 1, 0, 5, tzinfo=SHANGHAI)
    page.reload()
    cells = page.get_by_role('row').filter(has_text='2026-11').filter(has_text='已封存').locator('td')
    expect(cells.nth(2)).to_contain_text('1 / 3')
    expect(cells.nth(3)).to_contain_text('3 / 3')
    expect(cells.nth(4)).to_contain_text('1 / 1')
    expect(topic).to_contain_text('跨月')
    capture(page, images, 'sealed-360')
    history = page.get_by_role('region', name='历史月报明细')
    history.focus()
    expect(history).to_be_focused()
    if history.evaluate('e => e.scrollWidth > e.clientWidth'):
        history.press('ArrowRight')
        expect(history).not_to_have_js_property('scrollLeft', 0)


def complete_formal_review(page):
    button(page, '开始到期复测').first.click()
    issue(page, 'K10-D@v1')
    answer(page, ['4,5,6,7,8', '9,6,3,0', '[]'], '1 / 3')
    page.get_by_role('link', name='查看月报').click()
    topic = page.locator('.formal-topic').filter(has_text='K10')
    button(topic, '练习停止边界').click()
    issue(page, 'K10-P01@v1')
    answer(page, ['12,9,6'], '1 / 1')
    page.get_by_role('link', name='查看月报').click()
    expect(topic).to_contain_text('66.7% · 4 / 6 题')
    expect(page.locator('[data-measurement="practice"]')).to_contain_text('1 / 1')
    return topic


def split_month(page, case, images):
    case.immediate('K10')
    case.now += timedelta(days=1)
    page.goto(case.base)
    topic = complete_formal_review(page)
    expect(page.locator('[data-measurement="immediate"]')).to_contain_text('0 个有效批次')
    expect(page.locator('[data-measurement="delayed"] [data-cohort="formal"]')).to_contain_text('1 / 3')
    expect(topic.locator('summary').filter(has_text='跨月')).to_have_count(1)
    expect(topic.locator('summary').filter(has_text='跨月')).to_contain_text('2026-11-30')
    capture(page, images, 'november-december')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            for scenario, admitted, day in [(learner, False, 19), (mixed_report, True, 19), (split_month, True, 30)]:
                case = FeedbackHTTPTest()
                page = browser.new_page(locale='zh-CN', timezone_id='Asia/Shanghai',
                                        reduced_motion='reduce', viewport={'width': 1366, 'height': 900})
                errors = []
                page.set_default_timeout(6000)
                page.on('pageerror', lambda error: errors.append(str(error)))
                try:
                    case.open_profile(admitted=admitted, day=day)
                    page.route('**/*', lambda route: route.continue_()
                               if route.request.url.startswith(case.base + '/') else route.abort())
                    scenario(page, case, args.screenshots)
                    require(not errors, f'Browser errors {errors}')
                except Exception:
                    if args.screenshots:
                        page.screenshot(path=args.screenshots / (scenario.__name__ + '-error.png'))
                    raise
                finally:
                    page.close()
                    case.doCleanups()
            print(json.dumps({'passed': True, 'browser': browser.version, 'source': 'local synthetic',
                              'checks': ['K01 ordinary immediate', '23:59 vs 24:00', 'K02 unlocked',
                                         'K10 delayed 1/3 vs K01 fixed 3/3', '1/1 extra practice',
                                         'mixed mobile 360', 'archived counts', 'split November/December']}))
        finally:
            browser.close()


if __name__ == '__main__':
    main()
