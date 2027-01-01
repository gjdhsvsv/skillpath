<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Bookmark, Check, ChevronDown, ChevronUp, ExternalLink, Pause, Play, Square, X } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { client, explain, status, type Result } from './api'
import { useAccount } from './store'
import { duration, timer, needsTimerAction, outcomes, useActivityMode, useStudy, type Attempt, type Entry, type Outcome } from './study'
import ReportDifficulty from './ReportDifficulty.vue'
import LessonVideo from './LessonVideo.vue'
import TimeInput from './TimeInput.vue'
import { useWorkingDraft } from './journalDraft'
import { useJournalApi, type Options } from './journal'

const props = defineProps<{ session: Attempt }>()
const emit = defineEmits<{ saved: [entry: Entry, conflict: boolean] }>()
const account = useAccount()
const flow = useStudy()
const { recordOnly, paused } = useActivityMode()
const route = useRoute()
const expanded = ref(route.path === '/workspace')
const panel = ref<HTMLElement>()
const toggle = ref<HTMLButtonElement>()
const session = computed(() => props.session)
const path = '/study-sessions/' + session.value.id
const position = ref(session.value.position ?? '')
const busy = ref(false)
const issue = ref('')
const notice = ref('')
const finishOpen = ref(false)
const stopping = ref(false)
const result = ref<Outcome>()
function expand() {
  expanded.value = true
  void nextTick(() => {
    panel.value?.focus({ preventScroll: true })
    panel.value?.scrollIntoView({ block: 'start' })
  })
}
function collapse() {
  expanded.value = false
  void nextTick(() => toggle.value?.focus({ preventScroll: true }))
}
watch(() => route.path, path => { expanded.value = path === '/workspace' })
watch(() => flow.switchTo, target => { if (target) expand() })
watch(() => flow.opened, () => {
  expand()
  if (finishOpen.value) notice.value = '请先保存本次反馈，或选择“返回计时”后再操作。'
})
watch([finishOpen, stopping], ([form, pausing]) => {
  flow.feedbackFor = form || pausing ? session.value.id : undefined
}, { flush: 'sync' })

const mode = ref<Entry['duration_mode']>('measured')
const actual = ref<number | null>(null)
const remaining = ref<number | ''>('')
const feeling = ref('')

// A paused goal can temporarily leave the workspace when another tab edits it.
const owner = account.session?.csrf_token
const draft = flow.feedbackDrafts[session.value.id]
if (draft && draft.version === session.value.version && session.value.state === 'paused') {
  position.value = draft.position
  result.value = draft.result
  feeling.value = draft.feeling
  remaining.value = draft.remaining
  mode.value = draft.mode === 'estimated' && !session.value.estimated_min ? 'corrected' : draft.mode
  actual.value = draft.actual
  finishOpen.value = true
  notice.value = '已恢复本页尚未保存的反馈。'
}
delete flow.feedbackDrafts[session.value.id]
onUnmounted(() => {
  const { id, version } = session.value
  if (flow.feedbackFor === id) flow.feedbackFor = undefined
  if (!finishOpen.value || owner !== account.session?.csrf_token) return
  flow.feedbackDrafts[id] = {
    version, position: position.value, result: result.value, feeling: feeling.value,
    remaining: remaining.value, mode: mode.value, actual: actual.value,
  }
})
const note = computed({
  get: () => flow.sessionNotes[session.value.id] ?? '',
  set: (text: string) => { flow.sessionNotes[session.value.id] = text },
})
const journal = useJournalApi()
const noteWork = useWorkingDraft<{ title: string; body: string; local_day: string; record_ids: string[] }>(
  'note', () => 'session-' + session.value.id,
)
const { draft: copy, busy: savingNote, error: noteError, conflict: noteConflict } = noteWork
const copied = ref(false)
const noteNotice = ref('')
let checkingNote = false
async function checkNote() {
  if (checkingNote || copy.value || noteWork.busy.value) return
  checkingNote = true
  try { await noteWork.load() }
  finally { checkingNote = false }
}
function restoreNote() {
  if (!copy.value) return
  if (typeof copy.value.content.body !== 'string') {
    noteError.value = '这份草稿格式有变化，请到学习日志查看。'
    return
  }
  if (note.value && !window.confirm('用已保存的笔记替换本次输入？')) return
  note.value = copy.value.content.body
  copied.value = true
}
async function saveNote() {
  if (!note.value.trim() || busy.value || savingNote.value) return
  noteNotice.value = ''
  try {
    const day = copy.value?.content.local_day ?? (await journal.read<Options>('/journal-options')).today
    if (busy.value) return
    const saved = await noteWork.save({ title: session.value.title.slice(0, 200), body: note.value,
      local_day: day, record_ids: [] })
    if (saved) {
      copied.value = true
      noteNotice.value = '笔记草稿已保存，可从日志页找回。'
    }
  } catch (err) { noteNotice.value = explain(err) }
}
const segment = ref<number | null>(null)
const extra = ref(0)
let refreshed = Date.now()
const tick = window.setInterval(() => {
  if (session.value.state === 'running' && !stopping.value) {
    extra.value = Math.max(0, Math.floor((Date.now() - refreshed) / 1000))
  }
}, 1000)
onUnmounted(() => clearInterval(tick))

