import type { Extension } from './extensionLessons'
import { apiScript, htmlScript } from './extensionScripts'

interface Output {
  fields: string[]
  rows: string[][]
}

export interface Sample {
  key: string
  label: string
  source: string
  result: string
  output?: Output
}

const venueRows = [
  ['上海,浦东', '8'],
  ['杭州', '5'],
  ['北京', '0'],
]
const venueHeader = ['地点', '人数']
function page(issues: boolean) {
  const row = (cells: string[], heading = false) => {
    const tag = heading ? 'th' : 'td'
    return '<tr>' + cells.map(s => '<' + tag + '>' + s + '</' + tag + '>').join('') + '</tr>'
  }
  const lines = [row(venueHeader, true), row([' 上海,浦东 ', '8'])]
  if (issues) lines.push(row(venueHeader, true), row(['南京']))
  lines.push(...venueRows.slice(1).map(r => row(r)))
  return [
    '<!doctype html>', '<html lang="zh-CN"><meta charset="utf-8"><title>开放日练习</title>',
    '<table><caption>开放时间</caption><tr><th>开始</th><td>10:00</td></tr></table>',
    '<table id="visitors">', '  <caption>到访人数</caption>',
    ...lines.map(s => '  ' + s), '</table></html>', '',
  ].join('\n')
}

const visitors = { fields: venueHeader, rows: venueRows }
const tables: Sample[] = [
  { key:'clean', label:'原始网页', source:page(false), output:visitors,
    result:'选中「到访人数」，2 列、3 行数据。上海,浦东 8 人，杭州 5 人，北京 0 人，共 13 人。' },
  { key:'issues', label:'重复表头和缺列', source:page(true), output:visitors,
    result:'以目标表头为第 1 行。跳过第 3 行重复表头、第 4 行南京缺少人数。仍导出 3 行，共 13 人。' },
  { key:'merged', label:'合并单元格', source:page(false).replace('<td>杭州</td>', '<td rowspan="2">杭州</td>').replace('<td>北京</td>', ''),
    result:'地点跨两行，不能直接逐行配对。请改用没有合并单元格的表。本次不写 CSV。' },
]

const replies: Sample[] = [
  { key:'success', label:'200 有记录', source:'{"rows":[\n  {"id":7,"count":0},\n  {"id":8},\n  {"count":12,"id":9}\n]}\n',
    output:{fields:['id','count'],rows:[['7','0'],['9','12']]},
    result:'输入 3 条。编号 7 的 0 有效，编号 8 缺少 count，编号 9 的数量是 12。导出 2 条，加上缺少字段的 1 条，合计 3 条。' },
  { key:'empty', label:'空列表', source:'{"rows":[]}\n', output:{fields:['id','count'],rows:[]},
    result:'HTTP 200，查询成功，0 条结果。CSV 只写表头。' },
  { key:'404', label:'404', source:'{"error":"not found"}\n',
    result:'HTTP 404，目标不存在。即使有错误正文也不解析记录，不写 CSV。' },
  { key:'offline', label:'无响应', source:'',
    result:'模拟超时，没有收到响应，状态码和正文都不可用。不解析，不写 CSV。' },
  { key:'blank', label:'空正文', source:'',
    result:'HTTP 200，正文为空，无法判断记录数。不解析，不写 CSV。' },
  { key:'broken', label:'损坏的 JSON', source:'{"rows":[',
    result:'HTTP 200，JSON 格式错误。第 1 行缺少结束符，不能当成空列表，不写 CSV。' },
  { key:'missing', label:'缺少 rows', source:'{"message":"ok"}\n',
    result:'HTTP 200，能解析 JSON，但缺少 rows。先核对响应结构，不写 CSV。' },
]

export function samples(template: Extension) {
  return template === 'html-tables' ? tables : replies
}

export function expectedCsv(data: Output) {
  const quote = (value: string) => /[,"\r\n]/.test(value) ? '"' + value.replaceAll('"', '""') + '"' : value
  return [data.fields, ...data.rows].map(row => row.map(quote).join(',') + '\r\n').join('')
}

export function files(template: Extension, sample: Sample) {
  const html = template === 'html-tables'
  const base = html ? 'venues' : 'response'
  const mode = sample.key === '404' || sample.key === 'offline' ? sample.key : 'success'
  return {
    fixture: { name: html ? 'venues.html' : 'response.json', text: sample.source },
    script: { name: base + '.py', text: html ? htmlScript : apiScript(mode) },
    expected: sample.output ? { name: base + '-expected.csv', text: expectedCsv(sample.output) } : undefined,
    target: base + '.csv',
  }
}
