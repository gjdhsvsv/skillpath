import { randomUUID } from 'node:crypto'
import { buffer } from 'node:stream/consumers'
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test'
import type { Calendar, Plan } from '../src/calendar'
import type { Artifact, Journal } from '../src/journal'
import type { Document } from '../src/library'
import type { Consent } from '../src/service'
import type { Attempt, Entry } from '../src/study'
import {
  currentStudy, home, mainNav, menu, navigate, openMenu, openRecords, sharedFragments, signOut, visit, webFragments,
} from './navigation'

const origin = 'http://127.0.0.1:5175'
const api = origin + '/api/v1'
const narrow = { width: 390, height: 844 }
type Case = 'm6-graph' | 'm6-recovery' | 'm6-other' |
  'm6-goals' | 'm6-fragment' | 'm6-calendar' | 'm6-library' | 'm6-journal' |
  'm6-manual' | 'm6-outcome' | 'm6-privacy' | 'm6-services' | 'm6-admin' | 'm6-invited'

if (process.env.SP_BROWSER_TEST !== '1' || !process.env.SP_BROWSER_USERS) {
  throw new Error('请通过 backend/tests/browser_run.py --m6 运行独立测试。')
}
const accounts: Record<Case, { username: string; password: string }> = JSON.parse(process.env.SP_BROWSER_USERS)

async function localOnly(context: BrowserContext) {
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || /^\/api\/v1\/(analyses|service-jobs)\b/.test(url.pathname)) {
      expect.soft(false, '页面尝试联网或调用模型，已阻断').toBe(true)
      return route.abort()
    }
    return route.continue()
  })
  await context.routeWebSocket('**/*', socket => socket.close())
}

test.use({ serviceWorkers: 'block', actionTimeout: 8000, viewport: { width: 1366, height: 900 } })
test.beforeEach(async ({ context, baseURL }) => {
  expect(baseURL).toBe(origin)
  await localOnly(context)
})

const button = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true })
const link = (scope: Page | Locator, name: string) => scope.getByRole('link', { name, exact: true })
const field = (scope: Page | Locator, name: string) => scope.getByLabel(name, { exact: true })
const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true })

async function credentials(page: Page, scenario: Case) {
  await field(page, '用户名').fill(accounts[scenario].username)
  await field(page, '密码').fill(accounts[scenario].password)
}

async function login(page: Page, scenario: Case) {
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  await credentials(page, scenario)
  await button(page, '登录').click()
  await expect(home(page)).toBeVisible()
}

async function theme(page: Page, mode: 'dark' | 'light') {
  await menu(page).click()
  await button(openMenu(page), mode === 'dark' ? '切换深色' : '切换浅色').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
}

async function fits(page: Page) {
  await expect.poll(() => page.evaluate(() =>
    document.documentElement.scrollWidth - window.innerWidth), { message: '页面横向溢出像素' }).toBeLessThanOrEqual(0)
}

async function checkResponsiveHome(page: Page) {
  const nav = mainNav(page)
  const trigger = button(page, '打开导航')
  const rail = page.getByRole('complementary').filter({ has: nav })
  const main = page.getByRole('main')
  await page.setViewportSize({ width: 1440, height: 960 })
  await expect(home(page)).toBeVisible()
  await expect(home(page).getByRole('group', { name: '可用时长' }).getByRole('button')).toHaveText([
    '5 分钟', '15 分钟', '30 分钟', '自定义',
  ])
  await expect(rail).toHaveCSS('width', '228px')
  await expect(page.getByRole('banner')).toHaveCSS('height', '84px')
  await expect(nav.getByRole('link')).toHaveText([
    '学习首页', '学习目标', '学习日历', '知识图谱', '资源库', '学习档案', '学习分析', '个人设置',
  ])
  const width = await main.evaluate(el => el.clientWidth)
  expect(width).toBeGreaterThan(1080)
  expect(width).toBeLessThan(1160)
  await button(page, '折叠侧栏').press('Enter')
  const expand = button(page, '展开侧栏')
  await expect(expand).toBeFocused()
  await expect(expand).toHaveAttribute('aria-expanded', 'false')
  await expect(rail).toHaveCSS('width', '78px')
  expect(await main.evaluate(el => el.clientWidth)).toBeGreaterThan(width)
  await expect(link(nav, '知识图谱')).toBeInViewport()
  await expand.press('Space')
  await expect(button(page, '折叠侧栏')).toHaveAttribute('aria-expanded', 'true')
  await expect(rail).toHaveCSS('width', '228px')

  for (const width of [993, 992, 768, 767, 320, narrow.width]) {
    await page.setViewportSize({ width, height: narrow.height })
    await expect(page.getByRole('navigation', { name: '移动导航' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /手机/ })).toHaveCount(0)
    if (width < 768) {
      await expect(nav).toHaveCount(0)
      await trigger.press('Enter')
      await expect(trigger).toHaveAttribute('aria-expanded', 'true')
      await expect(rail).toHaveCSS('width', '228px')
    } else {
      await expect(trigger).toHaveCount(0)
      await expect(rail).toHaveCSS('width', width > 992 ? '228px' : '78px')
    }
    await expect(nav.locator('a[aria-current="page"]')).toHaveAccessibleName('学习首页')
    await expect(link(nav, '学习档案')).toBeInViewport()
    if (width < 768) {
      await page.keyboard.press('Escape')
      await expect(nav).toHaveCount(0)
      await expect(trigger).toHaveAttribute('aria-expanded', 'false')
      await expect(trigger).toBeFocused()
    }
    await fits(page)
  }
}

async function read<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(api + path, { maxRedirects: 0 })
  expect(response.status(), 'GET ' + path).toBe(200)
  return (await response.json()).data
}

async function submit<T>(page: Page, name: string, path: string, status = 201, method = 'POST'): Promise<T> {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === api + path && r.request().method() === method, { timeout: 8000 }),
    button(page, name).click(),
  ])
  expect(response.status(), method + ' ' + path).toBe(status)
  const headers = response.request().headers()
  expect(Boolean(headers['x-csrf-token'] && headers['idempotency-key'])).toBe(true)
  return (await response.json()).data
}

