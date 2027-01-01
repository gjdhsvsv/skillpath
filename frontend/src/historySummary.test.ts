import { describe, expect, it } from 'vitest'
import { offsetDay } from './calendar'
import { activityTime, buckets, intervalError, previousOrNext, qualifiers } from './historySummary'

describe('回顾范围和图表', () => {
  const shape = {record_count: 0, duration_sec: 0, unknown_count: 0, zero_count: 0}
  it('空、未知、明确零时长和非整分钟不会混用', () => {
    expect(activityTime(shape)).toBe('—')
    expect(activityTime({...shape,record_count:1,unknown_count:1})).toBe('用时未知')
    expect(activityTime({...shape,record_count:1,zero_count:1})).toBe('0 分钟')
    expect(activityTime({...shape,record_count:1,duration_sec:9})).toBe('9 秒')
    expect(activityTime({...shape,record_count:1,duration_sec:69})).toBe('1 分钟 9 秒')
    expect(qualifiers({...shape,unknown_count:1,zero_count:1})).toBe('1 次用时未知 · 1 次记为 0 分钟')
  })
  it('自定义含首尾最多 366 天，拒绝错误日期', () => {
    expect(intervalError('2020-01-01','2020-12-31')).toBe('')
    expect(intervalError('2020-01-01','2021-01-01')).toContain('366')
    expect(intervalError('2020-12-31','2020-12-30')).toContain('早于')
    expect(intervalError('2021-02-29','2021-03-01')).toContain('起止')
  })
  it('自然月切换不过界', () => {
    expect(previousOrNext('month','2020-12-01','2020-12-31',true)).toBe('2021-01-01')
    expect(previousOrNext('month','2020-03-01','2020-03-31',false)).toBe('2020-02-29')
    expect(previousOrNext('month','9999-12-01','9999-12-31',true)).toBeUndefined()
  })
  it.each([1,7,14,15,31,84,85,366])('图表只包含选定的 %i 天，分段后用时与次数不变', count => {
    const input = Array.from({length:count},(_,i) => ({
      ...shape, day:offsetDay('2020-12-31',i),record_count:3,zero_count:1,unknown_count:1,duration_sec:i+1,
    }))
    const {rows} = buckets(input)
    expect(rows[0].start).toBe(input[0].day)
    expect(rows.at(-1)?.end).toBe(input.at(-1)?.day)
    for (let i=1;i<rows.length;i++) expect(offsetDay(rows[i-1].end,1)).toBe(rows[i].start)
    expect(rows.reduce((sum,d)=>sum+d.record_count,0)).toBe(3*count)
    expect(rows.reduce((sum,d)=>sum+d.duration_sec,0)).toBe(count*(count+1)/2)
    expect(rows.reduce((sum,d)=>sum+d.unknown_count,0)).toBe(count)
    expect(rows.reduce((sum,d)=>sum+d.zero_count,0)).toBe(count)
  })
})
