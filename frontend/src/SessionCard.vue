<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Bookmark, Check, ExternalLink, Pause, Play, Square } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { client, explain, status, type Result } from './api'
import { useAccount } from './store'
import { duration, timer, needsTimerAction, outcomes, useStudy, type Attempt, type Entry, type Outcome } from './study'
import ReportDifficulty from './ReportDifficulty.vue'
import TimeInput from './TimeInput.vue'
import { useWorkingDraft } from './journalDraft'
import { useJournalApi, type Options } from './journal'

const props = defineProps<{ session: Attempt }>()
const emit = defineEmits<{ saved: [entry: Entry, conflict: boolean] }>()
const account = useAccount()
const flow = useStudy()
const session = computed(() => props.session)
const path = '/study-sessions/' + session.value.id
const position = ref(session.value.position ?? '')
const busy = ref(false)
const issue = ref('')
const notice = ref('')
const finishOpen = ref(false)
const result = ref<Outcome>()
const mode = ref<Entry['duration_mode']>('measured')
const actual = ref<number | null>(null)
const remaining = ref<number | ''>('')
const feeling = ref('')
const note = ref('')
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
const tick = window.setInterval(() => { extra.value = Math.max(0, Math.floor((Date.now() - refreshed) / 1000)) }, 1000)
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
const canSave = computed(() => result.value && !busy.value &&
  (mode.value !== 'measured' || !recheck.value) &&
  (mode.value !== 'corrected' || (actual.value !== null && actual.value <= 86400)))

watch(session, (updated, old) => {
  extra.value = 0
  refreshed = Date.now()
  if (position.value === (old.position ?? '')) position.value = updated.position ?? ''
})

async function transition(action: 'pause' | 'resume' | 'position' | 'abandon', switching = false) {
  if (busy.value) return
  if (action === 'abandon' && !window.confirm('放弃本次学习？不会产生记录，也不计入学习时间。')) return
  busy.value = true
  issue.value = notice.value = ''
  const target = switching ? flow.switchTo : undefined
  try {
    const response = await flow.api.write<Attempt>('post', path + '/transitions', {
      action, version: session.value.version, position: changed.value ? position.value.trim() : undefined,
      segment_sec: recheck.value && (action === 'pause' || action === 'resume') ? segment.value : undefined,
    })
    const updated = response.data.data
    if (action !== 'position') {
      flow.mark(updated)
      segment.value = null
      flow.switchTo = undefined
    } else {
      position.value = updated.position ?? ''
      notice.value = '位置已保存。'
    }
    await account.revalidate(true)
    if (target && !account.locked && updated.state === 'paused') await flow.open(target)
  } catch (err) {
    issue.value = explain(err)
    if (status(err) === 409) await account.revalidate(true)
    if (status(err) === 422 && running.value) flow.live = undefined
  } finally {
    busy.value = false
  }
}

function end() {
  void checkNote()
  finishOpen.value = true
  mode.value = recheck.value ? 'corrected' : 'measured'
  if (!recheck.value) actual.value = elapsed.value
  else if (pending.value && allowed.value && segment.value !== null) actual.value = prior.value + segment.value
  if (short.value) result.value = 'partial'
  issue.value = notice.value = ''
}

