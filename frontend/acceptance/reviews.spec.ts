import { randomUUID } from 'node:crypto'
import { expect, test, type Locator, type Page, type Request } from '@playwright/test'
import type { Workspace } from '../src/api'
import type { Calendar } from '../src/calendar'
import type { Consents } from '../src/learning'
import type { Attempt, Difficulty, Entry, Feedback } from '../src/study'
import { currentStudy, home, navigate, openRecords, sharedFragments, visit } from './navigation'

const origin = 'http://127.0.0.1:5175'
const api = origin + '/api/v1'
const consents = '/me/consents'
const question = '筛选金额和门店时，两个条件分别需要加括号吗？'
type Scenario = 'm5-off' | 'm5-unsaved' | 'm5-retry' | 'm5-retry-local' | 'm5-accept' | 'm5-reject' |
  'm5-cancel' | 'm5-withdraw' | 'm5-timeout' | 'm5-filter'
type Report = Difficulty & { version: number }
type Suggestion = { possible_cause: string; next_action: string; check: string }
type Job = {
  id: string
  status: string
  version: number
  source_id: string
  source_version: number
  error_code: string | null
  result: Suggestion | null
  decision: 'accept' | 'reject' | null
  chosen_action: string | null
}

if (process.env.SP_BROWSER_TEST !== '1' || !process.env.SP_BROWSER_USERS) {
  throw new Error('请使用 backend/tests/browser_run.py --reviews 创建临时测试账号。')
}
const accounts: Record<Scenario, { username: string; password: string }> =
  JSON.parse(process.env.SP_BROWSER_USERS)

test.use({ serviceWorkers: 'block' })
test.beforeEach(async ({ context, baseURL }) => {
  expect(baseURL).toBe(origin)
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || url.pathname.startsWith('/api/v1/analyses')) return route.abort()
    return route.continue()
  })
})

const button = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true })
const card = (page: Page, issue: Report) => page.getByRole('article', { name: issue.title + '的困难' })
  .filter({ hasText: issue.description })
const jobPath = (issue: Report) => '/jobs/' + issue.job_id

async function read<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(api + path, { maxRedirects: 0 })
  expect(response.status(), 'GET ' + path).toBe(200)
  return (await response.json()).data
}

async function submit<T>(page: Page, name: string, path: string, status = 200, method = 'POST'): Promise<T> {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === method && r.url() === api + path),
    button(page, name).click(),
  ])
  expect(response.status(), method + ' ' + path).toBe(status)
  const headers = response.request().headers()
  expect(Boolean(headers['x-csrf-token'])).toBe(true)
  if (method !== 'PUT') expect(headers['idempotency-key']).toBeTruthy()
  if (method !== 'POST') expect(headers['if-match']).toBeTruthy()
  if (path === consents) {
    expect(response.request().postDataJSON().items).toEqual([
      expect.objectContaining({ purpose: 'difficulty_review', category: 'difficulty' }),
    ])
  }
  return (await response.json()).data
}

async function begin(page: Page, scenario: Scenario) {
  await page.goto('/workspace')
  await expect(page).toHaveURL(origin + '/login')
  await page.getByLabel('用户名', { exact: true }).fill(accounts[scenario].username)
  await page.getByLabel('密码', { exact: true }).fill(accounts[scenario].password)
  await button(page, '登录').click()
  await expect(home(page)).toBeVisible()
  const session = await submit<Attempt>(page, '开始学习', '/study-sessions', 201)
  expect(session.title).toBe('筛选数据')
  await button(page, '遇到困难').click()
  return session
}

function permissions(enabled: boolean, allowed: boolean) {
  return {
    available: false, review_available: true, ai_enabled: enabled,
    items: [
      { purpose: 'goal_parse', category: 'goal_draft', allowed: false },
      { purpose: 'difficulty_review', category: 'difficulty', allowed },
    ],
  }
}

async function openPermissions(page: Page) {
  const master = page.getByRole('checkbox', { name: '启用 AI 辅助' })
  const review = page.getByRole('checkbox', { name: '允许分析知识困难' })
  if (!await master.isVisible()) await page.getByText('AI 困难建议与授权', { exact: true }).click()
  return { master, review }
}

