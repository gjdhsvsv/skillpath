<script setup lang="ts">
import { computed, ref } from 'vue'
import { monthlySales, monthlyChart, salesChart, salesFilters, salesInput, salesView, type SalesFilter } from './discoverySamples'

const props = defineProps<{ chart: boolean; topicId: string; initialMonthly?: boolean; locked?: boolean }>()
const filter = ref<SalesFilter>('all')
const monthly = ref(!!props.initialMonthly)
const emit = defineEmits<{ sample: [monthly: boolean] }>()
function choose(next: boolean) {
  if (next === monthly.value || props.locked) return
  monthly.value = next
  notice.value = ''
  emit('sample', next)
}
const reverse = ref(false)
const copied = ref('')
const notice = ref('')
const guidance: Record<string, string> = {
  'py.files': '先看每行代表什么。要做筛选，找逐笔销售明细，保留原始记录。',
  'py.read': '示例用 read_excel 读入后有 8 行。先核对行数，不要边读边删。',
  'py.numeric': '同时保留原值和转换值，看看哪些记录不能转成数字。',
  'py.missing': '把没填的金额和格式错误分别记下。0 是真实数值，也要保留。',
  'py.mask': '至少 40 元包含 40。先筛金额，看看哪些行留下来。',
  'py.conditions': '同时满足两个条件时，对两边分别加括号，用 & 连接。',
  'py.group': '先回到全部有效行，再按门店求和。用筛选结果分组会漏掉其他门店。',
}
const chartGuidance: Record<string,string> = {
  'py.files': '找一张每店一行的汇总表。若手上是销售明细，需要先按门店分组求和。',
  'py.read': '读入后应该只有 3 行，每行有门店和销售额。换顺序时要整行一起移动。',
  'py.bar': '从零起画。柱子高度用销售额，横轴用同一行的店名。调换顺序再对照一次。',
  'py.figure': '在绘制后、关闭画布前调用 Figure.savefig。重新打开图片，检查中文、单位和边缘。',
}
const sales = computed(() => salesView(filter.value).lines)
const totals = computed(() => salesChart.map(({store}) => {
  const rows = salesView('all').lines.filter(([s]) => s === store)
  return {store, count:rows.length, sum:rows.reduce((n, r) => n + Number(r[1]), 0)}
}))
const input = salesInput.lines.map(([store, amount]) => [store, amount === '空白' ? '' : amount])
const csv = ['门店,金额', ...input.map(row => row.join(','))].join('\n')
const chartRows = computed(() => {
  const values = monthly.value ? monthlyChart : salesChart
  return reverse.value ? [...values].reverse() : values
})
const chartCode = computed(() => [
  'import matplotlib.pyplot as plt',
  '# 若中文缺字，换成本机已安装的中文字体',
  'plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"]',
  'stores = ' + JSON.stringify(chartRows.value.map(s => s.store)),
  'amounts = ' + JSON.stringify(chartRows.value.map(s => s.value)),
  'fig, ax = plt.subplots()',
  'bars = ax.bar(stores, amounts)',
  'ax.bar_label(bars, padding=3)',
  'ax.set_ylim(0, 120)',
  'ax.set_ylabel("销售额（元）")',
  'fig.savefig("门店销售额.png", dpi=150, bbox_inches="tight")',
  'plt.close(fig)',
].join('\n'))
async function copy() {
  try {
    await navigator.clipboard.writeText(csv)
    copied.value = '已复制八行及表头。'
  } catch { copied.value = '请手动复制下方原始内容。' }
}
function table() {
  const contents = ['门店,销售额', ...chartRows.value.map(row => row.store + ',' + row.value)].join('\r\n')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob(['\ufeff', contents], { type:'text/csv;charset=utf-8' }))
  link.download = monthly.value ? '练习03加04汇总.csv' : '三店样表.csv'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
