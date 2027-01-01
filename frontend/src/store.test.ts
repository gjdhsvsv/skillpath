import { beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { effectScope, reactive } from 'vue'
import { api, type Session, type Workspace } from './api'
import { learning, optionsOf, type Form } from './learning'
import { useAccount } from './store'
import { useGoalDraft } from './useGoalDraft'

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {} }),
  useRouter: () => ({ replace: vi.fn() }),
  onBeforeRouteLeave: vi.fn(),
}))

const current: Session = {
  account: { id: 'first', username: 'first', role: 'learner' },
  csrf_token: 'session-token',
}
const second: Session = {
  account: { id: 'second', username: 'second', role: 'learner' },
  csrf_token: 'next-token',
}
const empty: Workspace = {
  account_id: 'second', goals: [], recent: null,
  study: { week_start: '2026-12-21', duration_sec: 0, record_count: 0, tasks: [], sessions: [], difficulties: [] },
}

beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
})

function signedIn() {
  const store = useAccount()
  store.session = second
  store.workspace = empty
  return store
}

async function editDraft() {
  const store = signedIn()
  const scope = effectScope()
  vi.useFakeTimers()
  onTestFinished(() => {
    scope.stop()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })
  const form = reactive<Form>({
    kind: 'project', priority: 3, domain_id: 'python', experience: '',
    target_topic_ids: [], required_level: 'applied', reuse_confirmed: true,
    media_types: [], excluded_media_types: [],
    mode: 'manual', analysis_id: null, title: '', criteria: '', description: '', deadline: null,
    known_topic_ids: [], language: 'any', free_only: true, preferred_language: null,
    session_min: null, selected_resources: {},
  })
  const client = learning(second.csrf_token)
  const save = vi.spyOn(client, 'save').mockImplementation(async (key, content) => ({
    tag: 'v1', draft: {
      key, content, saved_at: '', source_version: 1,
      source_ref: { kind: 'goal_draft' as const, id: 'draft' },
    },
  }))
  const editor = scope.run(() => useGoalDraft(client, form))!
  await editor.open()
  form.title = '合并月报'
  return { store, save, form, editor }
}

test('草稿与路线请求分别保留教材软偏好和视频排除条件', async () => {
  const { form, save } = await editDraft()
  form.media_types = ['book']
  form.excluded_media_types = ['video']
  const filters = { media_types: ['book'], excluded_media_types: ['video'] }
  expect(optionsOf(form)).toMatchObject(filters)
  await vi.advanceTimersByTimeAsync(550)
  expect(save).toHaveBeenCalledWith(expect.any(String), expect.objectContaining(filters), '*')
})

test('切换账号后迟到的旧工作台响应会被丢弃', async () => {
  const store = useAccount()
  let deliver!: (value: Workspace) => void
  const delayed = new Promise<Workspace>((resolve) => { deliver = resolve })
  vi.spyOn(api, 'session').mockResolvedValueOnce(current).mockResolvedValueOnce(second)
  const workspace = vi.spyOn(api, 'workspace').mockReturnValueOnce(delayed).mockResolvedValueOnce(empty)
  const first = store.enter()
  await vi.waitFor(() => expect(workspace).toHaveBeenCalledOnce())
  await store.enter()
  deliver({ ...empty, account_id: current.account.id })
  await first
  expect(store.workspace).toEqual(empty)
  expect(store.session).toEqual(second)
  expect(store.busy).toBe(false)
})

test('会话与工作台实际所属账号不一致时清空两者', async () => {
  const store = useAccount()
  vi.spyOn(api, 'session').mockResolvedValue(current)
  vi.spyOn(api, 'workspace').mockResolvedValue(empty)
  await store.enter()
  expect(store.session).toBeNull()
  expect(store.workspace).toBeNull()
  expect(store.error).toContain('账号已变化')
})

