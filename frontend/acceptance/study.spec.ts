import { randomUUID } from 'node:crypto'
import { expect, test, type BrowserContext, type Locator, type Page, type Request, type Response } from '@playwright/test'
import type { Workspace } from '../src/api'
import type { Calendar, Plan } from '../src/calendar'
import type { Attempt, Difficulty, Entry } from '../src/study'
import { currentStudy, home, navigate, openRecords, restrictedFragments, sharedFragments, webFragments } from './navigation'

const origin = 'http://127.0.0.1:5175'
const api = origin + '/api/v1'
const sessions = '/study-sessions'
const renameURL = 'https://pandas.pydata.org/docs/reference/api/pandas.DataFrame.rename.html'
type Scenario = 'm4-monthly' | 'm4-shared' | 'm4-recovery' | 'm4-correction' |
  'm4-step' | 'm4-device' | 'm4-review' | 'm4-seconds' | 'm4-settled' | 'm4-incomplete' | 'm4-report-retry'
type Report = Difficulty & { version: number; source_version: number }
if (process.env.SP_BROWSER_TEST !== '1' || !process.env.SP_BROWSER_USERS) {
  throw new Error('请使用 backend/tests/browser_run.py 创建临时测试账号。')
}
const accounts: Record<Scenario, { username: string; password: string }> =
  JSON.parse(process.env.SP_BROWSER_USERS)

async function localOnly(context: BrowserContext) {
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || url.pathname.startsWith('/api/v1/analyses')) return route.abort()
    return route.continue()
  })
}

test.use({ serviceWorkers: 'block' })
test.beforeEach(async ({ context, baseURL }) => {
  expect(baseURL).toBe(origin)
  await localOnly(context)
})

const button = (page: Page | Locator, name: string) => page.getByRole('button', { name, exact: true })
const link = (page: Page | Locator, name: string) => page.getByRole('link', { name, exact: true })
const field = (page: Page, name: string) => page.getByLabel(name, { exact: true })
const sessionPath = (session: Attempt) => sessions + '/' + session.id
const timerText = (seconds: number) =>
  [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':')

function trackTransitions(context: BrowserContext, attempt: Attempt) {
  const path = api + sessionPath(attempt) + '/transitions'
  const actions: string[] = []
  context.on('request', request => {
    if (request.method() === 'POST' && request.url() === path) actions.push(request.postDataJSON().action)
  })
  return actions
}

async function login(page: Page, scenario: Scenario) {
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  const account = accounts[scenario]
  await field(page, '用户名').fill(account.username)
  await field(page, '密码').fill(account.password)
  await button(page, '登录').click()
  await expect(home(page)).toBeVisible()
}

async function read<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(api + path, { maxRedirects: 0 })
  expect(response.status(), 'GET ' + path).toBe(200)
  return (await response.json()).data
}

const workspace = (page: Page) => read<Workspace>(page, '/workspace')
const records = async (page: Page) => (await read<{ items: Entry[] }>(page, '/records')).items

function pending(page: Page, path: string, method = 'POST') {
  return page.waitForResponse(r => r.url() === api + path && r.request().method() === method)
}

async function data<T>(response: Response, status: number): Promise<T> {
  expect(response.status(), new URL(response.url()).pathname).toBe(status)
  const headers = response.request().headers()
  expect(Boolean(headers['x-csrf-token'])).toBe(true)
  expect(headers['idempotency-key']).toBeTruthy()
  return (await response.json()).data
}

async function submit<T>(page: Page, name: string, path: string, status = 201, method = 'POST') {
  const [response] = await Promise.all([pending(page, path, method), button(page, name).click()])
  return data<T>(response, status)
}

const start = (page: Page, name = '开始学习') => submit<Attempt>(page, name, sessions)
const transition = (page: Page, attempt: Attempt, name: string) =>
  submit<Attempt>(page, name, sessionPath(attempt) + '/transitions', 200)
const save = (page: Page, attempt: Attempt) =>
  submit<Entry>(page, '保存记录', sessionPath(attempt) + '/finish')
const nextTask = (page: Page) => home(page).getByRole('region', { name: '下一步', exact: true })
const todayPlan = (page: Page) => home(page).getByRole('region', { name: '今日计划', exact: true })
const weeklySummary = (page: Page) => home(page).getByRole('region', { name: '本周学习', exact: true })
const learningPosition = (page: Page) => currentStudy(page).getByRole('textbox', { name: '学习位置', exact: true })
const quickNote = (page: Page) => currentStudy(page).getByRole('textbox', { name: '快速笔记', exact: true })

async function checkFrozenTimer(page: Page, paused: Attempt) {
  const timer = currentStudy(page).getByRole('timer')
  const expected = timerText(paused.elapsed_sec)
  await expect(timer).toBeVisible()
  await expect(timer).toHaveText(expected)
  // Sample the visible clock across a real one-second tick.
  const opened = performance.now()
  const readings = new Set<string>()
  await expect.poll(async () => {
    readings.add(await timer.innerText())
    return performance.now() - opened
  }, { intervals: [200] }).toBeGreaterThan(1500)
  expect([...readings]).toEqual([expected])
  expect(await read<Attempt>(page, sessionPath(paused))).toEqual(paused)
}

async function checkIndependentStudy(page: Page, task: Attempt, completed: boolean) {
  const day = todayPlan(page)
  await expect(day.getByText('今天还没有安排任务。', { exact: true })).toBeVisible()
  const independent = day.getByRole('region', { name: '今日自主学习', exact: true })
  await expect(independent.getByText(task.title, { exact: true })).toBeVisible()
  await expect(independent.getByText(completed ? '已完成 1 / 1' : '已完成 0 / 1', { exact: true })).toBeVisible()
  await expect(link(independent, '查看学习记录')).toHaveAttribute('href', '/records')
  expect((await workspace(page)).study.today).toMatchObject([
    { task_id: task.task_id, scheduled: false, start_min: null, completed },
  ])

  const banner = page.getByRole('banner')
  await button(banner, '学习提醒').click()
  await expect(banner.getByRole('heading', { name: '学习提醒', exact: true })).toBeVisible()
  await expect(banner.getByRole('link', { name: /困难待处理/ })).toBeVisible()
  await expect(banner.getByRole('link', { name: /今日计划|项未完成/ })).toHaveCount(0)
  await button(banner, '关闭面板').click()
}

