import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { client } from './api'
import { learning } from './learning'

const source = { source_ref: { id: 'draft', kind: 'goal_draft' as const }, source_version: 3 }
const waiting = { analysis_id: 'call', status: 'pending' }
const candidate = { title: '合并月报', criteria: null, missing: ['如何核对？'] }
const complete = { analysis_id: 'call', candidate }
const response = (data: object) => ({ data: { data } })

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

function pending() {
  const post = vi.spyOn(client, 'request').mockResolvedValue(response(waiting))
  const poll = vi.spyOn(client, 'get').mockResolvedValue(response(waiting))
  return { post, poll }
}

test('目标解析只发来源及版本，已完成的同步响应不再轮询', async () => {
  const { post, poll } = pending()
  post.mockResolvedValueOnce(response(complete))
  expect(await learning('bound').analyse(source, '"tag"', () => true)).toEqual({ analysis_id: 'call', ...candidate })
  expect(post).toHaveBeenCalledWith(expect.objectContaining({
    data: { purpose: 'goal_parse', ...source },
    headers: expect.objectContaining({ Prefer: 'respond-async', 'If-Match': '"tag"', 'X-CSRF-Token': 'bound' }),
  }))
  expect(poll).not.toHaveBeenCalled()
})

test('草稿已变或组件已关闭时丢弃在途结果并停止轮询', async () => {
  let current = true
  const { post, poll } = pending()
  poll.mockImplementationOnce(async () => {
    current = false
    return response(complete)
  })
  const result = learning('bound').analyse(source, '"tag"', () => current)
  await vi.runAllTimersAsync()
  expect(await result).toBeUndefined()
  expect(post).toHaveBeenCalledTimes(1)
  expect(poll).toHaveBeenCalledExactlyOnceWith('/analyses/call', { headers: { 'X-CSRF-Token': 'bound' } })
})

test('轮询遇到不同调用编号时停止，不采用另一份建议', async () => {
  const { post, poll } = pending()
  poll.mockResolvedValueOnce(response({ ...complete, analysis_id: 'other' }))
  const result = learning('bound').analyse(source, '"tag"', () => true)
  await vi.runAllTimersAsync()
  expect(await result).toBeUndefined()
  expect(poll).toHaveBeenCalledTimes(1)
  expect(post).toHaveBeenCalledTimes(1)
})

test('二十次都未完成会结束等待，不重发付费请求', async () => {
  const { post, poll } = pending()
  const result = learning('bound').analyse(source, '"tag"', () => true)
  await vi.runAllTimersAsync()
  expect(await result).toBeUndefined()
  expect(poll).toHaveBeenCalledTimes(20)
  expect(post).toHaveBeenCalledTimes(1)
})
