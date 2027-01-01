<script setup lang="ts">
import { computed } from 'vue'
import { BookOpen, ChevronDown } from '@lucide/vue'
import { type Idea, minutes } from './discovery'
import { availabilityText, chapterFormat, type Coverage } from './discoveryCoverage'
import DiscoveryTrial from './DiscoveryTrial.vue'
import { level } from './presetCoverage'

const props = defineProps<{ idea: Idea; info: Coverage; writable: boolean }>()
const emit = defineEmits<{ select: [ordinal:number, id:string] }>()
const first = computed(() => props.info.first)
const stages = computed(() => props.info.stages.map(stage => ({
  ...stage, rows:stage.steps.map(step => props.info.byTopic.get(step.topic_id)!),
})))
const explanations: Record<string,string> = {
  'py.files':'找到要处理的工作簿，排除临时文件，避免重复计入。',
  'py.read':'先读入销售明细并核对行数，避免漏读一家店。',
  'py.rename':'核对两张表中金额的含义和单位，找出乙店少算的 50 元。',
  'py.dict':'看一组旧名称如何对应到统一的字段名。',
  'py.select':'不依赖列的顺序，按列名选出需要的明细。',
  'py.concat':'把两家店的明细纵向接在一起，保留每一笔销售。',
  'py.check':'分别核对行数、金额及门店，找出漏掉或重复的数据。',
  'py.export':'把结果写到原始文件夹之外，避免下次又读入结果。',
}
const reason = computed(() => {
  const topic = first.value?.step.topic_id
  if (!topic) return ''
  if (props.info.s4 && props.idea.template_id === 'html-tables') return '从本地网页样本中找表格，提取字段并核对 CSV，不访问网站。'
  if (props.info.s4 && props.idea.template_id === 'public-api') return '用模拟响应识别状态和字段，再写出 CSV，不调用真实接口。'
  if (topic === 'py.run') return '先运行一行代码，看看修改商品数量怎样影响结果。'
  if (props.idea.template_id === 'file-organize' && topic === 'py.files') return '列出练习副本，检查重名，不动原件。'
  if (props.idea.template_id === 'excel-monthly' || props.idea.preferences.focus_only)
    return explanations[topic]
  return ''
})
</script>

