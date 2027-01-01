import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
import { client } from './api'
import { activity, activityBody, useJournalApi } from './journal'
import { useAccount } from './store'
import { duration, outcomeLabel, reportRequest, sameTask, startBody, timer, useActivityMode, type Feedback } from './study'

describe('轻量记录与续学', () => {
  it('本人进入试验组后记录不带默认完成，停写时仍按原样显示历史结果', () => {
    expect(client.defaults.headers['X-SkillPath-Compatibility']).toBe('2')
    setActivePinia(createPinia())
    const account = useAccount()
    account.session = { account: { id: 'E', username: 'example', role: 'learner' }, csrf_token: 'unit' }
    const { recordOnly, paused } = useActivityMode()
    const form = activity('2026-12-31')
    expect(activityBody(form, recordOnly.value).result).toBe('completed')
    account.session.learning_mode = { member: true, features: ['record_only'] }
    expect(activityBody(form, recordOnly.value)).toMatchObject({ intent: 'record_only', result: null, duration_sec: null })
    expect(activity('2026-12-31', true).result).toBeNull()
    expect(paused.value).toBe(false)
    account.session.learning_mode.features = ['browse_events']
    expect(recordOnly.value && paused.value).toBe(true)
    expect(outcomeLabel(null)).toBe('只记录')
    expect(outcomeLabel('completed')).toBe('已完成')
    expect(outcomeLabel('partial')).toBe('部分完成')
    expect(outcomeLabel('unfinished')).toBe('未完成')
  })
  it('记录写入复用原请求键，切换步骤或版本不沿用', async () => {
    setActivePinia(createPinia())
    useAccount().session = { account: { id: 'E', username: 'example', role: 'learner' }, csrf_token: 'unit' }
    const api = useJournalApi()
    const send = vi.spyOn(client, 'request').mockRejectedValue(new Error('offline'))
    onTestFinished(() => { vi.restoreAllMocks() })
    const first = { ...activityBody(activity('2026-12-31'), true), title: '统一表头' }
    await expect(api.record('/activities', first)).rejects.toThrow('offline')
    await expect(api.record('/activities', first)).rejects.toThrow('offline')
    await expect(api.record('/activities', { ...first, title: '筛选' })).rejects.toThrow('offline')
    await expect(api.write('post', '/records', activity('2026-12-31'))).rejects.toThrow('offline')
    const calls = send.mock.calls.map(([req]) => req)
    expect(calls[0]).toMatchObject({ baseURL: '/api/v2', url: '/activities', headers: { 'X-CSRF-Token': 'unit' } })
    expect(calls[0]).toEqual(calls[1])
    expect(calls[2].headers?.['Idempotency-Key']).not.toBe(calls[1].headers?.['Idempotency-Key'])
    expect(calls[3].baseURL).toBeUndefined()
    expect(first.title).toBe('统一表头')
  })
  it.each([[0, 2], [3, 0], [2, 5], [4, 4]])('反馈重试收紧权限 %i → %i 并沿用原键', (first, next) => {
    const body: Feedback = { category: 'knowledge', description: '怎样核对列名', session_id: 's', review_auth_rev: first }
    const previous = reportRequest(body)
    const retry = reportRequest({ ...body, review_auth_rev: next }, previous)
    expect(retry.key).toBe(previous.key)
    expect(retry.body.review_auth_rev).toBe(first === next ? first : 0)
    expect(reportRequest({ ...body, description: '补充说明' }, previous).key).not.toBe(previous.key)
  })
  it('总时长保留秒数，计时超过一小时显示小时', () => {
    expect([0, 9, 1800, 2675].map(duration)).toEqual(['0 秒', '9 秒', '30 分钟', '44 分钟 35 秒'])
    expect([0, 63, 3671].map(timer)).toEqual(['00:00', '01:03', '01:01:11'])
  })
  it('同一练习的短步骤复用原会话，补学独立', () => {
    const whole = { task_id: 'a', title: '统一表头' }
    const step = { ...whole, stop_at: '写出映射' }
    const review = { ...whole, recommendation_id: 'd' }
    expect(sameTask(whole, step)).toBe(true)
    expect(sameTask(whole, review)).toBe(false)
    expect(startBody(whole)).toEqual({ task_id: 'a' })
    expect(startBody({ ...whole, material: { item_id: 'io' } })).toEqual({ task_id: 'a', item_id: 'io' })
    expect(startBody(step)).toEqual({ task_id: 'a', stop_at: '写出映射' })
    expect(startBody(review)).toEqual({ recommendation_id: 'd' })
    expect(startBody({ ...review, material: { item_id: 'rename' } }))
      .toEqual({ recommendation_id: 'd', item_id: 'rename' })
  })
})
