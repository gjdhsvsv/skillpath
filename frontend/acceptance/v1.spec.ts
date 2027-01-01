import { expect, test, type Locator, type Page } from '@playwright/test'
import type { Preview, Route } from '../src/learning'
import { currentStudy, home, navigate, openRecords, visit } from './navigation'

const origin = 'http://127.0.0.1:5175'
const api = origin + '/api/v1'
type Scenario = 'v1-presets' | 'v1-graph' | 'v1-timer' | 'v1-start' | 'v1-videos'

if (process.env.SP_BROWSER_TEST !== '1' || !process.env.SP_BROWSER_USERS) {
  throw new Error('请通过 backend/tests/browser_run.py 提供独立环境和临时学习者。')
}
const accounts: Record<Scenario, { username: string; password: string }> = JSON.parse(process.env.SP_BROWSER_USERS)

test.use({ serviceWorkers: 'block', actionTimeout: 8000, viewport: { width: 1366, height: 900 } })
test.beforeEach(async ({ context, baseURL }) => {
  expect(baseURL).toBe(origin)
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || /^\/api\/v1\/(analyses|service-jobs)\b/.test(url.pathname)) {
      expect.soft(false, '页面尝试联网或调用模型，已阻断').toBe(true)
      return route.abort()
    }
    return route.continue()
  })
  await context.routeWebSocket('**/*', socket => socket.close())
})

const button = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true })
const link = (scope: Page | Locator, name: string) => scope.getByRole('link', { name, exact: true })
const field = (scope: Page | Locator, name: string) => scope.getByLabel(name, { exact: true })
const heading = (page: Page, name: string) => page.getByRole('heading', { name, exact: true })
const presets = (page: Page) => page.getByLabel('预设目标')
const goalTitle = (page: Page) => page.getByRole('main').getByRole('textbox', { name: '学习目标', exact: true })

async function login(page: Page, scenario: Scenario) {
  const account = accounts[scenario]
  if (!account) throw new Error('缺少独立学习者 ' + scenario)
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  await field(page, '用户名').fill(account.username)
  await field(page, '密码').fill(account.password)
  await button(page, '登录').click()
  await expect(home(page)).toBeVisible()
}

async function startGoal(page: Page, scenario: Scenario) {
  await login(page, scenario)
  await expect(heading(page, '还没有学习目标')).toBeVisible()
  await link(home(page), '新建学习目标').click()
  await expect(presets(page)).toHaveValue('python-basics')
}

async function preview(page: Page, template: string | null, options: {
  targets?: string[]; known?: string[]; matched?: string
} = {}) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === api + '/goal-previews' && r.request().method() === 'POST', { timeout: 8000 }),
    button(page, '预览学习路线').click(),
  ])
  expect(response.status(), 'POST /goal-previews').toBe(200)
  const input = response.request().postDataJSON()
  expect(input.template_id ?? null).toBe(template)
  expect(input.known_topic_ids).toEqual(options.known ?? [])
  expect(input.target_topic_ids).toEqual(options.targets ?? [])
  const result: Preview = (await response.json()).data
  expect(result.goal.template_id).toBe(options.matched ?? template)
  expect(result.plan?.gaps, '5175 测试夹具需要模拟发布这些练习的材料').toEqual([])
  await expect(button(page, '确认目标和路线')).toBeVisible()
  return result
}

async function confirmGoal(page: Page, title: string) {
  await button(page, '确认目标和路线').click()
  await expect(page).toHaveURL(/\/goals\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('heading', { level: 1, name: title, exact: true })).toBeVisible()
  await expect(link(page, '查看练习素材')).toHaveCount(0)
  return new URL(page.url()).pathname.split('/').pop()!
}

test('Python 基础语法默认、刷新与完成，月报切换手填读表和本机公开 API 建议改名及解除绑定', presetStudy)
test('F10 从全局图谱、销售目标和困难聚焦布尔索引，查看前置、后续与本人依据，路线不变', graphStudy)
test('无目标登录后核对暂停计时，保存后恢复新建目标引导', heldTimer)