async function returnFromMaterial(page: Page, attempt: Attempt, position: string) {
  const active = currentStudy(page)
  const material = active.getByRole('link', { name: 'DataFrame.rename · Rename columns', exact: true })
  await expect(material).toHaveAttribute('href', renameURL)
  await expect(material).toHaveAttribute('target', '_blank')
  // The new tab's first request belongs to the context. localOnly still blocks all other external URLs.
  const context = page.context()
  await context.route(url => url.href === renameURL, route => {
    const request = route.request()
    if (request.method() !== 'GET' || !request.isNavigationRequest()) return route.abort()
    return route.fulfill({
      contentType: 'text/html; charset=utf-8',
      body: '<!doctype html><html lang="zh"><title>模拟学习资料</title><h1>模拟内容 · 统一表头示例</h1></html>',
    })
  }, { times: 1 })
  const [external] = await Promise.all([context.waitForEvent('page'), material.click()])
  await external.bringToFront()
  await expect(external).toHaveURL(renameURL)
  await expect(external.getByRole('heading', { name: '模拟内容 · 统一表头示例' })).toBeVisible()
  const elapsed = async () => (await workspace(page)).study.sessions.find(s => s.id === attempt.id)!.elapsed_sec
  const openedAt = await elapsed()
  await expect.poll(elapsed).toBeGreaterThan(openedAt)
  await page.bringToFront()
  await external.close()
  await expect(page).toHaveURL(origin + '/workspace')
  await expect(active.getByRole('heading', { name: attempt.title, exact: true })).toBeVisible()
  await expect(active).toContainText('正在学习')
  await expect(learningPosition(page)).toHaveValue(position)
  await expect(active.getByRole('timer')).toBeVisible()
  await expect(active.getByRole('timer')).not.toHaveText('00:00')
  await test.step('切换日历再返回首页，保留同一次计时和已记录的位置', async () => {
    await navigate(page, '学习日历')
    await expect(page).toHaveURL('/calendar')
    await expect(home(page)).toHaveCount(0)
    await expect(active.getByRole('timer')).toBeVisible()
    const toggle = button(active, '展开学习')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(active.getByRole('heading', { name: attempt.title, exact: true })).toBeVisible()
    await expect(learningPosition(page)).toHaveValue(position)
    await learningPosition(page).press('Escape')
    await expect(toggle).toBeFocused()
    expect((await workspace(page)).study.sessions).toMatchObject([{
      id: attempt.id, state: 'running', version: attempt.version, position,
    }])
    await navigate(page, '学习首页')
    await expect(home(page)).toBeVisible()
    await expect(active.getByRole('timer')).toBeVisible()
    await expect(learningPosition(page)).toHaveValue(position)
  })
  expect((await workspace(page)).study.sessions).toMatchObject([{
    id: attempt.id, task_id: attempt.task_id, state: 'running', version: attempt.version, position,
  }])
  const paused = await transition(page, attempt, '暂停')
  expect(paused).toMatchObject({ id: attempt.id, state: 'paused', position })
  await expect(active).toContainText('已暂停')
  await expect(button(page, '换一项')).toHaveCount(0)
  const resumed = await transition(page, paused, '继续计时')
  expect(resumed).toMatchObject({ id: attempt.id, state: 'running', position })
  expect(resumed.elapsed_sec - resumed.segment_sec).toBe(paused.elapsed_sec)
  await expect(active).toContainText('正在学习')
  await expect(material).toHaveAttribute('href', renameURL)
  await expect(learningPosition(page)).toHaveValue(position)
}

async function actualDuration(page: Page, minutes: number, seconds: number) {
  await field(page, '实际分钟').fill(String(minutes))
  await field(page, '实际秒数').fill(String(seconds))
}

async function enterReport(page: Page, category: Report['category'], description: string) {
  await button(page, '遇到困难').click()
  await page.getByRole('radio', { name: category === 'knowledge' ? '知识没弄懂' : '设备不方便' }).check()
  await field(page, '困难描述').fill(description)
}

async function report(page: Page, category: Report['category'], description: string) {
  await enterReport(page, category, description)
  const issue = await submit<Report>(page, '保存困难', '/difficulties')
  expect(issue).toMatchObject({ category, description, state: 'open', record_id: null })
  await expect(page.getByRole('article', { name: issue.title + '的困难' })).toContainText(description)
  return issue
}

async function createMonthly(page: Page) {
  await expect(page.getByText('还没有学习目标')).toBeVisible()
  await link(home(page), '新建学习目标').click()
  await page.getByLabel('预设目标').selectOption('excel-monthly')
  await page.getByText('已会内容与选材偏好').click()
  for (const name of ['列出门店文件', '读取 Excel', '字典映射']) {
    await page.getByRole('checkbox', { name, exact: true }).check()
  }
  await button(page, '预览学习路线').click()
  await button(page, '确认目标和路线').click()
  await expect(page.getByRole('heading', { name: '合并 Excel 月报' })).toBeVisible()
  await expect(link(page, '打开第一节')).toHaveAttribute('href', renameURL)
  await expect(link(page, '打开第一节')).toHaveAttribute('target', '_blank')
}

async function preview(page: Page) {
  const plan = await submit<Plan>(page, '保存时间并预览', '/plans/previews')
  expect(plan.status).toBe('candidate')
  await expect(page.getByRole('heading', { name: '调整建议' })).toBeVisible()
  return plan
}

async function confirm(page: Page, plan: Plan) {
  const result = await submit<Plan>(page, '确认周计划', '/plans/' + plan.id + '/decisions', 200)
  expect(result).toMatchObject({ id: plan.id, status: 'current' })
  await expect(page.getByText('周计划已确认。', { exact: true })).toBeVisible()
}

