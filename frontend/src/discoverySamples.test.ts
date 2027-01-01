import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { describe, expect, it } from 'vitest'
import DiscoverySample from './DiscoverySample.vue'
import LessonContent from './LessonContent.vue'
import {
  appended, appendedTotal, checkBatch, fastValues, fileCopies, groupedSales, groupedTotal,
  matchedPay, monthlySales, planCopies, salesChart, salesInput, salesView, singleColumnTotal,
  sourceSheets, type DiscoveryKind,
} from './discoverySamples'

function render(kind: DiscoveryKind, compact = false) {
  return renderToString(createSSRApp({ render: () => h(DiscoverySample, { kind, compact }) }))
}

describe('exploration outcomes', () => {
  it('keeps all detail lines and places the total outside the table', async () => {
    expect(sourceSheets.map(t => t.lines.length)).toEqual([2, 1])
    expect(appended.lines.map(row => row.slice(1))).toEqual([['甲', 120], ['甲', 80], ['乙', 50]])
    expect([singleColumnTotal, appendedTotal]).toEqual([200, 250])
    const output = await render('append', true)
    expect(output.match(/<tbody.*?<\/tbody>/)?.[0].match(/<tr\b/g)).toHaveLength(3)
    expect(output.split('</table>')[1]).toContain('合计 250 元')
  })

  it('adds salaries by ID independently of the input order', () => {
    const initial = matchedPay(false)
    expect(initial.pay.lines.map(row => row[0])).toEqual(['002', '001'])
    expect(initial.result.lines).toEqual([['001', '小陈', 5000], ['002', '小林', 6000]])
    expect(matchedPay(true).result).toEqual(initial.result)
  })

  it('groups five monthly details separately from the chart and raw analysis sample', () => {
    expect(monthlySales.lines).toHaveLength(5)
    expect(groupedSales.lines).toEqual([['新甲', 2, 100], ['新乙', 2, 100], ['丙', 1, 35]])
    expect(groupedTotal).toBe(235)
    expect(salesChart.map(s => [s.store, s.value])).toEqual([['甲', 100], ['乙', 100], ['丙', 35]])
    expect(salesInput.lines).toHaveLength(8)
    expect(salesView('all').lines).toHaveLength(6)
    expect(salesView('all').lines).toContainEqual(['丙', 0])
    expect(salesView('minimum').lines).toHaveLength(3)
    expect(salesView('store').lines).toEqual([['乙', 40], ['乙', 60]])
    expect(salesView('strict').lines).toEqual([['乙', 60]])
  })

  it('only renames the safe copy and leaves five names intact on every rerun', () => {
    const preview = planCopies(fileCopies)
    expect(preview.map(f => f.reason)).toEqual(['两份重名', '两份重名', '目标已存在', '无需改名', ''])
    const next = preview.map(r => r.after)
    expect(next).toEqual(['01_甲.xlsx', '02_甲.xlsx', '03_乙.xlsx', '乙.xlsx', '丙.xlsx'])
    expect(planCopies(next).map(r => r.after)).toEqual(next)
    expect(fileCopies[4]).toBe('04_丙.xlsx')
  })

  it('does not carry amounts or invalid IDs into the next invocation', () => {
    expect(checkBatch(fastValues)).toMatchObject({ count: 2, sum: 12, blank: [2], invalid: [3] })
    expect(checkBatch([])).toEqual({ count: 0, sum: 0, blank: [], invalid: [], lines: [] })
    expect(checkBatch(fastValues)).toMatchObject({ count: 2, sum: 12, blank: [2], invalid: [3] })
  })

  it('provides a focused fix without borrowing the monthly ZIP or a dictionary step', async () => {
    const html = await renderToString(createSSRApp({ render: () => h(LessonContent, {
      templateId:null, topicId:'py.rename', monthly:false, title:'统一表头', hasMaterial:true,
    }) }))
    expect(html).toContain('为什么金额少了 50 元')
    expect(html).toContain('合计 250 元')
    expect(html).not.toMatch(/ZIP|临时查字典|下载/)
  })

  const previews: [DiscoveryKind, string][] = [
    ['append', '合计 250 元'], ['match', '新增 1 列工资'], ['group', '合计 235 元'],
    ['files', '可改名 1 份'], ['basics', '3 件共 36 元'], ['rename', '统一后 250 元'],
    ['analysis', '当前选出 2 笔'], ['chart', '丙比甲少 65 元'], ['fast', '合计 12 元'],
  ]
  it.each(previews)('has an interactive %s example and a read-only thumbnail', async (kind, outcome) => {
    const compact = await render(kind, true)
    expect(compact).toContain(outcome)
    expect(compact).not.toMatch(/<button|<summary|<input|<form|<a\b/)
    const full = await render(kind)
    expect(full).toContain(outcome)
    expect(full).toMatch(/<button|<summary/)
    expect(full).not.toMatch(/<form|<input|<a\b|下载|提交|ZIP/)
  })
  it.each([
    ['python-fast', 'py.function', 'summarize([])'],
    ['python-fast', 'py.errors', 'ValueError'],
    ['python-fast', 'py.records', '待核'],
    ['file-organize', 'py.conflicts', '甲.xlsx'],
    ['file-organize', 'py.move', '重名'],
  ])('lets learners skip to %s / %s with an independent practice', async (templateId, topicId, text) => {
    const html = await renderToString(createSSRApp({ render: () => h(LessonContent, {
      templateId, topicId, monthly:false, title:'练习', hasMaterial:false,
    }) }))
    expect(html).toContain(text)
    expect(html).toContain('直接看解法')
    expect(html).not.toMatch(/月报|ZIP|下载/)
  })
})