const running = computed(() => session.value.state === 'running')
const pending = computed(() => !running.value && needsTimerAction(session.value))
const elapsed = computed(() => session.value.elapsed_sec + (running.value ? extra.value : 0))
const span = computed(() => session.value.segment_sec + (running.value ? extra.value : 0))
const limit = computed(() => Math.min(86400, span.value))
const recheck = computed(() => pending.value || (running.value && (
  flow.live !== session.value.id + session.value.segment_started_at || limit.value > 14400)))
const allowed = computed(() => segment.value !== null && segment.value <= limit.value)
const prior = computed(() => session.value.elapsed_sec - (running.value ? session.value.segment_sec : 0))
const short = computed(() => session.value.scope_kind === 'step')
const changed = computed(() => position.value !== (session.value.position ?? ''))
const canSave = computed(() => !paused.value && (recordOnly.value || !!result.value) && !busy.value &&
  (mode.value !== 'measured' || !recheck.value) &&
  (mode.value !== 'corrected' || (actual.value !== null && actual.value <= 86400)))

watch(session, (updated, old) => {
  extra.value = 0
  refreshed = Date.now()
  if (position.value === (old.position ?? '')) position.value = updated.position ?? ''
  if (updated.state === 'running' && old.state === 'paused' && finishOpen.value) {
    finishOpen.value = false
    issue.value = '这次学习已在其他窗口继续，请重新核对时间。'
  }
})

async function transition(action: 'pause' | 'resume' | 'position' | 'abandon' | 'hold', switching = false) {
  if (busy.value) return
  if (action === 'abandon' && !window.confirm('放弃本次学习？不会产生记录，也不计入学习时间。')) return
  busy.value = true
  issue.value = notice.value = ''
  const token = account.session?.csrf_token
  const target = switching ? flow.switchTo : undefined
  try {
    const response = await flow.api.write<Attempt>('post', path + '/transitions', {
      action, version: session.value.version, position: changed.value ? position.value.trim() : undefined,
      segment_sec: recheck.value && (action === 'pause' || action === 'resume') ? segment.value : undefined,
    })
    if (token !== account.session?.csrf_token) return
    const updated = response.data.data
    if (updated.state === 'abandoned') delete flow.sessionNotes[updated.id]
    if (action !== 'position') {
      flow.mark(updated)
      segment.value = null
      flow.switchTo = undefined
    } else {
      position.value = updated.position ?? ''
      notice.value = '位置已保存。'
    }
    await account.revalidate(true)
    if (token === account.session?.csrf_token && target && !account.locked && updated.state === 'paused') await flow.open(target)
  } catch (err) {
    if (token !== account.session?.csrf_token) return
    expand()
    issue.value = explain(err)
    if (status(err) === 409) await account.revalidate(true)
    if (status(err) === 422 && running.value) {
      flow.live = undefined
      if (action === 'pause' && isAxiosError(err) && err.response?.data?.error?.details?.missing === 'segment_sec') {
        return 'unchecked'
      }
    }
  } finally {
    busy.value = false
  }
}