async function createGoal(page: Page, title: string, kind: 'course' | 'skill') {
  await link(page, '新建学习目标').click()
  await button(page, '手动填写').click()
  await page.getByRole('main').getByRole('textbox', { name: '学习目标', exact: true }).fill(title)
  await field(page, '怎样算完成').fill('能独立读出每个工作表的行数')
  await page.getByLabel('目标类型').selectOption(kind)
  await field(page.getByRole('group', { name: '想学的知识点' }), '读取 Excel').check()
  // Courses default to understanding, while the skill goal requires practice.
  await page.getByLabel('学习要求').selectOption('applied')
  await button(page, '预览学习路线').click()
  await button(page, '确认目标和路线').click()
  await expect(page).toHaveURL(/\/goals\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
  return new URL(page.url()).pathname.split('/').pop()!
}

type Progress = {
  completed: number
  tasks: { id: string; topic_id: string; title: string; uses: number; level: string }[]
}
const progress = (page: Page, id: string) => read<Progress>(page, '/goals/' + id + '/progress')

test('两类目标共用练习，调整优先级、暂停恢复后，知识自评跨目标保留且不代替练习', async ({ page }) => {
  test.setTimeout(60000)
  await login(page, 'm6-goals')
  const course = await createGoal(page, '读表入门课程', 'course')
  await visit(page, '全部目标')
  const skill = await createGoal(page, '门店读表练习', 'skill')
  await link(page, '管理目标与任务').click()
  await expect(page.getByText('学习中 2 · 共 2 个目标')).toBeVisible()
  await button(page, '编辑目标').click()
  await page.getByLabel('优先级').selectOption('5')
  await button(page, '保存修改').click()
  await expect(page.getByText(/技能型 · 优先级 5/)).toBeVisible()
  await button(page, '暂停目标').click()
  await expect(page.getByText('学习中 1 · 共 2 个目标')).toBeVisible()
  await button(page, '恢复学习').click()
  await expect(page.getByText('学习中 2 · 共 2 个目标')).toBeVisible()

  const shared = (await progress(page, skill)).tasks.find(t => t.topic_id === 'py.read')!
  expect(shared.uses).toBe(2)
  await link(page, shared.title).click()
  await expect(heading(page, '读取 Excel')).toBeVisible()
  await page.getByLabel('当前掌握程度').selectOption('understood')
  const basis = '可以解释表头与数据行的区别，换表后还要再练。'
  await field(page, '判断依据').fill(basis)
  await field(page, '标记为待复习').check()
  await button(page, '保存判断').click()
  await expect(heading(page, '我的判断 · 基本理解')).toBeVisible()
  await page.reload()
  await expect(page.getByText('基本理解 · ' + basis)).toBeVisible()
  await expect(field(page, '标记为待复习')).toBeChecked()
  for (const id of [course, skill]) {
    const result = await progress(page, id)
    expect(result.completed).toBe(0)
    expect(result.tasks.find(t => t.id === shared.id)?.level).toBe('understood')
  }
  await fits(page)
  await test.step('另一目标完成了已跳过的前置，恢复关联仍然只记一次', async () => {
    await page.goto('/goals?id=' + skill)
    const list = page.locator('.guide-rows').filter({ has: link(page, shared.title) }).first()
    const rows = list.locator(':scope > li')
    await expect(rows).toHaveCount(2)
    for (const index of [1, 0]) {
      await button(rows.nth(index), '跳过').click()
      await expect(button(rows.nth(index), '恢复练习')).toBeVisible()
    }
    await navigate(page, '学习首页')
    const session = await submit<Attempt>(page, '开始学习', '/study-sessions')
    await button(currentStudy(page), '结束学习').click()
    await button(page, '已完成').click()
    await field(page, '按估时记录').check()
    await submit<Entry>(page, '保存记录', '/study-sessions/' + session.id + '/finish')
    await expect(link(page, '查看记录')).toBeVisible()
    await page.goto('/goals?id=' + skill)
    await button(rows.first(), '恢复已完成的练习').click()
    await expect(rows.first()).toContainText('已完成')
    await button(rows.last(), '恢复练习').click()
    await expect(page.getByRole('heading', { name: /练习与知识依据 · 已完成 1 \/ 2/ })).toBeVisible()
    const data = await read<{ study: { duration_sec: number; record_count: number } }>(page, '/workspace')
    expect(data.study).toMatchObject({ duration_sec: session.estimated_min! * 60, record_count: 1 })
  })
})

test('窄屏深色下按可用时间找碎片学习，5 分钟无匹配，自定义 9 分钟完成短步骤', async ({ page }) => {
  await page.setViewportSize(narrow)
  await login(page, 'm6-fragment')
  await theme(page, 'dark')
  await link(page, '新建学习目标').click()
  await page.getByLabel('预设目标').selectOption('excel-monthly')
  await page.getByText('已会内容与选材偏好').click()
  for (const topic of ['列出门店文件', '读取 Excel', '字典映射']) await field(page, topic).check()
  await button(page, '预览学习路线').click()
  await button(page, '确认目标和路线').click()
  await expect(page).toHaveURL(/\/goals\/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i)
  await expect(page.getByRole('heading', { level: 1, name: '合并 Excel 月报' })).toBeVisible()
  await navigate(page, '学习首页')
  await expect(home(page)).toBeVisible()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await test.step('键盘收展网页侧栏，缩窗时切换到图标栏和导航抽屉', () => checkResponsiveHome(page))
  const longer = await webFragments(page, 30)
  expect(longer.items[0]).toMatchObject({ title: '统一表头' })
  await expect(heading(page, '统一表头 · ' + longer.items[0].estimated_min + ' 分钟')).toBeVisible()
  const short = await sharedFragments(page, 5)
  expect(short.items).toHaveLength(0)
  expect(short.gaps.length).toBeGreaterThan(0)
  await expect(page.getByText(short.gaps[0])).toBeVisible()
  await expect(home(page).getByRole('complementary', { name: '碎片学习' }).getByRole('article')).toHaveCount(0)
  const fit = await sharedFragments(page, 9)
  expect(fit.items).toMatchObject([{ scope_kind: 'step', estimated_min: 8, title: '统一表头' }])
  await expect(heading(page, '统一表头 · 8 分钟')).toBeVisible()
  await fits(page)
  const session = await submit<Attempt>(page, '开始短步骤', '/study-sessions')
  expect(session.stop_at).toBe(fit.items[0].stop_at)
  await button(currentStudy(page), '结束学习').click()
  await expect(button(page, '已完成')).toBeDisabled()
  await button(page, '部分完成').click()
  await field(page, '按估时记录').check()
  const record = await submit<Entry>(page, '保存记录', '/study-sessions/' + session.id + '/finish')
  expect(record).toMatchObject({ result: 'partial', scope_kind: 'step', duration_sec: 480 })
  await expect(page.getByText(/剩余时间待定/).first()).toBeVisible()
  await theme(page, 'light')
  await fits(page)
})

test('日历从时段改周预算，先解决原锁冲突，确认清单后锁定的次序不能被零预算冲掉', async ({ page }) => {
  await login(page, 'm6-calendar')
  await navigate(page, '学习日历')
  const budget = page.getByRole('region', { name: '本周时间预算' })
  await expect(budget).toContainText('300 分钟可用')
  const original = (await read<Calendar>(page, '/calendar')).current!
  const weekly = async (minutes: number) => {
    await button(page, '调整可用时间').click()
    await button(page, '周预算').click()
    await field(page, '每周可用分钟').fill(String(minutes))
    return submit<Plan>(page, '保存时间并预览', '/plans/previews')
  }
  const confirm = async (plan: Plan) => {
    await submit(page, '确认周计划', '/plans/' + plan.id + '/decisions', 200)
    await expect(page.getByText('当前计划 · 第 ' + plan.version_no + ' 版')).toBeVisible()
  }
  const conflict = await weekly(300)
  expect(conflict.conflicts.length).toBeGreaterThan(0)
  await expect(button(page, '确认周计划')).toBeDisabled()
  await expect(page.getByText('需要先处理冲突')).toBeVisible()
  await button(page, '保留原计划').click()
  await expect(page.getByText(/未采用建议/)).toBeVisible()
  expect((await read<Calendar>(page, '/calendar')).current?.id).toBe(original.id)
  await button(page, '解除锁定：写入工作表').click()
  const list = await submit<Plan>(page, '重新预览', '/plans/previews')
  expect(list).toMatchObject({ mode: 'weekly', cap_min: 240, scheduled_min: 240, conflicts: [] })
  await expect(budget.locator('dd')).toHaveText(['240 分钟', '240 分钟', '0 分钟'])
  const chosen = list.items.find(item => item.title === '筛选数据')!
  expect(chosen.list_order).not.toBeNull()
  expect(chosen.start_min).toBeNull()
  await confirm(list)
  await button(page, '锁定：筛选数据').click()
  await expect(page.getByText(/待调整 1 项锁定/)).toBeVisible()
  const locked = await submit<Plan>(page, '重新预览', '/plans/previews')
  await confirm(locked)
  await page.reload()
  await expect(button(page, '解除锁定：筛选数据')).toBeVisible()
  const zero = await weekly(0)
  expect(zero.items.find(item => item.task_id === chosen.task_id)).toMatchObject({
    locked: true, list_order: chosen.list_order,
  })
  await expect(budget.locator('dd')).toHaveText(['0 分钟', '75 分钟', '75 分钟'])
  await expect(button(page, '确认周计划')).toBeDisabled()
  expect((await read<Calendar>(page, '/calendar')).current?.id).toBe(locked.id)
})

async function checkWeekAgenda(page: Page, plan: Plan, tuesdayOff: boolean) {
  const placed = plan.items.filter(t => t.change !== 'unplaced')
  expect(placed.length).toBeGreaterThan(0)
  expect(placed.every(t => t.start_min !== null && t.start_min >= 19 * 60 &&
    t.start_min + t.minutes <= 20 * 60)).toBe(true)
  const days = Array.from('一二三四五六日', (name, index) => {
    const date = new Date(plan.week_start + 'T00:00:00Z')
    date.setUTCDate(date.getUTCDate() + index)
    const iso = date.toISOString().slice(0, 10)
    const tasks = placed.filter(t => t.day === iso)
    const minutes = tasks.reduce((sum, t) => sum + t.minutes, 0)
    const number = String(date.getUTCDate())
    return { name: '周' + name, number, date: `${date.getUTCMonth() + 1}月${number}日`,
      tasks, minutes, cancelled: tuesdayOff && index === 1 }
  })
  expect(days[1].minutes > 0).toBe(!tuesdayOff)
  expect(days.slice(5).flatMap(d => d.tasks)).toHaveLength(0)
  expect(days.reduce((sum, d) => sum + d.minutes, 0)).toBe(plan.scheduled_min)
  const budget = page.getByRole('region', { name: '本周时间预算' })
  await expect(budget.locator('dd').nth(1)).toHaveText(plan.scheduled_min + ' 分钟')

  const strip = page.getByRole('group', { name: '按日期查看' }).getByRole('button')
  await expect(strip.locator('span')).toHaveText(days.map(d => d.name))
  await expect(strip.locator('strong')).toHaveText(days.map(d => d.number))
  for (const [i, d] of days.entries()) {
    await expect(strip.nth(i)).toHaveAccessibleName(`${d.name}${d.date}，已排${d.minutes}分钟`)
    if (d.tasks.length) {
      const day = page.getByRole('region', { name: d.name + '安排', exact: true })
      await expect(day.getByRole('heading', { level: 3 })).toHaveText(d.tasks.map(t => t.title))
    }
  }
  // Daily minute badges are visible only in the narrower week grid.
  const viewport = page.viewportSize()!
  if (viewport.width > 1024) await page.setViewportSize({ ...viewport, width: 1024 })
  await expect(strip.locator('small:visible')).toHaveText(days.map(d =>
    d.cancelled ? '取消' : d.minutes ? d.minutes + '分' : '—'))
  if (viewport.width > 1024) await page.setViewportSize(viewport)
  // The week grid uses the date strip. The list also shows each day's header and full goal names.
  const views = page.getByRole('group', { name: '计划视图', exact: true })
  await button(views, '任务清单').click()
  await expect(button(views, '任务清单')).toHaveAttribute('aria-pressed', 'true')
  const groups = page.locator('.agenda-day')
  const shown = days.filter(d => d.tasks.length || d.cancelled)
  await expect(groups.locator('header b:visible')).toHaveText(shown.map(d => d.name))
  await expect(groups.locator('header > span:first-of-type:visible')).toHaveText(shown.map(d => d.date))
  await expect(groups.getByRole('article')).toHaveCount(placed.length)
  for (const [i, { tasks }] of shown.entries()) {
    const rows = groups.nth(i).getByRole('article')
    await expect(rows).toHaveCount(tasks.length)
    if (!tasks.length) continue
    const actual = await rows.evaluateAll(items => items.map(row => ({
      title: row.querySelector('h3')?.innerText,
      time: row.querySelector<HTMLElement>('.task-clock strong')?.innerText,
      minutes: row.querySelector<HTMLElement>('.task-clock span')?.innerText,
      goals: row.querySelector<HTMLElement>('.item-copy > p')?.innerText,
    })))
    expect(actual, shown[i].date).toEqual(tasks.map(t => ({
      title: t.title, time: new Date(t.start_min! * 60_000).toISOString().slice(11, 16),
      minutes: t.minutes + ' 分钟', goals: t.goal_titles.join(' · '),
    })))
  }
  await button(views, '周视图').click()
  await expect(strip).toHaveCount(7)
}

async function invitedPractice(page: Page) {
  await link(page, '新建学习目标').click()
  await button(page, '一句话描述').click()
  await page.getByLabel('想学什么').fill('想用 Python 合并各门店的 Excel 月报，核对合计。')
  await expect(page.getByText('草稿已保存', { exact: true })).toBeVisible()
  await button(page, '预览学习路线').click()
  await expect(button(page, '编辑建议')).toBeVisible()
  page.once('dialog', prompt => prompt.accept())
  await button(page, '放弃草稿').click()
  await expect(home(page)).toBeVisible()
  expect(await goals(page)).toEqual([])

  await link(page, '新建学习目标').click()
  await page.getByLabel('预设目标').selectOption('excel-monthly')
  await button(page, '预览学习路线').click()
  await button(page, '确认目标和路线').click()
  await expect(link(page, '打开第一节')).toHaveAttribute('href', /#pathlib.Path.glob$/)
  await page.reload()
  expect(await goals(page)).toMatchObject([{ title: '合并 Excel 月报', state: 'active' }])
  const session = await submit<Attempt>(page, '开始学习', '/study-sessions')
  expect(session.scope_kind).toBe('task')
  expect((await read<Calendar>(page, '/calendar')).current).toBeNull()
  await button(currentStudy(page), '结束学习').click()
  await button(page, '已完成').click()
  await field(page, '按估时记录').check()
  const refreshed = page.waitForResponse(r => r.url() === api + '/workspace' && r.status() === 200)
  const saved = await submit<Entry>(page, '保存记录', '/study-sessions/' + session.id + '/finish')
  expect(saved).toMatchObject({ result: 'completed', duration_sec: session.estimated_min! * 60 })
  await refreshed
  await link(page, '查看记录').click()
  await expect(heading(page, '学习记录')).toBeVisible()
  await page.locator('summary').filter({ hasText: '用时与进度统计' }).click()
  const use = page.locator('dl').filter({ hasText: '已知用时' })
  await expect(use.locator('dd')).toHaveText([session.estimated_min + ' 分钟', '1 次', '0 次'])
  await expect(page.getByText(/任务完成 1 \//)).toBeVisible()

  // Use next week, when every slot is still editable for a newly registered account.
  await page.setViewportSize({ width: 1366, height: 900 })
  await navigate(page, '学习日历')
  await button(page, '下一周').click()
  await expect(button(page, '回本周')).toBeVisible()
  await button(page, '选择空闲时间').click()
  const firstCell = button(page, '周一 19:00–19:30')
  const lastCell = button(page, '周五 19:30–20:00')
  const selected = page.getByRole('group', { name: '可用时间表' }).getByRole('button', { pressed: true })
  for (const count of [10, 0, 10]) {
    await firstCell.dragTo(lastCell)
    await expect(selected).toHaveCount(count)
  }
  const first = await submit<Plan>(page, '保存时间并预览', '/plans/previews')
  expect(first).toMatchObject({ status: 'candidate', available_min: 300, cap_min: 240, base_plan_id: null })
  const calendar = '/calendar?start_day=' + first.week_start
  expect((await read<Calendar>(page, calendar)).current).toBeNull()
  async function confirm(candidate: Plan) {
    const plan = await submit<Plan>(page, '确认周计划', '/plans/' + candidate.id + '/decisions', 200)
    expect(plan).toMatchObject({ id: candidate.id, status: 'current', mode: 'slots', items: candidate.items })
    await expect(page.getByText('周计划已确认。', { exact: true })).toBeVisible()
    return plan
  }
  await checkWeekAgenda(page, await confirm(first), false)
  await button(page, '取消本周二').click()
  const adjusted = await submit<Plan>(page, '保存时间并预览', '/plans/previews')
  expect(adjusted).toMatchObject({ week_start: first.week_start, base_plan_id: first.id, available_min: 240, cap_min: 192 })
  expect((await read<Calendar>(page, calendar)).current?.id).toBe(first.id)
  const current = await confirm(adjusted)
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.reload()
  const version = page.getByText(`当前计划 · 第 ${current.version_no} 版`, { exact: true })
  const titles = page.locator('.agenda-item h3')
  await expect(version).toBeVisible()
  await checkWeekAgenda(page, current, true)
  await fits(page)

  const strip = page.getByRole('group', { name: '按日期查看' }).getByRole('button')
  const monday = strip.first()
  const tuesday = strip.nth(1)
  await monday.focus()
  await page.keyboard.press('Tab')
  await expect(tuesday).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(tuesday).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('region', { name: '周二安排' })).toContainText('当天已取消')
  await expect(page.locator('.agenda-item')).toHaveCount(0)

  // Chrome pinch zoom changes the visual viewport without changing the layout viewport.
  const cdp = await page.context().newCDPSession(page)
  const scale = () => page.evaluate(() => window.visualViewport!.scale)
  try {
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1.5 })
    await expect.poll(scale).toBeCloseTo(1.5)
    await page.keyboard.press('Shift+Tab')
    await expect(monday).toBeFocused()
    await page.keyboard.press('Space')
    await expect(monday).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('.agenda-day header b')).toHaveText(['周一'])
    await expect(titles).toHaveText(current.items.filter(t => t.day === current.week_start).map(t => t.title))
  } finally {
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 })
    await expect.poll(scale).toBeCloseTo(1)
    await cdp.detach()
  }
  await expect.poll(scale).toBeCloseTo(1)
  await expect(monday).toBeFocused()
  await button(page, '查看整周').click()
  await expect(page.locator('.day-strip button[aria-pressed=true]')).toHaveCount(0)
  await expect(titles).toHaveText(current.items.filter(t => t.day).map(t => t.title))
  await button(page, '回本周').click()
  await expect(button(page, '回本周')).toHaveCount(0)
  await page.goBack()
  await expect(page).toHaveURL(origin + '/calendar?week=' + current.week_start)
  await expect(version).toBeVisible()
  await checkWeekAgenda(page, current, true)
  expect((await read<Calendar>(page, calendar)).current?.id).toBe(adjusted.id)
  expect(await read<Totals>(page, '/statistics')).toMatchObject({ record_count: 1, duration_sec: saved.duration_sec })
  expect((await read<{ items: unknown[] }>(page, '/me/ai-activity')).items).toEqual([])
}

