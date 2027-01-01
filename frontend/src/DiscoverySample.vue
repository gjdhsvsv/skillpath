<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  appended, appendedTotal, checkBatch, fastValues, fileCopies, groupedSales, groupedTotal, matchedPay,
  monthlySales, monthlyChart, people, planCopies, salesChart, salesFilters, salesInput, salesView, singleColumnTotal,
  sourceSheets, type DiscoveryKind, type Grid, type SalesFilter,
} from './discoverySamples'

const props = defineProps<{ kind: DiscoveryKind; compact?: boolean; chartMonthly?: boolean }>()
const alternate = ref(false)
const filter = ref<SalesFilter>('store')
const runs = ref(0)
watch(() => [props.kind, props.compact], () => {
  alternate.value = false
  filter.value = 'store'
  runs.value = 0
})

const pay = computed(() => matchedPay(alternate.value))
const cart = computed(() => alternate.value ? 4 : 3)
const batch = computed(() => checkBatch(alternate.value ? [] : fastValues))
const chart = computed(() => {
  const rows = props.chartMonthly ? monthlyChart : salesChart
  return alternate.value ? [...rows].reverse() : rows
})
const files = computed(() => {
  const initial = planCopies(fileCopies)
  return runs.value > 1 ? planCopies(initial.map(row => row.after)) : initial
})
const inputs = computed<Grid[]>(() => {
  switch (props.kind) {
    case 'append': return sourceSheets
    case 'match': return [people, pay.value.pay]
    case 'group': return [monthlySales]
    case 'analysis': return [salesInput]
    default: return []
  }
})
const output = computed<Grid | undefined>(() => {
  switch (props.kind) {
    case 'append': return appended
    case 'match': return pay.value.result
    case 'group': return groupedSales
    case 'analysis': return salesView(filter.value)
    case 'rename':
      if (props.compact || alternate.value) return { ...appended, caption: '表头统一后的明细' }
      return {
        caption: '按原列名直接拼接', labels: ['门店', '金额', '金额（元）'],
        lines: sourceSheets.flatMap((s, i) => s.lines.map(([, store, amount]) =>
          [store, i === 0 ? amount : '—', i === 1 ? amount : '—'])),
      }
    case 'files':
      if (props.compact) return {
        caption: '可安全改名的副本', labels: ['原名', '新名'],
        lines: files.value.filter(row => !row.reason).map(row => [row.name, row.after]),
      }
      return {
        caption: '练习副本清单', labels: ['文件副本', '目标名称', runs.value ? '结果' : '预览'],
        lines: files.value.map(row => [row.name, row.target, row.reason || (runs.value ? '已改名' : '可改名')]),
      }
    case 'fast': return {
      caption: '按记录编号检查金额', labels: ['编号', '金额文本', '处理结果'], lines: batch.value.lines,
    }
  }
})
const totals = computed(() => {
  switch (props.kind) {
    case 'append': return ['2 行 + 1 行 → 3 行', '合计 ' + appendedTotal + ' 元']
    case 'match': return ['花名册仍是 2 行', '新增 1 列工资']
    case 'group': return ['5 笔明细 → 3 家门店', '合计 ' + groupedTotal + ' 元']
    case 'analysis': return ['8 行中有 6 笔有效', '当前选出 ' + output.value!.lines.length + ' 笔']
    case 'rename': return ['只加「金额」' + singleColumnTotal + ' 元', '统一后 ' + appendedTotal + ' 元']
    case 'files': return ['保留 5 份副本', runs.value > 1 ? '重跑改名 0 份' : runs.value ? '已改名 1 份' : '可改名 1 份']
    case 'fast': return ['有效 ' + batch.value.count + ' 笔', '合计 ' + batch.value.sum + ' 元']
    case 'chart': return ['3 家门店', props.chartMonthly ? '丙比新甲少 65 元' : '丙比甲少 65 元']
    case 'basics': return ['每件 12 元', cart.value + ' 件共 ' + 12 * cart.value + ' 元']
  }
})
</script>