function png() {
  // Render only the fixed synthetic sample. No network or canvas upload.
  const canvas = document.createElement('canvas')
  canvas.width = 800
  canvas.height = 500
  const ctx = canvas.getContext('2d')
  if (!ctx) { notice.value = '暂时无法生成图片，可直接对照上方数据。'; return }
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, 800, 500)
  ctx.fillStyle = '#143d33'
  ctx.font = 'bold 26px sans-serif'
  ctx.fillText('门店销售额（元）', 48, 49)
  ctx.font = '22px sans-serif'
  ctx.textAlign = 'center'
  for (const tick of [0, 50, 100]) {
    ctx.fillStyle = '#52625e'
    ctx.fillText(String(tick), 52, 420 - tick * 3 + 7)
    ctx.fillStyle = tick ? '#dce8e5' : '#52625e'
    ctx.fillRect(85, 420 - tick * 3, 675, tick ? 1 : 2)
  }
  chartRows.value.forEach(({store,value},i) => {
    const x = 195 + i * 220
    ctx.fillStyle = '#256957'
    ctx.fillRect(x - 56, 420 - value * 3, 112, value * 3)
    ctx.fillStyle = '#142d27'
    ctx.fillText(value + ' 元', x, 407 - value * 3)
    ctx.fillText(store + '店', x, 458)
  })
  const link = document.createElement('a')
  link.href = canvas.toDataURL('image/png')
  link.download = monthly.value ? '追加练习门店销售额.png' : '门店销售额.png'
  link.click()
  notice.value = '已生成静态示例图。请打开图片，核对店名、单位与零起点。'
}
</script>

<template>
  <section class="sales-practice">
    <div class="question">
      <h2>{{ chart ? '换了行序，店名和金额还配得上吗？' : '八笔记录中，哪些金额可以用来分析？' }}</h2>
      <p>{{ (chart ? chartGuidance : guidance)[topicId] }}</p>
    </div>
    <template v-if="chart">
      <div class="tools">
        <button type="button" :aria-pressed="!monthly"  :disabled="locked" @click="choose(false)">三店汇总</button>
        <button type="button" :aria-pressed="monthly"  :disabled="locked" @click="choose(true)">追加练习汇总</button>
        <button type="button" @click="reverse = !reverse; notice = ''">调换门店顺序</button>
      </div>
      <template v-if="monthly">
        <p>03 统一金额列，04 只加丙店。新甲 75 + 25、新乙 40 + 60、丙 35。五笔先按门店归为三行，再逐店绘图。</p>
        <details>
          <summary>看五笔明细和按店求和的写法</summary>
          <table>
            <caption>练习 03 ＋ 04 · 金额（元）</caption>
            <tbody><tr v-for="([store,value],i) in monthlySales.lines" :key="i">
              <th scope="row">{{ store }}</th><td>{{ value }}</td>
            </tr></tbody>
          </table>
          <p>用上一步合并后的明细表 df，按店名分组。先求和，再整行排序。</p>
          <pre><code>summary = (df.groupby("门店", as_index=False, sort=False)["金额"]
             .sum().rename(columns={"金额": "销售额"}))
