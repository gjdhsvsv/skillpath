import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
import { client } from './api'
import { useAccount } from './store'
import { useStudy, type Attempt } from './study'
import { timerAge, timerBody, timerParts, useLessonTimer } from './lessonTimer'

const router = vi.hoisted(() => ({ push: vi.fn(), currentRoute: { value: { params: {}, query: {} } } }))
vi.mock('vue-router', () => ({ useRouter: () => router }))
const live = {
  id: 's', task_id: 't', state: 'running', version: 1, segment_started_at: 'start',
  segment_sec: 32700, elapsed_sec: 32700,
} as Attempt
const paused = { ...live, state: 'paused', segment_sec: 0, elapsed_sec: 300 } as Attempt

function account() {
  setActivePinia(createPinia())
  const a = useAccount()
  a.session = { account: { id: 'A', username: 'a', role: 'learner' }, csrf_token: 'token',
    learning_mode: { member: true, features: ['lesson_v2', 'record_only'] } }
  return a
}

describe('学习页面上的可选计时', () => {
  it('同一快照切换工具不重置时间，重读新快照时以服务器为准', () => {
    expect(timerAge(live, 1000)).toBe(0)
    expect(timerAge(live, 301000)).toBe(300)
    expect(timerAge({ ...live }, 301000)).toBe(0)
    const short = { ...live, elapsed_sec: 300, segment_sec: 300 }
    expect(timerParts(short, 'sstart', 2).display).toBe(302)
    expect(timerParts(short, undefined).recheck).toBe(true)
  })
  it('离开九小时，核对前不显示经过时间，也不自动提交', () => {
    const parts = timerParts(live, 'sstart')
    expect(parts).toMatchObject({ segment: 32700, recheck: true, display: 0 })
    expect(timerBody(live, parts, null, 600)).toBeNull()
    expect(timerBody(live, parts, 32701, 600)).toBeNull()
    expect(timerBody(live, parts, 300, 86400)).toBeNull()
    expect(timerBody(live, parts, 300, 600)).toEqual({
      intent: 'record_only', version: 1, lesson_timer: true, duration_mode: 'corrected',
      segment_sec: 300, additional_sec: 600,
    })
  })
  it('暂停已计五分钟与冻结待核对五分钟不可重复叠加', () => {
    const parts = timerParts(paused, undefined)
    expect(parts).toMatchObject({ display: 300, recheck: false })
    expect(timerBody(paused, parts, null, 600)).not.toHaveProperty('segment_sec')
    expect(timerBody(paused, parts, null, 0)?.duration_mode).toBe('measured')
    const held = { ...paused, segment_sec: 300, elapsed_sec: 0 }
    expect(timerParts(held, undefined)).toMatchObject({ display: 0, recheck: true })
    expect(timerBody(held, timerParts(held, undefined), 300, 0)).toMatchObject({ segment_sec: 300 })
  })
  it('普通学习入口不启动计时，共享任务无上下文时保留选择', async () => {
    account()
    const flow = useStudy()
    const send = vi.spyOn(client, 'request')
    onTestFinished(() => { vi.restoreAllMocks() })
    const t = { task_id: 't', title: '统一表头' }
    await flow.open({ ...t, goal_ids: ['a', 'b'] })
    expect(flow.lessonChoice?.goals).toEqual(['a', 'b'])
    expect(router.push).not.toHaveBeenCalled()
    await flow.open({ ...t, goal_ids: ['b'] })
    expect(router.push).toHaveBeenCalledWith({ path: '/goals/b/learn', query: { task: 't' } })
    expect(send).not.toHaveBeenCalled()
  })
  it('结算响应丢失原样重发，变更输入或切换账号不复用键，R 停写', async () => {
    const a = account()
    const tool = useLessonTimer()
    const send = vi.spyOn(client, 'request').mockRejectedValue(new Error('lost'))
    onTestFinished(() => { vi.restoreAllMocks() })
    const input = timerBody(live, timerParts(live, undefined), 300, 600)!
    await expect(tool.save(live, input, 'token')).rejects.toThrow('lost')
    await expect(tool.save(live, input, 'token')).rejects.toThrow('lost')
    await expect(tool.save(live, { ...input, additional_sec: 0 }, 'token')).rejects.toThrow('lost')
    a.session!.csrf_token = 'other'
    await expect(tool.save(live, input, 'other')).rejects.toThrow('lost')
    const requests = send.mock.calls.map(([r]) => r)
    expect(requests[0]).toEqual(requests[1])
    expect(requests[0]).toMatchObject({ baseURL: '/api/v2', url: '/study-sessions/s/finish' })
    const keys = requests.map(req => req.headers?.['Idempotency-Key'])
    expect(new Set(keys).size).toBe(3)
    expect(tool.writable).toBe(true)
    a.session!.learning_mode!.features = []
    expect(tool.writable).toBe(false)
  })
})