async function authorize(page: Page, enabled = true, allowed = enabled) {
  const { master, review } = await openPermissions(page)
  await master.setChecked(enabled)
  if (enabled) await review.setChecked(allowed)
  const saved = await submit<Consents>(page, '保存困难授权', consents, 200, 'PUT')
  expect(saved).toMatchObject(permissions(enabled, allowed))
  await expect(page.getByText('授权设置已保存。', { exact: true })).toBeVisible()
  return saved
}

async function report(page: Page, description = question, expected: Partial<Feedback> = {}) {
  const category = expected.category ?? 'knowledge'
  await page.getByRole('radio', { name: category === 'environment' ? '设备不方便' : '知识没弄懂' }).check()
  await page.getByLabel('困难描述', { exact: true }).fill(description)
  const [request, issue] = await Promise.all([
    page.waitForRequest(r => r.method() === 'POST' && r.url() === api + '/difficulties'),
    submit<Report>(page, '保存困难', '/difficulties', 201),
  ])
  expect(request.postDataJSON()).toMatchObject({ description, category, ...expected })
  expect(issue).toMatchObject({ state: 'open', description, category })
  await expect(page.getByLabel('困难描述', { exact: true })).toHaveCount(0)
  await expect(card(page, issue)).toBeVisible()
  return issue
}

async function enqueue(page: Page, scenario: Scenario) {
  const session = await begin(page, scenario)
  const saved = await authorize(page)
  const issue = await report(page, question, { review_auth_rev: saved.auth_rev })
  expect(issue.session_id).toBe(session.id)
  expect(issue.job_id).toBeTruthy()
  expect(await read<Job>(page, jobPath(issue))).toMatchObject({
    id: issue.job_id, status: 'queued', source_id: issue.id, source_version: issue.source_version,
    decision: null, result: null,
  })
  await expect(card(page, issue)).toContainText('正在等待后台建议')
  return issue
}

async function savePartial(page: Page, sessionId: string) {
  await button(currentStudy(page), '结束学习').click()
  await button(page, '部分完成').click()
  const record = await submit<Entry>(page, '保存记录', '/study-sessions/' + sessionId + '/finish', 201)
  expect(record).toMatchObject({ session_id: sessionId, result: 'partial' })
  await expect(page.getByRole('region', { name: '下一步' })).toContainText(record.title)
  return record
}

async function finish(page: Page, issue: Report) {
  const record = await savePartial(page, issue.session_id)
  expect(await read<Report>(page, '/difficulties/' + issue.id)).toMatchObject({
    record_id: record.id, job_id: issue.job_id, source_version: issue.source_version, version: issue.version + 1,
  })
  return record
}

async function learningFacts(page: Page) {
  const { goals } = await read<Workspace>(page, '/workspace')
  const { items } = await read<{ items: Entry[] }>(page, '/records')
  const { current } = await read<Calendar>(page, '/calendar')
  expect(current?.status).toBe('current')
  return { goals, records: items, plan: current }
}

// Drive one real queue claim, independently of when the UI polls. Only the
// temporary reviews app exposes this loopback control and injects a local reply.
async function runWorker(page: Page, issue: Report, calls = 1, advanced = true) {
  const { csrf_token } = await read<{ csrf_token: string }>(page, '/auth/session')
  const response = await page.request.post(origin + '/_test/reviews/' + issue.job_id, {
    headers: { Origin: origin, 'X-CSRF-Token': csrf_token, 'Idempotency-Key': randomUUID() },
    maxRedirects: 0,
  })
  expect(response.status()).toBe(200)
  const { data } = await response.json()
  expect(data).toEqual({ calls, advanced })
  return read<Job>(page, jobPath(issue))
}

async function showSuggestion(page: Page, issue: Report) {
  const job = await runWorker(page, issue)
  expect(job).toMatchObject({ id: issue.job_id, status: 'succeeded', decision: null, error_code: null })
  expect(job.result).not.toBeNull()
  const suggestion = job.result!
  const panel = card(page, issue)
  await button(panel, '查看 AI 建议').click({ timeout: 10000 })
  await expect(panel).toContainText(suggestion.possible_cause)
  await expect(panel).toContainText(suggestion.check)
  await expect(panel.getByLabel('建议的下一步')).toHaveValue(suggestion.next_action)
  return job
}