async function end() {
  if (busy.value || stopping.value || finishOpen.value) return
  expand()
  if (running.value) {
    // Stop on the server before asking for feedback. Saving the record remains a separate action.
    stopping.value = true
    try {
      const result = await transition(recheck.value && !allowed.value ? 'hold' : 'pause')
      // The server can notice a day boundary before this page does.
      if (result === 'unchecked') await transition('hold')
    } finally {
      stopping.value = false
    }
    if (issue.value || account.locked || running.value || flow.active?.id !== session.value.id) return
  }
  void checkNote()
  finishOpen.value = true
  mode.value = recheck.value ? 'corrected' : 'measured'
  if (!recheck.value) actual.value = elapsed.value
  else actual.value = pending.value && allowed.value && segment.value !== null ? prior.value + segment.value : null
  if (short.value && !recordOnly.value) result.value = 'partial'
  issue.value = notice.value = ''
}

async function save() {
  if (!canSave.value) return
  issue.value = notice.value = ''
  busy.value = true
  const api = flow.api
  const token = account.session?.csrf_token
  const selected = recordOnly.value ? null : result.value
  let entry: Entry
  let conflict = false
  try {
    const body = {
      version: session.value.version, result: selected, position: position.value.trim(),
      duration_mode: mode.value, duration_sec: mode.value === 'corrected' ? actual.value : undefined,
      remaining_min: selected === 'partial' && remaining.value !== '' ? remaining.value : undefined,
      feeling: feeling.value || undefined, note: note.value.trim() || undefined,
    }
    entry = recordOnly.value
      ? await journal.record<Entry>(path + '/finish', { ...body, intent: 'record_only' })
      : (await api.write<Entry>('post', path + '/finish', body)).data.data
  } catch (err) {
    if (token !== account.session?.csrf_token) return
    if (status(err) === 422 && running.value && mode.value === 'measured') {
      flow.live = undefined
      mode.value = 'corrected'
      actual.value = null
    }
    // The server may have saved the record even if the response never arrived.
    if (!status(err) || status(err)! >= 500 ||
        (isAxiosError(err) && err.response?.data?.error?.code === 'SESSION_ALREADY_SETTLED')) {
      try {
        const ref = isAxiosError(err) ? err.response?.data?.error?.details?.record_id : undefined
        const saved = ref ? (await client.get<Result<Entry>>('/records/' + ref)).data.data :
          (await api.list<Entry>('/records', { limit: 100 })).find(r => r.session_id === session.value.id)
        if (!saved || saved.session_id !== session.value.id) throw err
        conflict = !!ref || saved.result !== selected || (saved.position ?? '') !== position.value.trim()
          || (saved.note ?? '') !== note.value.trim() || (mode.value === 'corrected' && saved.duration_sec !== actual.value)
        entry = saved
      } catch {
        issue.value = '未能确认保存结果。请重试，或到学习记录核对。'
        busy.value = false
        return
      }
    } else {
      issue.value = explain(err)
      busy.value = false
      return
    }
  }
  if (token !== account.session?.csrf_token) return
  if (!conflict && copied.value && typeof copy.value?.content.body === 'string'
      && entry.note && entry.note === copy.value.content.body.trim()) {
    // A newer copy in another tab will fail the draft ETag check and remain recoverable.
    void noteWork.discard()
  }
  flow.live = flow.selected = flow.switchTo = undefined
  delete flow.sessionNotes[session.value.id]
  finishOpen.value = false
  emit('saved', entry, conflict)
}
</script>

