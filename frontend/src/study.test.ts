import { describe, expect, it } from 'vitest'
import { duration, sameTask, startBody, timer } from './study'

describe('轻量记录与续学', () => {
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
    expect(startBody(step)).toEqual({ task_id: 'a', stop_at: '写出映射' })
    expect(startBody(review)).toEqual({ recommendation_id: 'd' })
  })
})