test('受邀注册、越权拦截与重新启用后，从预览到完成学习和改期全程关闭 AI', async ({ page, browser }) => {
  test.setTimeout(60000)
  await login(page, 'm6-admin')
  await visit(page, '管理中心')
  await expect(heading(page, '用户管理')).toBeVisible()
  const admin = page.getByRole('navigation', { name: '管理功能', exact: true })
  for (const label of ['账号与邀请', '知识维护', '资源审核', '服务管理']) {
    await expect(link(admin, label)).toBeVisible()
  }
  await field(page, '可注册人数').fill('1')
  await field(page, '过期时间（本地）').fill(new Date(Date.now() + 86400000).toISOString().slice(0, 16))
  await test.step('服务端已签发但响应丢失，原表单重试不多发邀请码，也不重显明文', async () => {
    const path = '/admin/invitations'
    let firstId: string | undefined
    await page.route(api + path, async route => {
      const response = await route.fetch({ maxRedirects: 0 })
      expect(response.status()).toBe(201)
      firstId = (await response.json()).data.id
      await route.abort('failed')
    }, { times: 1 })
    await button(page, '生成邀请码').click()
    await expect(page.getByRole('alert')).toBeVisible()
    const recovered = await submit<{ id: string }>(page, '生成邀请码', path)
    expect(recovered.id).toBe(firstId)
    expect(Object.keys(recovered).sort()).toEqual(['id', 'state'])
    await expect(page.getByText(/邀请码已签发，无法再次显示/)).toBeVisible()
    await expect(page.getByRole('status').locator('code')).toHaveCount(0)
    await button(page, '关闭并隐藏').click()
    const lost = page.getByRole('listitem').filter({ hasText: recovered.id.slice(0, 8) })
    page.once('dialog', dialog => dialog.accept())
    await button(lost, '撤销').click()
    await expect(lost).toContainText('已撤销')
  })
  const issued = await submit<{ id: string }>(page, '生成邀请码', '/admin/invitations')
  const code = await page.getByRole('status').locator('code').innerText()
  await button(page, '关闭并隐藏').click()
  await expect(page.getByRole('status').locator('code')).toHaveCount(0)

  const context = await browser.newContext({ baseURL: origin, viewport: narrow, serviceWorkers: 'block' })
  try {
    await localOnly(context)
    const guest = await context.newPage()
    await guest.goto('/login')
    await button(guest, '受邀注册').click()
    await credentials(guest, 'm6-invited')
    await field(guest, '邀请码').fill(code)
    await button(guest, '创建学习者账号').click()
    await expect(guest.getByText('注册成功，请用新账号登录。')).toBeVisible()
    await login(guest, 'm6-invited')
    await guest.keyboard.press('Alt+Shift+KeyM')
    await expect(menu(guest)).toBeFocused()
    for (const label of ['我的账号', '学习记录', '练习素材']) {
      await expect(link(openMenu(guest), label)).toBeVisible()
    }
    await expect(button(openMenu(guest), '退出登录')).toBeVisible()
    await expect(link(guest, '管理中心')).toHaveCount(0)
    await fits(guest)
    await guest.keyboard.press('Escape')
    await expect(menu(guest)).toBeFocused()
    await expect(link(guest, '我的账号')).toBeHidden()
    // Deliberately bypass the hidden entry to verify both router and API authorization.
    await guest.goto('/admin')
    await expect(guest).toHaveURL(origin + '/workspace')
    expect((await guest.request.get(api + '/admin/accounts', { maxRedirects: 0 })).status()).toBe(403)

    await button(page, '刷新列表').click()
    const row = (name: string) => page.getByRole('listitem').filter({ hasText: name })
    await expect(row(issued.id.slice(0, 8))).toContainText('已用 1 / 1 · 可用 0 次')
    const learner = row(accounts['m6-invited'].username)
    for (const disable of [true, false]) {
      await button(learner, '管理').click()
      await learner.getByLabel('操作原因').selectOption('requested')
      await button(learner, disable ? '禁用并撤销旧登录' : '启用账号').click()
      await expect(page.getByText(disable ? '已禁用账号，旧登录已失效。' : '已启用账号，请让本人重新登录。')).toBeVisible()
      await expect(learner).toContainText(disable ? '已禁用' : '正常')
      if (disable) {
        await guest.reload()
        await expect(guest).toHaveURL(origin + '/login')
      }
    }
    await login(guest, 'm6-invited')
    await test.step('放弃首次预览，直接学习并核对统计，E2E-02 核对五晚计划、改期及平板浏览', () => invitedPractice(guest))
  } finally {
    await context.close()
  }
})

