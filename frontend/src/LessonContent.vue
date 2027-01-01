<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import { ChevronDown, Download, Lightbulb, Sheet } from '@lucide/vue'
import DiscoverySample from './DiscoverySample.vue'
import { fileCopies } from './discoverySamples'
import ExerciseDownload from './ExerciseDownload.vue'
import ExtensionPractice from './ExtensionPractice.vue'
import SalesPractice from './SalesPractice.vue'
import { monthlyGuides, type PracticeGroup } from './practiceMonthly'
import MonthlyPractice from './MonthlyPractice.vue'
import CasePractice from './CasePractice.vue'
import {
  basicPython, batchPython, firstPack, isFirstPack, lessonExample, readPython, renamePython, rows, splitPython, sumPython, total,
} from './lessonContent'

const props = defineProps<{
  monthly: boolean
  templateId?: string | null
  goalId?: string
  s6?: boolean
  chartMonthly?: boolean
  topicId: string
  title: string
  hasMaterial: boolean
  s4?: boolean
  initialGroup?: PracticeGroup
  availableExercises?: string[]
  canRecordMethod?: boolean
}>()
const emit = defineEmits<{ practice: [group: PracticeGroup]; method: [] }>()

const id = useId()
const monthly = computed(() => props.monthly && (props.templateId === undefined || props.templateId === 'excel-monthly'))
const example = computed(() => lessonExample(monthly.value ? 'excel-monthly' : props.templateId, props.topicId, props.s4))
const guide = computed(() => props.s4 && monthly.value && Object.hasOwn(monthlyGuides, props.topicId)
  ? monthlyGuides[props.topicId] : undefined)
const copies = { path: '/exercises/file-copies.zip', names: fileCopies, label: '下载 5 份练习副本' }
const read = computed(() => monthly.value && props.topicId === 'py.read')
const rename = computed(() => monthly.value && props.topicId === 'py.rename')
const main = computed(() => read.value || rename.value)
const setup = computed(() => example.value === 'setup')
const basics = computed(() => props.templateId === 'python-basics' && (setup.value || example.value === 'basics'))
const sample = computed(() => typeof example.value === 'object' ? example.value : undefined)
const standard = computed(() => monthly.value && ['py.select', 'py.concat'].includes(props.topicId))
const merged = computed(() => monthly.value && ['py.check', 'py.export'].includes(props.topicId))
const quantity = ref(3)
const answer = ref(false)
const hint = ref(false)
const downloading = ref(false)
const failed = ref(false)
const context = computed(() => JSON.stringify([props.monthly, props.templateId, props.topicId]))
let request: AbortController | undefined

watch(context, () => {
  request?.abort()
  request = undefined
  downloading.value = failed.value = hint.value = answer.value = false
  quantity.value = 3
})
onBeforeUnmount(() => request?.abort())