<template>
  <section aria-label="当前学习" class="current-study" :class="{ expanded, recheck, finishing: finishOpen }" :aria-busy="busy">
    <div id="session-panel" ref="panel" v-show="expanded" class="study-panel live-study" tabindex="-1" @keydown.esc.stop="collapse">
      <div class="study-heading">
        <div>
          <p class="caption">{{ finishOpen ? '本次学习' : recheck ? '中断后核对' : running ? '正在学习' : '已暂停' }} · {{ short ? '短步骤' : session.recommendation_id ? '补学' : '主线任务' }}</p>
          <h2>{{ session.title }}</h2>
        </div>
        <button class="quiet" :aria-label="finishOpen ? '收起本次反馈' : '收起学习面板'" @click="collapse">
          <X v-if="finishOpen" :size="20" /><ChevronDown v-else :size="22" />
        </button>
      </div>
      <div class="session-time" :class="{ muted: !running || recheck }">
        <strong aria-hidden="true">{{ timer(recheck ? prior : elapsed) }}</strong>
        <span>{{ stopping ? '正在暂停计时…' : finishOpen ? '计时已停止，填写反馈不计时' : recheck ? '已核对用时' : running ? '暂停时间已扣除' : '计时已暂停' }}</span>
      </div>
      <p v-if="!finishOpen && !short" class="study-rule">{{ session.completion_rule }}</p>
      <p v-if="short" class="saved-position">本次停止位置 · {{ session.stop_at }} 原任务仍会保留。</p>
      <p v-if="session.position" class="saved-position">上次手动记录 · {{ session.position }}</p>
      <div v-show="!finishOpen" class="study-line session-material">
        <a v-if="session.material?.url" :href="session.material.url" target="_blank" rel="noopener noreferrer" class="study-link">
          {{ session.material.title }} <ExternalLink :size="15" />
        </a>
        <span v-else-if="session.material">{{ session.material.resource_title }} · {{ session.material.title }}</span>
        <span v-else class="study-alert">原材料暂不可用，仍可保存本次记录。</span>
        <span v-if="session.material?.location" class="study-note">材料位置 · {{ session.material.location }}</span>
        <LessonVideo :material="session.material" />
        <RouterLink v-if="!flow.lesson && session.material && !session.material.item_id.startsWith('v1-')" to="/exercises" class="study-link">
          练习素材
        </RouterLink>
      </div>
      <div v-if="!finishOpen && recheck" class="reconcile">
        <h3>中断前这一段学了多久？</h3>
        <p>之前已核对 {{ duration(prior) }}。本段经过 {{ duration(span) }}，请排除离开期间的时间。</p>
        <p v-if="pending">计时已暂停，待核对的时间尚未计入。注销冷静期不计时。</p>
        <p>核对本段用时可继续学习。也可以直接结束，手动修正总时长{{ session.estimated_min ? '或按估时记录' : '' }}。</p>
        <TimeInput label="本段实际" v-model="segment" :max="limit" />
      </div>
      <div v-if="flow.switchTo && (running || pending) && !finishOpen" class="reconcile">
        <p>切换到「{{ flow.switchTo.title }}」前，先暂停当前学习。</p>
        <div class="study-line">
          <button class="primary" :disabled="busy || (recheck && !allowed)" @click="transition('pause', true)">暂停后切换</button>
          <button class="quiet" @click="flow.switchTo = undefined">返回原活动</button>
        </div>
      </div>
      <div class="study-position">
        <label>学习位置
          <input v-model="position" maxlength="240" placeholder="选填，例如第 3 步，核对金额列" @input="notice = ''" />
        </label>
        <button v-if="!finishOpen" class="secondary" :disabled="!changed || busy" @click="transition('position')">
          <Bookmark :size="15" />记录位置
        </button>
      </div>
      <p v-if="changed && !finishOpen" class="study-note">位置还未保存，关闭页面前请先记录。</p>
      <label v-if="!finishOpen" class="quick-note">快速笔记
        <textarea v-model="note" :disabled="busy" rows="1" maxlength="1000" placeholder="记下一个想法，结束学习时一起保存" @input="noteNotice = ''"></textarea>
      </label>
      <form v-if="finishOpen" class="study-fields" @submit.prevent="save">
        <h3>{{ recordOnly ? '记录这次学习' : '这次学得怎么样？' }}</h3>
        <p v-if="recordOnly" class="study-note">保存用时和位置，任务勾选保持不变。</p>
        <div v-else class="study-line feedback">
          <button v-for="(text, key) in outcomes" :key="key" type="button" class="secondary"
            :disabled="key === 'completed' && short" :aria-pressed="result === key" @click="result = key">{{ text }}</button>
        </div>
        <p v-if="short && !recordOnly" class="study-note">只记录这一步，原任务保留为未完成。</p>
        <label v-if="!recordOnly && result === 'partial' && !session.recommendation_id">估计还需几分钟
          <input v-model.number="remaining" type="number" min="1" max="10080" placeholder="选填，不确定可以直接跳过" />
        </label>
        <div class="study-line">
          <label v-if="!recheck"><input type="radio" v-model="mode" value="measured" /> 按计时</label>
          <label><input type="radio" v-model="mode" value="corrected" /> 修正时长</label>
          <label v-if="session.estimated_min"><input type="radio" v-model="mode" value="estimated" aria-label="按估时记录" />
            按估时记录（{{ session.estimated_min }} 分钟）</label>
        </div>
        <template v-if="mode === 'corrected'">
          <p v-if="pending" class="study-note">之前已核对 {{ duration(prior) }}，请另加暂停前最后一段的实际用时。</p>
          <p class="study-note">填写本次学习的总用时，包含之前各段，去掉暂停和离开的时间。</p>
          <TimeInput label="实际" v-model="actual" />
        </template>
        <details :open="!!copy || !!note">
          <summary>补充感受或笔记（可跳过）</summary>
          <div class="study-line">
            <label v-for="m in ['很顺利','基本理解','有些困难']" :key="m">
              <input type="radio" v-model="feeling" :value="m" /> {{ m }}
            </label>
          </div>
          <label>本次笔记<textarea v-model="note" :disabled="busy" rows="2" maxlength="1000" @input="noteNotice = ''"></textarea></label>
          <p v-if="noteError" role="alert" class="study-alert">{{ noteError }}</p>
          <p v-if="noteNotice" class="study-note" role="status">{{ noteNotice }}</p>
          <p v-if="noteConflict" class="saved-position">另一窗口的草稿 · {{ noteConflict.content.body }}</p>
          <p v-if="note || copy" class="study-note">只保留已上传的笔记。保存草稿不结算时长。</p>
          <button v-if="noteConflict || noteError" type="button" class="quiet" :disabled="savingNote" @click="copied = false; noteWork.load()">重新读取草稿</button>
          <button v-else-if="copy && !copied" type="button" class="quiet" :disabled="savingNote" @click="restoreNote">恢复本次笔记草稿</button>
          <button v-else-if="note.trim()" type="button" class="quiet" :disabled="savingNote || busy" @click="saveNote">保存笔记草稿</button>
        </details>
        <div class="study-line">
          <button class="primary" :disabled="!canSave"><Check :size="16" />{{ recordOnly ? '只记录这次学习' : '保存记录' }}</button>
          <button type="button" class="quiet" :disabled="busy" @click="finishOpen = false">返回计时</button>
        </div>
      </form>
      <p v-if="paused" role="status" class="study-note">暂时无法保存学习记录。你可以先暂停计时，稍后核对并保存。</p>
      <ReportDifficulty v-if="!session.recommendation_id" :session-id="session.id" @saved="notice = '困难已保存。'" />
      <p v-if="notice" role="status" class="study-note">{{ notice }}</p>
      <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
      <button v-if="!finishOpen" class="quiet abandon" :disabled="busy" @click="transition('abandon')">放弃本次</button>
    </div>
    <div class="session-dock">
      <div class="dock-inner wrap">
        <div class="dock-summary">
          <small>{{ stopping ? '正在暂停' : finishOpen ? '待保存' : recheck ? '待核对' : running ? '正在学习' : '已暂停' }}</small>
          <strong :title="session.title">{{ session.title }}</strong>
        </div>
        <strong class="timer" :class="{ muted: !running || recheck }" role="timer">{{ timer(recheck ? prior : elapsed) }}</strong>
        <div v-if="!finishOpen && (!recheck || expanded)" class="dock-actions">
          <button v-if="running || pending" class="secondary" :disabled="busy || (recheck && !allowed)" @click="transition('pause')">
            <Pause :size="16" />{{ pending ? '核对后保持暂停' : recheck ? '核对并暂停' : '暂停' }}
          </button>
          <button v-if="(!running || recheck) && session.material" class="primary" :disabled="busy || (recheck && !allowed)" @click="transition('resume')">
            <Play :size="16" />{{ recheck ? '核对并继续' : '继续计时' }}
          </button>
          <button :class="running && !recheck ? 'primary' : 'secondary'" :disabled="busy || stopping" @click="end">
            <Square :size="15" />结束学习
          </button>
        </div>
        <button ref="toggle" class="dock-toggle" :aria-expanded="expanded" aria-controls="session-panel"
          :aria-label="expanded ? '收起学习' : finishOpen ? '继续填写反馈' : recheck ? '核对用时' : '展开学习'"
          @click="expanded ? collapse() : expand()">
          <ChevronDown v-if="expanded" :size="20" /><ChevronUp v-else :size="20" />
          <span>{{ expanded ? '收起' : finishOpen ? '继续反馈' : recheck ? '核对用时' : '展开' }}</span>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.live-study { margin-bottom: 20px; padding: clamp(18px, 2vw, 30px); }