test('退出时服务中断，立即隐藏个人数据并提示重新核对', async () => {
  const store = useAccount()
  store.session = second
  store.workspace = empty
  const logout = vi.spyOn(api, 'logout').mockRejectedValue(new Error('offline'))
  const request = store.logout()
  expect(store.session).toBeNull()
  expect(store.workspace).toBeNull()
  await request
  expect(logout).toHaveBeenCalledWith(second.csrf_token)
  expect(store.error).toContain('未能确认退出')
})

test('匿名首次进入展示登录页，不显示错误凭据提示', async () => {
  const store = useAccount()
  vi.spyOn(api, 'session').mockRejectedValue({ isAxiosError: true, response: { status: 401 } })
  const workspace = vi.spyOn(api, 'workspace')
  await store.enter()
  expect(workspace).not.toHaveBeenCalled()
  expect(store.session).toBeNull()
  expect(store.error).toBe('')
})

test('编辑后立即退出会跳过 550 毫秒等待，保存完成才注销', async () => {
  const { store, save } = await editDraft()
  const logout = vi.spyOn(api, 'logout').mockResolvedValue()
  expect(save).not.toHaveBeenCalled()
  const request = store.logout()
  expect(save).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ title: '合并月报' }), '*')
  expect(store.session).toEqual(second)
  expect(logout).not.toHaveBeenCalled()
  expect(await store.logout()).toBe(false)
  expect(await request).toBe(true)
  await vi.advanceTimersByTimeAsync(550)
  expect(save).toHaveBeenCalledOnce()
  expect(logout).toHaveBeenCalledExactlyOnceWith(second.csrf_token)
  expect(store.session).toBeNull()
})

test('保存失败可取消退出并继续编辑，明确放弃才退出', async () => {
  const { store, save, form } = await editDraft()
  const logout = vi.spyOn(api, 'logout').mockResolvedValue()
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
  vi.stubGlobal('window', { confirm })
  save.mockRejectedValue(new Error('offline'))
  expect(await store.logout()).toBe(false)
  expect(store.busy).toBe(false)
  expect(store.session).toEqual(second)
  expect(logout).not.toHaveBeenCalled()
  form.title = '继续编辑'
  expect(await store.logout()).toBe(true)
  expect(save.mock.calls[1][1].title).toBe('继续编辑')
  expect(confirm).toHaveBeenCalledTimes(2)
  expect(logout).toHaveBeenCalledOnce()
})

test('导航核对期间保留当前页面，回首页等工作台刷新完成后才恢复交互', async () => {
  const store = signedIn()
  const previous = store.workspace
  const session = vi.spyOn(api, 'session').mockResolvedValue(second)
  let finish!: (data: Workspace) => void
  const workspace = vi.spyOn(api, 'workspace').mockReturnValue(new Promise(resolve => { finish = resolve }))
  const check = store.revalidate(true, 'navigation')
  expect(store.locked).toBe(true)
  expect(store.concealed).toBe(false)
  await vi.waitFor(() => expect(workspace).toHaveBeenCalledOnce())
  expect(session).toHaveBeenCalledOnce()
  expect(store.workspace).toBe(previous)
  expect(store.locked).toBe(true)
  expect(store.concealed).toBe(false)
  finish({ ...empty })
  await check
  expect(store.workspace).not.toBe(previous)
  expect(store.locked).toBe(false)
  expect(store.concealed).toBe(false)
})

test('导航核对被安全检查接管后，迟到的成功响应不能显示个人内容', async () => {
  const store = signedIn()
  let finish!: (data: Session) => void
  vi.spyOn(api, 'session').mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    .mockRejectedValueOnce(new Error('offline'))
  const pending = store.revalidate(false, 'navigation')
  const security = store.revalidate()
  expect(store.concealed).toBe(true)
  await security
  finish(second)
  await pending
  expect(store.locked).toBe(true)
  expect(store.concealed).toBe(true)
  expect(store.error).toBeTruthy()
})