const sales = '分析销售数据'
const monthly = '合并 Excel 月报'
const goals = (page: Page) => read<{ id: string; title: string; state: string }[]>(page, '/goals')

test('登记纸质资料，关联个人目标与知识点，窄屏刷新后按章节检索并找回书签', async ({ page }) => {
  await page.setViewportSize(narrow)
  await login(page, 'm6-library')
  const target = (await goals(page)).find(g => g.title === sales)!
  await visit(page, '学习资源库')
  await button(page, '登记私人资料').click()
  const title = '线下工作簿练习册'
  await field(page, '资料名称').fill(title)
  await field(page, '来源').fill('课堂自编练习')
  await page.getByLabel('语言').selectOption('zh-CN')
  await field(page, '费用').fill('0')
  await button(page, '添加章节').click()
  await field(page, '章节标题').fill('核对工作表行数')
  await field(page, '定位').fill('第 12 至 16 页')
  await field(page, '章节用时（分钟）').fill('20')
  await button(page, '关联知识点').click()
  await page.getByRole('combobox', { name: '知识点', exact: true }).selectOption('py.read')
  await page.getByLabel('覆盖方式').selectOption('practice')
  await field(page, '怎样算完成').fill('逐表核对行数和字段')
  await field(page, sales).check()
  await fits(page)
  const document = await submit<Document>(page, '保存私人资料', '/resources')
  expect(document).toMatchObject({ scope: 'private', title, goal_ids: [target.id], used_goal_ids: [] })
  await expect(heading(page, title)).toBeVisible()
  await expect(page.getByText('直接关联 · ' + sales)).toBeVisible()
  await expect(link(page, '读取 Excel')).toHaveAttribute('href', /topic_id=py\.read/)
  const bookmark = '第 14 页，第 3 题'
  await field(page, '我的位置').fill(bookmark)
  await button(page, '记录位置').click()
  await expect(page.getByText('已记录这份资料中的个人位置。')).toBeVisible()
  await page.reload()
  await field(page, '搜索资料').fill('核对工作表行数')
  await button(page, '筛选').click()
  const row = page.getByRole('article').filter({ has: heading(page, title) })
  await expect(row).toContainText('仅自己可见')
  await button(row, '查看目录').click()
  await expect(field(page, '我的位置')).toHaveValue(bookmark)
  await button(page, '查看删除影响').click()
  await expect(page.getByText(/1 个书签和 1 个直接关联/)).toBeVisible()
  await button(page, '保留资料').click()
  await fits(page)
  await page.setViewportSize({ width: 1280, height: 800 })
  await link(page, '读取 Excel').click()
  const topic = field(page, '知识点列表').getByRole('button', { pressed: true })
  await expect(topic).toContainText('读取 Excel')
  for (const width of [320, 375, 320]) {
    await page.setViewportSize({ width, height: 800 })
    await expect.poll(() => topic.evaluate(el => {
      const item = el.getBoundingClientRect()
      const list = el.parentElement!.getBoundingClientRect()
      return item.left >= list.left - 1 && item.right <= list.right + 1
    })).toBe(true)
  }
})

