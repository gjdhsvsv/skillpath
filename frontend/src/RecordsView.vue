<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { onBeforeRouteUpdate, useRoute } from 'vue-router'
import { ArrowLeft, Check, Clock3, PencilLine } from '@lucide/vue'
import { offsetDay } from './calendar'
import { intervalError, validDate } from './historySummary'
import { useAccount } from './store'
import { explain } from './api'
import { useStudy, duration, outcomeLabel, useActivityMode, type ReportDetails } from './study'
import { timeLabel, useJournalApi, type RecordEntry, type Options } from './journal'
import JournalStats from './JournalStats.vue'
import JournalManual from './JournalManual.vue'
import './journal.css'
import ObstacleList from './ObstacleList.vue'
import TimeInput from './TimeInput.vue'
import ReportDifficulty from './ReportDifficulty.vue'
import ReviewConsent from './ReviewConsent.vue'

const account = useAccount()
const flow = useStudy()
const { recordOnly, paused } = useActivityMode()
const api = useJournalApi()
const route = useRoute()
const goal = typeof route.query.goal_id === 'string' ? route.query.goal_id : undefined
const day = route.query.day
const history = computed(() => account.session?.learning_mode?.features?.includes('s5_history'))
const oneDay = validDate(day) && day < '9999-12-31' ? day : undefined
const range = validDate(route.query.start) && validDate(route.query.end)
  && !intervalError(route.query.start, route.query.end) && route.query.end < '9999-12-31'
  ? {start: route.query.start, end: route.query.end} : undefined
const start = oneDay ?? range?.start ?? (history.value ? flow.study?.week_start : undefined)
const end = start ? offsetDay(oneDay ?? range?.end ?? start, oneDay || range ? 1 : 7) : undefined
const entries = ref<RecordEntry[]>([])
const options = ref<Options>()
const statsRevision = ref(0)
const manual = ref(route.query.manual === '1')
const filter = ref<{ goal_id?: string; start_day?: string; end_day?: string }>({ goal_id: goal, start_day: start, end_day: end })
const scope = computed(() => ({goal_id: filter.value.goal_id, start: filter.value.start_day,
  end: filter.value.end_day && offsetDay(filter.value.end_day, -1)}))
const more = ref(false)
const difficulties = ref<ReportDetails[]>([])
const loaded = ref(false)
const busy = ref(false)
const issue = ref('')
const message = ref('')
const editing = ref<RecordEntry>()
const actual = ref<number | null>(null)
const unknown = ref(false)
const feeling = ref('')
const note = ref('')
const position = ref('')
const remaining = ref<number | ''>('')
const revision = ref(0)
const reviewModel = ref<string | null>(null)
function setReview(value: number, model: string | null) {
  revision.value = value
  reviewModel.value = model
}
const unbound = (e: RecordEntry) => difficulties.value.filter(d => e.session_id && d.session_id === e.session_id && !d.record_id)
const related = (e: RecordEntry) => difficulties.value.filter(d => d.record_id === e.id ||
  (!!e.session_id && e.session_id === d.session_id && !d.record_id))
let request = 0

async function load(append = false) {
  const seq = ++request
  busy.value = true
  issue.value = ''
  if (!append && history.value) {
    entries.value = []
    loaded.value = false
    more.value = false
  }
  try {
    const [list, reports, choices] = await Promise.all([
      api.read<{items: RecordEntry[]}>('/records', { limit: 100, offset: append ? entries.value.length : 0, ...filter.value }),
      api.read<{items: ReportDetails[]}>('/difficulties'),
      options.value ?? api.read<Options>('/journal-options'),
    ])
    if (seq !== request) return
    entries.value = append ? [...new Map([...entries.value, ...list.items].map(e => [e.id, e])).values()] : list.items
    more.value = list.items.length === 100
    difficulties.value = reports.items
    options.value = choices
    loaded.value = true
  } catch (err) { if (seq === request) issue.value = explain(err) }
  finally { if (seq === request) busy.value = false }
}
onMounted(() => load())
watch(() => flow.recordRevision, () => { statsRevision.value++; void load() })
onBeforeRouteUpdate((to, from) => (!editing.value && !manual.value) ||
  ['goal_id', 'day', 'start', 'end', 'manual'].every(key => to.query[key] === from.query[key]) ||
  window.confirm('切换记录范围会放弃尚未保存的修改，继续吗？'))

