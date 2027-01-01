import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import LessonContent from './LessonContent.vue'
import { contextualTitle, firstPack, hasLessonExample, isFirstPack, rows, total } from './lessonContent'
import { extensionGuide, sharedIdea } from './extensionLessons'
import { files, samples } from './extensionSamples'

function display(templateId: string | null, topicId: string, monthly = templateId === 'excel-monthly', hasMaterial = true, s4 = false) {
  return renderToString(createSSRApp({
    render: () => h(LessonContent, {
      templateId, topicId, monthly, hasMaterial, title: '某一步', s4,
    }, { dictionary: () => h('button', '临时查字典') }),
  }))
}

describe('first monthly input set', () => {
  it('uses the same headers and values as practice.zip and preserves the missing 50', () => {
    expect(firstPack.path).toBe('/exercises/practice.zip')
    expect(firstPack.sheet).toBe('销售明细')
    expect(firstPack.books.map(b => [b.file, b.header, b.rows.length])).toEqual([
      ['甲店月报.xlsx', '金额', 2], ['乙店月报.xlsx', '金额（元）', 1],
    ])
    expect(rows.map(r => [r.day, r.store, r.amount])).toEqual([
      ['2026-11-01', '甲', 120], ['2026-11-02', '甲', 80], ['2026-11-01', '乙', 50],
    ])
    const same = firstPack.books.filter(b => b.header === '金额').flatMap(b => b.rows)
    expect(same.reduce((sum, r) => sum + r.amount, 0)).toBe(200)
    expect(total).toBe(250)
  })

  it.each(['py.read', 'py.rename'])('provides an independent practice and solution on %s even with a gap', async topic => {
    const html = await display('excel-monthly', topic, true, false)
    for (const item of ['销售明细', '甲店月报.xlsx', '乙店月报.xlsx', '金额（元）', '自己练一练',
      '直接看解法', '看提示', '下载甲乙练习表', '原章节待补']) expect(html).toContain(item)
    expect(html.includes('临时查字典')).toBe(topic === 'py.rename')
    expect(html.indexOf('下载甲乙练习表')).toBeLessThan(html.indexOf('<details'))
    expect(html).not.toMatch(/<form|<input|提交|自评/)
  })

  it('rejects a fallback app shell and a truncated signature', () => {
    expect(isFirstPack(new TextEncoder().encode('<html>SkillPath</html>').buffer)).toBe(false)
    expect(isFirstPack(Uint8Array.of(80, 75, 3, 4).buffer)).toBe(false)
  })

  it('keeps dictionary practice distinct and provides intermediate data for skipped steps', async () => {
    const dictionary = await display('excel-monthly', 'py.dict')
    expect(dictionary).toContain('原列名')
    expect(dictionary).not.toMatch(/临时查字典|ZIP/)
    for (const topic of ['py.select', 'py.concat']) {
      const html = await display('excel-monthly', topic)
      expect(html).toContain('已统一表头')
      expect(html).not.toMatch(/金额（元）|筛选行|临时查字典/)
    }
    for (const topic of ['py.check', 'py.export']) {
      const html = await display('excel-monthly', topic)
      expect(html).toContain('已合并的明细')
      expect(html).toContain('250 元')
    }
  })
})

describe('offline examples for HTML tables and simulated responses', () => {
  it.each([
    ['html-tables','run values text html lists loop dict records table csv','venues.html','上海,浦东'],
    ['public-api','run values text dict query branch errors http lists json loop records fields csv','response.json','缺少 count'],
  ] as const)('supplies a worked example and local files for each %s position', async (template, topics, path, cue) => {
    const questions = new Set<string>()
    for (const name of topics.split(' ')) {
      const topic = 'py.' + name
      const guide = extensionGuide(template, topic)!
      expect(hasLessonExample(template, topic, true)).toBe(true)
      expect(hasLessonExample(template, topic, false)).toBe(['run','values','dict'].includes(name))
      const body = await display(template, topic, false, false, true)
      expect(body).toContain('data-topic="' + topic + '"')
      expect(body).toContain(guide.question)
      expect(body).toContain(guide.answer.replaceAll('"', '&quot;'))
      expect(body).toContain(cue)
      expect(body).toContain(path)
      expect(body).toContain('直接看解法')
      expect(body).toContain('当前没有匹配的配套章节')
      expect(body).not.toMatch(/暂无站内示例|月报|ZIP|<form|<input|<iframe|<a |提交|自评|计时/)
      questions.add(guide.question)
    }
    expect(questions.size).toBe(topics.split(' ').length)
  })

  it('keeps the five shared topics distinct across all ten positions', async () => {
    expect(Object.keys(sharedIdea)).toEqual(['py.text','py.lists','py.loop','py.records','py.csv'])
    for (const [topic, idea] of Object.entries(sharedIdea)) {
      const web = extensionGuide('html-tables', topic)!
      const api = extensionGuide('public-api', topic)!
      expect(web.code).not.toBe(api.code)
      expect(web.answer).not.toBe(api.answer)
      expect(await display('html-tables', topic, false, false, true)).toContain(idea)
      expect(await display('public-api', topic, false, false, true)).toContain(idea)
    }
    expect(hasLessonExample('public-api', 'py.table', true)).toBe(false)
    expect(hasLessonExample('html-tables', 'py.json', true)).toBe(false)
    expect(hasLessonExample(null, 'py.csv', true)).toBe(false)
    expect(hasLessonExample('file-organize', 'py.csv', true)).toBe(false)
    expect(hasLessonExample('html-tables', 'constructor', true)).toBe(false)
  })

  it('keeps the comma in the first field, skips both anomalous rows and stops on merged cells', () => {
    const [clean,issues,merged] = samples('html-tables').map(row => files('html-tables', row))
    expect(clean.expected?.text).toBe('地点,人数\r\n"上海,浦东",8\r\n杭州,5\r\n北京,0\r\n')
    expect(issues.fixture.text).toContain('<tr><td>南京</td></tr>')
    expect(issues.expected).toEqual(clean.expected)
    expect(merged.expected).toBeUndefined()
  })

  it('retains zero, distinguishes zero results from failure and keeps the fixtures local', () => {
    const data = samples('public-api').map(row => files('public-api', row))
    expect(data[0].expected?.text).toBe('id,count\r\n7,0\r\n9,12\r\n')
    expect(data[1].expected?.text).toBe('id,count\r\n')
    expect(data.slice(2).every(row => !row.expected)).toBe(true)
    for (const pack of data) {
      expect(pack.script.text).toContain('urllib.parse')
      expect(pack.script.text).not.toMatch(/urllib.request|urlopen|requests|https?:/)
    }
  })
})

