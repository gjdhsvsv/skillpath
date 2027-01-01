<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref } from 'vue'
import { isAxiosError } from 'axios'
import { explain, status } from './api'
import { tabs } from './store'
import type { ServiceJob } from './service'
import { activity, activityBody, categoryKeys, entryLabel, labels, timeLabel, useJournalApi,
  type ActivityForm, type Candidate, type Category, type Decision, type Journal, type Options,
  type Preview, type RecordEntry } from './journal'
import JournalActivity from './JournalActivity.vue'
import JournalRecordLookup from './JournalRecordLookup.vue'
import { useActivityMode } from './study'

const props = defineProps<{ journal: Journal; records: RecordEntry[]; options: Options; lookup?: boolean }>()
const emit = defineEmits<{ refresh: [recordsChanged: boolean]; found: [items: RecordEntry[]] }>()
interface Row {
  item: Candidate
  form: ActivityForm
  mode: Decision['decision'] | ''
  record: string
  difficulty: string
  category: Category
  done?: Decision
}
const api = useJournalApi()
const { recordOnly, paused } = useActivityMode()
const path = '/journals/' + props.journal.id
const busy = ref(false)
const issue = ref('')
const preview = ref<Preview>()
// Decisions from another extraction method cannot be matched to local rows by order.
const reviewOnly = computed(() => {
  const value = preview.value
  return value && !value.service_job_id && value.decisions.some(d => !value.items.some(i => i.item_id === d.item_id))
})
const checking = ref(false)
let consentRevision = 0
let expiry: number | undefined
const rows = ref<Row[]>([])
const history = ref<RecordEntry[]>([])
const choices = computed(() => Array.from(new Map([...props.records, ...history.value].map(r => [r.id, r])).values()))
const actionNames = { link: '已关联已有记录', create: '已新增记录', ignore: '已忽略' }
const unavailable = 'AI 候选暂不可用。已确认的记录仍会保留，可在本机核对原文或到学习记录补录遗漏的活动。'
const rejected = (err: unknown) => [403, 404, 409].includes(status(err) ?? 0)

function invalidate() {
  consentRevision++
  if (!preview.value?.service_job_id) return
  window.clearTimeout(expiry)
  preview.value = undefined
  rows.value = []
  checking.value = false
  issue.value = unavailable
}
function revoked(event: MessageEvent) { if (event.data === 'consents') invalidate() }
async function recheck() {
  const job = preview.value?.service_job_id
  if (!job) return
  checking.value = true
  const revision = ++consentRevision
  if (document.hidden) return
  try {
    const current = await api.read<ServiceJob>('/service-jobs/' + job)
    if (revision !== consentRevision) return
    const remaining = Date.parse(current.expires_at) - Date.now()
    if (current.status !== 'succeeded' || current.decision !== 'accept' || !current.result || !(remaining > 0)) {
      invalidate()
      return
    }
    window.clearTimeout(expiry)
    expiry = window.setTimeout(invalidate, remaining)
    checking.value = false
  } catch { if (revision === consentRevision) invalidate() }
}
onMounted(() => {
  tabs?.addEventListener('message', revoked)
  document.addEventListener('visibilitychange', recheck)
  window.addEventListener('focus', recheck)
})
onScopeDispose(() => {
  consentRevision++
  window.clearTimeout(expiry)
  tabs?.removeEventListener('message', revoked)
  document.removeEventListener('visibilitychange', recheck)
  window.removeEventListener('focus', recheck)
})
const matches = (row: Row) => choices.value.filter(r => r.local_day === row.form.local_day &&
  (r.duration_sec === row.form.duration_sec || props.journal.record_ids.includes(r.id)))
