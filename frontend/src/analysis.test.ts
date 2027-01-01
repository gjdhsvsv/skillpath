import { describe, expect, it } from 'vitest'
import { activityReports, studyTime, weekDays } from './analysis'

describe('分析页', () => {
  it('用本地日期生成跨年的七天，补齐空白日期并保留未记时的次数', () => {
    const chart = weekDays({
      start_day: '2026-12-28',
      days: [
        { day: '2026-12-30', duration_sec: 0, record_count: 1 },
        { day: '2027-01-03', duration_sec: 435, record_count: 2 },
      ],
    })
    expect(chart).toHaveLength(7)
    expect(chart[0]).toEqual({ day: '2026-12-28', label: '周一', seconds: 0, count: 0 })
    expect(chart[2]).toMatchObject({ label: '周三', seconds: 0, count: 1 })
    expect(chart[6]).toEqual({ day: '2027-01-03', label: '周日', seconds: 435, count: 2 })
  })
  it('保留整数小时与不足一分钟的实际秒数', () => {
    expect(studyTime(7200)).toBe('2 小时')
    expect(studyTime(3661)).toBe('1 小时 1 分钟 1 秒')
    expect(studyTime(59)).toBe('59 秒')
  })
  it('同一次学习按记录去重，保留多条反馈与待补关联的会话内容', () => {
    const rows = [{ id: 'a', session_id: 's1' }, { id: 'b', session_id: null }]
    const feedback = [
      { record_id: 'a', session_id: 's1' },
      { record_id: null, session_id: 's1' },
      { record_id: 'b', session_id: null },
      { record_id: 'other', session_id: 's1' },
      { record_id: null, session_id: null },
    ]
    expect(activityReports(rows, feedback)).toEqual([[feedback[0], feedback[1]], [feedback[2]]])
  })
})
