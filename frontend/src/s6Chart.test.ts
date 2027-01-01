import { expect, it } from 'vitest'
import { groupStores, monthlySales, groupedSales, groupedTotal, salesChart } from './discoverySamples'
import { practiceResult } from './practiceMonthly'

it('links the two real practice groups to the three keyed bars regardless of row order', () => {
  const rows = practiceResult('04').rows
  expect(rows.slice(0,4)).toEqual(practiceResult('03').rows)
  expect(monthlySales.lines).toEqual(rows.map(r => [r.store, r.amount]))
  expect(groupedTotal).toBe(235)
  expect(groupedSales.lines).toEqual([['新甲',2,100],['新乙',2,100],['丙',1,35]])
  const shuffled = [4,2,0,3,1].map(i => monthlySales.lines[i])
  expect(groupStores(shuffled)).toEqual([['丙',1,35],['新乙',2,100],['新甲',2,100]])
  expect(salesChart.map(s => [s.store, s.value])).toEqual([['甲',100],['乙',100],['丙',35]])
})
