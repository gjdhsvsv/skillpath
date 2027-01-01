import { expect, test } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { firstThree, initialIdea, scopeFor, toggleStep } from './discovery'
import { coverageFor, confirmedProposal, level, outcome, proposal } from './presetCoverage'
import { routeCoverage } from './discoveryCoverage'
import DiscoveryTrial from './DiscoveryTrial.vue'

const step = (topic_id:string,language:string|null=null) => ({topic_id,title:topic_id,language})
const monthly='excel-monthly'
const shared=['py.text','py.lists','py.loop','py.records','py.csv']

test('共用五个主题只在对应任务有真实内容时计入，开关变化时不保留旧数', () => {
  for(const id of ['html-tables','public-api']) {
    const summary={steps:[...shared.map(t=>step(t)),step('py.dict','en')],removed:[]}
    const on=coverageFor(id,summary,true)
    const off=coverageFor(id,summary,false)
    expect(on.counts).toEqual({chapter:1,example:5,missing:0})
    expect(on.grade).toBe('主要靠示例')
    expect(on.english).toBe(1)
    expect(on.allExamples).toBe(true)
    expect(outcome(id,on,true)).toContain('CSV')
    expect(off.counts).toEqual({chapter:1,example:0,missing:5})
    expect(off.grade).toBe('部分步骤待补')
    expect(outcome(id,off,false)).not.toContain('CSV')
  }
})
test('不能把别的任务、未知步骤或未匹配的预设当成可跟练',()=>{
  const unavailable=coverageFor('html-tables',{steps:[step('py.http'),step('py.json')],removed:[]},true)
  expect(unavailable.grade).toBe('内容待补')
  expect(unavailable.firstUsable).toBeUndefined()
  expect(outcome('html-tables',unavailable,true)).not.toContain('CSV')
  expect(level({chapter:2,example:1,missing:0})).toBe('可跟练')
  expect(level({chapter:8,example:0,missing:1})).toBe('部分步骤待补')
})
test('比较起点和过滤条件不写回原草稿。跨预设不复制手选材料或上次的略过',()=>{
  const i=initialIdea()
  i.template_id=i.source=monthly
  scopeFor(i,'read')
  toggleStep(i,'py.dict')
  i.preferences.selected_resources={'1':'A','4':'B'}
  const source=JSON.stringify(i)
  const filters={...i.preferences,language:'zh-CN' as const,session_min:15}
  const current=proposal(monthly,i,filters,'current')
  expect(current.preferences.known_topic_ids).toEqual(['py.files','py.read'])
  const next=proposal(monthly,i,filters,'read')
  expect(next.preferences.known_topic_ids).toEqual(firstThree)
  expect(confirmedProposal(next,['1']).preferences.selected_resources).toEqual({'4':'B'})
  expect(next.preferences.selected_resources).toEqual({'1':'A','4':'B'})
  const alternate=proposal('html-tables',i,filters,'read')
  expect(alternate.preferences).toMatchObject({session_min:15,language:'zh-CN',known_topic_ids:[],selected_resources:{}})
  expect(proposal(monthly,i,filters,'default').preferences.known_topic_ids).toEqual([])
  expect(JSON.stringify(i)).toBe(source)
})
test.each(['html-tables','public-api'])('确认目标前 %s 能用本地样本，不套用购物车或月报',async id=>{
  const info=routeCoverage(undefined,true)
  const view={...info,firstUsable:{step:{topic_id:'py.run'},title:'运行 Python 脚本'}}
  const html=await renderToString(createSSRApp({render:()=>h(DiscoveryTrial,{templateId:id,info:view as typeof info})}))
  expect(html).toContain('extension-practice')
  expect(html).toContain('直接看解法')
  expect(html).not.toMatch(/试一试购物算账|练习表.zip|合并月报/)
})