type Totals = { record_count: number; duration_sec: number; unknown_count: number }
const daily = (page: Page) =>
  read<Totals>(page, '/statistics?start_day=2026-12-22&end_day=2026-12-23')

test('日志关联已有记录，自动存草稿后刷新找回，保存原文不额外入账', async ({ page }) => {
  await login(page, 'm6-journal')
  await theme(page, 'dark')
  const before = await read<Totals>(page, '/statistics')
  await visit(page, '日志与补录')
  await button(page, '写日志').click()
  const title = '门店工作表复盘'
  const body = '前几天练习读表 20 分钟。室友练习了半小时。下一次先排除空白行，再试筛选。'
  await field(page, '标题（选填）').fill(title)
  await field(page, '日志正文').fill(body)
  await page.getByText(/关联已有学习记录（已选/).click()
  const existing = page.getByRole('checkbox', { name: /读取表格/ })
  await existing.check()
  await expect(page.getByText(/草稿已保存 ·/)).toBeVisible()
  await page.reload()
  await page.getByText('未提交的日志草稿（1）').click()
  await button(page, '找回草稿').click()
  await expect(field(page, '标题（选填）')).toHaveValue(title)
  await expect(field(page, '日志正文')).toHaveValue(body)
  await page.getByText('关联已有学习记录（已选 1 条）').click()
  await expect(existing).toBeChecked()
  const journal = await submit<Journal>(page, '保存日志', '/journals')
  expect(journal.record_ids).toHaveLength(1)
  await expect(heading(page, title)).toBeVisible()
  await expect(page.getByText(body)).toBeVisible()
  await expect(page.getByText('已关联 1 条学习记录')).toBeVisible()
  await page.reload()
  await expect(heading(page, title)).toBeVisible()
  await expect(page.getByText(/未提交的日志草稿/)).toHaveCount(0)
  await button(page.getByRole('article').filter({ has: heading(page, title) }), '查看全文').click()
  await button(page, '同意本机提取并预览').click()
  await expect(page.getByText(/活动 1 · 日期待确认 · 20 分钟/)).toBeVisible()
  await expect(page.locator('.journal-candidate')).toHaveCount(1)
  await field(page, '新增独立记录').check()
  const date = page.locator('.journal-candidate').getByLabel('学习日期')
  await expect(date).toHaveValue('')
  await expect(button(page, '确认新增')).toBeDisabled()
  await date.fill(journal.local_day)
  await expect(button(page, '确认新增')).toBeEnabled()
  await field(page, '忽略').check()
  await button(page, '确认忽略').click()
  await expect(page.locator('.journal-candidate [role="status"]')).toBeVisible()
  expect(await read<Totals>(page, '/statistics')).toMatchObject({
    record_count: before.record_count, duration_sec: before.duration_sec,
  })
  await fits(page)
})