<template>
  <div :key="kind" class="discovery-sample" :class="{ compact }">
    <div v-if="!compact" class="sample-intent">
      <p v-if="kind === 'append'">把两家店的销售记录上下接起来，每笔明细都保留。</p>
      <p v-else-if="kind === 'match'">{{ alternate ? '工资表已调换顺序。' : '两张表的工号顺序相反。' }}按相同工号找工资，行序变了也能对上人。</p>
      <p v-else-if="kind === 'group'">把同一个月、同一家店的销售额相加，每家只留一行。</p>
      <p v-else-if="kind === 'rename'">乙店的 50 元落在另一列。两列都记录销售金额，单位都是元，试试把它们改成同一个名字。</p>
      <p v-else-if="kind === 'files'">去掉文件名开头的两位数字和下划线，跳过重名。这里只操作示例，不会读取电脑上的文件。</p>
      <p v-else-if="kind === 'basics'">一件商品 12 元，改一下数量，看看程序会算出多少钱。</p>
      <p v-else-if="kind === 'fast'">按编号分别处理空值和格式错误。金额为零也算一笔。</p>
      <p v-else-if="kind === 'analysis'">甲店的空白和乙店的「待核」先放一边，丙店的 0 元保留。换个条件看看哪些记录符合。</p>
      <p v-else>柱子从 0 开始。甲、乙同高，换个行序看看每根柱子是否还对应原来的店。</p>
    </div>
    <details v-if="!compact && inputs.length" class="source" :open="kind === 'match'">
      <summary>{{ kind === 'match' ? '对照两张原表' : kind === 'group' ? '看 5 笔原始明细' : kind === 'analysis' ? '看清理前的 8 行' : '看两家店的原表' }}</summary>
      <div class="input-grids">
        <div v-for="input in inputs" :key="input.caption" class="sheet">
          <table>
            <caption>{{ input.caption }}</caption>
            <thead><tr><th v-for="name in input.labels" :key="name" scope="col">{{ name }}</th></tr></thead>
            <tbody>
              <tr v-for="(line, i) in input.lines" :key="i">
                <td v-for="(cell, j) in line" :key="j">{{ cell }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <p v-if="kind === 'append'" class="note">两张表的金额都以元计。先把「金额（元）」改为「金额」，再追加。</p>
    </details>

    <div v-if="kind === 'analysis' && !compact" class="tools" role="group" aria-label="筛选销售记录">
      <button v-for="item in salesFilters" :key="item.name" type="button"
        :aria-pressed="filter === item.name" @click="filter = item.name">{{ item.label }}</button>
    </div>
    <div v-if="kind === 'basics'" class="formula">
      <code>print(12 * {{ cart }})</code><span aria-hidden="true">→</span><output>{{ 12 * cart }}</output>
    </div>
    <div v-else-if="kind === 'chart'" class="plot" role="img"
      :aria-label="'门店销售额，从零起算。' + chart.map(s => s.store + '店 ' + s.value + ' 元').join('，')">
      <div v-for="store in chart" :key="store.store" class="store">
        <strong>{{ store.value }} 元</strong>
        <i :style="{ height: store.value + '%' }"></i>
        <span>{{ store.store }}</span>
      </div>
    </div>
    <div v-else-if="output" class="sheet result">
      <table>
        <caption>{{ output.caption }}</caption>
        <thead><tr><th v-for="name in output.labels" :key="name" scope="col">{{ name }}</th></tr></thead>
        <tbody>
          <tr v-for="(line, i) in output.lines" :key="i"
            :class="{ accent: (kind === 'files' && !files[i]?.reason) || (kind === 'append' && i === 2) }">
            <td v-for="(cell, j) in line" :key="j"
              :class="{ added: kind === 'match' && j === 2, different: kind === 'rename' && !compact && !alternate && i === 2 && j === 2 }">{{ cell }}</td>
          </tr>
          <tr v-if="!output.lines.length"><td :colspan="output.labels.length">空列表 · 没有记录</td></tr>
        </tbody>
      </table>
    </div>
    <div class="totals" aria-live="polite" aria-atomic="true">
      <span>{{ totals[0] }}</span><strong>{{ totals[1] }}</strong>
    </div>

    <template v-if="!compact">
      <p v-if="kind === 'files'" class="note">两份甲文件都指向甲.xlsx，乙.xlsx 已经存在。{{ runs > 1 ? '丙.xlsx 已没有编号，重跑不会继续改名。' : '只有 04_丙.xlsx 可以安全改成丙.xlsx。' }}</p>
      <p v-else-if="kind === 'fast'" class="note">
        {{ batch.blank.length ? '空值为 ' + batch.blank.join('、') + ' 号，格式错误为 ' + batch.invalid.join('、') + ' 号。' : '本次没有空值或格式错误，上一批的编号和合计也已清零。' }}
      </p>
      <p v-else-if="kind === 'analysis'" class="note">汇总全部销售额时，记得回到 6 笔有效明细。</p>
      <p v-else-if="kind === 'rename' && alternate" class="note">列名对齐后，乙店的 50 元也算进来了。换一批表时，先核对含义和单位。</p>
      <div v-if="!['append', 'group', 'analysis'].includes(kind)" class="tools">
        <template v-if="kind === 'files'">
          <button type="button" @click="runs++">{{ runs ? '再运行一次' : '按预览改名' }}</button>
          <button v-if="runs" type="button" @click="runs = 0">重置副本</button>
        </template>
        <button v-else-if="kind === 'basics'" type="button" @click="alternate = !alternate">改成 {{ alternate ? 3 : 4 }} 件</button>
        <button v-else-if="kind === 'match'" type="button" @click="alternate = !alternate">调换工资表顺序</button>
        <button v-else-if="kind === 'rename'" type="button" @click="alternate = !alternate">{{ alternate ? '还原表头' : '统一为「金额」' }}</button>
        <button v-else-if="kind === 'chart'" type="button" @click="alternate = !alternate">调换门店顺序</button>
        <button v-else-if="kind === 'fast'" type="button" @click="alternate = !alternate">{{ alternate ? '再处理这 4 条' : '接着处理空列表' }}</button>
      </div>
      <details v-if="kind === 'files' || kind === 'basics'" class="source">
        <summary>{{ kind === 'files' ? '文件名以「草稿_」开头呢？' : '试试让程序读入单价' }}</summary>
        <p v-if="kind === 'files'" class="note">这是另一条规则。比如「草稿_丁.xlsx」改为「丁.xlsx」，同样先检查重名。上面的练习只去掉两位数字和下划线。</p>
        <template v-else>
          <code>print(int(input()) * {{ cart }})</code>
          <p class="note">输入 12，程序先用 int 把文本转成整数，再乘以 {{ cart }}，输出 {{ 12 * cart }}。</p>
        </template>
      </details>
    </template>
  </div>
</template>

<style scoped>
.discovery-sample { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; min-width: 0; color: var(--ink); font-size: var(--text-aux); overflow-wrap: anywhere; }
.sample-intent p { font-size: var(--text-body); }
.source { min-width: 0; }
.source summary { min-height: 34px; padding: 4px 0; color: var(--green); font-weight: 500; }
.source .note { margin-top: 8px; }
.input-grids { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 10px; align-items: start; }
.sheet { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.sheet table { width: 100%; border-spacing: 0; text-align: left; font-size: inherit; }
.sheet caption { color: var(--muted); font-size: var(--text-label); padding: 7px 10px; text-align: left; }
.result caption { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.sheet :is(th,td) { padding: 6px 10px; font-weight: 400; border-top: 1px solid var(--line); }
.sheet :is(th,td):last-child { text-align: right; }
.sheet th { background: var(--subtle); color: var(--muted); font-weight: 500; }
.result th { border-top: none; }
.sheet .accent, .sheet .added { background: var(--soft); color: var(--green); }
.sheet .different { background: var(--amber-soft); color: var(--amber); }
.tools, .totals, .formula { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.totals { justify-content: space-between; }
.totals strong { color: var(--green); font-weight: 600; }
.note { color: var(--muted); }
.tools button { border: 1px solid var(--border); color: var(--green); border-radius: var(--radius); padding: 7px 12px; font-weight: 500; min-height: 40px; }
.tools button:hover, .tools button[aria-pressed=true] { background: var(--soft); border-color: var(--green); }
.formula { justify-content: space-evenly; background: var(--subtle); padding: 20px 10px; border-radius: var(--radius); }
.formula output { color: var(--green); font-weight: 600; font-size: 24px; }
.discovery-sample code { font-family: Consolas, monospace; }
.plot { display: flex; margin: 30px 0; padding: 0 8px; border-bottom: 1px solid var(--field); }
.store { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; width: 33.33%; height: 96px; }
.store i { background: var(--green); width: min(50%, 58px); flex-shrink: 0; border-radius: 4px 4px 0 0; }
.store strong { font-weight: 500; white-space: nowrap; }
.store span { position: absolute; top: calc(100% + 3px); }
.compact { gap: 6px; font-size: var(--text-label); }
.compact .sheet :is(th,td) { padding: 3px 7px; }
.compact .formula { padding-block: 8px; }
.compact .store { height: 58px; }
</style>