async function checkFallback(page: Page, issue: Report) {
  const panel = card(page, issue)
  await expect(panel).toContainText(issue.description)
  await expect(panel).toContainText(issue.advice!)
  await expect(panel.getByLabel('建议的下一步')).toHaveCount(0)
  const options = await sharedFragments(page, 15)
  expect(options.items).toContainEqual(expect.objectContaining({
    task_id: issue.task_id, recommendation_id: issue.id, estimated_min: 12,
  }))
  await expect(button(page, '开始复习')).toBeVisible()
}

test('困难分析默认关闭，保存问题和学习记录后仍有本机复习建议', async ({ page }) => {
  await begin(page, 'm5-off')
  const { master, review } = await openPermissions(page)
  await expect(master).not.toBeChecked()
  await expect(review).not.toBeChecked()
  expect(await read(page, consents)).toMatchObject(permissions(false, false))
  const issue = await report(page)
  expect(issue.job_id).toBeNull()
  await finish(page, issue)
  await expect(button(card(page, issue), '查看 AI 建议')).toHaveCount(0)
  await checkFallback(page, issue)
})

test('未保存的取消勾选在切换困难类型后仍有效，工作台和记录页都只在本机保存', async ({ page }) => {
  await begin(page, 'm5-unsaved')
  const saved = await authorize(page)
  const { review } = await openPermissions(page)
  await expect(review).toBeChecked()
  const extraWrites: string[] = []
  page.on('request', request => {
    if (request.method() === 'PUT' && request.url() === api + consents) extraWrites.push('授权')
    if (request.method() === 'POST' && request.url() === api + '/analyses') extraWrites.push('分析')
  })
  await review.uncheck()
  await expect(button(page, '保存困难授权')).toBeEnabled()
  await page.getByRole('radio', { name: '设备不方便' }).check()
  await page.getByRole('radio', { name: '知识没弄懂' }).check()
  const restored = await openPermissions(page)
  await expect(restored.review).toBeVisible()
  await expect(restored.review).not.toBeChecked()
  await expect(button(page, '保存困难授权')).toBeEnabled()
  const description = page.getByLabel('困难描述', { exact: true })
  await description.fill(question)
  await button(page, '遇到困难').click()
  await expect(description).toBeHidden()
  await button(page, '遇到困难').click()
  await expect(description).toHaveValue(question)
  await expect(restored.review).toBeVisible()
  await expect(restored.review).not.toBeChecked()
  await expect(page.getByText('本次只在本机保存困难。')).toBeVisible()
  const issue = await report(page, question, { review_auth_rev: 0 })
  expect(issue.job_id).toBeNull()
  expect(await read(page, consents)).toEqual(saved)
  await expect(button(card(page, issue), '查看 AI 建议')).toHaveCount(0)
  await checkFallback(page, issue)

  const record = await finish(page, issue)
  await openRecords(page)
  await expect(page.getByRole('heading', { name: '学习记录', level: 1 })).toBeVisible()
  const settings = await openPermissions(page)
  await expect(settings.review).toBeChecked()
  await settings.review.uncheck()
  await expect(button(page, '保存困难授权')).toBeEnabled()
  const entry = page.getByRole('article').filter({
    has: page.getByRole('heading', { name: record.title, level: 2, exact: true }),
  })
  await button(entry, '遇到困难').click()
  await expect(entry).toContainText('本次仅在本机保存')
  await expect(page.getByText('AI 困难建议与授权', { exact: true })).toHaveCount(1)
  await expect(entry.getByLabel('允许分析知识困难')).toHaveCount(0)
  const followup = await report(page, '筛选空白行时还需要判断金额吗？', {
    review_auth_rev: 0, record_id: record.id,
  })
  expect(followup).toMatchObject({ record_id: record.id, job_id: null })
  await expect(card(page, followup)).toContainText(followup.advice!)
  await expect(settings.review).not.toBeChecked()
  await test.step('记录页保存困难的响应断线，只能从原表单按本机授权重试一次', async () => {
    const text = '如何排除金额为空但门店名称有效的行？'
    const path = api + '/difficulties'
    const reports = async () => (await read<{ items: Report[] }>(page, '/difficulties?record_id=' + record.id)).items
    const before = await reports()
    await button(entry, '遇到困难').click()
    await expect(entry).toContainText('本次仅在本机保存')
    const input = entry.getByLabel('困难描述', { exact: true })
    await input.fill(text)
    // Commit to the local test API, then drop the response. A fresh key would insert a second report.
    let status = 0
    await page.route(path, async route => {
      status = (await route.fetch({ maxRedirects: 0 })).status()
      await route.abort('internetdisconnected')
    }, { times: 1 })
    const send = button(entry, '保存困难')
    const [first] = await Promise.all([
      page.waitForEvent('requestfailed', r => r.method() === 'POST' && r.url() === path),
      send.click(),
    ])
    expect(status).toBe(201)
    const key = first.headers()['idempotency-key']
    expect(key).toBeTruthy()
    expect(first.postDataJSON()).toMatchObject({
      record_id: record.id, category: 'knowledge', description: text, review_auth_rev: 0,
    })
    await expect(entry.getByRole('alert')).toContainText('暂时连不上学习服务')
    await expect(input).toHaveValue(text)
    await expect(send).toBeEnabled()
    await expect(page.getByRole('button', { name: /^(?:重试)?保存困难$/ })).toHaveCount(1)
    await expect(button(page, '放弃反馈')).toHaveCount(0)
    const committed = await reports()
    expect(committed).toHaveLength(before.length + 1)
    const added = committed.filter(d => d.description === text)
    expect(added).toMatchObject([{ record_id: record.id, job_id: null }])
    const [retry] = await Promise.all([
      page.waitForResponse(r => r.request().method() === 'POST' && r.url() === path),
      send.click(),
    ])
    expect(retry.status()).toBe(201)
    expect(retry.request().headers()['idempotency-key']).toBe(key)
    expect(retry.request().postDataJSON()).toEqual(first.postDataJSON())
    expect(retry.headers()['idempotency-replayed']).toBe('true')
    expect((await retry.json()).data).toEqual(added[0])
    await expect(input).toHaveCount(0)
    await expect(card(page, added[0])).toBeVisible()
    await expect(settings.review).not.toBeChecked()
    expect(await reports()).toEqual(committed)
  })
  expect(await read(page, consents)).toEqual(saved)
  expect(extraWrites).toEqual([])
})