async function planNextWeek(page: Page) {
  // Ordinary accounts use the real clock. Next Tuesday must still be editable.
  await link(page, '安排学习时间').click()
  await button(page, '下一周').click()
  await expect(button(page, '回本周')).toBeVisible()
  await button(page, '选择空闲时间').click()
  for (const day of ['周一', '周二', '周三', '周四']) {
    await button(page, day + ' 19:00–19:30').click()
  }
  const plan = await preview(page)
  expect(plan.base_plan_id).toBeNull()
  await expect(page.getByRole('region', { name: '周二安排' })).toContainText('纵向合并')
  await confirm(page, plan)
  return plan
}

async function reschedule(page: Page, plan: Plan) {
  await navigate(page, '学习日历')
  await button(page, '下一周').click()
  await expect(button(page, '回本周')).toBeVisible()
  await button(page, '取消本周二').click()
  const changed = await preview(page)
  expect(changed.base_plan_id).toBe(plan.id)
  expect(changed.available_min).toBe(90)
  const prior = plan.items.find(item => item.title === '纵向合并')!
  const moved = changed.items.find(item => item.task_id === prior.task_id)!
  expect(moved).toMatchObject({ change: 'moved', old_day: prior.day })
  expect(moved.day).not.toBe(prior.day)
  const path = '/calendar?start_day=' + plan.week_start
  expect((await read<Calendar>(page, path)).current?.id).toBe(plan.id)
  await confirm(page, changed)
  await page.reload()
  await expect(page.getByRole('region', { name: '周二安排' })).toContainText('当天已取消')
  expect((await read<Calendar>(page, path)).current?.id).toBe(changed.id)
}