// A fresh deployment may have the route but no exercises. A SPA fallback
// can even return a 200 HTML page instead of the zip.
async function download() {
  if (downloading.value || !main.value) return
  const controller = new AbortController()
  request = controller
  downloading.value = true
  failed.value = false
  const timeout = setTimeout(() => controller.abort(), 10000)
  try {
    const response = await fetch(firstPack.path, { signal: controller.signal, mode: 'same-origin', redirect: 'error' })
    if (!response.ok) throw new Error()
    const file = await response.blob()
    if (file.size > 1024 * 1024 || !isFirstPack(await file.arrayBuffer()) || controller.signal.aborted) throw new Error()
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = '甲乙门店练习表.zip'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch {
    if (request === controller) failed.value = true
  } finally {
    clearTimeout(timeout)
    if (request === controller) downloading.value = false
  }
}
</script>

<template>
  <section :key="context" class="lesson-content" :data-lesson-example="!!example"
    :aria-label="title + (example ? '示例与练习' : '学习内容')">
    <MonthlyPractice v-if="guide" :key="topicId" :guide="guide" :topic-id="topicId" :has-material="hasMaterial" :initial-group="initialGroup" :available-exercises="availableExercises"
      :goal-id="s6 ? goalId : undefined"
      :can-record-method="canRecordMethod" @practice="emit('practice', $event)" @method="emit('method')">
      <template #drafts><slot name="drafts" /></template>
      <template #dictionary><slot name="dictionary" /></template>
    </MonthlyPractice>
    <ExtensionPractice v-else-if="example === 'html-tables' || example === 'public-api'"
      :key="context" :template-id="example" :topic-id="topicId" :has-material="hasMaterial" />
    <SalesPractice v-else-if="example === 'analysis' || example === 'chart'" :chart="example === 'chart'" :topic-id="topicId" :initial-monthly="chartMonthly" />
    <template v-else-if="main || sample">
      <div class="question">
        <template v-if="read">
          <h2>两份工作簿里，一共有几笔销售？</h2>
          <p>先读出每家店的「销售明细」，核对表头和行数，就能在合并前发现漏读的记录。</p>
        </template>
        <template v-else-if="rename">
          <h2>为什么合计只有 200 元？</h2>
          <p>把两张表上下拼起来，只加「金额」这一列，乙店的 50 元去了哪里？</p>
        </template>
        <template v-else-if="sample">
          <h2>{{ sample.question }}</h2>
          <p>{{ sample.input }}</p>
        </template>
      </div>

      <div v-if="main || standard || merged" class="sample">
        <div class="sample-heading">
          <span><Sheet :size="17" aria-hidden="true" />
            {{ read ? '工作表「' + firstPack.sheet + '」' : rename ? '已读入的样表' : standard ? '已统一表头的样表' : '已合并的明细' }}
          </span>
          <button v-if="main" class="download" type="button" :disabled="downloading" @click="download">
            <Download :size="16" aria-hidden="true" />
            {{ downloading ? '正在获取练习表…' : '下载甲乙练习表 · ZIP' }}
          </button>
          <small v-else>练习包 01 · 合成数据</small>
        </div>
        <p v-if="main" class="annotation">练习包 01 · 合成数据。可直接对照下表，无需下载或安装 Python。</p>
        <p v-if="failed" role="status" class="hint">暂时无法下载，仍可对照下方样表看解法。稍后可重新下载。</p>
        <div v-if="!merged" class="sheets">
          <div v-for="book in firstPack.books" :key="book.file" class="sheet">
            <table>
              <caption>{{ book.file }}<span>{{ book.rows.length }} 行</span></caption>
              <thead>
                <tr>
                  <th scope="col">日期</th><th scope="col">门店</th>
                  <th scope="col" :class="{ difference: rename && book.header !== '金额' }">
                    {{ standard ? '金额' : book.header }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in book.rows" :key="row.day">
                  <td>{{ row.day }}</td><td>{{ row.store }}</td><td>{{ row.amount }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <p v-if="rename" class="annotation">两份表都来自「销售明细」。先对照最后一列的名称和单位。</p>
        <p v-if="read" class="annotation">两份文件各有一个同名工作表。表头用于命名列，数据从第二行开始。</p>
      </div>

      <div class="choices">
        <button type="button" class="show-answer" :aria-expanded="answer" :aria-controls="id + '-answer'" @click="answer = !answer">
          {{ answer ? '收起解法' : '直接看解法' }} <ChevronDown :size="15" aria-hidden="true" />
        </button>
        <button v-if="main" type="button" class="show-hint" :aria-expanded="hint" :aria-controls="id + '-hint'" @click="hint = !hint">
          <Lightbulb :size="16" aria-hidden="true" /> {{ hint ? '收起提示' : '看提示' }}
        </button>
        <slot v-if="rename" name="dictionary" />
      </div>
      <p v-if="main" v-show="hint" :id="id + '-hint'" class="hint">
        {{ read ? '先看工作表标签，再数每张表里有日期的明细行。别把列名算成一笔销售。' : '对照两张表的最后一列表头。拼接时，Python 会把「金额」和「金额（元）」放在不同的列里。' }}
      </p>
      <div v-show="answer" :id="id + '-answer'" class="answer">
        <template v-if="read">
          <h3>甲 2 行，乙 1 行，共 3 笔</h3>
          <p>用 <code>sheet_name</code> 指定「销售明细」。<code>columns</code> 能看到列名，<code>len</code> 只数数据行。</p>
          <pre><code>{{ readPython }}</code></pre>
          <p>两张表都是 3 列。甲店最后一列叫「金额」，乙店叫「金额（元）」。先保留原名，下一步再核对含义。</p>
        </template>
        <template v-else-if="rename">
          <h3>加上乙店的 50 元，合计 {{ total }} 元</h3>
          <p>按原列名拼接，「金额」只有甲店的 120 + 80 = 200 元。乙店的 50 元仍在「金额（元）」里。</p>
          <p>这里两列都指同一种销售金额，单位都是元。把乙店的「金额（元）」改为「金额」，再按行拼接。</p>
          <pre><code>b = b.rename(columns={"金额（元）": "金额"})</code></pre>
          <p>如果单位不同、列名有重复或含义不清，先停下来核对。直接改名不会换算金额。</p>
        </template>
        <template v-else-if="sample">
          <p>{{ sample.answer }}</p>
          <pre v-if="sample.code"><code>{{ sample.code }}</code></pre>
        </template>
      </div>

      <div v-if="merged || (answer && (rename || topicId === 'py.concat' && monthly))" class="sheet output">
        <table>
          <caption>合并后的示例 · {{ rows.length }} 行明细</caption>
          <thead><tr><th scope="col">日期</th><th scope="col">门店</th><th scope="col">金额</th></tr></thead>
          <tbody>
            <tr v-for="row in rows" :key="row.store + row.day">
              <td>{{ row.day }}</td><td>{{ row.store }}</td><td>{{ row.amount }}</td>
            </tr>
          </tbody>
          <tfoot><tr><th scope="row" colspan="2">合计</th><td>{{ total }} 元</td></tr></tfoot>
        </table>
      </div>
      <details v-if="main" class="practice">
        <summary>自己练一练 <span>约 3 分钟 · 可跳过</span></summary>
        <p v-if="read">分别写出两份工作簿的工作表名、最后一列的列名和数据行数。展开解法对照即可。</p>
        <p v-else>假如乙店把「金额（元）」改叫「销售额」，仍表示同一笔人民币金额。把参考写法里的旧列名换成什么，才能让总额保持不变？</p>
        <details v-if="rename">
          <summary>看这道练习的参考</summary>
          <p>把旧列名换成「销售额」，统一列名仍用「金额」。甲乙共 3 笔，合计 250 元。</p>
          <pre><code>b = b.rename(columns={"销售额": "金额"})</code></pre>
        </details>
      </details>
      <details v-if="main" class="practice">
        <summary>在电脑上用原表试试 <span>查看{{ read ? '读表' : '读表和统一表头' }}代码</span></summary>
        <p>把第一组练习表解压到一个新目录，在该目录运行 Python 3 脚本。需要 pandas 和 openpyxl，可以在终端安装。</p>
        <pre><code>python -m pip install pandas openpyxl</code></pre>
        <p>用解压后的原表运行以下代码。找不到文件时检查当前目录和文件名，找不到工作表时核对底部标签「销售明细」。</p>
        <pre><code>{{ rename ? readPython + '\n\n' + renamePython : readPython }}</code></pre>
      </details>
      <details v-else-if="sample && templateId === 'python-fast'" class="practice">
        <summary>用 4 条记录试两次</summary>
        <p v-if="s4">可从本步直接开始。先处理四条记录，再接着处理空列表。文件读写异常（OSError）需另外核对路径与权限，不能混入金额的格式错误。</p>
        <DiscoverySample kind="fast" />
        <details>
          <summary>看完整函数与两次返回值</summary>
          <p>依次返回有效笔数、金额合计、空值编号和格式错误编号。可以直接从这批输入开始。</p>
          <pre><code>{{ batchPython }}</code></pre>
        </details>
      </details>
      <details v-else-if="sample && templateId === 'file-organize'" class="practice">
        <summary>试试给 5 份副本改名</summary>
        <template v-if="s4">
          <p>这里只模拟文件名，不会读写本机文件。若要在电脑上试，解压到空目录。想重置时在另一个空目录重新解压，保留原包。</p>
          <ExerciseDownload :file="copies" />
        </template>
        <DiscoverySample kind="files" />
      </details>
      <details v-else-if="!templateId && topicId === 'py.rename'" class="practice">
        <summary>对照改名前后的两张表</summary>
        <DiscoverySample kind="rename" />
      </details>
    </template>

    <template v-else-if="basics || setup">
      <div v-if="setup" class="question">
        <h2>单价 12 元，买几件？</h2>
        <p>先改改数量看看结果。这个示例不用安装 Python。</p>
      </div>
      <div v-else-if="['py.text', 'py.lists'].includes(topicId)" class="question">
        <h2>一行金额里有几笔？</h2>
        <p>把「12, -3, 0, 8」拆成四项，看看数字旁边的空格应该怎么处理。</p>
      </div>
      <div v-else class="question">
        <h2>只统计非负金额，0 算一笔吗？</h2>
        <p>用「12, -3, 0, 8」试算一次。先想想哪些数要计入笔数，再把它们加起来。</p>
      </div>
      <div v-if="setup" class="quantity">
        <button v-for="n in [3, 4]" :key="n" type="button" :class="quantity === n ? 'primary' : 'secondary'"
          :aria-pressed="quantity === n" @click="quantity = n">{{ n }} 件</button>
        <output aria-live="polite">12 × {{ quantity }} = {{ 12 * quantity }} 元</output>
      </div>
      <details class="practice">
        <summary>第一次运行 Python</summary>
        <p>在终端输入 <code>python --version</code> 确认是 Python 3。找不到命令时，Windows 可试 <code>py</code>，macOS 或 Linux 可试 <code>python3</code>。还没有解释器时可先看下方示例。</p>
        <p>把第一段代码保存为 <code>price.py</code>，在文件所在目录用可用的命令运行，例如 <code>python price.py</code>。输入 12 后回车。</p>
        <p>输出没变时，先保存文件，再核对终端的目录和文件名。遇到 <code>ValueError</code> 时，检查是否只输入了整数，例如 12，别带「元」。</p>
      </details>
      <details class="practice" :open="setup">
        <summary>跟练一 · 把单价从文字转为整数</summary>
        <p><code>input</code> 读到的是文本。先用 <code>int</code> 转成整数，再乘以数量。输入 12，买 3 件得到 36，改成 4 件得到 48。</p>
        <pre><code>{{ basicPython.replace('quantity = 3', 'quantity = ' + quantity) }}</code></pre>
      </details>
      <details v-if="basics" class="practice" :open="['py.text', 'py.lists'].includes(topicId)">
        <summary>跟练二 · 把一行金额拆成列表</summary>
        <p>按英文逗号拆开，再去掉两侧空格。共 4 项，第一项是 12，最后一项是 8。</p>
        <pre><code>{{ splitPython }}</code></pre>
      </details>
      <details v-if="basics" class="practice" :open="['py.branch', 'py.loop'].includes(topicId)">
        <summary>完整练习 · 只累计非负金额</summary>
        <p>输入 <code>12, -3, 0, 8</code>。0 也算一笔，所以共 3 笔 20 元。换成 <code>-5, -2</code>，得到 0 笔 0 元。</p>
        <details>
          <summary>直接看解法</summary>
          <pre><code>{{ sumPython }}</code></pre>
        </details>
      </details>
    </template>
    <p v-else-if="hasMaterial">可以先看「{{ title }}」的原章节，选一个适合自己的例子试试。</p>
    <p v-else>「{{ title }}」暂无站内示例，也没有符合本次偏好的章节。可以留个备忘，或回到路线补选材料。</p>
    <p v-if="!guide && !hasMaterial && (main || sample || basics || setup)" class="annotation">以上为独立示例，原章节待补。</p>
    <CasePractice v-if="s6 && s4 && goalId && templateId === 'file-organize'" :template-id="templateId" :goal-id="goalId" :topic-id="topicId" />
  </section>
</template>

<style scoped>
.lesson-content { display: grid; min-width: 0; gap: 16px; color: var(--ink); overflow-wrap: anywhere; }
.lesson-content > * { min-width: 0; }
.question, .sample { display: grid; gap: 9px; }
.question h2 { font-size: 21px; letter-spacing: 0; }
.question p { color: var(--muted); }
.sample-heading, .sample-heading span, .choices, .quantity { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.sample-heading { justify-content: space-between; font-size: var(--text-aux); }
.download { display:inline-flex; align-items:center; gap:6px; min-height:42px; color:var(--green);
  font-size:var(--text-aux); font-weight:500; border-radius:9px; padding:6px 10px; border:1px solid var(--line); }
.download:hover { background:var(--soft); }
.sample-heading span, .answer h3, output { color: var(--green); font-weight: 600; }
.sample-heading small, caption span, .practice > summary span { color: var(--muted); font-size: var(--text-label); font-weight: 400; }
.sheets { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 272px), 1fr)); gap: 12px; align-items: start; }
.sheet { min-width: 0; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; background: var(--surface); }
.sheet table { width: 100%; font-size: var(--text-aux); border-spacing: 0; }
.sheet caption { text-align: left; padding: 10px 12px; font-weight: 500; }
.sheet caption span { float: right; }
.sheet :is(td, th) { border-top: 1px solid var(--line); padding: 7px clamp(5px, 1vw, 12px); text-align: left; }
.sheet :is(td, th):last-child { text-align: right; }
.sheet th { font-weight: 500; }
.sheet thead { color: var(--muted); background: var(--subtle); }
.sheet .difference { color: var(--amber); background: var(--amber-soft); }
.sheet tfoot { color: var(--green); background: var(--soft); font-weight: 600; }
.annotation { color: var(--muted); font-size: var(--text-aux); }
.choices { gap: 8px 12px; }
.show-answer, .show-hint { display: inline-flex; align-items: center; gap: 6px; font-size: var(--text-aux); min-height: 42px; color: var(--green); padding: 8px 12px; border-radius: var(--radius); font-weight: 500; }
.show-answer { background: var(--soft); }
.show-hint { background: transparent; }
.choices button:hover { text-decoration: underline; text-underline-offset: 4px; }
.show-answer[aria-expanded=true] svg { transform: rotate(180deg); }
.hint, .answer { padding: 12px 16px; border-radius: var(--radius); font-size: var(--text-aux); }
.hint { background: var(--amber-soft); color: var(--amber); }
.answer { background: var(--subtle); border-left: 3px solid var(--green); }
.answer > * + *, .practice :is(p, pre, details, button) { margin-top: 10px; }
.answer h3 { font-size: var(--text-body); }
.practice { padding-top: 6px; border-top: 1px solid var(--line); font-size: var(--text-aux); }
.practice summary { color: var(--green); font-weight: 500; }
.practice > summary span { margin-left: 8px; }
.lesson-content pre { margin-block-end: 0; padding: 12px; background: var(--paper); border: 1px solid var(--line); border-radius: var(--radius); white-space: pre-wrap; }
.lesson-content code { font-family: Consolas, Menlo, monospace; font-size: var(--text-aux); }
.quantity output { padding-inline: 8px; }
</style>