function edit(e: RecordEntry) {
  message.value = issue.value = ''
  editing.value = { ...e }
  actual.value = e.duration_sec
  unknown.value = e.duration_sec == null
  feeling.value = e.feeling ?? ''
  note.value = e.note ?? ''
  position.value = e.position ?? ''
  remaining.value = e.remaining_min ?? ''
}

async function save() {
  const e = editing.value
  if (!e || (!unknown.value && (actual.value === null || actual.value > 86400))) return
  const seconds = unknown.value ? null : actual.value
  const changed = {
    ...(e.duration_sec !== seconds ? { duration_sec: seconds } : {}),
    ...((e.feeling ?? '') !== feeling.value ? { feeling: feeling.value || null } : {}),
    ...((e.note ?? '') !== note.value ? { note: note.value.trim() || null } : {}),
    ...((e.position ?? '') !== position.value ? { position: position.value.trim() } : {}),
    ...((e.remaining_min ?? '') !== remaining.value ? { remaining_min: remaining.value || null } : {}),
  }
  if (!Object.keys(changed).length) { editing.value = undefined; return }
  busy.value = true
  issue.value = ''
  try {
    await flow.api.write('patch', '/records/' + e.id, changed, e.etag)
    editing.value = undefined
    message.value = '已修正记录，学习时间已同步。'
    statsRevision.value++
    await account.revalidate(true)
    await load()
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}

async function link(d: ReportDetails, e: RecordEntry) {
  busy.value = true
  try {
    await flow.api.link(d, e)
    message.value = '困难已关联，学习时间没有重复计算。'
    await load()
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}

async function refreshed(text: string) {
  message.value = text
  statsRevision.value++
  await account.revalidate(true)
  await load()
}
async function remove(e: RecordEntry) {
  const prompt = recordOnly.value
    ? '将这条记录移入回收站？统计会扣除这次学习，手动勾选保持不变。'
    : '将这条记录移入回收站？统计会扣除这次学习，已确认的任务和知识状态会保留，请核对相关依据。'
  if (busy.value || !window.confirm(prompt)) return
  busy.value = true
  try {
    await api.write('delete', '/records/' + e.id, undefined, e.etag)
    await refreshed('记录已移入回收站，用时已重新统计。')
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="study-history" aria-labelledby="record-title">
    <RouterLink v-if="history" class="study-link" :to="{path:'/history',query:scope}"><ArrowLeft :size="16" />查看这段时间的回顾</RouterLink>
    <RouterLink v-else class="study-link" to="/workspace"><ArrowLeft :size="16" />返回工作台</RouterLink>
    <div class="section-title">
      <h1 id="record-title">学习记录</h1>
      <span v-if="history && scope.start" class="study-summary">{{ scope.start }} 至 {{ scope.end }}</span>
      <span v-else-if="flow.study" class="study-summary"><Clock3 :size="17" />本周 {{ duration(flow.study.duration_sec) }}</span>
    </div>
    <p class="study-note">{{ recordOnly ? '计时按结算当天归档，补录按你选择的日期归档。' : '按结束当天归档，' }}跨目标共享的学习只计一次。{{ history ? '' : '这里显示最近 100 条。' }}</p>
    <p v-if="paused && !manual" class="study-note" role="status">暂时无法新增记录。已有记录仍可查看。</p>
    <div class="study-line journal-nav">
      <button class="secondary" :disabled="paused || !options || manual || !!editing" @click="manual = true">补录线下学习</button>
      <RouterLink class="study-link" :to="{path:'/journals', query: history ? scope : {}}">日志与笔记</RouterLink>
      <RouterLink class="study-link" to="/outcomes">成果档案</RouterLink>
    </div>
    <JournalManual v-if="manual && options" :options="options" :goal-id="goal" @cancel="manual = false"
      @saved="manual = false; refreshed('补录已保存，任务状态保持不变。')" />
    <JournalStats v-if="options" :options="options" :initial-goal="goal" :initial-start="start" :initial-end="end" :revision="statsRevision"
      :sync-range="history" @filter="filter = $event; load()" />
    <ReviewConsent settings @revision="setReview" />
    <p v-if="message" class="study-banner" role="status">{{ message }}</p>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}
      <button class="quiet" :disabled="busy" @click="editing = undefined; load()">刷新核对</button>
    </p>
    <p v-if="loaded && !entries.length" class="study-panel">{{ filter.goal_id || filter.start_day || filter.end_day ?
      '所选范围内还没有学习记录。' : '还没有学习记录。完成一段学习后，会在这里留下用时和位置。' }}</p>
    <article class="study-panel" v-for="e in entries" :key="e.id">
      <p class="caption">{{ e.local_day }} · {{ outcomeLabel(e.result) }}{{ e.scope_kind === 'step' ? ' · 短步骤' : '' }}
        {{ e.goal_count > 1 ? ' · 多目标共享' : '' }}{{ e.source === 'manual' ? ' · 线下补录' : e.source === 'journal' ? ' · 日志确认' : '' }}</p>
      <div class="study-heading">
        <h2>{{ e.title }}</h2>
        <strong>{{ timeLabel(e.duration_sec) }}{{ e.duration_mode === 'estimated' ? '（按估时）' : e.duration_mode === 'corrected' && e.source === 'session' ? '（已修正）' : '' }}</strong>
      </div>
      <p v-if="e.position" class="saved-position">学习位置 · {{ e.position }}</p>
      <p v-if="e.remaining_min">自估剩余 {{ e.remaining_min }} 分钟</p>
      <p v-if="e.feeling || e.note">{{ e.feeling }} {{ e.note }}</p>
      <form v-if="editing?.id === e.id" class="study-fields" @submit.prevent="save()">
        <label v-if="e.source !== 'session'"><input type="checkbox" v-model="unknown" /> 时长未知</label>
        <TimeInput v-if="!unknown" label="实际" v-model="actual" />
        <label>学习位置<input v-model="position" maxlength="240" /></label>
        <div class="study-line" role="radiogroup" aria-label="学习感受">
          <span>感受（选填）</span>
          <label v-for="m in ['很顺利','基本理解','有些困难']" :key="m">
            <input type="radio" name="feeling" v-model="feeling" :value="m" /> {{ m }}
          </label>
          <label><input type="radio" name="feeling" v-model="feeling" value="" /> 不填</label>
        </div>
        <label>记录笔记<textarea v-model="note" maxlength="20000" rows="2"></textarea></label>
        <label v-if="e.session_id && e.result === 'partial' && !e.recommendation_id">估计还需几分钟
          <input type="number" min="1" max="10080" v-model.number="remaining" placeholder="留空清除自估值" />
        </label>
        <div class="study-line">
          <button class="primary" :disabled="busy || (!unknown && (actual === null || actual > 86400))"><Check :size="16" />保存修正</button>
          <button type="button" class="quiet" :disabled="busy" @click="editing = undefined">取消</button>
        </div>
      </form>
      <div v-else class="study-line">
        <button v-if="e.session_id || e.source !== 'session'" class="quiet" :disabled="busy || !!editing" @click="edit(e)"><PencilLine :size="16" />修正记录</button>
        <RouterLink class="study-link" :to="{path:'/journals',query:{record_id:e.id}}">写关联笔记</RouterLink>
        <button class="quiet journal-danger" :disabled="busy || !!editing" @click="remove(e)">移入回收站</button>
      </div>
      <ReportDifficulty v-if="(e.session_id || e.source !== 'session') && !e.recommendation_id"
        :record-id="e.id" :record-revision="revision" :record-model="reviewModel" @saved="load()" />
      <button v-for="d in unbound(e)" :key="d.id" class="secondary" :disabled="busy" @click="link(d,e)">补关联困难</button>
      <ObstacleList :items="related(e)" @changed="load()" />
    </article>
    <button v-if="history && more" class="secondary" :disabled="busy || !!editing" @click="load(true)">查看更多记录</button>
  </section>
</template>
