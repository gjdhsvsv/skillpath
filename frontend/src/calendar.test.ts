import { describe, expect, it } from 'vitest'
import { cells, clock, describeTime, effective, offsetDay, ranges, timeSelection, weekday,
  type Calendar, type TimeSummary } from './calendar'

describe('周作息', () => {
  it('重叠格子只计一次，午夜相邻时段属于两天', () => {
    const selected = cells([
      { weekday: 1, start_min: 1380, end_min: 1440 },
      { weekday: 1, start_min: 1410, end_min: 1440 },
      { weekday: 2, start_min: 0, end_min: 30 },
    ])
    expect([...selected]).toEqual([46, 47, 48])
    expect(ranges(selected)).toEqual([
      { weekday: 1, start_min: 1380, end_min: 1440 },
      { weekday: 2, start_min: 0, end_min: 30 },
    ])
    expect(clock(1440)).toBe('24:00')
  })

  it('只扣除固定作息里的本周例外，切周前不改原始集合', () => {
    const fixed = new Set([1, 2, 3])
    expect([...effective(fixed, new Set([2, 4]))]).toEqual([1, 3])
    expect([...fixed]).toEqual([1, 2, 3])
  })

  it('跨年、闰日和周日仍按当地日历日期换周', () => {
    expect(offsetDay('2026-12-28', 7)).toBe('2027-01-04')
    expect(offsetDay('2028-03-01', -1)).toBe('2028-02-29')
    expect(weekday('2026-12-27')).toBe(6)
    expect(weekday('2026-12-28')).toBe(0)
  })

  it('核对作息后编辑表格不会暗改已预览的提交内容', () => {
    const cal = { week_start: '2027-01-04', input_revision: 4, timezone: 'Asia/Shanghai' } as Calendar
    const daily_min = [60,60,60,60,60,0,0]
    const draft = { key: cal.week_start, etag: 'draft1' }
    const edit = { id: 'r1', etag: 'rule1' }
    const selection = timeSelection(cal, {scope:'once',daily_min}, edit, draft)
    daily_min[0] = 0
    cal.input_revision++
    draft.etag = 'draft2'
    expect(selection.rule_id).toBe('r1')
    expect(selection.change?.daily_min?.[0]).toBe(60)
    expect(selection.change?.source?.etag).toBe('draft1')
    expect(selection.change?.input_revision).toBe(4)
    expect(timeSelection(cal,undefined,edit)).toEqual({input_revision:5,week_start:cal.week_start,rule_id:'r1'})
  })
  it('作息对照区分周预算、日预算、空时段和跨日边界', () => {
    const base: TimeSummary = {mode:'slots',available_min:0,cap_min:0,daily_min:null,weekly_min:null,slots:[]}
    expect(describeTime(base)).toBe('没有可用时段')
    expect(describeTime({...base,weekly_min:0})).toBe('周预算 0 分钟')
    expect(describeTime({...base,daily_min:[60,60,60,60,60,0,0]})).toContain('60 / 60 / 60 / 60 / 60 / 0 / 0')
    expect(describeTime({...base,slots:[{weekday:7,start_min:1380,end_min:1440}]})).toBe('周日 23:00–24:00')
  })
})
