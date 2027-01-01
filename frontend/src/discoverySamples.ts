import { practiceResult } from './practiceMonthly'
import { firstPack, rows, total } from './lessonContent'

export type DiscoveryKind = 'append' | 'match' | 'group' | 'files' | 'basics' | 'rename' | 'analysis' | 'chart' | 'fast'
export type SalesFilter = 'all' | 'minimum' | 'store' | 'strict'
type Cell = string | number
export type Grid = { caption: string; labels: string[]; lines: Cell[][] }

export const sourceSheets: Grid[] = firstPack.books.map(book => ({
  caption: book.file, labels: ['日期', '门店', book.header],
  lines: book.rows.map(row => [row.day, row.store, row.amount]),
}))
export const appended: Grid = {
  caption: '逐行追加后的明细', labels: ['日期', '门店', '金额'],
  lines: rows.map(row => [row.day, row.store, row.amount]),
}
export const appendedTotal = total
export const singleColumnTotal = firstPack.books.filter(b => b.header === '金额')
  .flatMap(b => b.rows).reduce((n, row) => n + row.amount, 0)

export const people: Grid = { caption: '花名册', labels: ['工号', '姓名'], lines: [['001', '小陈'], ['002', '小林']] }
export const salaries: Grid = { caption: '工资表', labels: ['工号', '工资（元）'], lines: [['002', 6000], ['001', 5000]] }
export function matchedPay(reversed: boolean) {
  const pay = reversed ? { ...salaries, lines: [...salaries.lines].reverse() } : salaries
  const amounts = new Map(pay.lines.map(([key, amount]) => [key, amount]))
  const result: Grid = {
    caption: '按工号补列后的花名册', labels: [...people.labels, '工资（元）'],
    lines: people.lines.map(([id, name]) => [id, name, amounts.get(id) ?? '缺失']),
  }
  return { pay, result }
}

// The five-row extension of the monthly exercise is separate from both the
// eight-line analysis exercise and the three-store standalone chart.
export const monthlySales: Grid = {
  caption: '同月的 5 笔明细', labels: ['门店', '金额（元）'],
  lines: practiceResult('04').rows.map(row => [row.store, row.amount]),
}
export function groupStores(lines: Grid['lines']): Grid['lines'] {
  const totals = new Map<Cell, { count: number; sum: number }>()
  for (const [store, amount] of lines) {
    const value = totals.get(store) ?? { count: 0, sum: 0 }
    value.count++
    value.sum += Number(amount)
    totals.set(store, value)
  }
  return [...totals].map(([store, value]) => [store, value.count, value.sum])
}
export const groupedSales: Grid = {
  caption: '每家门店一行', labels: ['门店', '笔数', '销售额（元）'],
  lines: groupStores(monthlySales.lines),
}
export const groupedTotal = groupedSales.lines.reduce((sum, row) => sum + Number(row[2]), 0)
export const salesChart = [{ store: '甲', value: 100 }, { store: '乙', value: 100 }, { store: '丙', value: 35 }]
export const monthlyChart = groupedSales.lines.map(([store, , value]) => ({store:String(store), value:Number(value)}))

export const salesInput: Grid = {
  caption: '清理前的 8 行销售记录', labels: ['门店', '金额'],
  lines: [['甲', 75], ['甲', 25], ['甲', '空白'], ['乙', 40], ['乙', 60], ['乙', '待核'], ['丙', 35], ['丙', 0]],
}
export const salesFilters: { name: SalesFilter; label: string }[] = [
  { name: 'all', label: '全部有效' }, { name: 'minimum', label: '至少 40 元' },
  { name: 'store', label: '乙店至少 40 元' }, { name: 'strict', label: '乙店大于 40 元' },
]
export function salesView(filter: SalesFilter): Grid {
  const lines = salesInput.lines.filter(([store, amount]) => {
    if (typeof amount !== 'number') return false
    if (filter === 'all') return true
    if (filter === 'minimum') return amount >= 40
    return store === '乙' && (filter === 'strict' ? amount > 40 : amount >= 40)
  })
  return { caption: '筛选后的销售明细', labels: ['门店', '金额（元）'], lines }
}

export const fileCopies = ['01_甲.xlsx', '02_甲.xlsx', '03_乙.xlsx', '乙.xlsx', '04_丙.xlsx']
export function planCopies(files: string[]) {
  const targets = files.map(name => name.replace(/^\d{2}_/, ''))
  return files.map((name, i) => {
    const target = targets[i]
    const reason = name === target ? '无需改名' : files.includes(target) ? '目标已存在' :
      targets.indexOf(target) !== targets.lastIndexOf(target) ? '两份重名' : ''
    return { name, target, reason, after: reason ? name : target }
  })
}

export const fastValues = ['12', '', '待核', '0']
export function checkBatch(values: string[]) {
  const blank: number[] = [], invalid: number[] = []
  let count = 0, sum = 0
  const lines = values.map((text, index) => {
    if (!text.trim()) blank.push(index + 1)
    else if (!/^[+-]?\d+$/.test(text.trim())) invalid.push(index + 1)
    else {
      count++
      sum += Number(text)
      return [index + 1, text, '有效']
    }
    return [index + 1, text || '空字符串', text.trim() ? '格式错误' : '空值']
  })
  return { count, sum, blank, invalid, lines }
}