test('读取授权失联且首次保存响应丢失，重读授权后仍按原键和零版本重试一次', async ({ page }) => {
  const session = await begin(page, 'm5-retry')
  const saved = await authorize(page)
  await button(page, '取消').click()
  // The next form cannot read the existing grant when it opens.
  await page.route(api + consents, route => route.abort('internetdisconnected'), { times: 1 })
  await button(page, '遇到困难').click()
  await expect(button(page, '重读授权')).toBeVisible()
  const field = page.getByLabel('困难描述', { exact: true })
  await field.fill(question)
  const path = api + '/difficulties'
  const reports = () => read<{ items: Report[] }>(page, '/difficulties?session_id=' + session.id)
  let committedStatus = 0
  await page.route(path, async route => {
    // Let the local API commit and lose only the reply to this browser.
    const response = await route.fetch({ maxRedirects: 0 })
    committedStatus = response.status()
    await route.abort('internetdisconnected')
  }, { times: 1 })
  const [first] = await Promise.all([
    page.waitForEvent('requestfailed', r => r.method() === 'POST' && r.url() === path),
    button(page, '保存困难').click(),
  ])
  expect(committedStatus).toBe(201)
  const key = first.headers()['idempotency-key']
  expect(key).toBeTruthy()
  expect(first.postDataJSON()).toMatchObject({
    session_id: session.id, category: 'knowledge', description: question, review_auth_rev: 0,
  })
  const before = await reports()
  expect(before.items).toHaveLength(1)
  expect(before.items[0]).toMatchObject({ description: question, job_id: null })
  await expect(field).toHaveValue(question)
  const [reread] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'GET' && r.url() === api + consents),
    button(page, '重读授权').click(),
  ])
  expect((await reread.json()).data).toEqual(saved)
  await expect((await openPermissions(page)).review).toBeChecked()
  await expect(field).toHaveValue(question)
  const [retry] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && r.url() === path),
    button(page, '保存困难').click(),
  ])
  expect(retry.request().headers()['idempotency-key']).toBe(key)
  expect(retry.request().postDataJSON()).toEqual(first.postDataJSON())
  expect(retry.status()).toBe(201)
  expect(retry.headers()['idempotency-replayed']).toBe('true')
  expect((await retry.json()).data).toEqual(before.items[0])
  await expect(field).toHaveCount(0)
  await expect(card(page, before.items[0])).toBeVisible()
  expect(await reports()).toEqual(before)
  await checkFallback(page, before.items[0])
})

