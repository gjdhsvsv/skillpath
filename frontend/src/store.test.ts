import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api, type Session, type Workspace } from './api'
import { useAccount } from './store'

const current: Session = {
  account: { id: 'first', username: 'first', role: 'learner' },
  csrf_token: 'session-token',
}
const second: Session = {
  account: { id: 'second', username: 'second', role: 'learner' },
  csrf_token: 'next-token',
}
const empty: Workspace = { account_id: 'second', goals: [], recent: null }

beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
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
