import { expect, test, type Page } from '@playwright/test'
import type { Plan } from '../src/calendar'
import { home, navigate } from './navigation'

const origin = 'http://127.0.0.1:5175'
const calendarURL = origin + '/api/v1/calendar'
type Sample = 'm3-d04' | 'm3-lock' | 'm3-race' | 'm3-retry'
type Scenario = Sample | 'm3-empty' | 'm3-route' | 'm3-edit' | 'm3-switch'
if (process.env.SP_BROWSER_TEST !== '1' || !process.env.SP_BROWSER_USERS) {
  throw new Error('请使用 backend/tests/browser_run.py 创建临时测试账号。')
}
const accounts: Record<Scenario, { username: string; password: string }> =
  JSON.parse(process.env.SP_BROWSER_USERS)

test.beforeEach(async ({ context, baseURL }) => {
  expect(baseURL).toBe(origin)
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || url.pathname.startsWith('/api/v1/analyses')) return route.abort()
    return route.continue()
  })
})

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const budget = (page: Page) => page.getByRole('region', { name: '本周时间预算' })
const day = (page: Page, name: string) => page.getByRole('region', { name: name + '安排', exact: true })

async function login(page: Page, scenario: Scenario) {
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  const account = accounts[scenario]
  await page.getByLabel('用户名').fill(account.username)
  await page.getByLabel('密码', { exact: true }).fill(account.password)
  await button(page, '登录').click()
  await expect(home(page)).toBeVisible()
}

async function openCalendar(page: Page, scenario: Scenario) {
  await login(page, scenario)
  await navigate(page, '学习日历')
  await expect(budget(page)).toBeVisible()
}

function calendarRead(page: Page) {
  return page.waitForResponse(r =>
    r.request().method() === 'GET' && r.url().split('?')[0] === calendarURL,
  )
}

async function preview(page: Page, action = '保存时间并预览'): Promise<Plan> {
  const pending = page.waitForResponse(origin + '/api/v1/plans/previews')
  await button(page, action).click()
  const response = await pending
  expect(response.status()).toBe(201)
  await expect(page.getByRole('heading', { name: '调整建议' })).toBeVisible()
  return (await response.json()).data
}

async function cancelDay(page: Page, scenario: Sample, weekday: string) {
  await openCalendar(page, scenario)
  await expect(budget(page)).toContainText('300 分钟可用')
  await button(page, '取消本' + weekday).click()
  await expect(button(page, '仅本周取消')).toHaveAttribute('aria-pressed', 'true')
  await expect(button(page, '恢复本' + weekday)).toBeVisible()
  return preview(page)
}

async function decide(page: Page, plan: Plan, action: '确认周计划' | '保留原计划') {
  const pending = page.waitForResponse(origin + '/api/v1/plans/' + plan.id + '/decisions')
  await button(page, action).click()
  return pending
}

async function confirmPlan(page: Page, plan: Plan) {
  const response = await decide(page, plan, '确认周计划')
  expect(response.status()).toBe(200)
  expect((await response.json()).data).toMatchObject({ id: plan.id, status: 'current' })
  await expect(page.getByText('周计划已确认。', { exact: true })).toBeVisible()
  await expect(page.getByText(`当前计划 · 第 ${plan.version_no} 版`)).toBeVisible()
}