test('同一空白账号确认月报路线、排周计划、记录列名困难，独立窄窗口补学后回原窗口重试、解决并改期', async ({ page, browser }) => {
  test.setTimeout(60000)
  await login(page, 'm4-monthly')
  await createMonthly(page)
  const plan = await planNextWeek(page)
  await navigate(page, '学习首页')
  await expect(link(nextTask(page), '先看材料')).toHaveAttribute('href', renameURL)
  await expect(button(page, '换一项')).toHaveCount(0)
  const [goal] = (await workspace(page)).goals
  const original = await start(page)
  expect(original).toMatchObject({ title: '统一表头', scope_kind: 'task', material: { url: renameURL } })
  const issue = await report(page, 'knowledge', '金额和金额（元）如何改成同一列名？')
  expect(issue.session_id).toBe(original.id)
  const path = '/difficulties/' + issue.id
  const position = '门店乙第 2 行，核对金额（元）的映射'
  await learningPosition(page).fill(position)
  const positioned = await transition(page, original, '记录位置')
  await expect(page.getByText('位置已保存。')).toBeVisible()
  await test.step('F27 在新页查看模拟资料，返回原会话后暂停、继续', () => returnFromMaterial(page, positioned, position))
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  await field(page, '估计还需几分钟').fill('25')
  await field(page, '修正时长').check()
  await actualDuration(page, 7, 15)
  const [patch, partial] = await Promise.all([pending(page, path, 'PATCH'), save(page, original)])
  expect(partial).toMatchObject({
    session_id: original.id, result: 'partial', position, duration_sec: 435, remaining_min: 25,
    task_id: original.task_id, goal_ids: [goal.id], topic_ids: ['py.rename'], item_id: 'rename',
  })
  const linked = await data<Report>(patch, 200)
  expect(patch.request().headers()['if-match']).toBe(issue.etag)
  expect(linked).toMatchObject({
    id: issue.id, record_id: partial.id, description: issue.description,
    version: issue.version + 1, source_version: issue.source_version,
  })
  await expect(nextTask(page)).toContainText('自估剩余 25 分钟')
  await expect(nextTask(page)).toContainText(position)
  await expect(link(weeklySummary(page), '本周 7 分钟 15 秒 · 1 次')).toBeVisible()
  await test.step('下周才排课，今天未完成的自主学习不触发计划提醒', () => checkIndependentStudy(page, original, false))
  expect((await workspace(page)).study).toMatchObject({ sessions: [], record_count: 1, duration_sec: 435 })
  expect(await records(page)).toEqual([partial])

  // Sign in afresh in a narrow browser window with touch support. No cookies or client state are copied.
  const secondContext = await browser.newContext({
    baseURL: origin, viewport: { width: 390, height: 844 }, hasTouch: true, serviceWorkers: 'block',
  })
  try {
    await localOnly(secondContext)
    const narrow = await secondContext.newPage()
    await login(narrow, 'm4-monthly')
    await expect(nextTask(narrow)).toContainText(position)
    await expect(narrow.getByText(issue.description, { exact: true })).toBeVisible()
    const { items } = await sharedFragments(narrow, 15)
    expect(items[0]).toMatchObject({ recommendation_id: issue.id, estimated_min: 12, task_id: original.task_id })
    await expect(narrow.getByRole('heading', { name: /复习「统一表头」.*12 分钟/ })).toBeVisible()
    await expect.poll(() => narrow.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    const [response] = await Promise.all([pending(narrow, sessions), button(narrow, '开始复习').tap()])
    expect(items[0].material?.item_id).toBe('rename')
    expect(response.request().postDataJSON()).toEqual({
      recommendation_id: issue.id, item_id: items[0].material?.item_id,
    })
    const review = await data<Attempt>(response, 201)
    expect(review.material?.item_id).toBe('rename')
    await button(currentStudy(narrow), '结束学习').tap()
    await button(narrow, '已完成').tap()
    await field(narrow, '按估时记录').check()
    const entry = await save(narrow, review)
    expect(entry).toMatchObject({
      recommendation_id: issue.id, session_id: review.id, result: 'completed', duration_sec: 720,
    })
    await expect(nextTask(narrow)).toContainText(position)
    await expect(narrow.getByText(/复习与原练习分开记录/)).toBeVisible()
    expect((await sharedFragments(narrow, 15)).items.some(item => item.recommendation_id === issue.id)).toBe(false)
    await expect(button(narrow, '开始复习')).toHaveCount(0)
    await expect.poll(() => narrow.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  } finally {
    await secondContext.close()
  }

  await page.reload()
  await expect(nextTask(page)).toContainText(position)
  const before = await workspace(page)
  expect(before.goals[0].completed_count).toBe(0)
  expect(before.study).toMatchObject({ duration_sec: 1155, record_count: 2 })
  const again = await start(page, '继续学习')
  expect(again).toMatchObject({ task_id: original.task_id, recommendation_id: null, position, estimated_min: 25 })
  await expect(learningPosition(page)).toHaveValue(position)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '已完成').click()
  const done = await save(page, again)
  await expect(nextTask(page)).toContainText('按列名筛选')
  await test.step('自主学习完成后只更新自主进度，今天仍无已排任务', () => checkIndependentStudy(page, again, true))
  const resolved = await submit<Report>(page, '标记解决', path, 200, 'PATCH')
  expect(resolved).toMatchObject({
    id: issue.id, state: 'resolved', record_id: partial.id, advice: null, source_version: issue.source_version + 1,
  })
  await expect(button(page, '标记解决')).toHaveCount(0)
  expect((await workspace(page)).study).toMatchObject({
    difficulties: [], sessions: [], record_count: 3, duration_sec: 1155 + done.duration_sec,
  })
  await reschedule(page, plan)
})

test('D04 首页与日历同时开始共享读表，三次点击结束，两个目标只记一份用时', async ({ page, context }) => {
  await login(page, 'm4-shared')
  const calendar = await context.newPage()
  await calendar.goto('/calendar')
  const fromCalendar = button(calendar, '开始学习：读取表格')
  await expect(fromCalendar).toBeVisible()
  await expect(button(page, '开始学习')).toBeVisible()
  const [home, agenda] = await Promise.all([
    pending(page, sessions), pending(calendar, sessions),
    button(page, '开始学习').click(), fromCalendar.click(),
  ])
  const [created, reused] = home.status() === 201 ? [home, agenda] : [agenda, home]
  const first = await data<Attempt>(created, 201)
  expect(first.title).toBe('读取表格')
  expect(await data<Attempt>(reused, 200)).toMatchObject({ id: first.id, state: 'running' })
  const owner = created === home ? page : calendar
  await owner.bringToFront()
  const timer = currentStudy(owner).getByRole('timer')
  await expect(timer).toBeVisible()
  await expect(timer).not.toHaveText('00:00')
  const actions = trackTransitions(context, first)
  const frozen = await test.step('结束学习只暂停一次，填写反馈时显示和实际用时均冻结', async () => {
    const paused = await transition(owner, first, '结束学习')
    expect(paused).toMatchObject({
      id: first.id, version: first.version + 1, state: 'paused', segment_started_at: null, segment_sec: 0, record_id: null,
    })
    expect(paused.elapsed_sec).toBeGreaterThan(0)
    await expect(field(owner, '按计时')).toBeChecked()
    await expect(button(owner, '保存记录')).toBeDisabled()
    expect(await records(owner)).toEqual([])
    await checkFrozenTimer(owner, paused)
    await expect(button(owner, '返回计时')).toBeVisible()
    expect(await records(owner)).toEqual([])
    expect(actions).toEqual(['pause'])
    return paused
  })
  await button(owner, '已完成').click()
  const entry = await save(owner, first)
  expect(entry).toMatchObject({
    goal_count: 2, result: 'completed', session_id: first.id, local_day: '2026-12-22',
    duration_mode: 'measured', duration_sec: frozen.elapsed_sec, note: null, remaining_min: null,
  })
  expect(actions).toEqual(['pause'])
  expect(entry.duration_sec).toBeGreaterThan(0)
  expect(await records(owner)).toEqual([entry])
  const { goals, study } = await workspace(owner)
  const totals = { record_count: 1, duration_sec: entry.duration_sec }
  expect(study).toMatchObject({ ...totals, sessions: [] })
  expect(goals.map(g => g.completed_count)).toEqual([1, 1])
  for (const goal of goals) {
    expect(await read(owner, '/statistics?goal_id=' + goal.id)).toMatchObject(totals)
  }
  await owner.reload()
  await expect(owner.getByText('2 个目标共用')).toBeVisible()
})

test('保存位置后关页重登，核对并继续，刷新后核对本段再暂停切换', async ({ page, context }) => {
  await login(page, 'm4-recovery')
  const original = await start(page)
  expect(original.title).toBe('筛选数据')
  const position = '已选中金额列，下一步核对日期'
  await learningPosition(page).fill(position)
  const saved = await transition(page, original, '记录位置')
  expect(saved.position).toBe(position)
  await expect(page.getByText('位置已保存。')).toBeVisible()
  await page.close()
  await context.clearCookies()
  const back = await context.newPage()
  await login(back, 'm4-recovery')
  await expect(learningPosition(back)).toHaveValue(position)
  await expect(button(back, '核对并继续')).toBeDisabled()
  await expect(button(back, '核对并暂停')).toBeDisabled()
  await field(back, '本段实际分钟').fill('120')
  await expect(button(back, '核对并继续')).toBeDisabled()
  // Wait for more than the credited time so a full wall-clock credit would fail.
  const segment = async () => (await read<Attempt>(back, sessionPath(original))).segment_sec
  await expect.poll(segment).toBeGreaterThan(1)
  await field(back, '本段实际分钟').fill('0')
  await field(back, '本段实际秒数').fill('1')
  const continued = await transition(back, original, '核对并继续')
  expect(continued).toMatchObject({ id: original.id, elapsed_sec: 1, state: 'running', position })
  await expect(button(back, '暂停')).toBeVisible()
  await back.reload()
  await expect(learningPosition(back)).toHaveValue(position)
  const filterNote = '筛选前检查日期列是否为空'
  await quickNote(back).fill(filterNote)
  await navigate(back, '学习日历')
  await button(back, '开始学习：写入工作表').click()
  await expect(button(back, '暂停后切换')).toBeDisabled()
  await expect.poll(segment).toBeGreaterThan(2)
  await field(back, '本段实际分钟').fill('0')
  await field(back, '本段实际秒数').fill('2')
  const [next, paused] = await Promise.all([
    pending(back, sessions), transition(back, original, '暂停后切换'),
  ])
  expect(paused).toMatchObject({ id: original.id, state: 'paused', elapsed_sec: 3, position })
  const other = await data<Attempt>(next, 201)
  expect(other).toMatchObject({ title: '写入工作表', state: 'running' })
  await expect(currentStudy(back)).toContainText(other.title)
  await test.step('暂停后在两个练习间往返，各自的快速笔记留在原会话', async () => {
    const writeNote = '另存到新的工作表'
    await expect(quickNote(back)).toHaveValue('')
    await quickNote(back).fill(writeNote)
    const second = await transition(back, other, '结束学习')
    await button(back, '部分完成').click()
    await field(back, '估计还需几分钟').fill('6')
    await button(back, paused.title).click()
    await expect(currentStudy(back)).toContainText('请先保存本次反馈')
    await expect(field(back, '估计还需几分钟')).toHaveValue('6')
    await expect(currentStudy(back)).toContainText(other.title)
    await button(back, '返回计时').click()
    await expect(button(currentStudy(back), '继续计时')).toBeVisible()
    for (const [target, note] of [[paused, filterNote], [second, writeNote]] as const) {
      const reused = await submit<Attempt>(back, target.title, sessions, 200)
      expect(reused).toMatchObject({ id: target.id, state: 'paused', version: target.version })
      await expect(currentStudy(back).getByRole('heading', { name: target.title, exact: true })).toBeVisible()
      await expect(quickNote(back)).toHaveValue(note)
    }
    await transition(back, second, '继续计时')
    await expect(button(currentStudy(back), '暂停')).toBeVisible()
  })
  back.once('dialog', dialog => dialog.accept())
  expect((await transition(back, other, '放弃本次')).state).toBe('abandoned')
  await expect(learningPosition(back)).toHaveValue(position)
  await expect(quickNote(back)).toHaveValue(filterNote)
  await expect(currentStudy(back).getByRole('timer')).toHaveText('00:03')
  expect((await workspace(back)).study).toMatchObject({
    record_count: 1, duration_sec: 1800, sessions: [{ id: original.id, state: 'paused' }],
  })
  const resumed = await transition(back, paused, '继续计时')
  expect(resumed).toMatchObject({ id: original.id, state: 'running', elapsed_sec: 3 })
})

test('结算响应丢失后同键重试，换键拒绝，修正记录后同步用时、位置和剩余估时', async ({ page }) => {
  await login(page, 'm4-correction')
  const attempt = await start(page)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  await field(page, '修正时长').check()
  await actualDuration(page, 8, 0)
  const path = sessionPath(attempt) + '/finish'
  // Commit to the real local API. Drop its reply and the first recovery lookup.
  let originalKey = ''
  let committedId = ''
  await page.route(api + path, async route => {
    originalKey = route.request().headers()['idempotency-key']
    const response = await route.fetch({ maxRedirects: 0 })
    expect(response.status()).toBe(201)
    committedId = (await response.json()).data.id
    await route.abort('internetdisconnected')
  }, { times: 1 })
  await page.route(url => url.origin + url.pathname === api + '/records',
    route => route.abort('internetdisconnected'), { times: 1 })
  await button(page, '保存记录').click()
  await expect(page.getByRole('alert')).toContainText('未能确认保存结果')
  const [retry] = await Promise.all([pending(page, path), button(page, '保存记录').click()])
  const entry = await data<Entry>(retry, 201)
  const headers = retry.request().headers()
  expect(headers['idempotency-key']).toBe(originalKey)
  expect(retry.headers()['idempotency-replayed']).toBe('true')
  expect(entry).toMatchObject({ id: committedId, duration_sec: 480, remaining_min: null })
  await expect(nextTask(page)).toContainText('剩余时间待定')

  const duplicate = await page.request.post(api + path, {
    headers: { Origin: origin, 'X-CSRF-Token': headers['x-csrf-token'], 'Idempotency-Key': randomUUID() },
    data: retry.request().postDataJSON(), maxRedirects: 0,
  })
  expect(duplicate.status()).toBe(409)
  expect((await duplicate.json()).error).toMatchObject({
    code: 'SESSION_ALREADY_SETTLED', details: { record_id: entry.id },
  })
  await openRecords(page)
  await button(page, '修正记录').click()
  await actualDuration(page, 14, 35)
  const position = '已核对第二份表'
  await page.getByRole('region', { name: '学习记录', exact: true }).getByLabel('学习位置').fill(position)
  await field(page, '基本理解').check()
  await field(page, '估计还需几分钟').fill('12')
  const [patch] = await Promise.all([
    pending(page, '/records/' + entry.id, 'PATCH'), button(page, '保存修正').click(),
  ])
  expect(patch.request().headers()['if-match']).toBe(entry.etag)
  const corrected = await data<Entry>(patch, 200)
  expect(corrected.etag).not.toBe(entry.etag)
  expect(corrected).toMatchObject({ id: entry.id, position, feeling: '基本理解', duration_sec: 875, remaining_min: 12 })
  await expect(page.getByText('14 分钟 35 秒（已修正）')).toBeVisible()
  await expect(page.getByText('本周 44 分钟 35 秒')).toBeVisible()
  const savedFeeling = page.getByRole('article').filter({ hasText: position }).getByText('基本理解', { exact: true })
  await expect(savedFeeling).toBeVisible()
  await page.reload()
  await expect(savedFeeling).toBeVisible()
  await button(page, '修正记录').click()
  await expect(field(page, '基本理解')).toBeChecked()
  await button(page, '取消').click()
  expect((await records(page)).filter(record => record.session_id === attempt.id)).toEqual([corrected])
  // Adjacent half-open days keep the seeded shared record separate from the correction.
  expect(await read(page, '/statistics?start_day=2026-12-21&end_day=2026-12-22')).toMatchObject({
    duration_sec: 1800, record_count: 1, days: [{ day: '2026-12-21', duration_sec: 1800, record_count: 1 }],
  })
  expect(await read(page, '/statistics?start_day=2026-12-22&end_day=2026-12-23')).toMatchObject({
    duration_sec: 875, record_count: 1, days: [{ day: '2026-12-22', duration_sec: 875, record_count: 1 }],
  })
  await link(page, '返回工作台').click()
  await expect(nextTask(page)).toContainText(position)
  await expect(nextTask(page)).toContainText('自估剩余 12 分钟')
  const choices = await webFragments(page, 15)
  expect(choices.items).toMatchObject([{ task_id: attempt.task_id, estimate_source: 'user', estimated_min: 12 }])
  const restricted = await restrictedFragments(page, 15)
  expect(restricted.items.some(item => item.task_id === attempt.task_id)).toBe(false)
})

test('8 分钟短步骤从路线重开仍是原范围，部分完成后不再推荐，也不完成整项', async ({ page }) => {
  await login(page, 'm4-step')
  await createMonthly(page)
  await navigate(page, '学习首页')
  const { items } = await restrictedFragments(page, 15)
  expect(items).toMatchObject([{
    title: '统一表头', scope_kind: 'step', estimated_min: 8, estimate_source: 'step',
  }])
  const step = items[0]
  expect(step.stop_at).toBeTruthy()
  // At 15 minutes the web client can complete the entire chapter. Choose 9 to exercise the same short step.
  const full = await webFragments(page, 15)
  expect(full.items).toMatchObject([{
    task_id: step.task_id, scope_kind: 'task', estimated_min: 12, device: 'computer',
  }])
  expect((await webFragments(page, 9)).items).toEqual(items)
  const attempt = await start(page, '开始短步骤')
  expect(attempt).toMatchObject({ task_id: step.task_id, scope_kind: 'step', stop_at: step.stop_at })
  await expect(currentStudy(page)).toContainText(step.stop_at!)
  await transition(page, attempt, '暂停')
  await expect(button(page, '继续计时')).toBeVisible()
  await link(page, '查看路线').click()
  const reused = await submit<Attempt>(page, '开始学习', sessions, 200)
  expect(reused).toMatchObject({
    id: attempt.id, state: 'paused', scope_kind: 'step', estimated_min: 8, stop_at: step.stop_at,
  })
  await button(currentStudy(page), '结束学习').click()
  await expect(button(page, '已完成')).toBeDisabled()
  await button(page, '部分完成').click()
  await field(page, '按估时记录').check()
  const entry = await save(page, attempt)
  expect(entry).toMatchObject({ scope_kind: 'step', result: 'partial', duration_sec: 480, remaining_min: null })
  await expect(nextTask(page)).toContainText('剩余时间待定')
  expect((await sharedFragments(page, 15)).items).toEqual([])
  await expect(button(page, '开始短步骤')).toHaveCount(0)
  const whole = await start(page, '继续学习')
  expect(whole).toMatchObject({ task_id: step.task_id, scope_kind: 'task', stop_at: null, estimated_min: null })
  await button(currentStudy(page), '结束学习').click()
  await expect(button(page, '未完成')).toBeEnabled()
  await expect(field(page, '按估时记录')).toHaveCount(0)
  expect((await workspace(page)).goals[0].completed_count).toBe(0)
})

test('设备不方便时受限设备接口无匹配，困难补关联断线后仅重试关联', async ({ page }) => {
  await login(page, 'm4-device')
  const original = await start(page)
  expect(original.estimated_min).toBe(45)
  const issue = await report(page, 'environment', '通勤中没有电脑，打不开练习表格')
  const path = '/difficulties/' + issue.id
  let interrupted = false
  await page.route(api + path, route => {
    if (route.request().method() !== 'PATCH' || interrupted) return route.fallback()
    interrupted = true
    return route.abort('internetdisconnected')
  })
  await button(currentStudy(page), '结束学习').click()
  await button(page, '未完成').click()
  const entry = await save(page, original)
  expect(entry.result).toBe('unfinished')
  await expect(page.getByRole('alert')).toContainText('困难关联还需核对')
  expect(interrupted).toBe(true)
  expect((await read<Report>(page, path)).record_id).toBeNull()
  const before = await records(page)
  const linked = await submit<Report>(page, '仅重试关联', path, 200, 'PATCH')
  expect(linked).toMatchObject({ id: issue.id, record_id: entry.id, source_version: issue.source_version })
  await expect(button(page, '仅重试关联')).toHaveCount(0)
  expect(await records(page)).toEqual(before)
  await expect(page.getByText(linked.advice!, { exact: true })).toBeVisible()
  const options = await sharedFragments(page, 15)
  expect(options.items).toEqual([])
  expect(options.gaps.length).toBeGreaterThan(0)
  await expect(page.getByText(options.gaps[0])).toBeVisible()
  await expect(button(page, '开始复习')).toHaveCount(0)
})

test('D04 暂停 45 分钟电脑练习，12 分钟复习独立计时，原练习仍可续学', async ({ page }) => {
  await login(page, 'm4-review')
  const original = await start(page)
  expect(original).toMatchObject({ title: '筛选数据', estimated_min: 45 })
  const issue = await report(page, 'knowledge', '没看懂怎样组合两个筛选条件')
  const position = '条件一已写完'
  const originalNote = '接着验证两个条件的交集'
  await quickNote(page).fill(originalNote)
  await learningPosition(page).fill(position)
  await transition(page, original, '暂停')
  await expect(button(page, '继续计时')).toBeVisible()
  await expect(button(page, '换一项')).toHaveCount(0)
  const options = await sharedFragments(page, 15)
  expect(options.items).toMatchObject([{
    task_id: original.task_id, recommendation_id: issue.id, estimated_min: 12, scope_kind: 'task',
  }])
  const review = await start(page, '开始复习')
  expect(review.id).not.toBe(original.id)
  const active = await read<{ items: Attempt[] }>(page, sessions)
  expect(active.items).toMatchObject([
    { id: review.id, state: 'running', recommendation_id: issue.id },
    { id: original.id, state: 'paused', position },
  ])
  await expect(currentStudy(page)).toContainText(review.title)
  await expect(quickNote(page)).toHaveValue('')
  const reviewNote = '每个比较式都要单独加括号'
  await quickNote(page).fill(reviewNote)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '已完成').click()
  await field(page, '按估时记录').check()
  const saved = await save(page, review)
  expect(saved).toMatchObject({ session_id: review.id, note: reviewNote, duration_sec: 720 })
  await expect(learningPosition(page)).toHaveValue(position)
  await expect(button(page, '继续计时')).toBeVisible()
  await test.step('复习结算后自动回到暂停的原练习，保留复习回执和原笔记', async () => {
    await expect(currentStudy(page).getByRole('heading', { name: original.title, exact: true })).toBeVisible()
    await expect(quickNote(page)).toHaveValue(originalNote)
    const receipt = page.getByRole('status').filter({ has: link(page, '查看记录') })
    await expect(receipt).toBeVisible()
    await expect(receipt).toContainText('已保存「' + review.title + '」 · 12 分钟')
    await expect(receipt).toContainText('复习与原练习分开记录')
    await expect(link(receipt, '查看记录')).toHaveAttribute('href', '/records')
    expect((await records(page)).filter(r => r.session_id === review.id)).toEqual([saved])
  })
  const after = (await workspace(page)).study
  expect(after).toMatchObject({
    sessions: [{ id: original.id, state: 'paused' }], record_count: 2, duration_sec: 2520,
  })
  expect((await sharedFragments(page, 15)).items).toEqual([])
  const resumed = await transition(page, original, '继续计时')
  expect(resumed).toMatchObject({ id: original.id, state: 'running', recommendation_id: null, position })
})

