import { expect, test } from 'vitest'
import type { LocationQuery } from 'vue-router'
import { dates, edited, frame, parseScope, saveFrame, searchFields, searchRequest, setSearchOwner } from './historySearch'
import { topicCaption } from './progress'

test('keep goal, day range, exact topic and page on the way back from a hit', () => {
  const goal_id = crypto.randomUUID()
  const parsed = parseScope({goal_id,topic_id:'py.rename',kind:'note',start:'2026-12-01',end:'2026-12-21',page:'2'})
  expect(parsed).toEqual({goal_id,topic_id:'py.rename',kind:'note',start:'2026-12-01',end:'2026-12-21',page:2})
  expect(dates({week:'2026-12-28'})).toEqual({start:'2026-12-28',end:'2027-01-03'})
})

test('illegal routes and duplicate bounds never silently expand into another scope', () => {
  const cases:LocationQuery[] = [{page:'0'},{page:'2.5'},{topic_id:''},{goal_id:'x'},{goal_id:['x','y']},
    {kind:'toString'},{kind:'none'},{start:'2026-02-29'},{end:'2026-02-01',start:'2026-02-02'},{item:'x'}]
  for(const params of cases){
    expect(()=>parseScope(params)).toThrow()
  }
})

test('private search text is scoped to a single login and removed when it ends', () => {
  const key = saveFrame('F','金额（元）')
  expect(key).not.toContain('金额')
  expect(frame('F',key)?.q).toBe('金额（元）')
  expect(frame('G',key)).toBeUndefined()
  setSearchOwner()
  expect(frame('F',key)).toBeUndefined()
})

test('knowledge captions present facts without inventing a level', () => {
  const base = {id:'py.rename',name:'统一表头',minutes:12,difficulty:1,domain_id:'python',description:'月报'}
  const counts = {record:0,note:0,bookmark:0,outcome:0,total:0}
  expect(topicCaption({...base,counts},true)).toBe('暂无相关记录')
  expect(topicCaption({...base,counts:{record:1,note:3,bookmark:1,outcome:1,total:6},marked:true},true))
    .toBe('想再看 · 有记录 · 笔记 3 · 收藏 1 · 作品 1')
})

test('only applied filters can paginate, including scoped dates and cleared keywords', () => {
  const applied = searchFields({ q:'月报', goal_id:crypto.randomUUID(),topic_id:'py.read', kind:'note',
    start:'2026-12-31', end:'2027-01-01' })
  expect(searchRequest({...applied,q:' 月报 '},applied,2).query.page).toBe('2')
  for (const changes of [{q:'金额（元）'},{q:''},{goal_id:crypto.randomUUID()},{goal_id:''},{topic_id:'py.rename'},
    {kind:'solution'},{start:'2027-01-01'},{end:'2026-12-31'},{end:''},searchFields()]) {
    const form = { ...applied, ...changes }
    expect(edited(form,applied)).toBe(true)
    const result = searchRequest(form,applied,3)
    expect(result.query.page).toBeUndefined()
    expect(result.query).not.toHaveProperty('q')
    expect(result.q).toBe(form.q)
    expect(applied.q).toBe('月报')
  }
  expect(searchRequest(applied,applied,3).query.page).toBe('3')
})

test('week bounds are shown as applied and invalid edits cannot replace the original list', () => {
  const applied = searchFields(parseScope({week:'2026-12-28'}))
  expect(applied).toMatchObject({start:'2026-12-28',end:'2027-01-03'})
  expect(()=>searchRequest({...applied,start:'2027-01-04'},applied,2)).toThrow('开始日期')
  expect(searchRequest(applied,applied,2).query).toMatchObject({page:'2',start:applied.start,end:applied.end})
})

test('separate history entries isolate edits, anchors and login boundaries', () => {
  const first = saveFrame('own','原关键词')
  const second = saveFrame('own','新关键词')
  const entry = frame('own',first)!
  entry.anchor = { key:'node~abc',index:8,y:1130 }
  entry.edit = searchFields({q:'未应用'})
  expect(frame('own',second)).toEqual({q:'新关键词'})
  expect(frame('own',first)?.edit?.q).toBe('未应用')
  setSearchOwner('other')
  expect(frame('own',first)).toBeUndefined()
  expect(frame('other',first)).toBeUndefined()
  expect(frame('other',second)).toBeUndefined()
  setSearchOwner()
})
