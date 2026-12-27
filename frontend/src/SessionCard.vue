<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Bookmark, Check, ExternalLink, Pause, Play, Square } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { client, explain, status, type Result } from './api'
import { useAccount } from './store'
import { duration, timer, outcomes, useStudy, type Attempt, type Entry, type Outcome } from './study'
import ReportDifficulty from './ReportDifficulty.vue'
import TimeInput from './TimeInput.vue'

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
const segment = ref<number | null>(null)
const extra = ref(0)
let refreshed = Date.now()
const tick = window.setInterval(() => { extra.value = Math.max(0, Math.floor((Date.now() - refreshed) / 1000)) }, 1000)
onUnmounted(() => clearInterval(tick))

const running = computed(() => session.value.state === 'running')
const elapsed = computed(() => session.value.elapsed_sec + (running.value ? extra.value : 0))
const limit = computed(() => Math.min(86400, session.value.segment_sec + extra.value))
const recheck = computed(() => running.value && (
  flow.live !== session.value.id + session.value.segment_started_at || limit.value > 14400))
const allowed = computed(() => segment.value !== null && segment.value <= limit.value)
const prior = computed(() => session.value.elapsed_sec - session.value.segment_sec)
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
  finishOpen.value = true
  mode.value = recheck.value ? 'corrected' : 'measured'
  if (!recheck.value) actual.value = elapsed.value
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
      <a v-if="session.material" :href="session.material.url" target="_blank" rel="noopener noreferrer" class="study-link">
        {{ session.material.title }} <ExternalLink :size="15" />
      </a>
      <span v-else class="study-alert">原材料暂不可用，仍可保存本次记录。</span>
      <RouterLink to="/exercises" class="study-link">练习素材</RouterLink>
    </div>
    <div v-if="!finishOpen && recheck" class="reconcile">
      <h3>中断前这一段学了多久？</h3>
      <p>之前已核对 {{ duration(prior) }}。本段经过 {{ duration(session.segment_sec + extra) }}，请排除离开期间的时间。</p>
      <TimeInput label="本段实际" v-model="segment" :max="limit" />
    </div>
    <div v-if="!finishOpen" class="study-line actions">
      <button v-if="running" class="secondary" :disabled="busy || (recheck && !allowed)" @click="transition('pause')">
        <Pause :size="16" />{{ recheck ? '核对并暂停' : '暂停' }}
      </button>
      <button v-if="(!running || recheck) && session.material" class="primary" :disabled="busy || (recheck && !allowed)" @click="transition('resume')">
        <Play :size="16" />{{ recheck ? '核对并继续' : '继续计时' }}
      </button>
      <button :class="running && !recheck ? 'primary' : 'secondary'" :disabled="busy" @click="end">
        <Square :size="15" />结束学习
      </button>
      <button class="quiet" :disabled="busy" @click="transition('abandon')">放弃本次</button>
    </div>
    <div v-if="flow.switchTo && running && !finishOpen" class="reconcile">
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
        <p class="study-note">填写本次学习的总用时，包含之前各段，去掉暂停和离开的时间。</p>
        <TimeInput label="实际" v-model="actual" />
      </template>
      <details>
        <summary>补充感受或笔记（可跳过）</summary>
        <div class="study-line">
          <label v-for="m in ['很顺利','基本理解','有些困难']" :key="m">
            <input type="radio" v-model="feeling" :value="m" /> {{ m }}
          </label>
        </div>
        <label>本次笔记<textarea v-model="note" rows="2" maxlength="1000"></textarea></label>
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