print(summary)</code></pre>
        </details>
      </template>
      <p v-else>独立样表的三家店已经各占一行，可以直接画图。</p>
      <table>
        <caption>绘图输入 · 销售额（元）</caption>
        <tbody>
          <tr><th scope="row">门店</th><td v-for="n in chartRows" :key="n.store">{{ n.store }}</td></tr>
          <tr><th scope="row">销售额</th><td v-for="n in chartRows" :key="n.store">{{ n.value }}</td></tr>
        </tbody>
      </table>
      <div class="plot" role="img" :aria-label="'从零起算。' + chartRows.map(n => n.store + '店 ' + n.value + ' 元').join('，')">
        <span v-for="n in chartRows" :key="n.store"><strong>{{ n.value }} 元</strong>
          <i :style="{ height: n.value + 'px' }" /><b>{{ n.store }}店</b>
        </span>
      </div>
      <p>从 0 元起算，合计 {{ chartRows.reduce((sum, row) => sum + row.value, 0) }} 元。</p>
      <div class="tools">
        <button type="button" class="secondary" @click="table">下载三行表 · CSV</button>
        <button type="button" class="secondary" @click="png">下载当前示例图 · PNG</button>
      </div>
      <p v-if="notice" role="status">{{ notice }}</p>
      <details>
        <summary>用 Python 绘图和保存</summary>
        <p>使用装有 Matplotlib 3.4 或更新版的 Python。在空目录中运行，文件会写到当前目录，已有同名文件会被替换。</p>
        <pre><code>{{ chartCode }}</code></pre>
      </details>
    </template>
    <template v-else>
      <table>
        <caption>清洗对照 · {{ sales.length }} 行符合当前条件</caption>
        <thead><tr><th scope="col">门店</th><th scope="col">原值</th><th scope="col">转换后</th><th scope="col">筛选</th></tr></thead>
        <tbody>
          <tr v-for="([store, amount],i) in salesInput.lines" :key="i">
            <td>{{ store }}</td><td>{{ amount }}</td>
            <td>{{ typeof amount === 'number' ? amount : '缺失' }}</td>
            <td>{{ typeof amount !== 'number' ? amount === '空白' ? '未填' : '格式错误' :
              sales.some(([s,v]) => s === store && v === amount) ? '保留' : '未选' }}</td>
          </tr>
        </tbody>
      </table>
      <div class="tools" role="group" aria-label="筛选销售记录">
        <button v-for="item in salesFilters" :key="item.name" type="button" :aria-pressed="filter === item.name"
          @click="filter = item.name">{{ item.label }}</button>
      </div>
      <p aria-live="polite">当前 {{ sales.length }} 行 · {{ sales.map(([s,v]) => s + '店 ' + v + ' 元').join('、') }}</p>
      <p>0 元是有效记录，空白和「待核」先分开核对。完整 6 笔分组后为{{ totals.map(n => n.store + '店 ' + n.count + ' 笔 ' + n.sum + ' 元').join('，') }}。</p>
      <details>
        <summary>复制八行样表和查看清洗写法</summary>
        <p>把下面的文本另存为 UTF-8 的 sales.csv。第三条金额为空，末条为 0。</p>
        <button type="button" class="secondary" @click="copy">复制原始 CSV</button> {{ copied }}
        <pre><code>{{ csv }}</code></pre>
        <pre><code>import pandas as pd
df = pd.read_csv("sales.csv", keep_default_na=False)
df["数值"] = pd.to_numeric(df["金额"], errors="coerce")
valid = df.dropna(subset=["数值"])
print(valid[(valid["门店"] == "乙") &amp; (valid["数值"] &gt;= 40)])
print(valid.groupby("门店")["数值"].agg(["size", "sum"]))</code></pre>
      </details>
    </template>
    <small>站内合成示例 · 免费 · 手机可操作，代码请在电脑上试用。</small>
  </section>
</template>

<style scoped>
.sales-practice,.question { display:grid; gap:14px; min-width:0; }
.sales-practice > * { min-width:0; }
.question { gap:6px; }
h2 { font-size:21px; }
p,small,caption { color:var(--muted); }
table,button,p,details { font-size:var(--text-aux); }
table { width:100%; border-spacing:0; border:1px solid var(--line); border-radius:9px; }
td,th,caption { padding:7px; text-align:left; }
tr + tr > *,thead + tbody td { border-top:1px solid var(--line); }
th { font-weight:500; }
.tools { display:flex; gap:4px; flex-wrap:wrap; }
button { color:var(--green); padding:8px 10px; min-height:40px; border-radius:8px; justify-self:start; }
button[aria-pressed=true] { background:var(--soft); font-weight:600; }
.plot { display:flex; height:144px; margin-bottom:28px; border-bottom:1px solid var(--muted); }
.plot span { flex:1 1 0; display:flex; flex-direction:column; justify-content:flex-end; align-items:center; gap:4px; position:relative; }
.plot i { background:var(--green); width:45%; border-radius:5px 5px 0 0; }
.plot b { position:absolute; top:100%; font-weight:400; }
.plot strong { color:var(--green); font-weight:500; }
summary { color:var(--green); cursor:pointer; }
details > * + * { margin-top:10px; }
pre { white-space:pre-wrap; padding:10px; background:var(--subtle); border-radius:8px; overflow-wrap:anywhere; }
</style>
