import { describe, expect, it } from 'vitest'
import { cells, clock, effective, offsetDay, ranges, weekday } from './calendar'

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
})
