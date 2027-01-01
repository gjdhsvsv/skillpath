<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { client, explain, type Result } from './api'
import BrowsingControls from './BrowsingControls.vue'
import type { Chapter, Lesson } from './lesson'
import { requestWriter } from './learning'
import { kinds, price, type Comparison, type Kind } from './library'
import { useAccount } from './store'

const props = defineProps<{ plan: Lesson; step: Lesson['nodes'][number]; peekHost?: HTMLElement; readOnly?:boolean; beforeApply?: () => Promise<boolean> }>()
const emit = defineEmits<{ changed: [] }>()
const reader = ref<InstanceType<typeof BrowsingControls>>()
defineExpose({ reader })

const purposes = { follow: '跟着做', lookup: '查用法', other: '配套材料', personal: '我的资料' }
type Option = Chapter & {
  minutes: number; device: string; cost: number | string | null; currency: string | null
  use: keyof typeof purposes; source: string; host: string | null; cue: string
  guidance: string; access: string; review: string; checked_on: string; notes: string[]
}
type Options = {
  node_id: string; route_version: number; input_revision: number; current: string | null
  items: Option[]
  limits: { language: string; free_only: boolean; excluded_media_types: Kind[] }
  history: { id: string; previous: string | null; replacement: string | null
    start_title: string | null; created_at: string; reason: string | null }[]
}
type Change = Comparison['requirements'][number] & { old_title: string | null; calendar: string[]; review_weeks: string[] }
type Preview = Omit<Comparison, 'requirements'> & { requirements: Change[] }
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token)
const writeV2 = requestWriter(token, '/api/v2')
const path = computed(() => '/goals/' + props.plan.goal_id + '/route/nodes/' + props.step.node_id)
const choices = ref<Options>()
const chosen = ref<string | null>()
const selected = computed(() => choices.value?.items.find(i => i.item_id === chosen.value))
const temporary = computed(() => !!selected.value && chosen.value !== choices.value?.current)
const active = computed(() => !props.readOnly && props.plan.goal_state === 'active' && !props.step.checked)
const preview = ref<Preview>()
const attach = ref(false)
const busy = ref(false)
const issue = ref('')
const affected = computed(() => preview.value?.requirements.some(r => r.repair_shared))
const permitted = computed(() => preview.value && !affected.value && !preview.value.blocked.length &&
  preview.value.suggested_start === chosen.value && preview.value.requirements.some(r => r.change))
const language = (key: string) => key === 'zh-CN' ? '中文' : key === 'en' ? '英文' : key
const limits = computed(() => {
  const rules = choices.value?.limits
  if (!rules) return ''
  return [rules.language !== 'any' && '仅' + language(rules.language), rules.free_only && '仅免费',
    ...rules.excluded_media_types.map(type => '排除' + kinds[type])].filter(Boolean).join(' · ')
})
let generation = 0
onUnmounted(() => { generation++ })
const valid = (id: number) => id === generation && token === account.session?.csrf_token
function cancel() {
  attach.value = false
  preview.value = undefined
}
async function run(action: (id: number) => Promise<void>) {
  const id = ++generation
  busy.value = true
  issue.value = ''
  try { await action(id) }
  catch (error) {
    if (valid(id)) {
      cancel()
      issue.value = explain(error)
    }
  } finally { if (valid(id)) busy.value = false }
}
function load() {
  cancel()
  choices.value = undefined
  void run(async id => {
    const result = (await client.get<Result<Options>>(path.value + '/options', { baseURL: '/api/v2' })).data.data
    if (!valid(id)) return
    if (result.node_id !== props.step.node_id || result.route_version !== props.plan.route_version ||
      result.current !== (props.step.material?.item_id ?? null)) {
      issue.value = '路线或原章节有变化，请刷新这一步。'
      return
    }
    choices.value = result
    chosen.value = result.current
  })
}
watch(() => [props.step.node_id, props.plan.route_version, props.step.material?.material_version,
  props.step.material?.item_id, props.step.checked, props.plan.goal_state] as const, load, { immediate: true })
