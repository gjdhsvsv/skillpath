import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { initialIdea, goalBody } from './discovery'
import { routeCoverage, scopeDescription, chapterFormat } from './discoveryCoverage'
import type { Preview, Step } from './learning'
import DiscoveryPlan from './DiscoveryPlan.vue'

function preview(template: string | null, topics: string[], matched: string[] = [], skipped: string[] = [], s4 = false) {
  const idea = initialIdea()
  idea.template_id = template
  const steps: Step[] = topics.map(topic_id => ({
    topic_id, title:topic_id, device:'any', minutes:matched.includes(topic_id) ? 8 : 99,
    reason:'', completion_rule:'', material:matched.includes(topic_id) ? {
      language:'en', kind:'reference', item_id:'demo', resource_title:'Source', title:'Chapter', url:null,
    } : null,
  }))
  const data: Preview = {
    goal:{...goalBody(idea), options:idea.preferences, criteria:''}, input_revision:1, missing:[],
    plan:{gaps:[],stages:[{ordinal:1,title:'阶段',milestone:'',skipped,steps,gaps:[],primary:null,alternatives:[]}]},
  }
  const info=routeCoverage(data, s4)
  const html=() => renderToString(createSSRApp({ render:() => h(DiscoveryPlan, {idea,info,writable:true}) }))
  return { info, html }
}

describe('route availability after filters', () => {
  it.each([
    ['sales-chart','py.figure','保存'],
    ['sales-analysis','py.group','按门店'],
    ['python-fast','py.lists','空字符串'],
  ])('the S4 example for %s survives skipping the first steps', async (id,topic,cue) => {
    const {info,html} = preview(id,[topic],[],['读表'],true)
    expect(info.counts).toEqual({chapter:0,example:1,missing:0})
    expect(info.chapterMinutes).toBe(0)
    const trial=await html()
    expect(trial).toContain(cue)
    expect(trial).not.toMatch(/月报练习|practice.zip|99 分钟/)
  })
  it('counts a chapter with a demo once without dropping its example', () => {
    const { info } = preview('excel-monthly',['py.read','py.rename'],['py.read'])
    expect(info.counts).toEqual({chapter:1,example:1,missing:0})
    expect(info.first.example).toBe(true)
    expect(info.chapterMinutes).toBe(8)
    expect(info.english).toBe(1)
    expect(chapterFormat(info.first.step.material!)).toBe('英文 · 参考资料')
  })
  it('offers a local calculation when all six chapters are missing', async () => {
    const {info,html}=preview('python-basics',['py.run','py.values','py.text','py.lists','py.branch','py.loop'])
    expect(info.counts).toEqual({chapter:0,example:6,missing:0})
    const page=await html()
    expect(page).toContain('改成 4 件试试')
    expect(page).not.toMatch(/0 分钟|99 分钟|<a /)
  })
  it('skipped reading does not reappear as a selected chapter or a download', async () => {
    const {info,html}=preview('excel-monthly',['py.rename','py.select','py.concat','py.check','py.export'],[],['列出文件','读取 Excel','字典映射'])
    expect(info.counts).toEqual({chapter:0,example:5,missing:0})
    expect(scopeDescription(info)).toContain('从“py.rename”开始，共 5 步')
    const page=await html()
    expect(page).toContain('找回少算的 50 元')
    expect(page).not.toMatch(/看甲乙两张样表|<a |99 分钟/)
  })
  it('does not classify a discovery chart as a lesson', async () => {
    const {info,html}=preview('sales-chart',['py.bar','py.figure'])
    expect(info.firstUsable).toBeUndefined()
    expect(info.counts).toEqual({chapter:0,example:0,missing:2})
    expect(await html()).toContain('还没有配套章节或站内示例')
  })
  it('keeps a missing start and suggests a real destination explicitly', async () => {
    const {info,html}=preview('html-tables',['py.text','py.dict'],['py.dict'])
    expect(info.startUnavailable).toBe(true)
    expect(info.firstUsable?.index).toBe(2)
    expect(await html()).toContain('可自行选择第 2 步')
  })
  it('prefers an earlier demo over jumping to a chapter', () => {
    const {info}=preview('file-organize',['py.run','py.files'],['py.files'])
    expect(info.firstUsable).toBe(info.first)
    expect(info.firstChapter.title).toBe('列出练习副本')
    expect(info.firstChapter.index).toBe(2)
  })
  it('allows unscoped header checks and keeps unrelated targets separate', () => {
    expect(preview(null,['py.rename']).info.first.example).toBe(true)
    expect(preview(null,['py.read']).info.first.example).toBe(false)
    expect(routeCoverage().steps).toHaveLength(0)
  })
})