test('导航遇到权限收回时先遮蔽，工作台核对失败仍须锁屏', async () => {
  const store = signedIn()
  vi.spyOn(api, 'session').mockResolvedValue({ ...second, learning_mode: { member: true, features: [] } })
  let fail!: (error: Error) => void
  const workspace = vi.spyOn(api, 'workspace').mockReturnValue(new Promise((_, reject) => { fail = reject }))
  const check = store.revalidate(false, 'navigation')
  await vi.waitFor(() => expect(workspace).toHaveBeenCalledOnce())
  expect(store.concealed).toBe(true)
  fail(new Error('offline'))
  await check
  expect(store.concealed).toBe(true)
  expect(store.error).toBeTruthy()
})

test('导航时会话失效或账号变更，移除旧页面和工作台', async () => {
  const session = vi.spyOn(api, 'session').mockResolvedValueOnce(current)
    .mockResolvedValueOnce({ ...second, csrf_token: 'replaced' })
    .mockRejectedValueOnce({ isAxiosError: true, response: { status: 401 } })
  const workspace = vi.spyOn(api, 'workspace')
  for (let i = 0; i < 3; i++) {
    const store = signedIn()
    await store.revalidate(true, 'navigation')
    expect(store.session).toBeNull()
    expect(store.workspace).toBeNull()
    expect(store.error).toBeTruthy()
  }
  expect(session).toHaveBeenCalledTimes(3)
  expect(workspace).not.toHaveBeenCalled()
})

test('断网复核期间锁住原工作区，重试同一会话后恢复未保存的输入', async () => {
  const { store, save, form } = await editDraft()
  const previous = store.workspace
  vi.spyOn(api, 'session').mockRejectedValueOnce(new Error('offline')).mockResolvedValue(second)
  const check = store.revalidate()
  expect(store.locked).toBe(true)
  expect(store.concealed).toBe(true)
  await check
  expect(store.locked).toBe(true)
  expect(store.error).toBeTruthy()
  expect(store.session).toEqual(second)
  expect(store.workspace).toBe(previous)
  await vi.advanceTimersByTimeAsync(550)
  expect(save).not.toHaveBeenCalled()
  await store.revalidate()
  expect(store.locked).toBe(false)
  expect(store.error).toBe('')
  expect(store.workspace).toBe(previous)
  expect(form.title).toBe('合并月报')
  await vi.advanceTimersByTimeAsync(550)
  expect(save).toHaveBeenCalledOnce()
})

test.each(['过期', '换号', '同账号新会话'])('断网重试确认%s后清除旧内容，不再发送旧草稿', async (reason) => {
  const { store, save } = await editDraft()
  const session = vi.spyOn(api, 'session').mockRejectedValueOnce(new Error('offline'))
  await store.revalidate()
  if (reason === '过期') session.mockRejectedValueOnce({ isAxiosError: true, response: { status: 401 } })
  else session.mockResolvedValueOnce(reason === '换号' ? current : { ...second, csrf_token: 'changed' })
  await store.revalidate()
  expect(store.locked).toBe(false)
  expect(store.session).toBeNull()
  expect(store.workspace).toBeNull()
  await vi.advanceTimersByTimeAsync(550)
  expect(save).not.toHaveBeenCalled()
})

test('换号后旧编辑器的退出请求不能注销新会话', async () => {
  const store = signedIn()
  const logout = vi.spyOn(api, 'logout').mockResolvedValue()
  let finish!: (ok: boolean) => void
  store.onBeforeLogout(() => new Promise<boolean>(resolve => { finish = resolve }))
  const pending = store.logout()
  vi.spyOn(api, 'session').mockResolvedValue(current)
  vi.spyOn(api, 'workspace').mockResolvedValue({ ...empty, account_id: current.account.id })
  await store.enter()
  finish(true)
  expect(await pending).toBe(false)
  expect(store.session).toEqual(current)
  expect(logout).not.toHaveBeenCalled()
  expect(await store.logout()).toBe(true)
  expect(logout).toHaveBeenCalledExactlyOnceWith(current.csrf_token)
})
