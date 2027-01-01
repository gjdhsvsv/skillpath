<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { ChevronDown, CircleHelp, Lightbulb } from '@lucide/vue'
import { exercises, groups, practiceResult, referencePython, type Guide, type PracticeGroup } from './practiceMonthly'
import ExerciseDownload from './ExerciseDownload.vue'
import ChartTrial from './ChartTrial.vue'
import MonthlyWalkthrough from './MonthlyWalkthrough.vue'

const props = defineProps<{
  goalId?: string
  availableExercises?: string[]
  guide: Guide; topicId: string; hasMaterial: boolean; initialGroup?: PracticeGroup; canRecordMethod?: boolean
}>()
const emit = defineEmits<{ practice: [group: PracticeGroup]; method: [] }>()
const id = useId()
const selected = ref<PracticeGroup>(props.initialGroup ?? '01')
watch(() => props.initialGroup, group => change(group ?? '01', true))
const available = (g:PracticeGroup) => !props.availableExercises || props.availableExercises.includes(g)
const practice = computed(() => exercises[selected.value])
const result = computed(() => practiceResult(selected.value))
const title = computed(() => {
  if (props.topicId !== 'py.rename' || selected.value === '01') return props.guide.question
  return selected.value === '02' ? '只有列顺序变了，也需要改名吗？' : '可以把「销售额」当作「金额」吗？'
})
const focus = ref<HTMLElement>()
const hint = ref(0)
const answer = ref(false)
const help = ref(false)
const offline = ref(false)
const script = ref<HTMLDetailsElement>()
const time = ref<5 | 15 | 30 | 0>(5)
const copied = ref('')
const source = ref<HTMLElement>()
const slots = [
  { minutes: 5, label: '5 分钟' }, { minutes: 15, label: '15 分钟' },
  { minutes: 30, label: '30 分钟' }, { minutes: 0, label: '手边没电脑' },
] as const
const intermediate = computed(() => ['py.select', 'py.concat', 'py.check', 'py.export'].includes(props.topicId))
const summaryStep = computed(() => ['py.check', 'py.export'].includes(props.topicId))
const columns = (header: string, reorder?: boolean) =>
  reorder ? [header, '日期', '门店'] : ['日期', '门店', header]
function change(group: PracticeGroup, restored = false) {
  if (group === selected.value) return
  selected.value = group
  hint.value = 0
  answer.value = help.value = offline.value = false
  copied.value = ''
  if (!restored) emit('practice', group)
}
function jump(el: HTMLElement | null | undefined) {
  if (!el) return
  el.focus({ preventScroll: true })
  el.scrollIntoView({ block: 'center' })
}
function jumpToMemo() { jump(document.querySelector<HTMLTextAreaElement>('.lesson-memo textarea')) }
function jumpToMaterials() {
  const area = document.getElementById('lesson-materials')
  if (!area) return
  area.tabIndex = -1
  jump(area)
}
async function readCode() {
  if (!script.value) return
  script.value.open = true
  await nextTick()
  jump(script.value.querySelector('summary'))
}
async function copyCode() {
  try {
    await navigator.clipboard.writeText(referencePython)
    copied.value = '已复制完整代码。'
  } catch {
    if (source.value) {
      const range = document.createRange()
      range.selectNodeContents(source.value)
      const selection = window.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
    }
    copied.value = '请手动复制下方代码。'
  }
}
function downloadCode() {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([referencePython], { type: 'text/plain;charset=utf-8' }))
  link.download = 'report.py'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
</script>

