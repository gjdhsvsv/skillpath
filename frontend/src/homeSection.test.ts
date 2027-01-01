import { createPinia, setActivePinia } from 'pinia'
import { effectScope } from 'vue'
import { beforeEach, expect, test, vi } from 'vitest'
import { useHomeSection } from './homeSection'
import { useAccount } from './store'

function delayed<T>() {
  let resolve!: (value: T) => void
  let reject!: () => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

beforeEach(() => {
  setActivePinia(createPinia())
  useAccount().session = { account: { id: 'one', username: 'one', role: 'learner' }, csrf_token: 'a' }
})

test('首页旧草稿未返回或读取失败时，目标可用且单独重试只读取草稿', async () => {
  const response = delayed<string[]>()
  const readDrafts = vi.fn().mockReturnValueOnce(response.promise).mockResolvedValueOnce([])
  const readGoals = vi.fn().mockResolvedValue(['月报'])
  const scope = effectScope()
  const { goals, drafts } = scope.run(() => ({
    goals: useHomeSection(readGoals), drafts: useHomeSection(readDrafts),
  }))!
  const pending = drafts.load()
  await goals.load()
  expect(goals.data.value).toEqual(['月报'])
  expect(drafts.data.value).toBeUndefined()
  expect(drafts.failed.value).toBe(false)
  response.reject()
  await pending
  expect(drafts.failed.value).toBe(true)
  expect(drafts.data.value).toBeUndefined()
  await drafts.load()
  expect(drafts.failed.value).toBe(false)
  expect(drafts.data.value).toEqual([])
  expect(readGoals).toHaveBeenCalledTimes(1)
  expect(readDrafts).toHaveBeenCalledTimes(2)
  scope.stop()
})

test('同一区域上次读取晚到的成功或错误不能覆盖新结果', async () => {
  const first = delayed<string>(), second = delayed<string>()
  const read = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise).mockResolvedValueOnce('新结果')
  const scope = effectScope()
  const section = scope.run(() => useHomeSection(read))!
  const a = section.load(), b = section.load()
  await section.load()
  first.resolve('旧结果')
  second.reject()
  await Promise.all([a, b])
  expect(section.data.value).toBe('新结果')
  expect(section.failed.value).toBe(false)
  scope.stop()
})

test('退出和更换会话后，已读内容和迟到的个人数据都不能显示', async () => {
  const scope = effectScope()
  const late = delayed<string>()
  const saved = scope.run(() => useHomeSection(async () => '个人草稿'))!
  const pending = scope.run(() => useHomeSection(() => late.promise))!
  const ticket = pending.load()
  await saved.load()
  expect(saved.data.value).toBe('个人草稿')
  const account = useAccount()
  account.session = null
  expect(saved.data.value).toBeUndefined()
  account.session = { account: { id: 'two', username: 'two', role: 'learner' }, csrf_token: 'b' }
  late.resolve('迟到的旧草稿')
  await ticket
  expect(pending.data.value).toBeUndefined()
  expect(saved.data.value).toBeUndefined()
  scope.stop()
})

test('页面销毁后不再接受在途错误', async () => {
  const scope = effectScope()
  const late = delayed<string>()
  const section = scope.run(() => useHomeSection(() => late.promise))!
  const ticket = section.load()
  scope.stop()
  late.reject()
  await ticket
  expect(section.failed.value).toBe(false)
})