test.describe('学习日历', { tag: '@regression' }, () => {
  test('D04 只取消本周二，拒绝后刷新保留冲突，再预览确认并核对历史', async ({ page }) => {
    const first = await cancelDay(page, 'm3-d04', '周二')
    await expect(budget(page)).toContainText('240 分钟可用')
    await expect(budget(page).locator('dd')).toHaveText(['192 分钟', '180 分钟', '12 分钟'])
    await expect(page.getByText(/移动 2 项，\s*已安排 4 项，待安排 1 项/)).toBeVisible()
    await expect(page.getByRole('heading', { name: '读取表格', exact: true })).toHaveCount(1)
    await expect(day(page, '周一')).toContainText(/读取表格.*已完成.*共享/s)
    await expect(day(page, '周三')).toContainText(/写入工作表.*已锁定/s)
    await expect(day(page, '周四')).toContainText('筛选数据')
    await expect(day(page, '周五')).toContainText('分组汇总')
    const backlog = page.getByRole('region', { name: '待安排任务' }).getByRole('article')
    await expect(backlog).toContainText(/批量导出.*预算/s)

    const rejected = await decide(page, first, '保留原计划')
    expect(rejected.status()).toBe(200)
    expect((await rejected.json()).data).toMatchObject({ id: first.id, status: 'rejected' })
    await expect(page.getByText(/未采用建议/)).toBeVisible()
    await page.reload()
    await expect(page.getByText('原计划有冲突')).toBeVisible()
    await expect(day(page, '周二')).toContainText(/当天已取消.*筛选数据.*时段冲突/s)
    const second = await preview(page, '重新预览')
    expect(second.id).not.toBe(first.id)
    expect(second.base_plan_id).toBe(first.base_plan_id)
    await confirmPlan(page, second)
    await page.reload()
    await expect(day(page, '周四')).toContainText('筛选数据')
    await expect(backlog).toContainText('批量导出')
    await expect(page.getByText('原计划有冲突')).toHaveCount(0)
    await button(page, '查看历史版本').click()
    await expect(page.getByText('第 1 版 · 240 分钟')).toBeVisible()
    await button(page, '下一周').click()
    await expect(budget(page)).toContainText('300 分钟可用')
    await page.getByRole('button', { name: /^周二.*已排0分钟$/ }).click()
    await expect(day(page, '周二')).toContainText('可用 19:00–20:00')
  })

  test('取消周三保留锁定任务，显示冲突并禁止确认', async ({ page }) => {
    const plan = await cancelDay(page, 'm3-lock', '周三')
    expect(plan.conflicts.length).toBeGreaterThan(0)
    await expect(page.getByText('需要先处理冲突')).toBeVisible()
    await expect(day(page, '周三')).toContainText(/19:00.*写入工作表.*已锁定.*时段冲突/s)
    await expect(button(page, '确认周计划')).toBeDisabled()
    await expect(button(page, '保留原计划')).toBeEnabled()
  })

  test('两个窗口从同一计划预览，过期确认返回 409，刷新后显示先确认的版本', async ({ page, context }) => {
    const winner = await cancelDay(page, 'm3-race', '周二')
    const other = await context.newPage()
    await other.goto('/calendar')
    const stale = await preview(other, '重新预览')
    expect(stale.id).not.toBe(winner.id)
    expect(stale.base_plan_id).toBe(winner.base_plan_id)
    expect(stale.input_revision).toBe(winner.input_revision)
    await confirmPlan(page, winner)

    const rejected = await decide(other, stale, '确认周计划')
    expect(rejected.status()).toBe(409)
    expect((await rejected.json()).error.code).toBe('PLAN_STALE')
    await expect(other.getByRole('alert')).toContainText('刷新')
    await expect(button(other, '确认周计划')).toBeDisabled()
    await button(other, '刷新核对').click()
    await expect(other.getByText(`当前计划 · 第 ${winner.version_no} 版`)).toBeVisible()
    await expect(other.getByRole('alert')).toHaveCount(0)
  })

  test('D04 切周断线后刷新读取目标周，再回本周查看原计划', async ({ page }) => {
    await openCalendar(page, 'm3-retry')
    await expect(day(page, '周二')).toContainText('筛选数据')
    const next = '2026-12-28'
    await page.route(
      url => url.origin + url.pathname === calendarURL && url.searchParams.get('start_day') === next,
      route => route.abort('internetdisconnected'),
      { times: 1 },
    )
    await button(page, '下一周').click()
    await expect(page).toHaveURL(origin + '/calendar?week=' + next)
    await expect(page.getByRole('alert')).toBeVisible()

    const retry = calendarRead(page)
    await button(page, '刷新核对').click()
    const response = await retry
    expect(response.status()).toBe(200)
    expect(new URL(response.url()).searchParams.get('start_day')).toBe(next)
    expect((await response.json()).data.week_start).toBe(next)
    await expect(page.getByRole('heading', { name: /12月28日.*1月3日/ })).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    await button(page, '回本周').click()
    await expect(page).toHaveURL(origin + '/calendar')
    await expect(day(page, '周二')).toContainText('筛选数据')
  })

  test('两窗编辑作息，旧窗口放弃编辑后仍须刷新才能再次修改', async ({ page, context }) => {
    await openCalendar(page, 'm3-edit')
    const other = await context.newPage()
    await other.goto('/calendar')
    const local = '周二 19:00–19:30'
    const saved = '周三 19:00–19:30'
    await button(page, '时间设置').click()
    await button(page, local).click()
    await button(other, '时间设置').click()
    await button(other, saved).click()
    await button(other, '保存时间').click()
    await expect(other.getByText('时间已保存。', { exact: true })).toBeVisible()

    const attempt = page.waitForResponse(calendarURL + '/rules')
    await button(page, '保存时间').click()
    const rejected = await attempt
    expect(rejected.status()).toBe(409)
    expect((await rejected.json()).error.code).toBe('PLAN_STALE')
    await expect(button(page, '保存时间')).toBeDisabled()
    await button(page, '放弃编辑').click()
    await expect(page.getByRole('alert')).toContainText('刷新')
    await expect(button(page, '保存时间')).toHaveCount(0)
    await expect(button(page, '时间设置')).toBeDisabled()
    await expect(button(page, '设置每周时间')).toBeDisabled()

    await button(page, '刷新核对').click()
    await button(page, '时间设置').click()
    await expect(button(page, saved)).toHaveAttribute('aria-pressed', 'true')
    await expect(button(page, local)).toHaveAttribute('aria-pressed', 'false')
    await button(page, local).click()
    await button(page, '保存时间').click()
    await expect(page.getByText('时间已保存。', { exact: true })).toBeVisible()
    await expect(budget(page)).toContainText('60 分钟可用')
  })

  test('切换账号未收到广播，旧窗口切周被拒绝且不显示新账号日历', async ({ page, context }) => {
    await openCalendar(page, 'm3-switch')
    // Replace this context's cookie without notifying the already mounted calendar.
    const other = accounts['m3-retry']
    await context.clearCookies()
    const switched = await context.request.post(origin + '/api/v1/auth/session', {
      headers: { Origin: origin, 'X-SkillPath-Client': 'web' },
      data: other,
      maxRedirects: 0,
    })
    expect(switched.status()).toBe(200)
    expect((await switched.json()).data.account.username).toBe(other.username)

    // A check only after redirection would miss a brief flash of the other account.
    const rendered = await page.evaluateHandle(username => {
      const state = { foreign: false }
      new MutationObserver(() => {
        const text = document.body.textContent ?? ''
        if (text.includes(username) || text.includes('双目标示例 · 固定在')) state.foreign = true
      }).observe(document.body, { subtree: true, childList: true, characterData: true })
      return state
    }, other.username)
    const pending = calendarRead(page)
    await button(page, '下一周').click()
    const blocked = await pending
    expect(blocked.status()).toBe(403)
    const body = await blocked.json()
    expect(body.error.code).toBe('CSRF_INVALID')
    expect(body).not.toHaveProperty('data')
    await expect(page).toHaveURL(origin + '/login')
    await expect(page.getByLabel('用户名')).toBeVisible()
    await expect(budget(page)).toHaveCount(0)
    expect(await rendered.evaluate(state => state.foreign)).toBe(false)
  })

  test.describe('390 像素触屏', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true })

    test('触摸和键盘选相邻时段，保存后下一周沿用每周作息', async ({ page }) => {
      await login(page, 'm3-empty')
      await navigate(page, '学习日历', 'tap')
      await button(page, '设置每周时间').tap()
      await expect(button(page, '每周固定')).toHaveAttribute('aria-pressed', 'true')
      const first = button(page, '周二 19:00–19:30')
      const second = button(page, '周二 19:30–20:00')
      const grid = page.getByRole('group', { name: '可用时间表' })
      async function move(key: string, target: typeof first) {
        await page.keyboard.press(key)
        await expect(target).toBeFocused()
      }

      const mondayEnd = button(page, '周一 23:30–24:00')
      const sundayStart = button(page, '周日 00:00–00:30')
      await mondayEnd.focus()
      await move('ArrowDown', mondayEnd)
      await move('ArrowLeft', mondayEnd)
      await sundayStart.focus()
      await move('ArrowUp', sundayStart)
      await move('ArrowRight', sundayStart)

      await first.tap()
      await expect(first).toHaveAttribute('aria-pressed', 'true')
      await first.focus()
      await move('ArrowDown', second)
      await expect(second).toHaveAttribute('aria-pressed', 'false')
      await move('ArrowLeft', button(page, '周一 19:30–20:00'))
      await move('ArrowRight', second)
      await expect(grid.getByRole('button', { pressed: true })).toHaveAccessibleName('周二 19:00–19:30')
      await page.keyboard.press('Space')
      await move('ArrowUp', first)
      await page.keyboard.press('Enter')
      await expect(first).toHaveAttribute('aria-pressed', 'false')
      await page.keyboard.press('Enter')
      await expect(first).toHaveAttribute('aria-pressed', 'true')
      await expect(second).toHaveAttribute('aria-pressed', 'true')
      await expect(grid.locator('button:enabled:not([tabindex="-1"])')).toHaveCount(1)
      await page.keyboard.press('Tab')
      await expect(page.getByText('按起止时间选择', { exact: true })).toBeFocused()
      await expect(budget(page)).toContainText('60 分钟可用')
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
      await button(page, '保存时间').tap()
      await expect(page.getByText('时间已保存。', { exact: true })).toBeVisible()
      await button(page, '下一周').tap()
      await expect(button(page, '回本周')).toBeVisible()
      await page.getByRole('button', { name: /^周二.*已排0分钟$/ }).tap()
      await expect(day(page, '周二')).toContainText('可用 19:00–20:00')
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    })
  })

  test('普通用户确认月报路线后，从路线页安排并重开首份周计划', async ({ page }) => {
    await login(page, 'm3-route')
    await home(page).getByRole('link', { name: '新建学习目标', exact: true }).click()
    await page.getByLabel('预设目标').selectOption('excel-monthly')
    await button(page, '预览学习路线').click()
    await button(page, '确认目标和路线').click()
    const schedule = page.getByRole('link', { name: '安排学习时间' })
    await expect(schedule).toBeVisible()
    const route = page.getByRole('list', { name: '学习路线', exact: true })
    const firstStep = await route.getByRole('heading', { level: 2 }).innerText()
    await schedule.click()
    // The ordinary account uses the real clock. Monday of next week is always ahead.
    await button(page, '下一周').click()
    await expect(button(page, '回本周')).toBeVisible()
    await button(page, '选择空闲时间').click()
    await button(page, '周一 19:00–19:30').click()
    await button(page, '周一 19:30–20:00').click()
    const plan = await preview(page)
    expect(plan.base_plan_id).toBeNull()
    expect(plan.scheduled_min).toBeGreaterThan(0)
    await expect(day(page, '周一')).toContainText(firstStep)
    await confirmPlan(page, plan)
    await page.reload()
    await expect(day(page, '周一')).toContainText(firstStep)
    await expect(day(page, '周一')).toContainText('合并 Excel 月报')
  })
})
