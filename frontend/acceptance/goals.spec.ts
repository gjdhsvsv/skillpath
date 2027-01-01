import { expect, test, type Page } from '@playwright/test'
import { home, menu, navigate, signOut } from './navigation'

const origin = 'http://127.0.0.1:5175'
const session = '/api/v1/auth/session'
const chapter = 'https://docs.python.org/zh-cn/3.12/library/pathlib.html#pathlib.Path.glob'
const goalURL = /\/goals\/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i
const titles = ['读取工作表', '统一字段', '合并与核对', '写出与复用']
type Scenario = 'route' | 'draft' | 'expired' | 'logout' | 'minutes' | 'language' | 'conflict' | 'm6-async'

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

async function login(page: Page, scenario: Scenario) {
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  const account = accounts[scenario]
  await page.getByLabel('用户名').fill(account.username)
  const password = page.locator('#password')
  await expect(password).toBeEditable()
  await password.fill(account.password)
  await password.press('Enter')
  await expect(home(page)).toBeVisible()
  await expect(page.getByText('还没有学习目标')).toBeVisible()
}

async function startGoal(page: Page, scenario: Scenario) {
  await login(page, scenario)
  const workspaceVisible = performance.now()
  await home(page).getByRole('link', { name: '新建学习目标', exact: true }).click()
  await expect(page.getByRole('button', { name: '预览学习路线' })).toBeVisible()
  return workspaceVisible
}

async function saveSentence(page: Page, description: string) {
  await page.getByRole('button', { name: '一句话描述' }).click()
  await page.getByLabel('想学什么').fill(description)
  await expect(page.getByText('草稿已保存')).toBeVisible()
  await expect(page).toHaveURL(/[?&]draft=[a-zA-Z0-9_-]+/)
}

async function checkStages(page: Page) {
  const first = page.getByRole('heading', { name: titles[0], exact: true })
  const stages = page.getByRole('list').filter({ has: first })
  await expect(first).toBeVisible()
  await expect(stages.getByRole('heading', { level: 3 })).toHaveText(titles)
  await expect(stages.getByRole('link', { name: 'pathlib · Path.glob' })).toHaveAttribute('href', chapter)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
}

test('390 像素宽的空白工作台可预览、确认月报路线并重开第一节', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const start = await startGoal(page, 'route')
  await page.getByLabel('预设目标').selectOption('excel-monthly')
  await expect(page.getByRole('main')).toContainText('合并 Excel 月报')
  await page.getByRole('button', { name: '预览学习路线' }).click()
  await expect(page.getByRole('link', { name: 'pathlib · Path.glob' })).toBeVisible()
  const previewMs = Math.round(performance.now() - start)
  await checkStages(page)
  console.log(`最快预览（仅自动化路径，单次从空工作台可见到首节链接可见）${previewMs} ms`)
  const before = await page.request.get('/api/v1/workspace')
  expect(before.status()).toBe(200)
  expect((await before.json()).data.goals).toEqual([])

  await page.getByRole('button', { name: '确认目标和路线' }).click()
  const open = page.getByRole('link', { name: '打开第一节' })
  await expect(open).toHaveAttribute('href', chapter)
  await expect(page.getByRole('link', { name: '查看练习素材' })).toHaveAttribute('href', '/exercises')
  await checkStages(page)
  await navigate(page, '学习首页')
  const view = page.getByRole('link', { name: '查看路线' })
  await expect(view).toHaveCount(1)
  await expect(page.getByRole('heading', { name: '合并 Excel 月报' })).toBeVisible()
  await expect(page.getByRole('link', { name: '继续编辑' })).toHaveCount(0)
  await view.click()
  await expect(page).toHaveURL(goalURL)
  await expect(open).toHaveAttribute('href', chapter)
  await page.reload()
  await expect(open).toHaveAttribute('href', chapter)
  await checkStages(page)
})

