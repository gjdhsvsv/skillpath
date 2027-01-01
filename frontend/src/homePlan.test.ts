import { describe, expect, it } from 'vitest'
import { homePlan, samePlanStep } from './homePlan'
import type { Entry, Mode, Plan } from './calendar'
import type { CalendarGoal } from './calendarProgress'

const day = '2026-12-31'
const lesson = (task_id: string, changes: Partial<Entry> = {}) => ({
  task_id, day, title: '读取 Excel', goal_titles:['旧名'], change:'added', completed:false,
  start_min:720, minutes:12, locked:true, ...changes,
} as Entry)
const goal = (goal_id:string, changes:Partial<CalendarGoal> = {}) => ({
  title:'同名', goal_id, state:'active', mark:'unchecked', ...changes,
} as CalendarGoal)
function calendar(items:Entry[], mode:Mode='slots', goals = [goal('one')]) {
  const current: Pick<Plan, 'mode' | 'items' | 'status'> = { mode, items, status:'current' }
  return { today:day, sample_clock:false, current,
    task_progress:{ read:{ goals, logged:{ records:0, actual_sec:null, estimated_sec:null, unknown:0 } } },
  }
}

describe('首页仅展示本人已确认的下一项', () => {
  it('没有日历、候选、历史和未排入的任务都不显示', () => {
    expect(homePlan()).toBeUndefined()
    const source = calendar([lesson('read')])
    for (const status of ['candidate','history','rejected'] as const) {
      source.current.status = status
      expect(homePlan(source)).toBeUndefined()
    }
    expect(homePlan(calendar([lesson('read',{change:'unplaced'})]))).toBeUndefined()
  })
  it('按账号自然日和时刻排序，不用浏览器日期，也不改旧顺序', () => {
    const items = [lesson('late',{start_min:770}), lesson('next',{day:'2027-01-01',start_min:0}),
      lesson('done',{completed:true,start_min:30}),lesson('read')]
    const next = homePlan(calendar(items))!
    expect(next.item.task_id).toBe('read')
    expect(next.when).toBe('今日 12:00–12:12 · 预计 12 分钟 · 已锁定')
    expect(items[0].task_id).toBe('late')
  })
  it('周清单只有顺序，日清单没有具体时间', () => {
    const row = lesson('read',{day:null,start_min:null,list_order:2})
    const first = lesson('other',{day:null,start_min:null,list_order:1})
    const next = homePlan(calendar([row,first],'weekly'))!
    expect(next.item.task_id).toBe('other')
    expect(next.when).toContain('本周清单 · 未指定日期')
    expect(homePlan(calendar([{...row,day}],'daily'))?.when).toContain('今日清单 · 未指定时刻')
    expect(homePlan(calendar([row],'daily'))).toBeUndefined()
  })
  it('共享步骤只在目标与任务都相同时合并，名称无关', () => {
    const data = calendar([lesson('read')],'slots',[goal('same-a',{mark:'checked'}),goal('same-b')])
    const next = homePlan(data)!
    expect(next.context).toBe('同名 · same-b')
    expect(samePlanStep(next,'same-a','read')).toBe(false)
    expect(samePlanStep(next,'same-b','read')).toBe(true)
    expect(samePlanStep(next,'same-b','read2')).toBe(false)
    expect(samePlanStep(next,'same-b',null)).toBe(false)
    expect(samePlanStep({...next,item:{...next.item,recommendation_id:'more'}},'same-b','read')).toBe(false)
  })
  it('不催办暂停、已略过、达成、已勾或旧完成的目标', () => {
    const goals = [goal('a',{state:'paused'}),goal('b',{skipped:true}),goal('c',{state:'completed'}),
      goal('d',{mark:'checked'}),goal('e',{mark:'legacy'})]
    expect(homePlan(calendar([lesson('read')],'slots',goals))).toBeUndefined()
  })
  it('旧快照仅凭标题不能推断目标关联', () => {
    const next = homePlan(calendar([lesson('old')]))!
    expect(next.context).toBe('旧名')
    expect(samePlanStep(next,'one','old')).toBe(false)
  })
})