test('修正时长时清空秒数再输入，保留已填分钟并按完整时长保存', async ({ page }) => {
  await login(page, 'm4-seconds')
  const selected = await test.step('F26 只换下一步，保留今日任务、进度和已确认的周计划', async () => {
    const before = await workspace(page)
    const plan = (await read<Calendar>(page, '/calendar')).current
    expect(plan?.status).toBe('current')
    const [first, other] = before.study.tasks
    expect([first.title, other.title]).toEqual(['筛选数据', '写入工作表'])
    expect(before.study.today).toMatchObject([{ task_id: first.task_id, scheduled: true, completed: false }])
    const card = nextTask(page)
    const change = card.getByRole('button', { name: '换一项', exact: true })
    await expect(card.getByRole('heading', { level: 2 })).toHaveText(first.title)
    const writes: string[] = []
    const track = (request: Request) => {
      if (request.method() !== 'GET') writes.push(new URL(request.url()).pathname)
    }
    page.on('request', track)
    for (const option of [other, first, other]) {
      await change.click()
      await expect(card.getByRole('heading', { level: 2 })).toHaveText(option.title)
      await expect(card).toContainText(option.completion_rule)
      await expect(card).toContainText(option.reason)
      await expect(link(nextTask(page), '先看材料')).toHaveAttribute('href', option.material!.url!)
    }
    await expect(button(page, first.title)).toBeVisible()
    await expect(button(page, other.title)).toHaveCount(0)
    await expect(todayPlan(page).getByText('已完成 0 / 1', { exact: true })).toBeVisible()
    const banner = page.getByRole('banner')
    await button(banner, '学习提醒').click()
    const due = banner.getByRole('link', { name: /今日计划/ })
    await expect(due).toBeVisible()
    await expect(due).toContainText('还有 1 项未完成')
    await expect(due).toHaveAttribute('href', '/calendar')
    await button(banner, '关闭面板').click()
    await expect(link(weeklySummary(page), '本周 30 分钟 · 1 次')).toBeVisible()
    for (const goal of before.goals) {
      await expect(page.getByRole('progressbar', { name: goal.title + '任务进度' }))
        .toHaveAttribute('value', String(goal.completed_count))
    }
    expect(await workspace(page)).toEqual(before)
    expect((await read<Calendar>(page, '/calendar')).current).toEqual(plan)
    page.off('request', track)
    expect(writes).toEqual([])
    return other
  })
  const attempt = await start(page)
  expect(attempt).toMatchObject({ task_id: selected.task_id, material: { item_id: selected.material!.item_id } })
  await expect(currentStudy(page)).toContainText(selected.title)
  await expect(button(page, '换一项')).toHaveCount(0)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  await field(page, '修正时长').check()
  await actualDuration(page, 12, 34)
  const seconds = field(page, '实际秒数')
  await seconds.clear()
  await expect(field(page, '实际分钟')).toHaveValue('12')
  await expect(button(page, '保存记录')).toBeDisabled()
  await seconds.pressSequentially('56')
  await expect(field(page, '实际分钟')).toHaveValue('12')
  const entry = await save(page, attempt)
  expect(entry).toMatchObject({ duration_sec: 776, duration_mode: 'corrected' })
  await expect(nextTask(page)).toBeVisible()
  await openRecords(page)
  await expect(page.getByText('12 分钟 56 秒（已修正）')).toBeVisible()
})