function choose(item: string | null) {
  cancel()
  issue.value = ''
  chosen.value = item
}
function scope(item: Option) {
  return { goal_id: props.plan.goal_id, stage: props.step.stage, lesson_node_id: props.step.node_id,
    route_version: props.plan.route_version, preferred_item_id: item.item_id, preferred_version: item.material_version }
}
const resource = (item: Option) => '/resources/' + encodeURIComponent(item.resource_id)
function compare() {
  const item = selected.value
  if (!item || busy.value || !active.value || !temporary.value) return
  if (!props.step.task_id) { attach.value = true; return }
  void run(async id => {
    const response = await write<Preview>('post', resource(item) + '/replacement-previews', scope(item))
    if (valid(id)) preview.value = response.data.data
  })
}
function apply() {
  const item = selected.value
  const draft = preview.value
  const options = choices.value
  if (!item || busy.value || !active.value || !temporary.value || !options) return
  if (!attach.value && !permitted.value) return
  void run(async id => {
    if (props.beforeApply && (!await props.beforeApply() || !valid(id))) return
    if (attach.value && !props.step.task_id) {
      await writeV2('post', path.value + '/material', { item_id: item.item_id,
        route_version: options.route_version, input_revision: options.input_revision })
    } else if (draft && permitted.value) {
      await write('post', resource(item) + '/replacements', { ...scope(item),
        input_revision: draft.input_revision, start_item_id: draft.suggested_start })
    } else return
    if (valid(id)) {
      cancel()
      choices.value = undefined
      emit('changed')
    }
  })
}
function refresh() {
  load()
  emit('changed')
}
</script>

