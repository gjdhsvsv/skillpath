import { describe, expect, it } from 'vitest'
import { exportDays, exportRangeError } from './privacy'

describe('导出与回顾采用相同的自然日选择，v1 请求保持左闭右开', () => {
  it.each([
    ['2026-12-31', '2027-01-01'],
    ['2026-04-30', '2026-05-01'],
    ['2028-02-29', '2028-03-01'],
    ['2026-03-08', '2026-03-09'],
    ['2026-11-01', '2026-11-02'],
  ])('同日起止 %s 只取当天', (day, next) => {
    expect(exportDays(day, day)).toEqual({ start_day: day, end_day: next })
  })
  it('月末含当天，未填日期不擅自加上限或下限', () => {
    expect(exportDays('2026-12-01', '2026-12-31')).toEqual({ start_day: '2026-12-01', end_day: '2027-01-01' })
    expect(exportDays('', '2026-12-31')).toEqual({ end_day: '2027-01-01' })
    expect(exportDays('2026-12-31', '')).toEqual({ start_day: '2026-12-31' })
    expect(exportDays('', '')).toEqual({})
  })
  it('拒绝逆序、无效日期与无法用 v1 表达的排除上界', () => {
    expect(exportRangeError('2026-12-22', '2026-12-21')).toContain('不能早于')
    expect(() => exportDays('2026-02-29', '')).toThrow('日期无效')
    expect(() => exportDays('', '9999-12-31')).toThrow('超出可选范围')
  })
})