test('从空首页到语法首课，视频和官方教材可手动打开，反馈不计时', async ({ page }) => {
  await login(page, 'v1-start')
  const reading = 'https://docs.python.org/zh-cn/3.12/tutorial/interpreter.html'
  async function materials(area: Locator) {
    const video = area.getByRole('link', { name: /第一个 Python 程序/ })
    await expect(video).toHaveAttribute('href', 'https://www.bilibili.com/video/BV1qW4y1a7fU?p=7')
    const tutorial = area.locator('a[href="' + reading + '"]')
    for (const resource of [video, tutorial]) {
      await expect(resource).toBeVisible()
      await expect(resource).toHaveAttribute('target', '_blank')
      await expect(resource).toHaveAttribute('rel', 'noopener noreferrer')
    }
  }
  await materials(home(page))
  await expect(currentStudy(page)).toHaveCount(0)
  await link(home(page), '新建学习目标').click()
  await expect(presets(page)).toHaveValue('python-basics')
  await preview(page, 'python-basics')
  await confirmGoal(page, '从零开始，写出第一个 Python 小程序')
  await navigate(page, '学习首页')
  const next = home(page).getByRole('region', { name: '下一步' })
  await materials(next)
  await expect(next.getByRole('heading', { level: 2 })).toHaveCSS('font-size', '18px')
  await expect(home(page).getByRole('heading', { level: 1 })).toHaveCSS('font-size', '28px')
  const start = page.waitForResponse(r => r.url() === api + '/study-sessions' && r.status() === 201)
  await button(next, '开始学习').click()
  const attempt = (await (await start).json()).data
  expect(attempt).toMatchObject({ state: 'running', material: { item_id: 'v1-run' } })
  const current = currentStudy(page)
  await materials(current)
  await expect(link(current, '练习素材')).toHaveCount(0)
  await button(current, '结束学习').click()
  await expect(current).toContainText('计时已停止，填写反馈不计时')
  await button(current, '部分完成').click()
  await field(current, '估计还需几分钟').fill('4')
  await link(home(page), '管理目标').click()
  await button(page, '暂停目标').click()
  await expect(current).toContainText('请先保存本次反馈')
  await expect(field(current, '估计还需几分钟')).toHaveValue('4')
  await expect(button(page, '暂停目标')).toBeVisible()
  await navigate(page, '学习首页')
  await expect(page).toHaveURL(/\/workspace$/)
  const refresh = page.waitForResponse(r => r.url() === api + '/workspace' && r.ok())
  await page.reload()
  await expect(button(current, '继续计时')).toBeVisible()
  await expect(current).toContainText('已暂停')
  expect((await (await refresh).json()).data.study.sessions).toMatchObject([
    { id: attempt.id, state: 'paused', record_id: null, segment_sec: 0 },
  ])
  await button(current, '结束学习').click()
  await field(current, '修正时长').check()
  await field(current, '实际分钟').fill('5')
  await button(current, '返回计时').click()
  const prior = await current.getByRole('timer').innerText()
  await button(current, '继续计时').click()
  await expect(button(current, '暂停')).toBeVisible()
  await expect(current.getByRole('timer')).not.toHaveText(prior)
  // Simulate only the day-boundary refusal. The follow-up hold goes to the real test database.
  const path = api + '/study-sessions/' + attempt.id + '/transitions'
  await page.route(path, async route => {
    expect(route.request().postDataJSON().action).toBe('pause')
    await route.fulfill({ status: 422, json: { error: { code: 'VALIDATION_FAILED', details: { missing: 'segment_sec' } } } })
  }, { times: 1 })
  const held = page.waitForResponse(r => r.url() === path && r.request().postDataJSON().action === 'hold')
  await button(current, '结束学习').click()
  const stopped = (await (await held).json()).data
  expect(stopped).toMatchObject({ id: attempt.id, state: 'paused', record_id: null })
  expect(stopped.segment_sec).toBeGreaterThan(0)
  await expect(field(current, '修正时长')).toBeChecked()
  await expect(field(current, '实际分钟')).toHaveValue('')
  const restored = page.waitForResponse(r => r.url() === api + '/workspace' && r.ok())
  await page.reload()
  expect((await (await restored).json()).data.study.sessions).toMatchObject([
    { id: attempt.id, state: 'paused', record_id: null, segment_sec: stopped.segment_sec },
  ])
  await expect(current).toContainText('待核对')
  await expect(button(current, '核对并继续')).toBeDisabled()
  await button(current, '结束学习').click()
  await expect(field(current, '按计时')).toHaveCount(0)
  await expect(field(current, '修正时长')).toBeChecked()
  await field(current, '按估时记录').check()
  await button(current, '部分完成').click()
  await button(current, '保存记录').click()
  await expect(current).toHaveCount(0)
  await expect(home(page).getByRole('region', { name: '最近学习' })).toContainText('10 分钟')
})

