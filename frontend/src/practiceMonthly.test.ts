import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { hasLessonExample } from './lessonContent'
import { exercises, groups, monthlyGuides, practiceResult, referencePython, type PracticeGroup } from './practiceMonthly'
import LessonContent from './LessonContent.vue'
import MonthlyPractice from './MonthlyPractice.vue'

const monthly = 'excel-monthly'
const render = (templateId: string | null, topicId: string, initialGroup: PracticeGroup = '01', s4 = true) =>
  renderToString(createSSRApp({
    render: () => h(LessonContent, {
      templateId, topicId, monthly: templateId === monthly, title: '合成测试', hasMaterial: false, s4, initialGroup,
    }, { dictionary: () => h('button', '临时查字典') }),
  }))

describe('the monthly practice inputs', () => {
  it('retains the original sparse fourth archive and pairs it with the third only', () => {
    expect(groups).toEqual(['01', '02', '03', '04'])
    expect(exercises['04'].downloads.map(d => d.path)).toEqual(['/exercises/rename.zip', '/exercises/extra.zip'])
    expect(exercises['04'].downloads[1].names).toEqual(['丙店月报.xlsx'])
    for (const group of ['02','03'] as const) expect(exercises[group].downloads[0].names).toEqual(['新甲月报.xlsx','新乙月报.xlsx'])
    expect(exercises['02'].sheets[1].header).toBe('金额')
    expect(exercises['03'].sheets[1].header).toBe('销售额')
    expect(exercises['02'].sheets[1].reordered && exercises['03'].sheets[1].reordered).toBe(true)
    expect(referencePython).toContain('folder.glob("*.xlsx")')
    expect(referencePython).toContain('root / "outputs"')
  })
  it.each([
    ['01', 3, 250, [['甲', 2, 200], ['乙', 1, 50]]],
    ['02', 4, 200, [['新甲', 2, 100], ['新乙', 2, 100]]],
    ['03', 4, 200, [['新甲', 2, 100], ['新乙', 2, 100]]],
    ['04', 5, 235, [['新甲', 2, 100], ['新乙', 2, 100], ['丙', 1, 35]]],
  ] as const)('%s has correct counts, amounts and source dates', async (id, count, total, stores) => {
    const actual = practiceResult(id)
    expect(actual.rows).toHaveLength(count)
    expect(actual.total).toBe(total)
    expect(actual.stores.map(s => [s.store, s.count, s.amount])).toEqual(stores)
    expect(actual.rows.every(r => r.day === '2026-11-01' || r.day === '2026-11-02')).toBe(true)
    const html = await render(monthly, 'py.rename', id)
    expect(html).toContain('data-group="' + id + '"')
    expect(html).toContain(count + ' 行明细 · 合计 ' + total + ' 元')
    expect(html.includes('为什么合计只有 200 元')).toBe(id === '01')
  })
})

describe('every practice guide is independent of chapter availability', () => {
  it.each(['files','read','dict','rename','select','concat','check','export'])('py.%s', async name => {
    const topic = 'py.' + name
    const guide = monthlyGuides[topic]
    expect(guide.hints).toHaveLength(2)
    expect(guide.questionHelp && guide.remedy && guide.snippet).toBeTruthy()
    const html = await render(monthly, topic)
    for (const label of [guide.question,guide.purpose,guide.focus,guide.hints[0],'直接看解法','查看参考结果',
      '遇到困难','参考解法','查看完整做法','复制完整代码','手机可看','教学复核待确认','合计 250 元']) expect(html).toContain(label)
    expect(html.includes('临时查字典')).toBe(name === 'rename')
    expect(html).not.toMatch(/<form|<input|提交|自评|开始计时|掌握/)
  })
  it('keeps the older card when the feature is disabled and never guesses the goal from a title', async () => {
    expect(await render(monthly, 'py.rename','01',false)).not.toContain('选择练习组')
    for (const preset of [null, 'unknown', 'sales-chart', 'public-api']) {
      expect(await render(preset, 'py.rename')).not.toContain('练习包')
      expect(await render(preset, 'py.read')).not.toContain('ZIP')
    }
  })
  it.each([
    ['python-fast','run values function lists loop dict records branch errors'],
    ['file-organize','run values text files pathparts lists loop naming branch conflicts errors move'],
    ['sales-analysis','files read numeric missing mask conditions group'],
    ['sales-chart','files read bar figure'],
  ])('gives %s an independent set of examples under the pilot', async (template, list) => {
    for (const id of list.split(' ')) {
      const topic = 'py.' + id
      const html = await render(template, topic)
      expect(hasLessonExample(template,topic,true)).toBe(true)
      expect(html).toContain('class="question"')
      expect(html).not.toMatch(/下载甲乙|练习包 01|合并明细.xlsx/)
    }
    expect(hasLessonExample(template,'py.unknown',true)).toBe(false)
  })
  it('preserves the old gap in each non-pilot preview', async () => {
    for (const [template, topic] of [['file-organize','py.text'],['python-fast','py.loop'],
      ['sales-analysis','py.group'],['sales-chart','py.figure']]) {
      expect(hasLessonExample(template,topic)).toBe(false)
      expect(await render(template,topic,'01',false)).toContain('暂无站内示例')
    }
  })
})

describe('Chinese monthly walkthrough for a learner starting at rename', () => {
  it.each(['rename','select','concat','check','export'])('keeps the whole chain available at py.%s', async step => {
    const html = await render(monthly, 'py.' + step)
    const guide = html.split('class="monthly-walkthrough"')[1].split('</details>')[0]
    expect(guide.match(/data-part="[^"]+"/g)).toEqual(
      ['read','rename','select','concat','check','export'].map(part => 'data-part="' + part + '"')
    )
    expect(guide).toContain('data-part="' + step + '" aria-current="step"')
    for (const s of ['销售明细','甲店月报.xlsx','乙店月报.xlsx','120 + 80 = 200 元',
      '200 + 50 = 250 元','金额（万元）','2 + 1 = 3 行明细','合并明细_2.xlsx','5 笔共 235 元']) expect(guide).toContain(s)
    expect(guide).not.toMatch(/<form|<input|上传|提交|勾选|计时/)
    expect(html).toContain('下载 report.py')
  })
  it('follows 03 + 04 inputs with per-row verification and a separate result', async () => {
    const html = await render(monthly,'py.export','04')
    const guide = html.split('class="monthly-walkthrough"')[1].split('</details>')[0]
    for (const s of ['新甲月报.xlsx','新乙月报.xlsx','丙店月报.xlsx','销售额、日期、门店',
      '100 + 100 + 35 = 235 元','2 + 2 + 1 = 5 行明细','汇总应有 3 行','75 元','40 元']) expect(guide).toContain(s)
    expect(guide).not.toContain('250 元')
    expect(referencePython).toContain('pd.testing.assert_frame_equal(check, detail')
    expect(referencePython).toContain('pd.testing.assert_frame_equal(by_store, totals')
  })
  it('never suggests or downloads a retired exercise', async () => {
    const card = (initialGroup:PracticeGroup) => renderToString(createSSRApp({
      render: () => h(MonthlyPractice,{ guide:monthlyGuides['py.rename'],topicId:'py.rename',hasMaterial:false,
        initialGroup,availableExercises:['01','02','03'] })
    }))
    expect(await card('01')).not.toContain('5 笔共 235 元')
    const unavailable = await card('04')
    expect(unavailable).toContain('组练习暂不可用')
    expect(unavailable).not.toMatch(/monthly-walkthrough|下载 report.py|查看完整做法/)
  })
})