test('一句话草稿刷新和重登后可恢复，确认放弃后不建目标', async ({ page }) => {
  const description = '我想用 Python 合并三家门店的 Excel 月报，核对明细和总额。'
  await startGoal(page, 'draft')
  await saveSentence(page, description)
  await page.reload()
  const sentence = page.getByLabel('想学什么')
  await expect(sentence).toHaveValue(description)
  await signOut(page)
  await expect(page).toHaveURL(origin + '/login')
  await login(page, 'draft')
  await page.getByRole('link', { name: '继续编辑' }).click()
  await expect(sentence).toHaveValue(description)

  const dialog = page.waitForEvent('dialog').then(async prompt => {
    await prompt.accept()
    return prompt.type()
  })
  const removed = page.waitForResponse(r =>
    r.request().method() === 'DELETE' && new URL(r.url()).pathname.startsWith('/api/v1/drafts/goal/'),
  )
  await page.getByRole('button', { name: '放弃草稿' }).click()
  expect(await dialog).toBe('confirm')
  expect((await removed).status()).toBe(204)
  await page.goto('/workspace')
  await expect(page.getByText('还没有学习目标')).toBeVisible()
  const drafts = await page.request.get('/api/v1/drafts?kind=goal')
  expect(drafts.status()).toBe(200)
  expect((await drafts.json()).data).toEqual([])
  await expect(page.getByRole('link', { name: '继续编辑' })).toHaveCount(0)
})

test('服务端撤销会话后，站内导航清空旧编辑器并要求重登', async ({ page, playwright }) => {
  await startGoal(page, 'expired')
  await saveSentence(page, '合并 Excel 月报，逐行核对门店。')

  // Revoke the same server session in a separate cookie jar. The tab keeps its stale cookie.
  const remote = await playwright.request.newContext({
    baseURL: origin, storageState: await page.context().storageState(),
  })
  try {
    const current = await remote.get(session)
    expect(current.status()).toBe(200)
    const { csrf_token } = (await current.json()).data
    const revoked = await remote.delete(session, {
      headers: { Origin: origin, 'X-CSRF-Token': csrf_token, 'X-SkillPath-Client': 'web' },
    })
    expect(revoked.status()).toBe(204)
  } finally {
    await remote.dispose()
  }
  const expired = page.waitForResponse(r => r.url() === origin + session && r.status() === 401)
  await navigate(page, '学习首页')
  expect((await (await expired).json()).error.code).toBe('SESSION_EXPIRED')
  await expect(page).toHaveURL(origin + '/login')
  await expect(page.getByLabel('用户名')).toBeVisible()
  await expect(page.getByLabel('想学什么')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '退出登录' })).toHaveCount(0)
  await expect(menu(page)).toHaveCount(0)
})

function draftWrite(page: Page) {
  return page.waitForResponse(r =>
    r.request().method() === 'PUT' && r.url().startsWith(origin + '/api/v1/drafts/goal/'),
  )
}

async function enterMinutes(page: Page) {
  await page.getByText('已会内容与选材偏好').click()
  const minutes = page.getByLabel('每次想学多久')
  await minutes.fill('15')
  await expect(minutes).toHaveValue('15')
  return minutes
}