<template>
  <section class="monthly-practice" :data-group="selected" :aria-labelledby="id">
    <div class="question">
      <h2 :id="id" ref="focus" tabindex="-1">{{ title }}</h2>
      <p>{{ guide.purpose }}</p>
      <small>中文示例 · 免费 · 约 {{ guide.minutes }} 分钟 · 手机可看，电脑跟做</small>
    </div>
    <div class="groups" role="group" aria-label="选择练习组">
      <button v-for="group in groups" :key="group" type="button" :aria-pressed="selected === group"
        @click="change(group)">{{ group }} {{ available(group) ? exercises[group].name : '查看旧记录' }}</button>
    </div>
    <slot name="drafts" />
    <p v-if="!available(selected)" role="status">第 {{ selected }} 组练习暂不可用。可以在下方查看原来的解法和订正，或选择其他组继续。</p>
    <template v-else>
    <MonthlyWalkthrough :group="selected" :topic-id="topicId" :show-variant="available('04')" @code="readCode" />
    <div class="exercise" :key="selected">
      <p class="intro">{{ practice.instruction }}</p>
      <div class="row">
        <span>练习包 {{ selected }} · 销售明细</span>
        <ExerciseDownload v-for="file in practice.downloads" :key="file.path" :file="file" />
      </div>
      <p v-if="intermediate" class="intro">
        {{ summaryStep ? '以下是已合并的明细，直接从这里核对即可。' : '以下已统一表头，仍保留原来的列顺序。' }}
      </p>
      <div v-if="!summaryStep" class="sheets">
        <div v-for="sheet in practice.sheets" :key="sheet.file" class="sheet">
          <table>
            <caption>{{ sheet.file }} <small>{{ sheet.rows.length }} 行</small></caption>
            <thead><tr>
              <th v-for="col in columns(intermediate ? '金额' : sheet.header, sheet.reordered)" :key="col"
                :class="{ highlight: ['金额（元）','销售额'].includes(col) }" scope="col">{{ col }}</th>
            </tr></thead>
            <tbody>
              <tr v-for="line in sheet.rows" :key="line.day">
                <td v-if="sheet.reordered">{{ line.amount }}</td>
                <td>{{ line.day }}</td><td>{{ line.store }}</td>
                <td v-if="!sheet.reordered">{{ line.amount }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <div v-else class="sheet">
        <table>
          <caption>已合并的明细</caption>
          <thead><tr><th scope="col">日期</th><th scope="col">门店</th><th scope="col">金额</th></tr></thead>
          <tbody><tr v-for="r in result.rows" :key="r.store + r.day"><td>{{ r.day }}</td><td>{{ r.store }}</td><td>{{ r.amount }}</td></tr></tbody>
        </table>
      </div>
      <small>本页为合成练习，可直接看解法，无需下载。{{ guide.focus }}</small>
    </div>
    <div class="actions">
      <button type="button" class="answer-toggle" :aria-controls="id + '-answer'" :aria-expanded="answer" @click="answer = !answer">
        {{ answer ? '收起解法' : '直接看解法' }}<ChevronDown :size="15" />
      </button>
      <button type="button" :aria-expanded="!!hint" :aria-controls="id + '-hint'" @click="hint = hint ? 0 : 1">
        <Lightbulb :size="15" />{{ hint ? '收起提示' : '看提示' }}
      </button>
      <button type="button" :aria-expanded="help" :aria-controls="id + '-help'" @click="help = !help">
        <CircleHelp :size="16" />{{ help ? '收起帮助' : '遇到困难' }}
      </button>
      <slot v-if="topicId === 'py.rename'" name="dictionary" />
    </div>
    <div v-show="hint" :id="id + '-hint'" class="hints">
      <p><b>先观察</b>　{{ guide.hints[0] }}</p>
      <button v-if="hint === 1" class="link" type="button" @click="hint = 2">再给一点提示</button>
      <p v-else><b>再试试</b>　{{ guide.hints[1] }}</p>
    </div>
    <section v-show="answer" :id="id + '-answer'" class="solution">
      <h3>参考解法 · 练习 {{ selected }}</h3>
      <p v-if="topicId === 'py.files'">{{ practice.sheets.map(b => b.file).join('、') }}，共 {{ practice.sheets.length }} 份。</p>
      <p v-else-if="topicId === 'py.read'">指定「销售明细」，用 len 统计数据，不计表头。{{ result.stores.map(s => s.store + ' ' + s.count + ' 行').join('，') }}，共 {{ result.rows.length }} 笔。</p>
      <p v-else-if="topicId === 'py.dict'">用键查原名，用值表示统一名称。已经叫「金额」的列保留原名。</p>
      <p v-else-if="topicId === 'py.rename'">{{ selected === '02' ? '金额列名一致，无需改名，直接按列名选择。' : '已确认各列均为同一口径的人民币金额。先改名，再单独检查是否出现重复列。' }}</p>
      <p v-else-if="topicId === 'py.select'">输出依次为日期、门店、金额。即使金额原来在第一列，也会排到第三列。</p>
      <p v-else-if="topicId === 'py.concat'">{{ result.stores.map(s => s.count).join(' + ') }} = {{ result.rows.length }} 行。两笔交易即使金额相同，也各自保留。</p>
      <p v-else-if="topicId === 'py.check'">先分店核对，再逐条核对日期和金额。行序可以不同，每一笔的归属不能变。</p>
      <p v-else>输出文件放在 outputs，工作表名分别为「明细」和「门店汇总」。复跑会生成新文件，笔数与总额不变。</p>
      <p>{{ practice.clue }}</p>
      <pre><code>{{ guide.snippet }}</code></pre>
      <small>上面是本步写法。要从空文件运行，请展开下方完整代码。</small>
    </section>
    <details :key="'check-' + selected" class="reference" :open="answer">
      <summary>查看参考结果 <small>逐笔和分店核对</small></summary>
      <div class="sheet">
        <table>
          <caption>{{ result.rows.length }} 行明细 · 合计 {{ result.total }} 元</caption>
          <thead><tr><th scope="col">日期</th><th scope="col">门店</th><th scope="col">金额（元）</th></tr></thead>
          <tbody><tr v-for="r in result.rows" :key="r.store + r.day"><td>{{ r.day }}</td><td>{{ r.store }}</td><td>{{ r.amount }}</td></tr></tbody>
        </table>
      </div>
      <p class="breakdown">{{ result.stores.map(s => s.store + '店 ' + s.count + ' 笔 ' + s.amount + ' 元').join(' · ') }}</p>
      <p v-if="selected === '01'">只加甲店的「金额」是 200 元，加上乙店「金额（元）」的 50 元才是 250 元。</p>
      <p v-else-if="selected === '04'">按门店汇总后是新甲、新乙、丙三行，依次为 100、100、35 元。合计不计入明细。</p>
    </details>
    <section v-if="help" :id="id + '-help'" class="help">
      <h3>{{ guide.questionHelp }}</h3>
      <p>{{ guide.remedy }}</p>
      <p>{{ practice.clue }}</p>
      <div class="actions">
        <button type="button" :aria-expanded="offline" @click="offline = !offline">{{ offline ? '收起字段对照' : '字典与字段对照' }}</button>
        <button v-if="hasMaterial" type="button" @click="jumpToMaterials">查看配套章节</button>
        <button v-if="canRecordMethod" type="button" @click="emit('method')">记下我的办法</button>
      </div>
      <div v-if="offline" class="dictionary">
        <p>字典把原名映射到统一名称。这里只处理含义相同、单位均为元的列。</p>
        <p>金额（元） → 金额　　销售额 → 金额</p>
        <code>names = {"金额（元）": "金额", "销售额": "金额"}</code>
        <p>未知列先核对。改名不会换算单位。</p>
      </div>
      <div class="groups" role="group" aria-label="现在方便怎么学">
        <button v-for="slot in slots" :key="slot.minutes" type="button" :aria-pressed="time === slot.minutes"
          @click="time = slot.minutes">{{ slot.label }}</button>
      </div>
      <p v-if="time === 5">先对照列名，或回看自己的备忘。<button class="link" type="button" @click="jumpToMemo">看本步备忘</button></p>
      <p v-else-if="time === 15">先用 01 跟做一次，核对甲乙各自的笔数和金额。<button type="button" class="link" @click="readCode">看完整代码</button></p>
      <p v-else-if="time === 30">分别试 02 和 03，再在 03 的目录追加 04，连续运行两次。<button type="button" class="link" @click="readCode">看完整代码</button></p>
      <p v-else>对照本页样表和参考结果，先说说每笔钱属于哪家店，无需安装或下载。</p>
      <button class="link" type="button" @click="help = false; jump(focus)">回到本步</button>
    </section>
    <ChartTrial v-if="goalId && selected === '04'" :goal-id="goalId" />
    <details ref="script" class="script">
      <summary>查看完整做法 <small>读表、合并、核对和输出</small></summary>
      <p>在空白练习目录保存 report.py，旁边新建 inputs，仅放入本组解压后的工作簿。{{ practice.instruction }}</p>
      <p>如果只想看过程，直接展开上方的「从读表到复查」。要在本机运行，用装好 pandas 和 openpyxl 的 Python 3.12，在练习目录打开终端。</p>
      <pre><code>python report.py</code></pre>
      <p>如果缺少这两个库，可以在同一个 Python 环境准备好依赖后再试。<code>python -m pip install pandas openpyxl</code> 通常需要联网，运行下面的代码只读取本地样表。</p>
      <p>输出在同级 outputs，不会读回输入。重新运行会保留上次的输出，用新文件名保存。只在这些合成练习表上试用。</p>
      <div class="actions">
        <button class="secondary" type="button" @click="downloadCode">下载 report.py</button>
        <button class="secondary" type="button" @click="copyCode">复制完整代码</button>
      </div>
      <span role="status">{{ copied }}</span>
      <pre><code ref="source">{{ referencePython }}</code></pre>
    </details>
    <small>站内示例可用 · 教学复核待确认。{{ hasMaterial ? '配套章节和位置见下方材料区。' : '当前没有符合条件的配套章节。' }}</small>
    </template>
  </section>
</template>

<style scoped>
.monthly-practice,.exercise,.question,.help,.solution,.hints,.dictionary { display:grid; gap:12px; min-width:0; }
.monthly-practice { gap:16px; color:var(--ink); overflow-wrap:anywhere; }
.monthly-practice :is(div,section,pre,details) { min-width:0; }
.question { gap:7px; }
h2 { font-size:21px; letter-spacing:0; outline:none; }
h3 { font-size:17px; }
small,.intro,.question p { color:var(--muted); }
small { font-size:var(--text-label); }
.row,.actions,.groups { display:flex; align-items:center; flex-wrap:wrap; gap:6px 12px; }
.row { justify-content:space-between; font-weight:500; color:var(--green); }
.exercise,.solution,.hints,.help,details,button { font-size:var(--text-aux); }
.groups { padding:4px; background:var(--subtle); border-radius:10px; gap:4px; }
.groups button,.actions > button { border-radius:8px; min-height:40px; padding:7px 10px; }
.groups button { flex:1 1 auto; color:var(--muted); }
.groups button[aria-pressed=true] { color:var(--green); background:var(--surface); box-shadow:0 1px 4px #142a2714; font-weight:600; }
.actions { gap:4px; }
.actions button,.link { color:var(--green); display:inline-flex; align-items:center; gap:6px; }
.actions .answer-toggle,.help { background:var(--soft); }
.actions button:hover,.link:hover { text-decoration:underline; }
.hints,.solution,.help,.dictionary { padding:14px; border-radius:10px; }
.hints { background:var(--amber-soft); }
.solution { background:var(--subtle); }
.dictionary { background:var(--surface); }
.sheets { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr)); gap:10px; align-items:start; }
.sheet { border:1px solid var(--line); border-radius:9px; overflow:hidden; }
table { width:100%; border-spacing:0; font-size:var(--text-aux); }
caption,td,th { padding:8px 7px; text-align:left; }
caption { padding:10px; font-weight:500; }
caption small { float:right; }
td,th { border-top:1px solid var(--line); }
td:last-child,th:last-child { text-align:right; }
th { background:var(--subtle); color:var(--muted); font-weight:500; }
.highlight { color:var(--amber); background:var(--amber-soft); }
details { border-top:1px solid var(--line); padding-top:12px; }
summary,.breakdown { font-weight:500; color:var(--green); }
summary { cursor:pointer; }
summary small { margin-left:5px; font-weight:400; }
details > * + * { margin-top:10px; }
pre { margin-bottom:0; padding:13px; border-radius:9px; background:var(--paper); white-space:pre-wrap; }
code { font-family:Consolas,Menlo,monospace; font-size:var(--text-aux); }
.script span { margin-left:8px; }
@media(max-width:620px) {
  .groups { display:grid; grid-template-columns:1fr 1fr; }
  .groups button { padding-inline:4px; }
}
</style>
