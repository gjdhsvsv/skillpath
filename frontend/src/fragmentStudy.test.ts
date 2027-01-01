import { createPinia, setActivePinia } from 'pinia'
import { effectScope, type EffectScope } from 'vue'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { client } from './api'
import { useAccount } from './store'
import { cardKey, useFragments, validTime, type FragmentCard } from './fragmentStudy'

const short: FragmentCard = {
  goal_id: 'g', node_id: 'n', task_id: 't', topic_id: 'py.rename', title: '统一表头',
  goal_title: '月报', device: 'any', current_step: false, has_memo: true, estimate_source: 'step',
  scope_kind: 'step', estimated_min: 8, estimate_tag: 'tag', reason: '示例', stop_at: '对照',
}
const items = (...cards: FragmentCard[]) => ({data:{data:{items:cards,gaps:[]}}})
let scope: EffectScope
beforeEach(() => {
  scope = effectScope()
  setActivePinia(createPinia())
  useAccount().session = {
    account: { id: 'A', username: 'a', role: 'learner' }, csrf_token: 'synthetic',
    learning_mode: { member: true, features: ['s4_learning','record_only'] },
  }
})
afterEach(() => {
  scope.stop()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

test('time first does not guess a computer or submit until the device is chosen', async () => {
  const request = vi.spyOn(client, 'request').mockResolvedValue(items())
  const home = scope.run(useFragments)!
  await home.duration(5)
  expect(home.selected.value).toBeUndefined()
  expect(request).not.toHaveBeenCalled()
  await home.device('phone')
  expect(request).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    url: '/recommendations', data: {scene:'fragment', short_view:true, device:'phone', available_min:5},
  }))
  await home.device('computer')
  await home.duration(30)
  expect(request).toHaveBeenLastCalledWith(expect.objectContaining({
    data: {scene:'fragment', short_view:true, device:'computer', available_min:30},
  }))
})

test('custom time is bounded and ignores late results for the previous choice', async () => {
  vi.useFakeTimers()
  const home = scope.run(useFragments)!
  const request = vi.spyOn(client, 'request').mockResolvedValue(items(short))
  await home.device('computer')
  expect(request).not.toHaveBeenCalled()
  for (const s of ['0', '-1', '1.2', '1441', 'NaN']) {
    home.enter(s)
    expect(home.issue.value).toContain('整数')
    expect(validTime(s)).toBeNull()
  }
  expect(validTime('1440')).toBe(1440)
  let resolve!: (value: ReturnType<typeof items>) => void
  request.mockImplementationOnce(() => new Promise(r => { resolve = r }))
  const slow = home.duration(15)
  home.enter('1')
  home.enter('12')
  await vi.advanceTimersByTimeAsync(350)
  expect(request).toHaveBeenCalledTimes(2)
  expect(request).toHaveBeenLastCalledWith(expect.objectContaining({
    data: {scene:'fragment', short_view:true, device:'computer', available_min:12},
  }))
  resolve(items())
  await slow
  expect(home.shown.value).toEqual([short])
})

test('memo is only fetched on demand and never carries over to another choice', async () => {
  const home = scope.run(useFragments)!
  vi.spyOn(client, 'request').mockResolvedValue(items(short))
  const get = vi.spyOn(client, 'get').mockResolvedValue({data:{data:{text:'先看金额单位'}}})
  await home.device('phone')
  await home.duration(15)
  expect(get).not.toHaveBeenCalled()
  await home.memo(short)
  expect(home.memos.value[cardKey(short)]).toBe('先看金额单位')
  await home.duration(5)
  expect(home.memos.value).toEqual({})
})

test('estimated short activity requires an explicit click and reuses both retry keys', async () => {
  const home = scope.run(useFragments)!
  const request = vi.spyOn(client, 'request').mockResolvedValueOnce(items(short))
    .mockRejectedValueOnce(new Error('connection lost')).mockResolvedValue({data:{data:{duration_sec:480}}})
  await home.duration(15)
  await home.device('phone')
  expect(request).toHaveBeenCalledTimes(1)
  await home.save(short)
  expect(home.recorded.value.size).toBe(0)
  await home.save(short)
  await home.save(short)
  expect(request).toHaveBeenCalledTimes(3)
  expect(request.mock.calls[1]).toEqual(request.mock.calls[2])
  expect(home.notes.value.tag).toContain('8 分钟')
  expect(home.recorded.value.has('tag')).toBe(true)
})

test('a replacement conflict expires the old estimate without silently retrying', async () => {
  const home = scope.run(useFragments)!
  const request = vi.spyOn(client, 'request').mockResolvedValueOnce(items(short)).mockRejectedValue({
    isAxiosError: true, response:{status:409, data:{error:{message:'请重新选择'}}},
  })
  await home.device('phone')
  await home.duration(15)
  await home.save(short)
  await home.save(short)
  expect(request).toHaveBeenCalledTimes(2)
  expect(home.notes.value.tag).toContain('重新选择')
  expect(home.expired.value.has('tag')).toBe(true)
  expect(home.recorded.value.size).toBe(0)
})
