import { expect, test } from 'vitest'
import { goalLabels, goalState, loggedLabel, markSummary, selectedGoal, type CalendarGoal } from './calendarProgress'

const logged = { records:1, actual_sec:900, estimated_sec:null, unknown:0 }
const a:CalendarGoal = { goal_id:'abce0001', title:'合并 Excel 月报', state:'active', skipped:false, mark:'checked', logged }
const b:CalendarGoal = { ...a, goal_id:'abce1002', title:'门店销售分析', mark:'unchecked' }

test('目标选项以 ID 去重，同名和前缀相同时仍能区分，改名保留选中身份', () => {
  const pair = { goals:[a,{...b,title:a.title}], logged }
  const options = goalLabels({read:pair,files:pair})
  expect([...options.keys()]).toEqual([a.goal_id,b.goal_id])
  expect(new Set(options.values()).size).toBe(2)
  expect(selectedGoal(pair,b.goal_id)?.mark).toBe('unchecked')
  expect(selectedGoal(pair,a.title)).toBeUndefined()
  pair.goals[1].title=b.title
  expect(selectedGoal(pair,b.goal_id)?.title).toBe(b.title)
  expect(goalLabels({read:pair}).get(b.goal_id)).toBe(b.title)
})
test('各目标独立，暂停与略过不作待办，没有依据不推断', () => {
  expect(markSummary([a,b])).toBe('2 个目标中已勾 1 个')
  expect(markSummary([a,{...b,state:'paused'}])).toBe('1 个在学目标中已勾 1 个')
  expect(goalState({...b,state:'paused'})).toBe('已暂停 · 未勾选')
  expect(goalState({...b,skipped:true})).toBe('已略过 · 未勾选')
  expect(goalState({...b,mark:'legacy'})).toBe('旧记录完成')
  expect(goalState({...b,mark:'review'})).toBe('依据待核对')
  expect(goalState({...b,mark:'unknown'})).toBe('未留存单独勾选信息')
})
test('计划分钟不参与实记，已知零秒、未知时长与估算单列', () => {
  expect(loggedLabel(logged)).toBe('实记 15 分钟')
  expect(loggedLabel({records:0,actual_sec:null,estimated_sec:null,unknown:0})).toBe('')
  expect(loggedLabel({records:3,actual_sec:0,estimated_sec:305,unknown:1}))
    .toBe('实记 0 秒 · 估算记录 5 分钟 5 秒 · 1 次未计时')
  expect(loggedLabel({records:1,actual_sec:null,estimated_sec:null,unknown:1})).toBe('1 次未计时')
})