test('双目标线下补录按单日去重，未知时长单独计次，仅导出当天学习记录', async ({ page }) => {
  await page.setViewportSize(narrow)
  await login(page, 'm6-manual')
  const before = await daily(page)
  await openRecords(page)
  await button(page, '补录线下学习').click()
  const title = '纸上核对工作表列名'
  await field(page, '学习内容').fill(title)
  await field(page, '学习日期').fill('2026-12-22')
  await field(page, '记不清时长，单独计次').uncheck()
  await field(page, '实际学习分钟').fill('12')
  await field(page, '实际学习秒数').fill('15')
  await page.getByText('关联目标、知识点或学习材料（选填）').click()
  for (const name of [sales, monthly]) await field(page, name).check()
  await field(page, '学到哪里').fill('习题第 4 页')
  await fits(page)
  const record = await submit<Entry>(page, '保存补录', '/records')
  expect(record).toMatchObject({ goal_count: 2, duration_sec: 735, source: 'manual', local_day: '2026-12-22' })
  const row = page.getByRole('article').filter({ has: heading(page, title) })
  await expect(row).toContainText('多目标共享 · 线下补录')
  await expect(row).toContainText('习题第 4 页')
  expect(await daily(page)).toMatchObject({
    record_count: before.record_count + 1, duration_sec: before.duration_sec + 735,
  })
  await button(page, '补录线下学习').click()
  await field(page, '学习内容').fill('回顾检查清单')
  await field(page, '学习日期').fill('2026-12-22')
  await field(page, '记不清时长，单独计次').check()
  const other = await submit<Entry>(page, '保存补录', '/records')
  expect(other.duration_sec).toBeNull()
  await expect(heading(page, '回顾检查清单')).toBeVisible()
  expect(await daily(page)).toMatchObject({
    record_count: before.record_count + 2, duration_sec: before.duration_sec + 735,
    unknown_count: before.unknown_count + 1,
  })
  await visit(page, '数据与回收站')
  await button(page, '清空选择').click()
  await page.getByRole('checkbox', { name: '学习记录', exact: true }).check()
  await field(page, '开始日（含当天）').fill('2026-12-22')
  await field(page, '结束日（含当天）').fill('2026-12-21')
  const download = button(page, '验证并下载 ZIP')
  await expect(download).toBeDisabled()
  await expect(page.getByText(/结束日不能早于开始日/)).toBeVisible()
  await field(page, '结束日（含当天）').fill('2026-12-22')
  await expect(page.getByText(/仅 2026-12-22 当天/)).toBeVisible()
  await expect(download).toBeEnabled()
  await field(page, '当前密码').fill(accounts['m6-manual'].password)
  const [file, response] = await Promise.all([
    page.waitForEvent('download', { timeout: 10000 }),
    page.waitForResponse(api + '/me/exports', { timeout: 10000 }),
    download.click(),
  ])
  expect(response.status()).toBe(200)
  expect(response.headers()['content-type']).toBe('application/zip')
  const { categories, start_day, end_day } = response.request().postDataJSON()
  expect({ categories, start_day, end_day }).toEqual({
    categories: ['records'], start_day: '2026-12-22', end_day: '2026-12-23',
  })
  expect(file.suggestedFilename()).toBe('skillpath-data.zip')
  const zip = await buffer(await file.createReadStream())
  await file.delete()
  expect(zip.equals(await response.body())).toBe(true)
  expect(zip.readUInt32LE(0)).toBe(0x04034b50)
  for (const name of ['README.md', 'manifest.json', 'records.json']) expect(zip.includes(name)).toBe(true)
  expect(zip.includes('profile.json')).toBe(false)
  expect(await field(page, '当前密码').inputValue() === '').toBe(true)
  await fits(page)
})

test('从目标登记可核对的成果，仅保存链接，归档不自动达成目标或更改练习', async ({ page }) => {
  await login(page, 'm6-outcome')
  await visit(page, '全部目标')
  await page.getByRole('button', { name: new RegExp(sales) }).click()
  await expect(heading(page, sales)).toBeVisible()
  const goal = (await goals(page)).find(g => g.title === sales)!
  const before = await progress(page, goal.id)
  await link(page, '查看或记录成果').click()
  await button(page, '登记成果').click()
  await expect(page.getByLabel('关联目标')).toHaveValue(goal.id)
  const title = '三店工作表对照'
  const href = 'https://example.invalid/learning/sheets'
  await field(page, '成果名称').fill(title)
  await field(page, '有可核对链接').check()
  await field(page, '成果说明').fill('三张表使用相同字段，并逐行复核。')
  await field(page, '成果链接').fill(href)
  const saved = await submit<Artifact>(page, '保存成果', '/outcomes')
  expect(saved).toMatchObject({ goal_id: goal.id, title, origin: 'reference', archived: false })
  await expect(link(page, '打开成果链接')).toHaveAttribute('href', href)
  await expect(link(page, '打开成果链接')).toHaveAttribute('rel', /noopener.*noreferrer/)
  await button(page, '归档成果').click()
  await expect(page.getByText('成果已归档，仍可在档案中查阅。')).toBeVisible()
  await page.reload()
  await page.getByLabel('归档状态').selectOption('archived')
  await expect(heading(page, title)).toBeVisible()
  await expect(button(page, '取消归档')).toBeVisible()
  expect((await goals(page)).find(g => g.id === goal.id)?.state).toBe('active')
  expect((await progress(page, goal.id)).tasks).toEqual(before.tasks)
})

test('学习目标移入回收站后从日常列表消失，恢复为暂停状态，由本人重新开始', async ({ page }) => {
  await login(page, 'm6-privacy')
  const title = '表格校验练习'
  const id = await createGoal(page, title, 'skill')
  const before = await progress(page, id)
  await link(page, '管理目标与任务').click()
  const [warning] = await Promise.all([
    page.waitForEvent('dialog', { timeout: 8000 }).then(async dialog => {
      const message = dialog.message()
      await dialog.accept()
      return message
    }),
    button(page, '移入回收站').click(),
  ])
  expect(warning).toContain('「' + title + '」移入回收站 30 天')
  await expect(page.getByText(/目标已移入回收站/)).toBeVisible()
  expect(await goals(page)).toHaveLength(0)

  await visit(page, '数据与回收站')
  await link(page, '回收站').click()
  const entry = page.getByRole('listitem').filter({ has: heading(page, title) })
  await button(entry, '恢复或清理').click()
  await expect(entry).toContainText('原本在学习的目标会先恢复为暂停状态')
  await button(entry, '恢复').click()
  await expect(page.getByText(/^已恢复/)).toBeVisible()
  await expect(page.getByText('暂无可恢复的内容。')).toBeVisible()
  expect(await goals(page)).toMatchObject([{ id, title, state: 'paused' }])
  await visit(page, '全部目标')
  const paused = page.getByRole('button', { name: /^已暂停\s*1$/ })
  await expect(paused).toHaveAttribute('aria-expanded', 'false')
  await paused.click()
  await expect(paused).toHaveAttribute('aria-expanded', 'true')
  await button(page, title).click()
  await expect(page).toHaveURL('/goals?id=' + id)
  await expect(heading(page, title)).toBeVisible()
  await button(page, '恢复学习').click()
  await expect(button(page, '暂停目标')).toBeVisible()
  expect(await goals(page)).toMatchObject([{ id, title, state: 'active' }])
  expect((await progress(page, id)).tasks.map(t => t.id)).toEqual(before.tasks.map(t => t.id))
})

