<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowLeft, Check, Clock3, PencilLine } from '@lucide/vue'
import { useAccount } from './store'
import { explain } from './api'
import { useStudy, duration, outcomes, type Difficulty, type Entry } from './study'
import ObstacleList from './ObstacleList.vue'
import TimeInput from './TimeInput.vue'
import ReportDifficulty from './ReportDifficulty.vue'
import ReviewConsent from './ReviewConsent.vue'

const account = useAccount()
const flow = useStudy()
const entries = ref<Entry[]>([])
const difficulties = ref<Difficulty[]>([])
const loaded = ref(false)
const busy = ref(false)
const issue = ref('')
const message = ref('')
const editing = ref<Entry>()
const actual = ref<number | null>(null)
const position = ref('')
const remaining = ref<number | ''>('')
const revision = ref(0)
const unbound = (e: Entry) => difficulties.value.filter(d => d.session_id === e.session_id && !d.record_id)

async function load() {
  busy.value = true
  issue.value = ''
  try {
    const [list, reports] = await Promise.all([
      flow.api.list<Entry>('/records', { limit: 100 }), flow.api.list<Difficulty>('/difficulties'),
    ])
    entries.value = list
    difficulties.value = reports
    loaded.value = true
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
onMounted(load)

function edit(e: Entry) {
  message.value = issue.value = ''
  editing.value = { ...e }
  actual.value = e.duration_sec
  position.value = e.position ?? ''
  remaining.value = e.remaining_min ?? ''
}

async function save() {
  const e = editing.value
  if (!e || actual.value === null || actual.value > 86400) return
  const changed = {
    ...(e.duration_sec !== actual.value ? { duration_sec: actual.value } : {}),
    ...((e.position ?? '') !== position.value ? { position: position.value.trim() } : {}),
    ...((e.remaining_min ?? '') !== remaining.value ? { remaining_min: remaining.value || null } : {}),
  }
  if (!Object.keys(changed).length) { editing.value = undefined; return }
  busy.value = true
  issue.value = ''
  try {
    await flow.api.write('patch', '/records/' + e.id, changed, e.etag)
    editing.value = undefined
    message.value = '已修正记录，本周学习时间已同步。'
    await account.revalidate(true)
    await load()
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}

async function link(d: Difficulty, e: Entry) {
  busy.value = true
  try {
    await flow.api.link(d, e)
    message.value = '困难已关联，学习时间没有重复计算。'
    await load()
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="study-history" aria-labelledby="record-title">
    <RouterLink class="study-link" to="/workspace"><ArrowLeft :size="16" />返回工作台</RouterLink>
    <div class="section-title">
      <h1 id="record-title">学习记录</h1>
      <span v-if="flow.study" class="study-summary"><Clock3 :size="17" />本周 {{ duration(flow.study.duration_sec) }}</span>
    </div>
    <p class="study-note">按结束当天归档，跨目标共享的学习只计一次。这里显示最近 100 条。</p>
    <ReviewConsent settings @revision="revision = $event" />
    <p v-if="message" class="study-banner" role="status">{{ message }}</p>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}
      <button class="quiet" :disabled="busy" @click="editing = undefined; load()">刷新核对</button>
    </p>
    <p v-if="loaded && !entries.length" class="study-panel">还没有学习记录。完成一段学习后，会在这里留下用时和位置。</p>
    <article class="study-panel" v-for="e in entries" :key="e.id">
      <p class="caption">{{ e.local_day }} · {{ outcomes[e.result] }}{{ e.scope_kind === 'step' ? ' · 短步骤' : '' }}
        {{ e.goal_count > 1 ? ' · 多目标共享' : '' }}</p>
      <div class="study-heading">
        <h2>{{ e.title }}</h2>
        <strong>{{ duration(e.duration_sec) }}{{ e.duration_mode === 'estimated' ? '（按估时）' : e.duration_mode === 'corrected' ? '（已修正）' : '' }}</strong>
      </div>
      <p v-if="e.position" class="saved-position">学习位置 · {{ e.position }}</p>
      <p v-if="e.remaining_min">自估剩余 {{ e.remaining_min }} 分钟</p>
      <p v-if="e.feeling || e.note">{{ e.feeling }} {{ e.note }}</p>
      <form v-if="editing?.id === e.id" class="study-fields" @submit.prevent="save()">
        <TimeInput label="实际" v-model="actual" />
        <label>学习位置<input v-model="position" maxlength="240" /></label>
        <label v-if="e.result === 'partial' && !e.recommendation_id">估计还需几分钟
          <input type="number" min="1" max="10080" v-model.number="remaining" placeholder="留空清除自估值" />
        </label>
        <div class="study-line">
          <button class="primary" :disabled="busy || actual === null || actual > 86400"><Check :size="16" />保存修正</button>
          <button type="button" class="quiet" :disabled="busy" @click="editing = undefined">取消</button>
        </div>
      </form>
      <button v-else-if="e.session_id" class="quiet" :disabled="busy || !!editing" @click="edit(e)"><PencilLine :size="16" />修正记录</button>
      <ReportDifficulty v-if="e.session_id && !e.recommendation_id" :record-id="e.id" :record-revision="revision" @saved="load()" />
      <button v-for="d in unbound(e)" :key="d.id" class="secondary" :disabled="busy" @click="link(d,e)">补关联困难</button>
      <ObstacleList :items="difficulties.filter(d => d.session_id === e.session_id)" @changed="load" />
    </article>
  </section>
</template>