test('两个窗口结算同一次学习，后提交的窗口提示另一窗口已保存并保留原记录', async ({ page, context }) => {
  await login(page, 'm4-settled')
  const attempt = await start(page)
  const actions = trackTransitions(context, attempt)
  const before = await records(page)
  const frozen = await test.step('结束学习首次暂停断网，重试后返回仍暂停，手动继续才重新计时', async () => {
    const active = currentStudy(page)
    const end = button(active, '结束学习')
    const path = sessionPath(attempt) + '/transitions'
    await page.route(api + path, route => route.abort('internetdisconnected'), { times: 1 })
    const [failed] = await Promise.all([
      page.waitForEvent('requestfailed', r => r.method() === 'POST' && r.url() === api + path),
      end.click(),
    ])
    expect(failed.postDataJSON()).toMatchObject({ action: 'pause', version: attempt.version })
    const error = active.getByRole('alert')
    await expect(error).toBeVisible()
    await expect(error).toContainText(/连不上|网络|重试|暂停失败|未能暂停/)
    await expect(end).toBeEnabled()
    await expect(button(active, '保存记录')).toHaveCount(0)
    expect(await read<Attempt>(page, sessionPath(attempt))).toMatchObject({
      id: attempt.id, state: 'running', version: attempt.version, record_id: null,
    })
    expect(await records(page)).toEqual(before)
    expect(actions).toEqual(['pause'])
    const [retry] = await Promise.all([pending(page, path), end.click()])
    expect(retry.request().headers()['idempotency-key']).toBe(failed.headers()['idempotency-key'])
    expect(retry.request().postDataJSON()).toEqual(failed.postDataJSON())
    const paused = await data<Attempt>(retry, 200)
    expect(paused).toMatchObject({ id: attempt.id, state: 'paused', version: attempt.version + 1, record_id: null })
    await button(active, '返回计时').click()
    await expect(button(active, '继续计时')).toBeEnabled()
    await checkFrozenTimer(page, paused)
    expect(await records(page)).toEqual(before)
    expect(actions).toEqual(['pause', 'pause'])
    const resumed = await transition(page, paused, '继续计时')
    expect(resumed).toMatchObject({ id: attempt.id, state: 'running', version: paused.version + 1 })
    expect(resumed.elapsed_sec - resumed.segment_sec).toBe(paused.elapsed_sec)
    await expect(active.getByRole('timer')).not.toHaveText(timerText(paused.elapsed_sec))
    expect(actions).toEqual(['pause', 'pause', 'resume'])
    return paused
  })
  const pausedAgain = await transition(page, attempt, '暂停')
  expect(pausedAgain.elapsed_sec).toBeGreaterThan(frozen.elapsed_sec)
  await expect(button(page, '继续计时')).toBeVisible()
  const other = await context.newPage()
  await other.goto('/workspace')
  await expect(button(other, '继续计时')).toBeVisible()
  for (const tab of [page, other]) {
    await button(currentStudy(tab), '结束学习').click()
    await button(tab, tab === page ? '部分完成' : '已完成').click()
    await field(tab, '修正时长').check()
    await actualDuration(tab, tab === page ? 6 : 12, 30)
  }
  expect(actions, '两个窗口对已暂停的会话点结束均不再发送暂停').toEqual(['pause', 'pause', 'resume', 'pause'])
  expect(await records(page)).toEqual(before)
  const first = await save(page, attempt)
  expect(first).toMatchObject({ duration_sec: 390, result: 'partial' })
  await expect(nextTask(page)).toBeVisible()
  const [conflict] = await Promise.all([
    pending(other, sessionPath(attempt) + '/finish'), button(other, '保存记录').click(),
  ])
  expect(conflict.status()).toBe(409)
  expect((await conflict.json()).error).toMatchObject({
    code: 'SESSION_ALREADY_SETTLED', details: { record_id: first.id },
  })
  await expect(other.getByRole('alert')).toContainText(/另一窗口.*部分完成.*6 分钟 30 秒/)
  await expect(nextTask(other)).toContainText(attempt.title)
  expect((await records(other)).filter(r => r.session_id === attempt.id)).toEqual([first])
  expect((await workspace(other)).study).toMatchObject({ record_count: 2, duration_sec: 2190 })
})