test('发出反馈前断网，取消勾选未保存就结束学习，工作台重试保留原键并改用零版本', async ({ page }) => {
  const session = await begin(page, 'm5-retry-local')
  const saved = await authorize(page)
  expect(saved.auth_rev).toBeGreaterThan(0)
  const field = page.getByLabel('困难描述', { exact: true })
  await field.fill(question)
  const path = api + '/difficulties'
  const reports = () => read<{ items: Report[] }>(page, '/difficulties?session_id=' + session.id)
  // Abort before forwarding the request. No server-side report exists to replay.
  await page.route(path, route => route.abort('internetdisconnected'), { times: 1 })
  const [first] = await Promise.all([
    page.waitForEvent('requestfailed', r => r.method() === 'POST' && r.url() === path),
    button(page, '保存困难').click(),
  ])
  const key = first.headers()['idempotency-key']
  expect(key).toBeTruthy()
  expect(first.postDataJSON()).toMatchObject({
    session_id: session.id, category: 'knowledge', description: question, review_auth_rev: saved.auth_rev,
  })
  await expect(page.getByRole('alert')).toContainText('暂时连不上学习服务')
  await expect(field).toHaveValue(question)
  const { review } = await openPermissions(page)
  await expect(review).toBeChecked()
  await review.uncheck()
  await expect(button(page, '保存困难授权')).toBeEnabled()
  const record = await savePartial(page, session.id)
  await expect(page.getByText(question, { exact: true })).toBeVisible()
  expect((await reports()).items).toHaveLength(0)
  const [retry, issue] = await Promise.all([
    page.waitForRequest(r => r.method() === 'POST' && r.url() === path),
    submit<Report>(page, '重试保存困难', '/difficulties', 201),
  ])
  expect(retry.headers()['idempotency-key']).toBe(key)
  expect(retry.postDataJSON()).toEqual({ ...first.postDataJSON(), review_auth_rev: 0 })
  expect(issue).toMatchObject({
    session_id: session.id, record_id: record.id, description: question, job_id: null,
  })
  await expect(button(page, '重试保存困难')).toHaveCount(0)
  expect((await reports()).items).toEqual([issue])
  expect(await read(page, consents)).toEqual(saved)
  await checkFallback(page, issue)

  await test.step('记录页断网后从首页重试，响应返回前切回记录页不能重复保存', async () => {
    await openRecords(page)
    const settings = await openPermissions(page)
    await expect(settings.review).toBeChecked()
    await settings.review.uncheck()
    const entry = page.getByRole('article').filter({
      has: page.getByRole('heading', { name: record.title, level: 2, exact: true }),
    })
    const edit = button(entry, '遇到困难')
    const send = button(entry, '保存困难')
    const input = entry.getByLabel('困难描述', { exact: true })
    const text = '筛选时怎样保留金额为零的行？'
    await edit.click()
    await expect(entry).toContainText('本次仅在本机保存')
    await input.fill(text)
    const writes: string[] = []
    page.on('request', request => {
      if (request.url() === path && request.method() === 'POST') writes.push(request.headers()['idempotency-key'])
    })
    await page.route(path, route => route.abort('internetdisconnected'), { times: 1 })
    const [failed] = await Promise.all([
      page.waitForEvent('requestfailed', r => r.method() === 'POST' && r.url() === path),
      send.click(),
    ])
    await expect(entry.getByRole('alert')).toContainText('暂时连不上学习服务')
    const originalKey = failed.headers()['idempotency-key']
    expect(originalKey).toBeTruthy()
    expect(failed.postDataJSON()).toMatchObject({
      record_id: record.id, description: text, category: 'knowledge', review_auth_rev: 0,
    })
    expect((await reports()).items).toEqual([issue])
    await navigate(page, '学习首页')
    await expect(home(page)).toBeVisible()
    await expect(page.getByText(text, { exact: true })).toBeVisible()

    // The local API commits before the records page reloads. Hold only the browser's POST response.
    let release!: () => void
    const hold = new Promise<void>(resolve => { release = resolve })
    let committed = 0
    await page.route(path, async route => {
      const response = await route.fetch({ maxRedirects: 0 })
      committed = response.status()
      await hold
      await route.fulfill({ response })
    }, { times: 1 })
    let pending: Request
    try {
      [pending] = await Promise.all([
        page.waitForRequest(r => r.method() === 'POST' && r.url() === path),
        button(page, '重试保存困难').click(),
      ])
      expect(pending.headers()['idempotency-key']).toBe(originalKey)
      expect(pending.postDataJSON()).toEqual(failed.postDataJSON())
      await expect.poll(() => committed).toBe(201)
      await visit(page, '学习记录')
      await expect(page).toHaveURL('/records')
      await expect(input).toHaveValue(text)
      await expect(input).toBeDisabled()
      await expect(send).toBeDisabled()
      await expect(button(page, '重试保存困难')).toHaveCount(0)
    } finally {
      release()
    }
    const reply = await pending.response()
    expect(reply?.status()).toBe(201)
    expect(reply!.headers()['idempotency-replayed']).not.toBe('true')
    const added: Report = (await reply!.json()).data
    expect(added).toMatchObject({ record_id: record.id, session_id: session.id, description: text, job_id: null })
    await expect(edit).toHaveAttribute('aria-expanded', 'false')
    await expect(input).toHaveCount(0)
    await expect(entry.getByText(text, { exact: true })).toHaveCount(1)
    await expect(card(page, added)).toBeVisible()
    await edit.click()
    await expect(input).toBeEditable()
    await expect(input).toHaveValue('')
    await button(entry, '取消').click()
    expect(writes).toEqual([originalKey, originalKey])
    const after = (await reports()).items
    expect(after).toHaveLength(2)
    expect(after).toEqual(expect.arrayContaining([issue, added]))
    expect(await read(page, consents)).toEqual(saved)
  })
})