test('外部服务关闭时不能发起分析，撤回日志权限不影响目录，关闭总开关清空剩余授权', async ({ page }) => {
  await login(page, 'm6-services')
  await visit(page, 'AI 授权与活动')
  await expect(page.getByText('个人 AI 已关闭')).toBeVisible()
  await expect(page.getByText(/当前没有已启用的外部服务/)).toBeVisible()
  const permission = (name: string) => page.getByRole('checkbox', { name: new RegExp('^' + name) })
  const labels = ['整理目标', '分析知识困难', '提取日志活动', '解析章节目录', '比较候选材料']
  for (const name of labels) {
    await expect(permission(name)).toBeDisabled()
    await expect(permission(name)).not.toBeChecked()
  }
  for (const task of ['journal_extract', 'resource_mapping', 'resource_recommendation']) {
    await page.getByLabel('用途').selectOption(task)
    await expect(page.getByText('请先核对上方的服务状态、总开关和本项授权。')).toBeVisible()
    await expect(button(page, '提交分析')).toHaveCount(0)
  }

  // Simulate existing personal grants on a deployment whose switches are now off.
  // Only this learner's consents change. No provider, job or global setting is touched.
  const url = '/me/consents'
  const { csrf_token } = await read<{ csrf_token: string }>(page, '/auth/session')
  const current = await page.request.get(api + url, { maxRedirects: 0 })
  expect(current.status()).toBe(200)
  const initial: Consent = (await current.json()).data
  expect(Object.values(initial.availability).some(Boolean)).toBe(false)
  const items = initial.extensions.filter(p => ['journal_extract', 'resource_mapping'].includes(p.purpose))
  expect(items).toHaveLength(2)
  const prepared = await page.request.put(api + url, {
    headers: {
      Origin: origin, 'X-CSRF-Token': csrf_token, 'If-Match': current.headers().etag, 'Idempotency-Key': randomUUID(),
    },
    data: { ai_enabled: true, items: items.map(p => ({ ...p, allowed: true })) },
    maxRedirects: 0,
  })
  expect(prepared.status()).toBe(200)
  await page.reload()
  await expect(permission('提取日志活动')).toBeChecked()
  await expect(permission('解析章节目录')).toBeChecked()
  await permission('提取日志活动').uncheck()
  await expect(page.getByText(/修改尚未保存/)).toBeVisible()
  const after = await submit<Consent>(page, '保存授权设置', url, 200, 'PUT')
  expect(after.extensions.filter(p => p.allowed).map(p => p.purpose)).toEqual(['resource_mapping'])
  expect(after.items.some(p => p.allowed)).toBe(false)
  await expect(page.getByText('已保存授权设置。')).toBeVisible()
  await field(page, '启用外部 AI').uncheck()
  await expect(permission('解析章节目录')).not.toBeChecked()
  await submit(page, '保存授权设置', url, 200, 'PUT')
  await page.reload()
  await expect(page.getByText('个人 AI 已关闭')).toBeVisible()
  const final = await read<Consent>(page, url)
  expect([...final.items, ...final.extensions].some(p => p.allowed)).toBe(false)
  await expect(page.getByText('还没有 AI 活动。保存授权不会发起调用。')).toBeVisible()
  expect((await read<{ items: unknown[] }>(page, '/me/ai-activity')).items).toHaveLength(0)
  await fits(page)
})

test('本机模拟授权变化时中止发送，重读后必须重新确认内容和统计预览', async ({ page }) => {
  await login(page, 'm6-services')
  const base = await read<Consent>(page, '/me/consents')
  const data = {
    ...base, ai_enabled: true, model: 'DeepSeek-V4.1-Flash',
    availability: { ...base.availability, journal_extract: true, profile_review: true },
    extensions: base.extensions.map(p => ({ ...p, allowed: ['journal_extract', 'profile_review'].includes(p.purpose) })),
  }
  // These three routes terminate in the page. The context also blocks any unhandled model job.
  let reads = 0
  await page.route(api + '/me/consents', route => route.fulfill({
    json: { data }, headers: { etag: '"grants-' + ++reads + '"' },
  }))
  const tags: string[] = []
  await page.route(api + '/service-profile-preview', route => {
    tags.push(route.request().headers()['if-match'])
    return route.fulfill({
      headers: { etag: '"statistics"' },
      json: { data: { sample_count: 4, median_sec: 1800, lower_min: 25, upper_min: 40 } },
    })
  })
  await page.route(api + '/service-jobs', route => {
    tags.push(route.request().headers()['if-match'])
    return route.fulfill({ status: 412, json: { error: { code: 'VERSION_MISMATCH' } } })
  })
  await visit(page, 'AI 授权与活动')
  const draft = field(page, '已完成的学习活动、用时与困难')
  await draft.fill('今天练习合并月报 25 分钟')
  await expect(page.getByText(/DeepSeek-V4.1-Flash.*消耗额度/)).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/同济|校内|tongji/i)
  const confirm = field(page, '我已核对内容，同意本次发送给 DeepSeek-V4.1-Flash')
  await confirm.check()
  await button(page, '提交分析').click()
  await expect(page.getByText(/授权或预览已变化/)).toBeVisible()
  await expect(confirm).toHaveCount(0)
  await button(page, '重新读取').click()
  await expect(draft).toHaveValue('今天练习合并月报 25 分钟')
  await expect(confirm).not.toBeChecked()
  await page.getByLabel('用途').selectOption('profile_review')
  await expect(page.getByText(/有效会话 4 次/)).toBeVisible()
  await confirm.check()
  await button(page, '提交分析').click()
  await expect(page.getByText(/授权或预览已变化/)).toBeVisible()
  expect(tags).toEqual(['"grants-1"', '"grants-2"', '"statistics"'])
  expect((await read<{ items: unknown[] }>(page, '/me/ai-activity')).items).toHaveLength(0)
})