<template>
  <section class="draft-route" aria-label="路线预览">
    <div class="headline">
      <h2>路线预览</h2>
      <span v-if="info.steps.length" class="grade">{{ level(info.counts) }}</span>
      <span>{{ stages.filter(s => s.steps.length).length }} 个阶段 · {{ info.steps.length }} 步</span>
    </div>
    <div class="coverage" v-if="info.steps.length">
      <div class="bar" aria-hidden="true">
        <i v-for="(count, key) in info.counts" :key="key" v-show="count" :class="key" :style="{flex:count}"></i>
      </div>
      <div class="counts">
        <span v-for="(count,key) in info.counts" v-show="count" :key="key" :data-count="key">
          <i :class="key"></i>{{ count }} 步{{ key === 'chapter' ? '有配套章节' : key === 'example' ? '仅有站内示例' : '两者都待补' }}
        </span>
      </div>
      <p v-if="info.hasChapters" class="summary">已匹配章节约 {{ info.chapterMinutes }} 分钟<span v-if="info.english">，其中 {{ info.english }} 步为英文</span>。{{ info.chapters.length < info.steps.length ? '示例与待补步骤不计入时长。' : '' }}</p>
      <p v-else-if="info.firstUsable" class="summary">当前没有符合条件的配套章节。可以直接试用站内示例。</p>
      <p v-else class="warning">这些步骤还没有配套章节或站内示例。可以先保留想法，或返回调整学习范围。</p>
    </div>
    <div v-if="first" class="start-step">
      <small><BookOpen :size="16"/>确认后从这里开始</small>
      <h3>{{ first.title }}</h3>
      <p v-if="reason && !info.startUnavailable">{{ reason }}</p>
      <template v-if="first.step.material">
        <p>{{ first.step.material.resource_title }} · {{ first.step.material.title }}</p>
        <p>{{ chapterFormat(first.step.material) }} · {{ first.step.minutes }} 分钟{{ first.example ? ' · 也有站内示例' : '' }}</p>
      </template>
      <p v-else-if="first.example">第一步可以看站内示例，配套章节待补。</p>
      <p v-else>这一步目前没有章节或示例。确认后会保留这个起点，不会自动跳步。</p>
      <p v-if="info.startUnavailable && info.firstUsable">可自行选择第 {{ info.firstUsable.index }} 步“{{ info.firstUsable.title }}”，那里有{{ info.firstUsable.step.material ? '配套章节' : '站内示例' }}。</p>
      <p v-else-if="!first.step.material && info.firstChapter">想先看配套章节，可以在学习页选择第 {{ info.firstChapter.index }} 步“{{ info.firstChapter.title }}”。</p>
    </div>
    <DiscoveryTrial :info="info" :template-id="idea.template_id"/>
    <ol>
      <li v-for="s in stages" :key="s.ordinal" :class="{skipped:!s.steps.length}">
        <span class="number">{{ s.ordinal }}</span>
        <div class="stage">
          <div class="headline">
            <h3>{{ s.title }}</h3>
            <small v-if="minutes(s.steps).chapters">章节 {{ minutes(s.steps).chapters }} 分钟</small>
          </div>
          <p v-if="s.skipped.length" class="skipped">本次略过 · {{ s.skipped.join('、') }}</p>
          <div v-for="row in s.rows" :key="row.step.topic_id" class="subject" :data-topic="row.step.topic_id"
            :data-availability="row.availability" :data-example="String(row.example)">
            <span>{{ row.index }}. {{ row.title }}</span>
            <small><i :class="row.availability"></i>{{ availabilityText[row.availability] }}{{ row.example && row.step.material ? '和示例' : '' }}</small>
          </div>
          <p class="selection" v-if="s.primary && idea.preferences.selected_resources[s.ordinal] === s.primary.resource_id">已选 · {{ s.primary.title }}</p>
          <details v-if="s.rows.some(r => !!r.step.material) || s.alternatives.length">
            <summary>查看章节与用时 <ChevronDown :size="14"/></summary>
            <template v-for="{step,title} in s.rows" :key="step.topic_id">
              <div v-if="step.material" class="chapter-details">
                <b>{{ title }}</b>
                <p>{{ step.material.resource_title }} · {{ chapterFormat(step.material) }} · {{ step.minutes }} 分钟</p>
                <a v-if="step.material.url" :href="step.material.url" target="_blank" rel="noopener noreferrer">{{ step.material.title }} ↗</a>
                <p v-else>{{ step.material.title }}</p>
              </div>
            </template>
            <button v-for="alt in s.alternatives" :key="alt.resource_id" type="button" class="quiet" :disabled="!writable"
              @click="emit('select',s.ordinal,alt.resource_id)">换用 {{ alt.title }}</button>
          </details>
        </div>
      </li>
    </ol>
    <p v-if="info.missing.length && info.firstUsable" class="warning">“{{ info.missing.slice(0,2).map(s=>s.title).join('”、“') }}”{{ info.missing.length > 2 ? '等 ' + info.missing.length + ' 步' : '' }}还没有配套章节或示例。可以先看其他有内容的步骤。</p>
  </section>
</template>
<style scoped>
.draft-route { color:var(--ink); font-size:var(--text-aux); }
.headline,.counts,.start-step small,summary,.subject,.subject small,.counts span { display:flex; gap:6px 10px; align-items:center; flex-wrap:wrap; }
.headline,.subject { justify-content:space-between; }
h2 { font-size:21px; }
h3 { font-size:17px; }
.headline span,.headline small,.skipped,.summary,.subject small { color:var(--muted); }
.summary,.subject,.selection { margin-top:8px; }
.summary,.start-step p,.warning { line-height:1.6; }
.bar { display:flex; gap:3px; height:6px; border-radius:6px; overflow:hidden; margin:16px 0 10px; }
i.chapter { background:var(--green); }
i.example { background:#7196c6; }
i.missing { background:var(--amber); }
.counts span,.subject small { gap:6px; font-size:13px; }
.counts i,.subject i { width:8px; height:8px; border-radius:50%; }
.start-step { margin:16px 0 0; border-radius:12px; background:var(--soft); padding:16px; display:grid; gap:6px; }
.start-step small,.selection { color:var(--green); font-size:13px; }
ol { padding:0; margin:0; list-style:none; }
li { display:grid; grid-template-columns:28px minmax(0,1fr); gap:12px; padding:16px 0; }
li + li { border-top:1px solid var(--line); }
.number { width:28px; height:28px; display:grid; place-items:center; color:var(--green); background:var(--soft); border-radius:50%; }
.skipped .number { background:var(--subtle); color:var(--muted); }
summary,a { color:var(--green); cursor:pointer; }
summary { padding-top:10px; }
.chapter-details { padding:12px 0 0; }
.chapter-details p { margin:4px 0; }
.warning { padding:12px; background:var(--amber-soft); color:var(--amber); border-radius:8px; margin-top:10px; }
@media(max-width:520px){li{gap:8px;grid-template-columns:24px minmax(0,1fr)} .number{width:24px;height:24px} }
</style>