test('排队时补关联记录，查看建议并编辑采用，学习事实保持不变', async ({ page }) => {
  const issue = await enqueue(page, 'm5-accept')
  await finish(page, issue)
  const before = await learningFacts(page)
  const job = await showSuggestion(page, issue)
  const edited = '先用一行金额为零的数据分别验证两个条件。'
  const panel = card(page, issue)
  await panel.getByLabel('建议的下一步').fill(edited)
  const accepted = await submit<Job>(page, '采用建议', jobPath(issue) + '/decisions')
  expect(accepted).toMatchObject({
    id: job.id, version: job.version + 1, decision: 'accept', chosen_action: edited, result: null,
  })
  await expect(panel).toContainText(edited)
  await expect(panel.getByLabel('建议的下一步')).toHaveCount(0)
  expect(await read(page, jobPath(issue))).toEqual(accepted)
  expect(await learningFacts(page)).toEqual(before)
  const resolved = await submit<Report>(page, '标记解决', '/difficulties/' + issue.id, 200, 'PATCH')
  expect(resolved).toMatchObject({ state: 'resolved', source_version: issue.source_version + 1, job_id: null })
  await expect(panel).toHaveCount(0)
  expect(await read(page, jobPath(issue))).toMatchObject({ status: 'stale', result: null, chosen_action: null })
})

test('拒绝建议后刷新，原问题和本机复习保留，候选不再出现', async ({ page }) => {
  const issue = await enqueue(page, 'm5-reject')
  const before = await learningFacts(page)
  const job = await showSuggestion(page, issue)
  const rejected = await submit<Job>(page, '拒绝建议', jobPath(issue) + '/decisions')
  expect(rejected).toMatchObject({
    id: job.id, version: job.version + 1, decision: 'reject', chosen_action: null, result: null,
  })
  await expect(card(page, issue)).toContainText('已拒绝建议')
  await expect(card(page, issue)).not.toContainText(job.result!.possible_cause)
  await page.reload()
  await expect(card(page, issue)).toContainText('已拒绝建议')
  await checkFallback(page, issue)
  await expect(button(card(page, issue), '查看 AI 建议')).toHaveCount(0)
  expect(await read(page, jobPath(issue))).toEqual(rejected)
  expect(await learningFacts(page)).toEqual(before)
})