describe('lesson and preview share the same example inventory', () => {
  it.each([
    ['excel-monthly', 'files read dict rename select concat check export', ''],
    ['python-basics', 'run values text lists branch loop', ''],
    ['python-fast', 'run values function dict records errors', 'lists loop branch'],
    ['file-organize', 'run values files naming conflicts errors move', 'text pathparts lists loop branch'],
    ['sales-analysis', 'files read mask conditions', 'numeric missing group'],
    ['sales-chart', 'files read', 'bar figure'],
    ['html-tables', 'run values dict', 'text html lists loop records table csv'],
    ['public-api', 'run values dict', 'text query branch errors http lists json loop records fields csv'],
    [null, 'run values rename', 'files read dict text check'],
  ] as const)('checks every delivered lesson body in %s', async (template, present, absent) => {
    for (const list of [present, absent]) {
      for (const topic of list.split(' ').filter(Boolean)) {
        const id = 'py.' + topic
        const expected = list === present
        expect(hasLessonExample(template, id)).toBe(expected)
        const html = await display(template, id, template === 'excel-monthly', false)
        expect(html.includes('class="question"')).toBe(expected)
        expect(html.includes('暂无站内示例')).toBe(!expected)
        if (!template) expect(html).not.toContain('ZIP')
      }
    }
    expect(hasLessonExample(template, 'py.not-present')).toBe(false)
  })
})

describe('purpose-specific practice', () => {
  it.each([
    ['python-fast', 'py.dict', '编号'],
    ['file-organize', 'py.files', '04_丙.xlsx'],
    ['sales-analysis', 'py.files', '8 行'],
    ['sales-analysis', 'py.read', '8 行'],
    ['sales-chart', 'py.files', '3 行'],
    ['sales-chart', 'py.read', '3 行'],
    ['html-tables', 'py.dict', '上海,浦东'],
    ['public-api', 'py.dict', '查询参数'],
  ])('keeps %s / %s separate from the monthly pack', async (template, topic, expected) => {
    const html = await display(template, topic)
    expect(contextualTitle(template, topic, '旧标题')).not.toBe('旧标题')
    expect(html).toContain(expected)
    expect(html).not.toMatch(/月报|下载|ZIP|练习包|临时查字典|exercises/)
  })

  it('keeps titles specific to the intended goal', () => {
    expect(contextualTitle('file-organize', 'py.files', '列出门店文件')).toBe('列出练习副本')
    expect(contextualTitle('excel-monthly', 'py.files', '列出门店文件')).toBe('列出门店文件')
    expect(contextualTitle(null, 'py.files', '自选步骤')).toBe('自选步骤')
  })

  it('does not infer monthly samples from custom steps or inconsistent preset data', async () => {
    for (const template of [null, 'unknown', 'sales-chart']) {
      const html = await display(template, 'py.read', true)
      expect(html).not.toMatch(/月报|ZIP|练习包|下载/)
    }
  })

  it('keeps short sales exercises and their boundary values separate from the full eight-row exercise', async () => {
    const mask = await display('sales-analysis', 'py.mask')
    const conditions = await display('sales-analysis', 'py.conditions')
    expect(mask).toContain('50 和 60 都符合')
    expect(conditions).toContain('只有甲店 60 元')
    expect(conditions).toContain('任意一个条件的有 3 笔')
    expect(mask + conditions).not.toMatch(/8 行|月报|ZIP/)
  })

  it('offers the first script and the nonnegative sum without an environment or submission', async () => {
    const html = await display('python-basics', 'py.run', false, false)
    for (const item of ['12 × 3 = 36 元', '48', 'int(input', 'price.py', '3 笔 20 元', '0 笔 0 元']) {
      expect(html).toContain(item)
    }
    expect(html).not.toMatch(/月报|ZIP|提交/)
  })
})