test('未完成补学的剩余时间未知，从原困难卡继续复习，不能沿用 12 分钟估时', async ({ page }) => {
  await login(page, 'm4-incomplete')
  const original = await start(page)
  const issue = await report(page, 'knowledge', '第二个条件怎样加括号？')
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  await save(page, original)
  await expect(nextTask(page)).toContainText(original.title)
  await sharedFragments(page, 15)
  const review = await start(page, '开始复习')
  expect(review).toMatchObject({ recommendation_id: issue.id, estimated_min: 12 })
  const position = '已读单条件，停在组合示例'
  await learningPosition(page).fill(position)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '未完成').click()
  const unfinished = await save(page, review)
  expect(unfinished).toMatchObject({ result: 'unfinished', recommendation_id: issue.id, position })
  await expect(nextTask(page)).toBeVisible()
  await page.reload()
  const card = page.getByRole('article', { name: original.title + '的困难' })
  await expect(card).toContainText(issue.description)
  await expect(card).toContainText('剩余时间待定')
  await expect(card).toContainText(position)
  expect((await sharedFragments(page, 15)).items).toEqual([])
  const [response] = await Promise.all([
    pending(page, sessions), card.getByRole('button', { name: '继续复习' }).click(),
  ])
  expect(review.material?.item_id).toBe('subset')
  expect(response.request().postDataJSON()).toEqual({
    recommendation_id: issue.id, item_id: review.material?.item_id,
  })
  const resumed = await data<Attempt>(response, 201)
  expect(resumed.material?.item_id).toBe('subset')
  expect(resumed.id).not.toBe(review.id)
  expect(resumed).toMatchObject({ recommendation_id: issue.id, estimated_min: null, position })
  await expect(learningPosition(page)).toHaveValue(position)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '已完成').click()
  await expect(field(page, '按估时记录')).toHaveCount(0)
  await save(page, resumed)
  await expect(nextTask(page)).toContainText(original.title)
  await expect(card.getByRole('button', { name: '继续复习' })).toHaveCount(0)
})