function order(row: Row) {
  const first = new Set(matches(row).map(r => r.id))
  return [...choices.value].sort((a, b) => Number(first.has(b.id)) - Number(first.has(a.id)))
}
async function extract(useAccepted = false) {
  if (busy.value) return
  busy.value = true
  issue.value = ''
  const revision = consentRevision
  try {
    const result = await api.write<Preview>('post', path + '/extractions', {
      source_version: props.journal.version, confirmed: true, use_accepted: useAccepted,
    })
    if (result.service_job_id && (revision !== consentRevision || document.hidden)) {
      issue.value = unavailable
      return
    }
    preview.value = result
    rows.value = result.items.map(item => ({
      item, form: { ...activity(item.local_day ?? '', recordOnly.value), title: item.title, duration_sec: item.duration_sec,
        topic_ids: [...item.topic_ids], position: item.position },
      mode: '', record: '', difficulty: item.difficulty ?? '', category: item.category ?? 'other',
      done: result.decisions.find(a => a.item_id === item.item_id),
    }))
    emit('refresh', false)
    if (reviewOnly.value) return
    if (result.service_job_id) await recheck()
    if (rows.value.length) {
      const days = rows.value.map(r => r.item.local_day).filter(d => d !== null)
      const start = days.length === rows.value.length ? days.sort()[0] : undefined
      const older = await api.read<{items: RecordEntry[]}>('/records', { start_day: start, limit: 100 })
      history.value = older.items
    }
  } catch (err) {
    issue.value = useAccepted && !preview.value?.service_job_id && rejected(err) ? unavailable : explain(err)
  }
  finally { busy.value = false }
}
async function decide(row: Row) {
  if (paused.value) return
  if (checking.value || reviewOnly.value || !preview.value || !row.mode || busy.value || row.done) return
  busy.value = true
  issue.value = ''
  try {
    const item = {
      item_id: row.item.item_id, decision: row.mode,
      ...(row.mode === 'create' ? { activity: activityBody(row.form, recordOnly.value) } : {}),
      ...(row.mode === 'link' ? { record_id: row.record } : {}),
      ...(row.mode !== 'ignore' && row.difficulty.trim()
        ? { difficulty: row.difficulty.trim(), category: row.category } : {}),
    }
    const body = {
      source_version: preview.value.source_version, extraction_id: preview.value.extraction_id, items: [item],
    }
    const result = recordOnly.value
      ? await api.record<{ items: Decision[] }>(path + '/extraction-decisions', body)
      : await api.write<{ items: Decision[] }>('post', path + '/extraction-decisions', body)
    row.done = result.items[0]
    emit('refresh', row.mode !== 'ignore')
  } catch (err) {
    if (isAxiosError(err) && err.response?.data?.error?.code === 'FEATURE_DISABLED') issue.value = explain(err)
    else if (preview.value?.service_job_id && rejected(err)) invalidate()
    else issue.value = explain(err)
  }
  finally { busy.value = false }
}
</script>
<template>
  <section class="study-fields" aria-label="提取学习活动">
    <h3>把日志整理成学习记录</h3>
    <p v-if="paused" role="status" class="study-note">可以预览，暂时无法新增、关联或忽略活动。</p>
    <p class="study-note">本机按文字和时间提取，不向外发送。逐项确认后才会入账，遇到已计时的活动请选择关联。</p>
    <div v-if="!preview || reviewOnly" class="study-line">
      <button v-if="!preview" class="secondary" :disabled="busy" @click="extract()">同意本机提取并预览</button>
      <button class="quiet" :disabled="busy" @click="extract(true)">载入已采纳的 AI 候选</button>
    </div>
    <p v-if="!preview" class="study-note">AI 候选仅从“AI 授权与活动”读取已采纳、与正文相同的结果。这里不会发起调用。</p>
    <p v-else-if="checking" class="study-note">正在核对候选是否仍然可用…</p>
    <p v-else-if="reviewOnly" class="study-note" role="status">
      之前已处理 {{ preview.decisions.length }} 项，已确认的记录仍会保留。
      {{ rows.length ? '以下内容按原文在本机重新提取，仅供核对，可能包含已处理的活动。' : '本机没有找到明确的学习活动。' }}
      请到<RouterLink class="study-link" to="/records">学习记录</RouterLink>核对，只补录遗漏的活动。
    </p>
    <p v-else-if="!rows.length" class="study-note">没有找到明确的学习活动。可修改原文或去学习记录手工补录。</p>
    <p v-else class="study-note">{{ preview.service_job_id ? '已采纳的 AI 候选' : '本机候选' }} · 已核对 {{ rows.filter(r => r.done).length }} / {{ rows.length }}，请核实日期与用时。</p>
    <JournalRecordLookup v-if="lookup && !checking && !reviewOnly && rows.some(r => !r.done)"
      :day="journal.local_day" @found="emit('found',$event)" />
    <aside v-if="!recordOnly && preview?.ability_hints.length && !checking" class="journal-extra">
      <h3>可能的能力变化</h3>
      <p v-for="hint in preview.ability_hints" :key="hint" class="journal-body">{{ hint }}</p>
      <p class="study-note">这些描述仅供核对，不增加用时。可以到<RouterLink class="study-link" to="/knowledge">知识视图</RouterLink>确认掌握情况。</p>
    </aside>
    <form v-for="(row, i) in checking ? [] : rows" :key="row.item.item_id" class="journal-candidate" @submit.prevent="decide(row)">
      <p class="caption">活动 {{ i + 1 }} · {{ row.item.local_day ?? '日期待确认' }} · {{ timeLabel(row.item.duration_sec) }}</p>
      <p class="journal-body">{{ row.item.evidence }}</p>
      <p v-if="row.done" role="status" class="saved-position">{{ actionNames[row.done.decision] }}</p>
      <fieldset v-else-if="!reviewOnly" class="journal-fields" :disabled="busy">
        <p v-if="!row.item.local_day" class="study-note">原文日期不明确。请核对已有记录，或在新增前选择学习日期。</p>
        <p v-if="matches(row).length" class="study-alert">当天有 {{ matches(row).length }} 条已关联或时长相同的记录，请先核对。独立练习仍可新增。</p>
        <div class="study-line journal-choices" role="radiogroup" :aria-label="'第 ' + (i + 1) + ' 项确认方式'">
          <label><input v-model="row.mode" type="radio" value="link" :disabled="!choices.length" /> 关联已有记录</label>
          <label><input v-model="row.mode" type="radio" value="create" /> 新增独立记录</label>
          <label><input v-model="row.mode" type="radio" value="ignore" /> 忽略</label>
        </div>
        <label v-if="row.mode === 'link'">选择本人记录<select v-model="row.record" required>
          <option value="" disabled>核对日期、内容和时长</option>
          <option v-for="r in order(row)" :key="r.id" :value="r.id">{{ entryLabel(r) }}</option>
        </select></label>
        <JournalActivity v-if="row.mode === 'create'" v-model="row.form" :options="options" />
        <template v-if="row.mode === 'create' || row.mode === 'link'">
          <label>同时记录困难（选填，清空可跳过）<textarea rows="2" v-model="row.difficulty" maxlength="600"></textarea></label>
          <label v-if="row.difficulty.trim()">困难类型<select v-model="row.category">
            <option v-for="c in categoryKeys" :key="c" :value="c">{{ labels[c] }}</option>
          </select></label>
        </template>
        <button v-if="row.mode" class="secondary" :disabled="paused || (row.mode === 'create' && (!row.form.local_day || !row.form.title.trim() || (row.form.duration_sec ?? 0) > 86400))">
          {{ row.mode === 'create' ? (recordOnly ? '只记录这次学习' : '确认新增') : row.mode === 'link' ? '确认关联，不重复计时' : '确认忽略' }}
        </button>
      </fieldset>
    </form>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
  </section>
</template>
