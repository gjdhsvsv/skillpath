import { describe, expect, it } from 'vitest'
import { duration, reportRequest, sameTask, startBody, timer, type Feedback } from './study'

describe('轻量记录与续学', () => {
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