async function save() {
  if (!canSave.value) return
  issue.value = notice.value = ''
  busy.value = true
  const api = flow.api
  let entry: Entry
  let conflict = false
  try {
    const response = await api.write<Entry>('post', path + '/finish', {
      version: session.value.version, result: result.value, position: position.value.trim(),
      duration_mode: mode.value, duration_sec: mode.value === 'corrected' ? actual.value : undefined,
      remaining_min: result.value === 'partial' && remaining.value !== '' ? remaining.value : undefined,
      feeling: feeling.value || undefined, note: note.value.trim() || undefined,
    })
    entry = response.data.data
  } catch (err) {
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
        conflict = !!ref || saved.result !== result.value || (saved.position ?? '') !== position.value.trim()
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
  if (!conflict && copied.value && typeof copy.value?.content.body === 'string'
      && entry.note && entry.note === copy.value.content.body.trim()) {
    // A newer copy in another tab will fail the draft ETag check and remain recoverable.
    void noteWork.discard()
  }
  flow.live = flow.selected = flow.switchTo = undefined
  emit('saved', entry, conflict)
}
</script>

<template>
  <section class="study-panel live-study" aria-label="当前学习" :aria-busy="busy">
    <div class="study-heading">
      <div>
        <p class="caption">{{ recheck ? '中断后核对' : running ? '正在学习' : '已暂停' }} · {{ short ? '短步骤' : session.recommendation_id ? '补学' : '主线任务' }}</p>
        <h2>{{ session.title }}</h2>
      </div>
      <strong class="timer" :class="{ muted: !running || recheck }" role="timer">{{ timer(recheck ? prior : elapsed) }}</strong>
    </div>
    <p v-if="!short" class="study-rule">{{ session.completion_rule }}</p>
    <p v-if="short" class="saved-position">本次停止位置 · {{ session.stop_at }} 原任务仍会保留。</p>
    <p v-if="session.position" class="saved-position">上次手动记录 · {{ session.position }}</p>
    <div class="study-line">
      <a v-if="session.material?.url" :href="session.material.url" target="_blank" rel="noopener noreferrer" class="study-link">
        {{ session.material.title }} <ExternalLink :size="15" />
      </a>
      <span v-else-if="session.material">{{ session.material.resource_title }} · {{ session.material.title }}</span>
      <span v-else class="study-alert">原材料暂不可用，仍可保存本次记录。</span>
      <span v-if="session.material?.location" class="study-note">材料位置 · {{ session.material.location }}</span>
      <RouterLink to="/exercises" class="study-link">练习素材</RouterLink>
    </div>
    <div v-if="!finishOpen && recheck" class="reconcile">
      <h3>中断前这一段学了多久？</h3>
      <p>之前已核对 {{ duration(prior) }}。本段经过 {{ duration(span) }}，请排除离开期间的时间。</p>
      <p v-if="pending">计时已在申请注销时暂停，冷静期不计入用时。</p>
      <TimeInput label="本段实际" v-model="segment" :max="limit" />
    </div>
    <div v-if="!finishOpen" class="study-line actions">
      <button v-if="running || pending" class="secondary" :disabled="busy || (recheck && !allowed)" @click="transition('pause')">
        <Pause :size="16" />{{ pending ? '核对后保持暂停' : recheck ? '核对并暂停' : '暂停' }}
      </button>
      <button v-if="(!running || recheck) && session.material" class="primary" :disabled="busy || (recheck && !allowed)" @click="transition('resume')">
        <Play :size="16" />{{ recheck ? '核对并继续' : '继续计时' }}
      </button>
      <button :class="running && !recheck ? 'primary' : 'secondary'" :disabled="busy" @click="end">
        <Square :size="15" />结束学习
      </button>
      <button class="quiet" :disabled="busy" @click="transition('abandon')">放弃本次</button>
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
    <form v-if="finishOpen" class="study-fields" @submit.prevent="save">
      <h3>这次学得怎么样？</h3>
      <div class="study-line feedback">
        <button v-for="(text, key) in outcomes" :key="key" type="button" class="secondary"
          :disabled="key === 'completed' && short" :aria-pressed="result === key" @click="result = key">{{ text }}</button>
      </div>
      <p v-if="short" class="study-note">只记录这一步，原任务保留为未完成。</p>
      <label v-if="result === 'partial' && !session.recommendation_id">估计还需几分钟
        <input v-model.number="remaining" type="number" min="1" max="10080" placeholder="选填，不确定可以直接跳过" />
      </label>
      <div class="study-line">
        <label v-if="!recheck"><input type="radio" v-model="mode" value="measured" /> 按计时</label>
        <label><input type="radio" v-model="mode" value="corrected" /> 修正时长</label>
        <label v-if="session.estimated_min"><input type="radio" v-model="mode" value="estimated" aria-label="按估时记录" />
          按估时记录（{{ session.estimated_min }} 分钟）</label>
      </div>
      <template v-if="mode === 'corrected'">
        <p v-if="pending" class="study-note">之前已核对 {{ duration(prior) }}，请另加注销前最后一段的实际用时。</p>
        <p class="study-note">填写本次学习的总用时，包含之前各段，去掉暂停和离开的时间。</p>
        <TimeInput label="实际" v-model="actual" />
      </template>
      <details :open="!!copy">
        <summary>补充感受或笔记（可跳过）</summary>
        <div class="study-line">
          <label v-for="m in ['很顺利','基本理解','有些困难']" :key="m">
            <input type="radio" v-model="feeling" :value="m" /> {{ m }}
          </label>
        </div>
        <label>本次笔记<textarea v-model="note" rows="2" maxlength="1000" @input="noteNotice = ''"></textarea></label>
        <p v-if="noteError" role="alert" class="study-alert">{{ noteError }}</p>
        <p v-if="noteNotice" class="study-note" role="status">{{ noteNotice }}</p>
        <p v-if="noteConflict" class="saved-position">另一窗口的草稿 · {{ noteConflict.content.body }}</p>
        <p v-if="note || copy" class="study-note">只保留已上传的笔记。保存草稿不结算时长。</p>
        <button v-if="noteConflict || noteError" type="button" class="quiet" :disabled="savingNote" @click="copied = false; noteWork.load()">重新读取草稿</button>
        <button v-else-if="copy && !copied" type="button" class="quiet" :disabled="savingNote" @click="restoreNote">恢复本次笔记草稿</button>
        <button v-else-if="note.trim()" type="button" class="quiet" :disabled="savingNote || busy" @click="saveNote">保存笔记草稿</button>
      </details>
      <div class="study-line">
        <button class="primary" :disabled="!canSave"><Check :size="16" />保存记录</button>
        <button type="button" class="quiet" :disabled="busy" @click="finishOpen = false">返回计时</button>
      </div>
    </form>
    <ReportDifficulty v-if="!session.recommendation_id" :session-id="session.id" @saved="notice = '困难已保存。'" />
    <p v-if="notice" role="status" class="study-note">{{ notice }}</p>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
  </section>
</template>
