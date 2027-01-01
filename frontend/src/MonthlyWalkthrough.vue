<script setup lang="ts">
import { computed } from 'vue'
import { exercises, practiceResult, type PracticeGroup } from './practiceMonthly'

const props = defineProps<{ group: PracticeGroup; topicId: string; showVariant: boolean }>()
defineEmits<{code:[]}>()

const books = computed(() => exercises[props.group].sheets)
const result = computed(() => practiceResult(props.group))
const first = computed(() => props.group === '01')
const amountHeader = computed(() => books.value[1].header)
const counts = computed(() => result.value.stores.map(s => s.count).join(' + '))
const breakdown = computed(() => result.value.stores.map(s => s.amount).join(' + '))
const sampleRow = computed(() => books.value[1].rows[0])
const steps = [
  ['read','先数清销售明细'],
  ['rename','把各店的销售额放进同一列'],
  ['select','按名字选列'],
  ['concat','逐笔向下追加'],
  ['check','先看总数，再查每笔归属'],
  ['export','写出后重新打开'],
] as const
</script>

<template>
  <details class="monthly-walkthrough">
    <summary>从读表到复查 <small>第 {{ group }} 组 · 不用安装或下载</small></summary>
    <p>沿用这一组样表。即使略过了读表，也能在这里接上。展开和收起都不会改变学习位置。</p>
    <ol>
      <li v-for="[key,label] of steps" :key="key" :data-part="key"
        :aria-current="topicId === 'py.' + key ? 'step' : undefined">
        <h3>{{ label }} <span v-if="topicId === 'py.' + key">当前步骤</span></h3>
        <template v-if="key === 'read'">
          <p>工作簿里可能有多张表。用 <code>sheet_name="销售明细"</code> 指定标签，第一行作为表头。读完后查看列名并用 <code>len(table)</code> 数数据行。</p>
          <pre><code>table = pd.read_excel(path, sheet_name="销售明细")
print(table.columns.tolist(), len(table))</code></pre>
          <p v-for="book in books" :key="book.file" class="line">
            <b>{{ book.file }}</b> · {{ book.rows.length }} 行 · {{ book.reordered ? book.header + '、日期、门店' : '日期、门店、' + book.header }}
          </p>
        </template>
        <template v-else-if="key === 'rename'">
          <template v-if="first">
            <p>如果直接合并，pandas 会把不同列名分开。只对「金额」求和时，乙店那一格为空，求和默认跳过了它。乙店的 50 元还在旁边。</p>
            <table>
              <caption>改名前的两列，空格用「—」表示</caption>
              <thead><tr><th scope="col">门店</th><th scope="col">金额</th><th scope="col">金额（元）</th></tr></thead>
              <tbody>
                <tr v-for="row in result.rows" :key="row.store + row.day">
                  <td>{{ row.store }}</td><td>{{ row.store === '甲' ? row.amount : '—' }}</td>
                  <td>{{ row.store === '乙' ? row.amount : '—' }}</td>
                </tr>
              </tbody>
            </table>
            <p class="line">只加第一列金额，120 + 80 = 200 元。统一后，200 + 50 = 250 元。</p>
          </template>
          <p v-if="group === '02'">所有金额列都叫「金额」，只是顺序不同。保留原名，直接做下一步。</p>
          <template v-else>
            <p>本组已确认「{{ amountHeader }}」和「金额」表示相同的销售额，都用元。只改列名，保留原值。</p>
            <pre><code>table = table.rename(columns={"{{ amountHeader }}": "金额"})</code></pre>
            <p>如果看到「金额（万元）」，先停下来核对单位。只改列名就会把 1 万元当作 1 元。两列改名后重名也要先查来源。</p>
          </template>
        </template>
        <template v-else-if="key === 'select'">
          <p><code>table[["日期", "门店", "金额"]]</code> 会按列名取出这三列，并按给定的顺序放好。</p>
          <p v-if="!first">新乙原来把金额放在最左边。直接盖上新表头会把 {{ sampleRow.amount }} 写到日期列。按名字选好后，这一笔应为</p>
          <p v-else>乙店的那一笔应为</p>
          <p class="line">{{ sampleRow.day }}　{{ sampleRow.store }}　{{ sampleRow.amount }} 元</p>
        </template>
        <template v-else-if="key === 'concat'">
          <p>把整理好的各店明细放入 <code>parts</code>。<code>pd.concat(parts, ignore_index=True)</code> 逐行追加并重新编号，每笔保留一行。</p>
          <p class="line">{{ counts }} = {{ result.rows.length }} 行明细。合计不再加作一行。</p>
        </template>
        <template v-else-if="key === 'check'">
          <p>按门店分组数笔数、加金额，再把日期、门店、金额一起对回原表。即使总额没变，金额也可能记到了别的门店。</p>
          <p class="line">{{ result.stores.map(s => s.store + '店 ' + s.count + ' 笔').join(' · ') }}<br>{{ breakdown }} = {{ result.total }} 元</p>
          <p v-if="group === '04'">原来 03 的新甲和新乙各 100 元。少了 04 包就只有 4 笔 200 元，单独用 04 则只有丙店 1 笔 35 元。两包合用才是 5 笔 235 元。</p>
          <p v-if="group === '03' || group === '04'">例如新甲首笔是 75 元，新乙首笔是 40 元。即使交换这两笔后总额仍对，也要回到第一步重新核对来源。</p>
        </template>
        <template v-else>
          <p>把结果写入独立的 <code>outputs/合并明细.xlsx</code>。写完关闭工作簿，再分别读回「明细」和「门店汇总」。</p>
          <p>比对写入前后的每一行，明细应有 {{ result.rows.length }} 行，汇总应有 {{ result.stores.length }} 行。两张表各自合计都应为 {{ result.total }} 元，不要把两张表相加。</p>
          <p>同一份输入运行第二次，会生成「合并明细_2.xlsx」。如果行数变多，先检查 <code>inputs</code> 是否混入了上次结果或别组文件。</p>
        </template>
      </li>
    </ol>
    <p v-if="first && showVariant">想换一组数据试试，可以在上方选「04 追加丙店」。用第 03 组的两张表和第 04 组的丙店表，核对 5 笔共 235 元。</p>
    <button type="button" class="secondary" @click="$emit('code')">查看这一组的完整代码</button>
  </details>
</template>

<style scoped>
.monthly-walkthrough { padding:12px 14px; border-radius:10px; background:var(--subtle); font-size:var(--text-aux); }
summary,h3 { font-weight:600; color:var(--green); cursor:pointer; }
summary small,h3 span { margin-left:6px; color:var(--muted); font-size:var(--text-label); font-weight:400; }
h3 { font-size:inherit; cursor:auto; }
ol { display:grid; gap:16px; padding-inline-start:1.4em; margin:14px 0; list-style:decimal; }
li { min-width:0; }
li::marker { color:var(--green); font-weight:600; }
p,pre,table,button { margin-top:8px; }
code { font:inherit; font-family:Consolas,Menlo,monospace; }
pre,.line { padding:8px 10px; background:var(--surface); border-radius:7px; white-space:pre-wrap; overflow-wrap:anywhere; }
table { width:100%; border-collapse:collapse; text-align:left; }
caption { text-align:left; color:var(--muted); }
td,th { padding:5px; border-bottom:1px solid var(--line); }
</style>
