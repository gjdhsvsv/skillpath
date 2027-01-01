<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Coverage } from './discoveryCoverage'
import { lessonExample, readPython, renamePython, splitPython, sumPython } from './lessonContent'
import DiscoverySample from './DiscoverySample.vue'
import SalesPractice from './SalesPractice.vue'
import ExtensionPractice from './ExtensionPractice.vue'

const props = defineProps<{ info: Coverage; templateId: string | null }>()
const first = computed(() => props.info.firstUsable)
const example = computed(() => first.value && lessonExample(props.templateId, first.value.step.topic_id, props.info.s4))
const monthly = computed(() => props.templateId === 'excel-monthly')
const canRead = computed(() => monthly.value && props.info.byTopic.has('py.read'))
const canRename = computed(() => props.info.byTopic.has('py.rename') && (monthly.value || !props.templateId))
const tried = ref(false)
</script>

<template>
  <section v-if="canRead || canRename" class="trial" aria-label="中文样表">
    <strong>先看中文示例</strong>
    <p>不用安装 Python，展开就能看。试用不会创建任务或学习记录。</p>
    <details v-if="canRead">
      <summary>读取 Excel · 看甲乙两张样表</summary>
      <p>在每个文件中读取“销售明细”工作表。甲店有 2 行，乙店有 1 行。先核对列名和行数，再把它们放到一起。</p>
      <DiscoverySample kind="append" />
      <pre><code>{{ readPython }}</code></pre>
    </details>
    <details v-if="canRename">
      <summary>统一表头 · 找回少算的 50 元</summary>
      <DiscoverySample kind="rename"/>
      <p>甲店的两笔合计 200 元。乙店的 50 元在“金额（元）”列，核实两列含义和单位相同后再统一。</p>
      <details><summary>看代码</summary><p>假设 a、b 已分别读入甲、乙的明细表，并用 pd 代表 pandas。</p>
        <pre><code>{{ renamePython }}</code></pre>
      </details>
    </details>
  </section>
  <section v-else-if="first && (example === 'html-tables' || example === 'public-api')" class="trial" aria-label="试用离线样本">
    <details :key="example+'-'+first.step.topic_id">
      <summary>先试试{{ example === 'html-tables' ? '网页表格' : '模拟响应' }} · {{ first.title }}</summary>
      <ExtensionPractice :key="example+'-'+first.step.topic_id" :template-id="example"
        :topic-id="first.step.topic_id" :has-material="!!first.step.material" />
      <p>只试示例不会创建任务或学习记录。</p>
    </details>
  </section>
  <section v-else-if="first && example && !info.hasChapters" class="trial" aria-label="试用站内示例">
    <template v-if="example === 'setup'">
      <strong>试一试购物算账</strong>
      <p>每件 12 元，改一下件数，看看程序会算出多少钱。</p>
      <div class="math"><code>print(12 * {{ tried ? 4 : 3 }})</code> → <output aria-live="polite">{{ tried ? 48 : 36 }} 元</output></div>
      <button type="button" class="primary" @click="tried = !tried">{{ tried ? '改回 3 件' : '改成 4 件试试' }}</button>
    </template>
    <template v-else-if="example === 'basics'">
      <strong>试算一行金额</strong>
      <p>把“12, -3, 0, 8”拆成四项，只累计非负数。0 也要计入笔数。</p>
      <details><summary>看拆分与计算过程</summary>
        <p>12、0 和 8 共 3 笔，合计 20 元。</p>
        <pre><code>{{ splitPython }}</code></pre>
        <pre><code>{{ sumPython }}</code></pre>
      </details>
    </template>
    <SalesPractice v-else-if="example === 'analysis' || example === 'chart'" :key="first.step.topic_id"
      :chart="example === 'chart'" :topic-id="first.step.topic_id" />
    <template v-else-if="typeof example === 'object'">
      <strong>{{ example.question }}</strong>
      <p>{{ example.input }}</p>
      <details><summary>看示例解法</summary><p>{{ example.answer }}</p>
        <pre v-if="example.code"><code>{{ example.code }}</code></pre>
      </details>
    </template>
    <p>只试示例不会创建任务或学习记录。</p>
  </section>
</template>

<style scoped>
.trial { display:grid; gap:10px; border:1px solid var(--line); border-radius:12px; padding:16px; margin:14px 0 0; min-width:0; grid-template-columns:minmax(0,1fr); }
p { color:var(--muted); line-height:1.65; }
summary { color:var(--green); cursor:pointer; padding:6px 0; font-weight:600; }
details[open] > summary, details > p { margin-bottom:10px; }
pre,.math { background:var(--subtle); padding:12px; border-radius:8px; white-space:pre-wrap; overflow-wrap:anywhere; }
pre { font-size:13px; margin-top:12px; }
.math { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
output { font-weight:600; color:var(--green); }
button { justify-self:start; }
</style>