test.describe('目标编辑回归', { tag: '@regression' }, () => {
  test('一句话描述首次输入和再次编辑后立即退出，重登均恢复最后输入', async ({ page }) => {
    await startGoal(page, 'logout')
    await page.getByRole('button', { name: '一句话描述' }).click()
    const sentence = page.getByLabel('想学什么')
    for (const text of ['合并两家门店的 Excel 月报。', '改为合并三家门店的 Excel 月报，并核对合计。']) {
      // Keep exit adjacent to the edit. Waiting for autosave would hide lost changes.
      await sentence.fill(text)
      await signOut(page)
      await expect(page).toHaveURL(origin + '/login')
      await login(page, 'logout')
      const resume = page.getByRole('link', { name: '继续编辑' })
      await expect(resume).toHaveCount(1)
      await resume.click()
      await expect(sentence).toHaveValue(text)
    }
  })

  test('已保存的 15 分钟可以清空，刷新后仍为不限', async ({ page }) => {
    await startGoal(page, 'minutes')
    const initial = draftWrite(page)
    const minutes = await enterMinutes(page)
    const created = await initial
    expect(created.status()).toBe(201)
    expect((await created.json()).data.content.session_min).toBe(15)
    await expect(page).toHaveURL(/[?&]draft=[a-zA-Z0-9_-]+/)

    const update = draftWrite(page)
    await minutes.clear()
    const saved = await update
    expect(saved.status()).toBe(200)
    expect((await saved.json()).data.content.session_min).toBeNull()
    await expect(page.getByText('草稿已保存')).toBeVisible()
    await page.reload()
    await expect(page.getByText('草稿已恢复')).toBeVisible()
    await page.getByText('已会内容与选材偏好').click()
    await expect(minutes).toHaveValue('')
  })

  test('清空时长后仅中文有缺口，先保存目标再放宽语言并确认同一目标的路线', async ({ page }) => {
    await startGoal(page, 'language')
    await page.getByLabel('预设目标').selectOption('excel-monthly')
    const minutes = await enterMinutes(page)
    await minutes.clear()
    const language = page.getByLabel('可用语言')
    await language.selectOption({ label: '仅中文' })
    const preview = page.getByRole('button', { name: '预览学习路线' })
    await preview.click()
    const gap = page.getByRole('region', { name: '路线预览' }).getByText(/有 [1-9]\d* 项缺少合适的材料/)
    await expect(gap).toBeVisible()
    await expect(page.getByRole('button', { name: '确认目标和路线' })).toHaveCount(0)
    await page.getByRole('button', { name: '只保存目标' }).click()
    await expect(page.getByText('已保存目标，路线待确认')).toBeVisible()
    const resume = page.getByRole('link', { name: '继续选材' })
    await expect(resume).toHaveAttribute('href', goalURL)
    await resume.click()
    await expect(page).toHaveURL(goalURL)
    const goalId = page.url().split('/').at(-1)
    await expect(gap).toBeVisible()
    await page.getByText('已会内容与选材偏好').click()
    await expect(minutes).toHaveValue('')
    await expect(language).toHaveValue('zh-CN')

    await language.selectOption({ label: '中英文均可' })
    await preview.click()
    const confirm = page.getByRole('button', { name: '确认路线', exact: true })
    await expect(confirm).toBeVisible()
    await expect(gap).toHaveCount(0)
    await confirm.click()
    await expect(page.getByRole('link', { name: '打开第一节' })).toHaveAttribute('href', chapter)
    const goals = await page.request.get('/api/v1/goals')
    expect(goals.status()).toBe(200)
    expect((await goals.json()).data).toMatchObject([{
      id: goalId, state: 'active', options: { language: 'any', session_min: null },
    }])
  })

  test('两个窗口编辑同一草稿，旧窗口保留本地输入且不能覆盖新版', async ({ page, context }) => {
    const first = '合并门店的 Excel 月报。'
    const latest = '合并门店的 Excel 月报，核对每家门店的行数。'
    const local = '合并门店的 Excel 月报，先统一列名。'
    await startGoal(page, 'conflict')
    await saveSentence(page, first)
    const other = await context.newPage()
    await other.goto(page.url())
    const stale = other.getByLabel('想学什么')
    await expect(stale).toHaveValue(first)

    const update = draftWrite(page)
    await page.getByLabel('想学什么').fill(latest)
    expect((await update).status()).toBe(200)
    await expect(page.getByText('草稿已保存')).toBeVisible()
    const attempt = draftWrite(other)
    await stale.fill(local)
    const rejected = await attempt
    expect(rejected.status()).toBe(412)
    expect((await rejected.json()).error.code).toBe('VERSION_MISMATCH')
    await expect(other.getByRole('alert')).toContainText(/另一个窗口|新版本/)
    await expect(stale).toHaveValue(local)
    await expect(other.getByRole('button', { name: '预览学习路线' })).toBeDisabled()
    await page.reload()
    await expect(page.getByLabel('想学什么')).toHaveValue(latest)
  })

  test('异步整理只提交一次，等待时能预览，采纳后保留原话供补全验收条件', async ({ page }) => {
    const endpoint = origin + '/api/v1/analyses'
    const description = '想用 Python 合并 Excel 月报，新增第三家应为五行，合计235。'
    let posts = 0
    // Only the loopback test server is allowed. Its parser is a fixed in-memory fixture.
    await page.route(endpoint + '**', route => {
      if (route.request().method() === 'POST') posts++
      return route.continue()
    })
    await startGoal(page, 'm6-async')
    await saveSentence(page, description)
    await page.getByText('AI 整理目标与授权').click()
    await page.getByRole('checkbox', { name: '启用外部 AI' }).check()
    await page.getByRole('checkbox', { name: '允许解析当前目标描述' }).check()
    await page.getByRole('button', { name: '保存授权设置' }).click()
    const submission = page.waitForResponse(r => r.url() === endpoint && r.request().method() === 'POST')
    await page.getByRole('button', { name: '请 AI 整理', exact: true }).click()
    const response = await submission
    expect(response.status()).toBe(202)
    expect(response.request().headers().prefer).toBe('respond-async')
    expect(response.request().headers()['if-match']).toBeTruthy()
    const { data } = await response.json()
    expect(data.status).toBe('pending')
    const completed = page.waitForResponse(r => r.url() === endpoint + '/' + data.analysis_id &&
      r.request().method() === 'GET' && r.status() === 200)
    await expect(page.getByText(/正在后台整理/)).toBeVisible()
    await page.getByRole('button', { name: '预览学习路线' }).click()
    await expect(page.getByRole('button', { name: '编辑建议' })).toBeVisible()
    await completed
    await expect(page.getByRole('region', { name: 'AI 建议' })).toContainText('怎么核对结果？')
    await page.getByRole('button', { name: '采用并编辑' }).click()
    const original = page.getByRole('complementary', { name: '原始目标描述' })
    await expect(original).toContainText(description)
    await page.getByLabel('怎样算完成').fill('核对五行和合计235。')
    await expect(page.getByText('草稿已保存', { exact: true })).toBeVisible()
    await page.reload()
    await expect(original).toContainText(description)
    await expect(page.getByLabel('怎样算完成')).toHaveValue('核对五行和合计235。')
    expect(posts).toBe(1)
  })

  test('目标授权显示实际模型和额度提示，勾选、预览和保存均不触发解析', async ({ page }) => {
    const scope = { purpose: 'goal_parse', category: 'goal_draft' }
    const writes: unknown[] = []
    let attempts = 0
    await page.route(origin + '/api/v1/me/consents', route => {
      const request = route.request()
      if (request.method() === 'PUT') writes.push(request.postDataJSON())
      const saved = writes.length > 0
      return route.fulfill({
        headers: { ETag: `"consent-${writes.length}"` },
        json: {
          trace_id: 'local-consent',
          data: {
            available: true, provider_name: '同济大学人工智能服务平台', model: 'Qwen4-35B-A3B',
            auth_rev: writes.length, ai_enabled: saved, items: [{ ...scope, allowed: saved }],
          },
        },
      })
    })
    await page.route(origin + '/api/v1/analyses**', route => {
      attempts++
      return route.abort()
    })

    // This account has no formal goals. Consent changes stay in this page's mock.
    await startGoal(page, 'minutes')
    await saveSentence(page, '我想用 Python 合并门店的 Excel 月报。')
    await page.getByText('AI 整理目标与授权').click()
    await expect(page.getByText(/Qwen4-35B-A3B.*消耗额度/)).toBeVisible()
    await expect(page.locator('main')).not.toContainText(/同济|校内|tongji/i)
    const enabled = page.getByRole('checkbox', { name: '启用外部 AI' })
    const allowed = page.getByRole('checkbox', { name: '允许解析当前目标描述' })
    const save = page.getByRole('button', { name: '保存授权设置' })
    const parse = page.getByRole('button', { name: '请 AI 整理', exact: true })
    await expect(enabled).not.toBeChecked()
    await expect(allowed).not.toBeChecked()
    await enabled.check()
    await expect(allowed).not.toBeChecked()
    await expect(parse).toHaveCount(0)
    await allowed.check()
    await expect(save).toBeEnabled()
    await expect(parse).toHaveCount(0)
    await page.getByRole('button', { name: '预览学习路线' }).click()
    await expect(page.getByRole('button', { name: '编辑建议' })).toBeVisible()
    expect(writes).toHaveLength(0)
    expect(attempts).toBe(0)

    await save.click()
    await expect(parse).toBeEnabled()
    expect(writes).toEqual([{ ai_enabled: true, items: [{ ...scope, allowed: true }] }])
    await allowed.uncheck()
    await expect(save).toBeEnabled()
    await expect(parse).toHaveCount(0)
    expect(writes).toHaveLength(1)
    expect(attempts).toBe(0)

    // A rule-based candidate can omit details too. Check the original survives an edit and reload.
    await page.getByRole('button', { name: '编辑建议' }).click()
    const original = page.getByRole('complementary', { name: '原始目标描述' })
    await expect(original).toContainText('我想用 Python 合并门店的 Excel 月报。')
    await page.getByLabel('怎样算完成').fill('新增第三家，核对五行和合计235。')
    await expect(page.getByText('草稿已保存', { exact: true })).toBeVisible()
    await page.reload()
    await expect(original).toContainText('我想用 Python 合并门店的 Excel 月报。')
    await expect(page.getByLabel('怎样算完成')).toHaveValue('新增第三家，核对五行和合计235。')
    expect(attempts).toBe(0)
  })
})