test('语法六课的可选分集随当前章节更新，视频时长不会写进学习记录', async ({ page }) => {
  test.setTimeout(60000)
  await startGoal(page, 'v1-videos')
  await preview(page, 'python-basics')
  const goalId = await confirmGoal(page, '从零开始，写出第一个 Python 小程序')
  await navigate(page, '学习首页')
  const next = home(page).getByRole('region', { name: '下一步' })
  const lessons = [
    ['第一个 Python 程序', 7, '05:08'], ['变量', 16, '12:15'], ['字符串的定义和操作', 69, '22:24'],
    ['列表的定义语法', 63, '10:37'], ['if 语句', 30, '10:28'], ['for 循环', 43, '10:16'],
  ] as const
  for (const [title, part, duration] of lessons) {
    const url = 'https://www.bilibili.com/video/BV1qW4y1a7fU?p=' + part
    const resource = next.getByRole('link', { name: new RegExp('视频.*' + title) })
    await expect(resource).toHaveAttribute('href', url)
    await expect(resource).toContainText(duration)
    await expect(link(next, '先看材料')).toHaveAttribute('href', /^https:\/\/docs\.python\.org\//)
    await button(next, '开始学习').click()
    const card = currentStudy(page)
    await expect(card.getByRole('link', { name: /视频/ })).toHaveAttribute('href', url)
    await button(card, '结束学习').click()
    if (part === 7) {
      await test.step('另一标签页暂停再恢复目标，本页同一会话的未交反馈可找回', async () => {
        await button(card, '部分完成').click()
        await field(card, '估计还需几分钟').fill('6')
        await card.getByText('补充感受或笔记（可跳过）').click()
        await field(card, '基本理解').check()
        await field(card, '本次笔记').fill('明天再改一次输出')
        const second = await page.context().newPage()
        try {
          await second.goto('/goals?id=' + goalId)
          for (const action of ['暂停目标', '恢复学习']) {
            await button(second, action).click()
            await expect(button(second, action === '暂停目标' ? '恢复学习' : '暂停目标')).toBeVisible()
            await page.bringToFront()
            await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
            if (action === '暂停目标') await expect(card).toHaveCount(0)
          }
          await expect(card).toContainText('已恢复本页尚未保存的反馈')
          await expect(field(card, '估计还需几分钟')).toHaveValue('6')
          await expect(field(card, '基本理解')).toBeChecked()
          await expect(field(card, '本次笔记')).toHaveValue('明天再改一次输出')
        } finally { await second.close() }
      })
    }
    await button(card, '已完成').click()
    await field(card, '修正时长').check()
    await field(card, '实际分钟').fill('0')
    await field(card, '实际秒数').fill('1')
    const saved = page.waitForResponse(r => r.url().endsWith('/finish') && r.request().method() === 'POST')
    await button(card, '保存记录').click()
    expect((await (await saved).json()).data).toMatchObject({ duration_sec: 1, result: 'completed' })
    await expect(card).toHaveCount(0)
  }
  await expect(next).toContainText('路线上的练习都完成了')
  await expect(next.getByRole('link', { name: /视频/ })).toHaveCount(0)
})

async function heldTimer({ page }: { page: Page }) {
  const [workspace] = await Promise.all([
    page.waitForResponse(r => r.url() === api + '/workspace' && r.status() === 200),
    login(page, 'v1-timer'),
  ])
  expect((await workspace.json()).data).toMatchObject({
    goals: [],
    study: { sessions: [{ state: 'paused', elapsed_sec: 300, segment_sec: 32400 }] },
  })
  const card = currentStudy(page)
  await expect(card).toContainText('计时已暂停，待核对的时间尚未计入。注销冷静期不计时。')
  await expect(heading(page, '还没有学习目标')).toHaveCount(0)
  await expect(card.getByRole('timer')).toHaveText('05:00')
  await expect(field(card, '学习位置')).toHaveValue('第 3 步')
  await expect(button(card, '核对后保持暂停')).toBeDisabled()
  await field(card, '本段实际分钟').fill('10')
  await button(card, '结束学习').click()
  await expect(field(card, '实际分钟')).toHaveValue('15')
  await button(card, '部分完成').click()
  await button(card, '保存记录').click()
  await expect(heading(page, '还没有学习目标')).toBeVisible()
  await expect(card).toHaveCount(0)
  await expect(link(home(page), '新建学习目标')).toBeVisible()
  const recent = page.getByRole('region', { name: '最近学习' })
  await expect(recent).toContainText('核对工作簿')
  await expect(recent.getByText('15 分钟', { exact: true })).toBeVisible()
}

async function presetStudy({ page }: { page: Page }) {
  test.setTimeout(60000)
  await startGoal(page, 'v1-presets')
  await expect(presets(page).locator('option').first()).toHaveAttribute('value', 'python-basics')
  await expect(presets(page).locator('option').nth(1)).toHaveAttribute('value', 'excel-monthly')
  const title = '从零开始，写出第一个 Python 小程序'
  await expect(goalTitle(page)).toHaveValue(title)
  await expect(link(page, '查看练习素材')).toHaveCount(0)
  await page.getByText('已会内容与选材偏好').click()
  const draftWrite = page.waitForResponse(r => r.url().startsWith(api + '/drafts/goal/') && r.request().method() === 'PUT')
  await page.getByLabel('已有基础').fill('第一次使用 Python')
  const saved = await draftWrite
  expect(saved.status()).toBe(201)
  expect((await saved.json()).data.content).toMatchObject({
    template_id: 'python-basics', experience: '第一次使用 Python', known_topic_ids: [],
  })
  await expect(page).toHaveURL(/[?&]draft=[a-zA-Z0-9_-]+/)
  await page.reload()
  await expect(page.getByText('草稿已恢复')).toBeVisible()
  await expect(presets(page)).toHaveValue('python-basics')
  await expect(goalTitle(page)).toHaveValue(title)
  await expect(field(page, '怎样算完成')).toHaveValue(/只统计非负金额的笔数和总额/)
  const original = await preview(page, 'python-basics')
  expect(original.goal.experience).toBe('第一次使用 Python')
  const result = page.getByRole('region', { name: '路线预览' })
  await expect(result.getByRole('heading', { level: 3 })).toHaveText([
    '跑通第一笔计算', '把一行金额拆成列表', '只累计非负金额',
  ])
  await expect(result.getByText('运行 Python 脚本', { exact: true })).toBeVisible()
  await page.getByText('已会内容与选材偏好').click()
  const known = ['py.run', 'py.values', 'py.text', 'py.lists', 'py.branch']
  for (const name of ['运行 Python 脚本', '变量、数值与类型转换', '整理字符串', '列表与下标', '比较与条件判断']) {
    await field(page, name).check()
  }
  const remaining = await preview(page, 'python-basics', { known })
  expect(remaining.plan?.stages.flatMap(s => s.steps.map(step => step.topic_id))).toEqual(['py.loop'])
  await expect(result.getByText('循环与累计', { exact: true })).toBeVisible()
  await confirmGoal(page, title)

  await button(page, '开始学习').click()
  const session = currentStudy(page)
  await button(session, '结束学习').click()
  await button(session, '已完成').click()
  await field(session, '按估时记录').check()
  await button(session, '保存记录').click()
  const next = home(page).getByRole('region', { name: '下一步', exact: true })
  await expect(next.getByRole('heading', { name: '路线上的练习都完成了' })).toBeVisible()
  await expect(next).toContainText(original.goal.criteria)
  await expect(next).not.toContainText('门店月报')
  await expect(link(next, '查看练习素材')).toHaveCount(0)

  await link(home(page), '新建学习目标').click()
  await expect(presets(page)).toHaveValue('python-basics')
  const rejected: string[] = []
  page.on('response', response => {
    if (response.status() === 422 && response.url().startsWith(api + '/')) rejected.push(new URL(response.url()).pathname)
  })
  await presets(page).selectOption('excel-monthly')
  await expect(goalTitle(page)).toHaveValue('合并 Excel 月报')
  await expect(link(page, '查看练习素材')).toHaveAttribute('href', '/exercises')
  await page.getByText('已会内容与选材偏好').click()
  // py.dict is deliberately outside the prerequisite closure of py.read.
  await field(page, '字典映射').check()
  await button(page, '手动填写').click()
  await expect(presets(page)).toHaveCount(0)
  await goalTitle(page).fill('读出工作表行数')
  await field(page, '怎样算完成').fill('独立读取指定工作表并核对行数')
  const topics = page.getByRole('group', { name: '想学的知识点' })
  await field(topics, '读取 Excel').check()
  await expect(topics.getByRole('checkbox', { checked: true })).toHaveCount(1)
  await preview(page, null, { targets: ['py.read'] })
  await expect(result.getByText('列出门店文件', { exact: true })).toBeVisible()
  await expect(result.getByText('读取 Excel', { exact: true })).toBeVisible()
  await expect(result.getByText('字典映射', { exact: true })).toHaveCount(0)
  expect(rejected, '从勾选基础到手填预览都不应出现 422').toEqual([])

  await test.step('本地建议改名后仍可预览同一路线，解除后不再按标题绑定', async () => {
    const description = '调用公开 API 整理数据'
    const renamed = '整理 JSON 中的客户编号'
    await button(page, '一句话描述').click()
    await field(page, '想学什么').fill(description)
    const suggested = await preview(page, null, { matched: 'public-api' })
    await button(page, '编辑建议').click()
    await expect(presets(page)).toHaveValue('public-api')
    await goalTitle(page).fill(renamed)
    const edited = await preview(page, 'public-api')
    expect(edited.plan).toEqual(suggested.plan)
    await expect(result.getByRole('heading', { name: renamed })).toBeVisible()
    await expect(heading(page, '整理 JSON 记录')).toBeVisible()
    await page.reload()
    await expect(presets(page)).toHaveValue('public-api')
    await expect(goalTitle(page)).toHaveValue(renamed)
    await expect(field(page, '原始目标描述')).toContainText(description)
    await button(page, '解除预设绑定').click()
    await expect(button(page, '手动填写')).toHaveAttribute('aria-pressed', 'true')
    await expect(goalTitle(page)).toHaveValue(renamed)
    await expect(field(page, '怎样算完成')).toHaveValue(suggested.goal.criteria)
    await goalTitle(page).fill(description)
    const response = page.waitForResponse(r => r.url() === api + '/goal-previews' && r.request().method() === 'POST')
    await button(page, '预览学习路线').click()
    const detached = await response
    expect(detached.status()).toBe(200)
    expect(detached.request().postDataJSON().template_id).toBeNull()
    await expect(heading(page, '还需要确认一下')).toBeVisible()
    await expect(button(page, '确认目标和路线')).toHaveCount(0)
  })
}

async function graphStudy({ page }: { page: Page }) {
  test.setTimeout(60000)
  await startGoal(page, 'v1-graph')
  const goal = '用 pandas 分析门店销售数据'
  const topic = '布尔索引'
  const missing = '识别与处理缺失值'
  const numeric = '整理金额列的数据类型'
  const conditions = '组合筛选条件'
  const record = '筛选满 40 元的门店明细'
  const basis = '能写出比较条件，还不会独立核对刚好等于门槛的行。'
  await presets(page).selectOption('sales-analysis')
  const sales = await preview(page, 'sales-analysis')
  const path = ['py.read', 'py.numeric', 'py.missing', 'py.mask', 'py.conditions']
  expect(sales.plan?.stages.flatMap(s => s.steps.map(step => step.topic_id)).filter(id => path.includes(id))).toEqual(path)
  await expect(heading(page, '区分空值、错值和零')).toBeVisible()
  await expect(heading(page, '用布尔索引组合筛选')).toBeVisible()
  const goalId = await confirmGoal(page, goal)
  const readRoute = async (): Promise<Route> => {
    const response = await page.request.get(api + '/goals/' + goalId + '/route', { maxRedirects: 0 })
    expect(response.status()).toBe(200)
    return (await response.json()).data
  }

  await openRecords(page)
  await button(page, '补录线下学习').click()
  await field(page, '学习内容').fill(record)
  await page.getByText('关联目标、知识点或学习材料（选填）').click()
  await field(page, goal).check()
  await field(page, topic).check()
  await button(page, '保存补录').click()
  const entry = page.getByRole('article').filter({ has: heading(page, record) })
  await button(entry, '遇到困难').click()
  // Practice feedback stays local even when knowledge reviews have been authorised.
  await entry.getByRole('radio', { name: '独立操作困难' }).check()
  await field(entry, '困难描述').fill('写成了大于 40，漏掉了金额等于 40 的那一行。')
  await button(entry, '保存困难').click()
  const fromDifficulty = link(entry, '查看相关知识点')
  await expect(fromDifficulty).toHaveAttribute('href', '/knowledge?topic_id=py.mask')
  const before = await readRoute()
  expect(before.stages.flatMap(s => s.steps.map(step => step.topic_id)).filter(id => path.includes(id))).toEqual(path)

  const list = field(page, '知识点列表')
  const chain = field(page, '前置与后续关系')
  const neighbor = (side: '前置' | '后续', name: string) =>
    button(chain.locator('div').filter({ has: page.getByText(side, { exact: true }) }), name)
  const records = page.getByText('引用学习记录（选填）')
  const source = page.getByRole('checkbox', { name: new RegExp(record) })
  async function checkFocus(scope = '') {
    await expect(heading(page, topic)).toBeVisible()
    await expect(field(page, '图谱范围')).toHaveValue(scope)
    expect(new URL(page.url()).searchParams.get('topic_id')).toBe('py.mask')
    await expect(list.getByRole('button', { pressed: true })).toContainText(topic)
    await expect(list.getByRole('button', { name: /运行 Python 脚本/ })).toHaveCount(scope ? 0 : 1)
    await expect(neighbor('前置', missing)).toBeVisible()
    await expect(neighbor('前置', '读取 Excel')).toHaveCount(0)
    await expect(neighbor('后续', conditions)).toBeVisible()
    await expect(heading(page, '我的判断 · 存在困难')).toBeVisible()
    await expect(page.getByText('存在困难 · ' + basis)).toBeVisible()
    await expect(page.getByText(/本人填写 · .* · 引用 1 条记录/)).toBeVisible()
    await expect(link(page, '筛选行 · 单个布尔条件')).toBeVisible()
    await expect(page.locator('p').filter({ has: link(page, goal) })).toContainText('布尔索引 · 待练习')
    await records.click()
    await expect(source).toBeVisible()
  }

  await visit(page, '知识图谱')
  await field(page, '查找知识点').fill(topic)
  await list.getByRole('button', { name: /布尔索引/ }).click()
  await expect(heading(page, topic)).toBeVisible()
  await page.getByLabel('当前掌握程度').selectOption('struggling')
  await field(page, '判断依据').fill(basis)
  await records.click()
  await source.check()
  await button(page, '保存判断').click()
  await expect(page.getByText('存在困难 · ' + basis)).toBeVisible()
  await checkFocus()
  for (const [side, names] of [
    ['前置', [missing, numeric, '读取 Excel']],
    ['后续', [numeric, missing, topic, conditions]],
    ['前置', [topic]],
  ] as const) {
    for (const name of names) {
      await neighbor(side, name).click()
      await expect(heading(page, name)).toBeVisible()
    }
  }

  await link(page, goal).click()
  await expect(heading(page, goal)).toBeVisible()
  await link(page, topic).click()
  await checkFocus(goalId)
  await openRecords(page)
  await fromDifficulty.click()
  await checkFocus()
  expect(await readRoute()).toEqual(before)
}