<template>
  <section id="lesson-materials" aria-label="配套章节" :aria-busy="busy">
    <header>
      <strong>配套章节</strong>
      <span v-if="limits">{{ limits }}</span>
    </header>
    <template v-if="choices">
      <p v-if="choices.current && choices.items.length > 1">临时换个讲法 · 选一份看看，确认换课后才会改动主课。</p>
      <div v-if="choices.items.length > 1 || !choices.current" class="choices">
        <button v-for="item in choices.items" :key="item.item_id" type="button"
          :data-item="item.item_id" :aria-pressed="chosen === item.item_id"
          :disabled="busy || reader?.busy" @click="choose(item.item_id)">
          {{ purposes[item.use] }} · {{ item.resource_title }}
          <small v-if="choices.items.filter(other => other.resource_id === item.resource_id).length > 1">{{ item.title }}</small>
          <small v-if="item.item_id === choices.current">当前</small>
        </button>
      </div>
      <p v-if="temporary" class="peek">
        临时查看，不改主课、偏好或学习位置。
        <button class="quiet" :disabled="busy" @click="choose(choices.current)">返回原步骤</button>
      </p>
      <div v-if="selected" class="candidate" :data-use="selected.use" :data-chapter="selected.item_id">
        <strong>{{ selected.title }}</strong>
        <p v-if="choices.items.length === 1">{{ purposes[selected.use] }} · {{ selected.resource_title }}</p>
        <p>{{ language(selected.language) }} · {{ price(selected) }} · 约 {{ selected.minutes }} 分钟 · {{ selected.access }}
          · {{ selected.device === 'computer' ? '实际操作需电脑' : '阅读设备不限' }}</p>
        <p>{{ selected.cue }}</p>
        <p>重点 · {{ selected.guidance }}</p>
        <p v-if="selected.notes.length">{{ selected.notes.join('') }}</p>
        <small>{{ selected.source }}{{ selected.host && selected.host !== selected.source ? ' · ' + selected.host : '' }}
          · {{ selected.review }}{{ selected.use !== 'personal' ? ' · ' + selected.checked_on : '' }}</small>
      </div>
      <p v-else>当前没有可直接打开的原章。可以选自己的资料，或先略过这一步。</p>
      <p v-if="choices.current && choices.items.length === 1">符合条件的只有这一份，暂时没有其他讲法。</p>
      <RouterLink v-if="!choices.current || choices.items.length === 1" :to="{ path: '/resources',
        query: { goal_id: plan.goal_id, topic_id: step.topic_id } }">去资源库找资料或添加自己的材料</RouterLink>
    </template>
    <BrowsingControls ref="reader" :key="selected?.item_id ?? step.node_id" :chapter="selected" :goal-id="plan.goal_id"
      :peek-host="peekHost" lesson @missing="refresh" />
    <button v-if="active && temporary && !preview && !attach" class="secondary" :disabled="busy" @click="compare">
      {{ step.task_id ? '预览本阶段换课' : '预览补选这一步' }}
    </button>
    <div v-if="preview || attach" class="impact" aria-live="polite">
      <strong>{{ attach ? '只为这一步补选章节' : '第 ' + step.stage + ' 阶段 · ' + step.stage_title }}</strong>
      <p>{{ attach ? '不自动排进日历。' : '只调整本阶段未完成的章节，日历时段保持原样。' }}原位置、笔记和收藏保留。</p>
      <template v-if="preview">
        <div v-for="row in preview.requirements" :key="row.task_id" class="delta">
          <strong>{{ row.title }} · {{ row.change ? '将更换' : '保留' }}</strong>
          <p v-if="row.change">{{ row.old_title || '原章已不可用' }} → {{ row.chapter?.resource_title }} · {{ row.chapter?.title }}（约 {{ row.chapter?.minutes }} 分钟）</p>
          <p v-else>{{ row.chapter?.title }}{{ row.busy ? ' · 正在计时' : row.shared ? ' · 其他目标共用' : '' }}</p>
          <p>日历 · {{ row.calendar.join('、') || '本周及以后暂无安排' }}</p>
          <p v-if="row.change && row.separate" class="warning">
            只给本目标换章。{{ row.shared_goals.join('、') }}保留原章与已有时段。新章需另选时间，过去的共同记录仍保留。
          </p>
          <p v-if="row.chapter && row.schedule_warnings[row.chapter.item_id]" class="warning">
            {{ row.schedule_warnings[row.chapter.item_id] }}，可另行调整日历。
          </p>
        </div>
        <p v-if="affected">原章与其他目标共用且已失效，请在资源库核对受影响的目标。</p>
        <p v-for="problem in preview.blocked" :key="problem">{{ problem }}</p>
        <p v-if="!preview.requirements.some(r => r.change)">没有可以变更的独立步骤。</p>
      </template>
      <div class="choices">
        <button class="secondary" :disabled="busy" @click="cancel">取消</button>
        <button class="primary" :disabled="busy || (!attach && !permitted)" @click="apply">{{ attach ? '确认补选' : '确认换课' }}</button>
      </div>
    </div>
    <p v-if="issue" role="alert">{{ issue }} <button class="quiet" :disabled="busy" @click="refresh">重新核对</button></p>
    <details v-if="choices?.history.length">
      <summary>本阶段换课记录（{{ choices.history.length }}）</summary>
      <div v-for="row in choices.history" :key="row.id" class="delta">
        <small>{{ new Date(row.created_at).toLocaleString('zh-CN') }}</small>
        <p>主课 · {{ row.previous || '未指定或已移除' }} → {{ row.replacement || '已移除' }}</p>
        <p v-if="row.reason">{{ row.reason }}</p>
      </div>
    </details>
  </section>
</template>

<style scoped>
#lesson-materials { display:grid; gap:10px; border-top:1px solid var(--line); padding-top:16px; margin:18px 0;
  min-width:0; overflow-wrap:anywhere; font-size:var(--text-aux); line-height:1.65; scroll-margin-top:86px }
header,.choices,.peek { display:flex; flex-wrap:wrap; gap:6px 12px; align-items:center }
header { justify-content:space-between }
.choices [aria-pressed] { display:flex; flex-wrap:wrap; align-items:center; gap:5px; max-width:100%; text-align:left;
  padding:7px 11px; border-radius:9px; border:1px solid var(--line); color:inherit; background:transparent; font:inherit }
.choices [aria-pressed=true] { color:var(--green); border-color:var(--green); background:rgba(91,145,116,.08) }
small,header span { font-size:inherit; color:var(--muted) }
.candidate,.impact,.delta { display:grid; gap:5px; min-width:0 }
.delta { padding:10px 0; border-top:1px solid var(--line) }
.impact { gap:10px; padding:14px; border:1px solid var(--line); border-radius:12px }
p { margin:0 }
.warning,[role=alert] { color:#995018 }
summary,a { cursor:pointer; color:var(--green) }
</style>