test('F10 从全局、目标任务和困难聚焦读取 Excel，按范围查看关联内容且浏览不改路线', async ({ page }) => {
  await login(page, 'm6-graph')
  const course = '工作表入门课'
  const skill = '核对门店明细'
  const courseId = await createGoal(page, course, 'course')
  await visit(page, '全部目标')
  const skillId = await createGoal(page, skill, 'skill')
  const task = (await progress(page, courseId)).tasks.find(t => t.topic_id === 'py.read')!
  const topic = '读取 Excel'
  const lesson = '辨认表头行'
  const practice = '核对门店行数'
  await openRecords(page)
  for (const [goal, title] of [[course, lesson], [skill, practice]]) {
    await button(page, '补录线下学习').click()
    await field(page, '学习内容').fill(title)
    await page.getByText('关联目标、知识点或学习材料（选填）').click()
    await field(page, goal).check()
    await field(page, topic).check()
    await button(page, '保存补录').click()
    await expect(heading(page, title)).toBeVisible()
  }
  const entry = page.getByRole('article').filter({ has: heading(page, lesson) })
  await button(entry, '遇到困难').click()
  await field(entry, '困难描述').fill('第一行是说明，怎样从第二行读表头？')
  await button(entry, '保存困难').click()
  const fromDifficulty = link(entry, '查看相关知识点')
  await fromDifficulty.click()
  await expect(heading(page, topic)).toBeVisible()
  await page.getByLabel('当前掌握程度').selectOption('struggling')
  const basis = '能打开工作表，还不会跳过开头的说明行。'
  await field(page, '判断依据').fill(basis)
  const records = page.getByText('引用学习记录（选填）')
  const source = page.getByRole('checkbox', { name: new RegExp(lesson) })
  await records.click()
  await source.check()
  await button(page, '保存判断').click()
  await expect(page.getByText('存在困难 · ' + basis)).toBeVisible()
  await navigate(page, '学习首页')
  await expect(home(page)).toBeVisible()

  const routes = () => Promise.all([courseId, skillId].map(id => read(page, '/goals/' + id + '/route')))
  const before = await routes()
  const list = page.locator('[aria-label="知识点列表"]')
  const chain = page.locator('[aria-label="前置与后续关系"]')
  async function checkTopic(goalId = '') {
    await expect(heading(page, topic)).toBeVisible()
    await expect(field(page, '图谱范围')).toHaveValue(goalId)
    expect(new URL(page.url()).searchParams.get('topic_id')).toBe('py.read')
    await expect(list.getByRole('button', { pressed: true })).toContainText(topic)
    await expect(button(chain, '列出门店文件')).toBeVisible()
    await expect(button(chain, '统一表头')).toHaveCount(goalId ? 0 : 1)
    await expect(list.getByRole('button', { name: /统一表头/ })).toHaveCount(goalId ? 0 : 1)
    await expect(heading(page, '我的判断 · 存在困难')).toBeVisible()
    await expect(page.getByText('存在困难 · ' + basis)).toBeVisible()
    await expect(page.getByText(/本人填写 · .* · 引用 1 条记录/)).toBeVisible()
    await expect(link(page, 'pandas.read_excel · Examples')).toBeVisible()
    await expect(page.locator('p').filter({ has: link(page, course) })).toContainText(task.title)
    await expect(link(page, skill)).toHaveCount(goalId ? 0 : 1)
    await records.click()
    await expect(source).toBeVisible()
    await expect(page.getByRole('checkbox', { name: new RegExp(practice) })).toHaveCount(goalId ? 0 : 1)
  }
  await visit(page, '知识图谱')
  await field(page, '查找知识点').fill(topic)
  await list.getByRole('button', { name: /读取 Excel/ }).click()
  await checkTopic()
  for (const neighbor of ['列出门店文件', '统一表头']) {
    await button(chain, neighbor).click()
    await expect(heading(page, neighbor)).toBeVisible()
    await button(chain, topic).click()
    await expect(heading(page, topic)).toBeVisible()
  }
  await visit(page, '全部目标')
  await page.getByRole('button', { name: new RegExp(course) }).click()
  await expect(heading(page, course)).toBeVisible()
  await link(page, task.title).click()
  await checkTopic(courseId)
  await openRecords(page)
  await fromDifficulty.click()
  await checkTopic()
  await page.goto('/knowledge?topic_id=py.retired')
  await expect(page.getByText(/这个知识点可能已合并/)).toBeVisible()
  await expect(list.locator('[aria-pressed="true"]')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: /我的判断/ })).toHaveCount(0)
  await field(page, '查找知识点').fill(topic)
  await list.getByRole('button', { name: /读取 Excel/ }).click()
  await checkTopic()
  expect(await routes()).toEqual(before)
})

test('F31 五类草稿断网未上传时保留输入，换号隔离，重登恢复最后一次成功保存的版本', async ({ page, context }) => {
  test.setTimeout(90000)
  await login(page, 'm6-recovery')
  const drafts = [
    { path: '/goals/new', action: '一句话描述', name: '想学什么', label: '目标' },
    { path: '/journals', action: '写日志', name: '日志正文', label: '日志' },
    { path: '/journals', action: '写笔记', name: '笔记正文', label: '笔记' },
    { path: '/outcomes', action: '登记成果', name: '成果名称', label: '成果' },
    { path: '/calendar', action: '设置每周时间', name: '每周可用分钟', label: '作息' },
  ]
  const stored: { url: string; saved: string; edit: Page }[] = []
  for (const { path, action, name, label } of drafts) {
    const edit = await context.newPage()
    await edit.goto(path)
    await button(edit, action).click()
    const calendar = label === '作息'
    if (calendar) await button(edit, '周预算').click()
    const saved = calendar ? '120' : label + ' · 合并两家门店的报表'
    const unsent = calendar ? '180' : label + ' · 再增加第三家门店'
    const control = edit.getByLabel(name)
    const uploaded = edit.waitForResponse(r => r.request().method() === 'PUT' &&
      r.url().startsWith(api + '/') && r.request().postData()?.includes(saved) === true)
    await control.fill(saved)
    if (calendar) await button(edit, '保存作息草稿').click()
    const response = await uploaded
    expect(response.ok()).toBe(true)
    const url = response.url()
    expect(url).toMatch(/\/(working-drafts|drafts)\/[^/]+\/[^/]+$/)
    stored.push({ url, saved, edit })
    const success = calendar ? /作息草稿已保存/ : /草稿已保存/
    await expect(edit.getByText(success)).toBeVisible()

    // Only this second upload is offline. The previous saved copy is on the test server.
    await edit.route(url, route => route.request().method() === 'PUT'
      ? route.abort('internetdisconnected') : route.fallback())
    await control.fill(unsent)
    if (calendar) await button(edit, '保存作息草稿').click()
    await expect(edit.getByRole('alert').filter({ hasText: '暂时连不上学习服务' })).toBeVisible()
    await expect(edit.getByText(success)).toHaveCount(0)
    await expect(edit.getByText(/更改未保存|更改尚未上传|作息修改尚未确认保存/)).toBeVisible()
    await expect(control).toHaveValue(unsent)
    await edit.unroute(url)
  }

  async function switchTo(other: Case) {
    await signOut(page)
    await expect(page).toHaveURL(origin + '/login')
    await expect(mainNav(page)).toHaveCount(0)
    await expect(menu(page)).toHaveCount(0)
    await expect(currentStudy(page)).toHaveCount(0)
    await login(page, other)
    await menu(page).click()
    await expect(openMenu(page).getByText(accounts[other].username, { exact: true })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(menu(page)).toBeFocused()
  }
  const unexpected: string[] = []
  context.on('request', request => {
    if (request.method() === 'PUT') unexpected.push(new URL(request.url()).pathname)
  })
  await switchTo('m6-other')
  for (const [index, { url, edit }] of stored.entries()) {
    await expect(edit.getByLabel(drafts[index].name)).toHaveCount(0)
    await edit.close()
    const response = await page.request.get(url, { maxRedirects: 0 })
    expect(response.status()).toBe(404)
  }
  expect(unexpected).toEqual([])
  await switchTo('m6-recovery')
  for (const [index, { label, path, name }] of drafts.entries()) {
    const view = await context.newPage()
    await view.goto(label === '目标' ? '/workspace' : path)
    if (label === '目标') {
      await link(view, '继续编辑').click()
    } else if (label === '作息') {
      await button(view, '恢复作息草稿').click()
    } else {
      const summary = view.getByText('未提交的' + label + '草稿（1）')
      await summary.click()
      await button(view, '找回草稿').click()
    }
    await expect(view.getByLabel(name)).toHaveValue(stored[index].saved)
    await view.close()
  }
  expect(await goals(page)).toHaveLength(0)
  expect((await read<Calendar>(page, '/calendar')).rule_items).toHaveLength(0)
  expect((await read<Totals>(page, '/statistics')).record_count).toBe(0)
})