.live-study:focus { outline: none; }
.study-heading { flex-wrap: nowrap; align-items: start; }
.study-heading .quiet { min-width: 44px; flex-shrink: 0; }
.session-time {
  margin: 18px 0; display: flex; align-items: center; gap: 18px; padding: 18px 22px;
  background: var(--soft); color: var(--green); border-radius: 5px;
}
.session-time.muted { color: var(--muted); }
.session-time strong { font: 600 var(--text-page)/1.15 var(--font-ui); font-variant-numeric: tabular-nums; }
.session-material { border-block: 1px solid var(--line); padding-block: 6px; }
.session-material .study-link:last-child { margin-left: auto; }
.quick-note { display: block; margin-top: 14px; }
.quick-note textarea { min-height: 50px; }
.abandon { font-size: var(--text-aux); padding-left: 0; }
.abandon:hover { color: var(--danger); background: none; text-decoration: underline; }
.session-dock {
  position: fixed; z-index: 24; inset: auto 0 0 var(--rail);
  background: var(--surface); border-top: 1px solid var(--border); box-shadow: 0 -3px 18px #19211e0b;
}
.dock-inner, .dock-summary, .dock-actions, .dock-toggle { display: flex; align-items: center; gap: 12px; }
.dock-inner { height: calc(var(--session-space) - 1px); gap: 22px; }
.dock-summary { flex: 1; min-width: 0; }
.dock-summary small { color: var(--green); background: var(--soft); border-radius: 4px; padding: 4px 10px; font-weight: 600; white-space: nowrap; }
.dock-summary strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-body); }
.timer { font-size: var(--text-card); }
.dock-toggle { color: var(--green); min-height: 44px; justify-content: center; padding: 6px; gap: 6px; font-weight: 600; }
.dock-toggle:hover { background: var(--soft); border-radius: var(--radius); }
@media (max-width: 1180px) {
  .dock-inner { gap: 14px; }
  .dock-actions { gap: 8px; }
  .dock-actions button { padding: 8px 13px; gap: 6px; }
  .dock-summary { flex-direction: column-reverse; gap: 0; align-items: flex-start; }
  .dock-summary small { padding: 0; background: none; font-size: var(--text-label); }
  .dock-summary strong { max-width: 100%; }

}
@media (max-width: 767px) {
  .session-time { justify-content: center; flex-wrap: wrap; gap: 10px; padding: 16px; }
  .session-time strong { font-size: var(--text-page); }
  .session-material { align-items: flex-start; }
  .dock-inner { min-height: 76px; align-content: center; flex-wrap: wrap; gap: 2px 10px; }
  .dock-summary { flex-direction: row; align-items: center; gap: 8px; }
  .dock-actions { order: 1; flex-basis: 100%; }
  .dock-actions button { min-height: 44px; flex: 1; font-size: var(--text-body); padding: 5px; }
  .dock-actions svg { display: none; }
  .dock-toggle { padding: 0; width: 44px; }
  .dock-toggle span { display: none; }

}
</style>