test('排队后关总开关，旧作业不发送，重新同意只处理新问题', async ({ page }) => {
  const issue = await enqueue(page, 'm5-cancel')
  await button(page, '遇到困难').click()
  await authorize(page, false)
  expect(await runWorker(page, issue, 0)).toMatchObject({ status: 'cancelled', result: null })
  await expect(card(page, issue)).toContainText('这次分析已失效')
  const { master, review } = await openPermissions(page)
  await master.check()
  await expect(review).not.toBeChecked()
  await authorize(page)
  expect(await runWorker(page, issue, 0, false)).toMatchObject({ status: 'cancelled', result: null })
  const newer = await report(page, '为什么合并两个筛选条件时只留下一个门店？')
  expect(newer.job_id).toBeTruthy()
  expect(newer.job_id).not.toBe(issue.job_id)
  await showSuggestion(page, newer)
  await expect(button(card(page, issue), '查看 AI 建议')).toHaveCount(0)
  await expect(card(page, issue)).toContainText(issue.advice!)
})

test('同一登录的另一标签页撤回困难授权，已展开的候选消失，仍可按规则复习', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const issue = await enqueue(page, 'm5-withdraw')
  const other = await page.context().newPage()
  await other.goto('/records')
  await expect((await openPermissions(other)).review).toBeChecked()
  await page.bringToFront()
  const job = await showSuggestion(page, issue)
  // Keep the original tab open and do not reload to trigger the invalidation.
  await authorize(other, true, false)
  const panel = card(page, issue)
  await expect(panel).toContainText('这次分析已失效')
  await expect(panel.getByLabel('建议的下一步')).toHaveCount(0)
  await expect(panel).not.toContainText(job.result!.possible_cause)
  await expect(button(panel, '采用建议')).toHaveCount(0)
  expect(await read(page, jobPath(issue))).toMatchObject({ status: 'cancelled', result: null, decision: null })
  await other.close()
  await page.reload()
  await expect(panel).toContainText('这次分析已失效')
  await checkFallback(page, issue)
  await expect(button(panel, '查看 AI 建议')).toHaveCount(0)
  expect(await read(page, consents)).toMatchObject(permissions(true, false))
})

test('已同意分析也只保存设备困难、空描述和带隐私提示的反馈，不入队', async ({ page }) => {
  const session = await begin(page, 'm5-filter')
  await authorize(page)
  const blank = await report(page, '')
  await expect(card(page, blank)).toContainText(blank.advice!)
  await button(page, '遇到困难').click()
  const equipment = await report(page, '手边没有可以打开表格的电脑。', { category: 'environment', review_auth_rev: 0 })
  await expect(card(page, equipment)).toContainText(equipment.advice!)
  await button(page, '遇到困难').click()
  await page.getByRole('radio', { name: '知识没弄懂' }).check()
  // Wait for the saved permission, so an uninitialised form cannot mask a missed privacy filter.
  await expect((await openPermissions(page)).review).toBeChecked()
  const sensitive = await report(page, '表中有账号列，筛选时怎样排除这一列？')
  await expect(card(page, sensitive)).toContainText(sensitive.advice!)
  const saved = await read<{ items: Report[] }>(page, '/difficulties?session_id=' + session.id)
  expect(saved.items).toHaveLength(3)
  for (const issue of [blank, equipment, sensitive]) {
    expect(issue.job_id).toBeNull()
    expect(saved.items).toContainEqual(issue)
  }
  await expect(button(page, '查看 AI 建议')).toHaveCount(0)
})

test('模拟发送超时后作业待核对，再推进也不重发，学习照常结算', async ({ page }) => {
  const issue = await enqueue(page, 'm5-timeout')
  await button(card(page, issue), '查看 AI 建议').click()
  const uncertain = await runWorker(page, issue)
  expect(uncertain).toMatchObject({ status: 'needs_review', error_code: 'AI_TIMEOUT', result: null })
  await expect(card(page, issue)).toContainText('已停止重试', { timeout: 10000 })
  expect(await runWorker(page, issue, 0, false)).toEqual(uncertain)
  await finish(page, issue)
  await checkFallback(page, issue)
  await expect(button(card(page, issue), '查看 AI 建议')).toHaveCount(0)
  expect(await read(page, jobPath(issue))).toEqual(uncertain)
})