test('保存困难时断网，先结束学习，工作台保留原问题并可单独重试保存困难', async ({ page }) => {
  await login(page, 'm4-report-retry')
  const attempt = await start(page)
  const description = '筛选金额大于零时，空白金额会被保留吗？'
  await enterReport(page, 'knowledge', description)
  await page.route(api + '/difficulties', route => route.abort('internetdisconnected'), { times: 1 })
  const [lost] = await Promise.all([
    page.waitForEvent('requestfailed', r => r.url() === api + '/difficulties' && r.method() === 'POST'),
    button(page, '保存困难').click(),
  ])
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(field(page, '困难描述')).toHaveValue(description)
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  const entry = await save(page, attempt)
  await expect(nextTask(page)).toBeVisible()
  await expect(page.getByText(description, { exact: true })).toBeVisible()
  const before = await records(page)
  expect((await workspace(page)).study.difficulties).toEqual([])
  const [retry] = await Promise.all([
    pending(page, '/difficulties'), button(page, '重试保存困难').click(),
  ])
  expect(retry.request().headers()['idempotency-key']).toBe(lost.headers()['idempotency-key'])
  expect(retry.request().postDataJSON()).toEqual(lost.postDataJSON())
  const issue = await data<Report>(retry, 201)
  expect(issue).toMatchObject({
    category: 'knowledge', description, session_id: attempt.id, record_id: entry.id,
  })
  await expect(button(page, '重试保存困难')).toHaveCount(0)
  await expect(page.getByRole('article', { name: attempt.title + '的困难' })).toContainText(description)
  await page.reload()
  await expect(page.getByText(description, { exact: true })).toBeVisible()
  expect((await workspace(page)).study.difficulties).toEqual([issue])
  expect(await records(page)).toEqual(before)
})
