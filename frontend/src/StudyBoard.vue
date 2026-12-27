<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, Check, Clock3, ExternalLink, Laptop, Play, Smartphone } from '@lucide/vue'
import { explain } from './api'
import { completedPractice, MONTHLY, type Goal } from './learning'
import { read } from './progress'
import { useAccount } from './store'
import { duration, sameTask, outcomes, useStudy, type Activity, type Difficulty, type Entry, type Feedback } from './study'
import SessionCard from './SessionCard.vue'
import ObstacleList from './ObstacleList.vue'

const account = useAccount()
const flow = useStudy()
const result = ref<Entry>()
const conflict = ref(false)
const retryError = ref('')
const pending = computed(() => Object.values(flow.unsent).filter(p => !p.body.session_id || p.body.session_id !== flow.active?.id))
const pendingLink = ref(false)
const info = ref('')
const busy = ref(false)
const device = ref<'phone' | 'computer'>()
const span = ref(15)
const customMinutes = ref<number | string>(20)
const minutes = computed(() => span.value || Number(customMinutes.value))
const choices = ref<Activity[]>([])
const gaps = ref<string[]>([])
const tasks = computed(() => flow.study?.tasks.filter(t => !t.recommendation_id) ?? [])
const today = computed(() => {
  const byId = new Map(tasks.value.map(t => [t.task_id, t]))
  return (flow.study?.today ?? []).map(item => ({ ...item, activity: byId.get(item.task_id) }))
})
const previewId = ref<string>()
const next = computed(() => tasks.value.find(t => t.task_id === previewId.value) ?? tasks.value[0])
const others = computed(() => tasks.value.filter(t => flow.active ? !sameTask(t, flow.active) : t !== next.value))

function taskLabel(item: Activity) {
  if (!tasks.value.some(t => t.title === item.title && t.task_id !== item.task_id)) return item.title
  const goals = account.workspace?.goals.filter(g => item.goal_ids.includes(g.id))
  return goals?.length ? item.title + ' · ' + goals.map(g => g.title).join('、') : item.title
}

function changeTask() {
  const list = tasks.value
  if (flow.active || list.length < 2) return
  previewId.value = list[(list.indexOf(next.value) + 1) % list.length].task_id
}

const completed = computed(() => completedPractice(account.workspace?.goals ?? []))
const monthlyFromDetail = ref(false)
watch(() => completed.value?.lookupGoalId, async (id, _, cleanup) => {
  monthlyFromDetail.value = false
  if (!id) return
  let current = true
  cleanup(() => { current = false })
  try {
    const goal = await read<Goal>('/goals/' + id)
    if (current) monthlyFromDetail.value = goal.template_id === MONTHLY
  } catch {
    // The workspace already has the completion criteria. An unverified shortcut stays hidden.
  }
}, { immediate: true })

const reset = () => {
  device.value = undefined
  choices.value = []
  gaps.value = []
}
watch(() => flow.study, reset)
watch(minutes, () => { reset(); info.value = '' })
watch(() => flow.active?.id, (id, old) => {
  if (id && !old) {
    result.value = undefined
    previewId.value = undefined
  }
})

async function suggest(forDevice: 'phone' | 'computer') {
  if (busy.value) return
  if (!Number.isInteger(minutes.value) || minutes.value < 1 || minutes.value > 1440) {
    info.value = '请填写 1 至 1440 之间的整数分钟。'
    return
  }
  if (forDevice === device.value) { reset(); return }
  busy.value = true
  info.value = ''
  try {
    const response = await flow.api.write<{items: Activity[]; gaps: string[]}>('post', '/recommendations',
      { scene: 'fragment', available_min: minutes.value, device: forDevice })
    device.value = forDevice
    choices.value = response.data.data.items
    gaps.value = response.data.data.gaps
  } catch (err) { info.value = explain(err) }
  finally { busy.value = false }
}

async function retry(body: Feedback) {
  busy.value = true
  retryError.value = ''
  try {
    // A detached draft no longer has the editor's current consent state.
    const d = await flow.report({ ...body, review_auth_rev: 0 })
    if (!d.record_id && result.value?.session_id === d.session_id) await flow.api.link(d, result.value)
    await account.revalidate(true)
  } catch (err) { retryError.value = explain(err) }
  finally { busy.value = false }
}

async function saved(entry: Entry, competing = false) {
  conflict.value = competing
  result.value = entry
  info.value = ''
  busy.value = true
  pendingLink.value = false
  try {
    if (!entry.recommendation_id) {
      const reports = await flow.api.list<Difficulty>('/difficulties', { session_id: entry.session_id })
      for (const d of reports) if (!d.record_id) await flow.api.link(d, entry)
    }
  } catch {
    pendingLink.value = true
  } finally {
    await account.revalidate(true)
    busy.value = false
    window.scrollTo(0, 0)
  }
}

function buttonLabel(activity: Activity) {
  if (activity.recommendation_id) return '开始复习'
  if (activity.scope_kind === 'step') return '开始短步骤'
  return activity.position || activity.estimate_source !== 'initial' ? '继续学习' : '开始学习'
}
</script>

<template>
  <div v-if="flow.study" class="study-board">
    <div v-if="result && conflict" class="study-alert" role="alert">
      另一窗口已保存「{{ result.title }}」为{{ outcomes[result.result] }}，用时 {{ duration(result.duration_sec) }}。本窗口的填写未覆盖原记录。
      <RouterLink to="/records" class="study-link">核对学习记录</RouterLink>
    </div>
    <div v-else-if="result" class="study-banner" role="status">
      <Check :size="17" />
      <span>已保存「{{ result.title }}」 · {{ duration(result.duration_sec) }}。
        {{ result.recommendation_id ? '复习与原练习分开记录。' : result.scope_kind === 'step' ? '原任务仍可继续。' : '' }}</span>
      <RouterLink to="/records" class="study-link">查看记录</RouterLink>
    </div>
    <p v-if="pendingLink && result" class="study-alert" role="alert">学习记录已保存，困难关联还需核对。
      <button class="quiet" :disabled="busy" @click="saved(result, conflict)">仅重试关联</button>
    </p>
    <div v-for="draft in pending" :key="draft.key" class="study-alert">
      <p>困难尚未确认保存，关闭页面会丢失未发送的文字。</p>
      <p>{{ draft.body.description }}</p>
      <button class="secondary" :disabled="busy" @click="retry(draft.body)">重试保存困难</button>
      <button class="quiet" :disabled="busy" @click="delete flow.unsent[draft.body.session_id ?? draft.body.record_id!]">放弃反馈</button>
    </div>
    <p v-if="retryError" role="alert" class="study-alert">{{ retryError }}</p>
    <div class="study-grid">
      <SessionCard v-if="flow.active" :key="flow.active.id" :session="flow.active" @saved="saved" />
      <section v-else class="study-panel next-task" aria-label="下一步">
        <p class="caption">下一步 <span v-if="next"> · {{ next.device === 'computer' ? '需要电脑' : '手机可学' }}
          · {{ next.estimated_min ? (next.estimate_source === 'user' ? '自估剩余 ' : '约 ') + next.estimated_min + ' 分钟' : '剩余时间待定' }}</span></p>
        <template v-if="next">
          <h2 aria-live="polite">{{ taskLabel(next) }}</h2>
          <p class="study-rule">{{ next.completion_rule }}</p>
          <p v-if="next.position" class="saved-position">上次手动记录 · {{ next.position }}</p>
          <p class="study-note">{{ next.reason }}</p>
          <div class="study-line">
            <button class="primary" :disabled="flow.busy" @click="flow.open(next)"><Play :size="17" />{{ buttonLabel(next) }}</button>
            <button v-if="others.length" class="study-link" :disabled="flow.busy" @click="changeTask">换一项</button>
            <span v-if="next.material && !next.material.url" class="study-note">{{ next.material.title }} · {{ next.material.location || '线下材料' }}</span>
            <a v-if="next.material?.url" :href="next.material.url" target="_blank" rel="noopener noreferrer" class="study-link">
              先看材料 <ExternalLink :size="15" />
            </a>
          </div>
        </template>
        <template v-else-if="completed">
          <h2>路线上的练习都完成了</h2>
          <p v-for="goal in completed.goals" :key="goal.id" class="study-rule">
            <strong v-if="completed.goals.length > 1">{{ goal.title }} · </strong>{{ goal.criteria }}
          </p>
          <RouterLink v-if="completed.monthly || monthlyFromDetail" to="/exercises" class="secondary">查看练习素材 <ArrowRight :size="16" /></RouterLink>
        </template>
        <p v-else>暂无可开始的任务。请核对路线、前置进度或可用材料。</p>
      </section>
      <aside class="study-panel short-study" aria-label="碎片学习">
        <RouterLink to="/records" class="study-summary">
          <Clock3 :size="18" />本周 {{ duration(flow.study.duration_sec) }} · {{ flow.study.record_count }} 次 <ArrowRight :size="16" />
        </RouterLink>
        <label class="fragment-time">现在有
          <select v-model="span" aria-label="可用时长" :disabled="busy">
            <option v-for="n in [5,15,30]" :key="n" :value="n">{{ n }} 分钟</option>
            <option :value="0">自定义</option>
          </select>
          <template v-if="!span">
            <input v-model="customMinutes" type="number" min="1" max="1440" aria-label="自定义分钟" :disabled="busy" /> 分钟
          </template>
        </label>
        <div class="study-line">
          <button class="secondary" :disabled="busy" :aria-pressed="device === 'phone'" @click="suggest('phone')">
            <Smartphone :size="17" />手机 {{ minutes }} 分钟
          </button>
          <button class="secondary" :disabled="busy" :aria-pressed="device === 'computer'" :aria-label="`电脑 ${minutes} 分钟`" @click="suggest('computer')">
            <Laptop :size="17" />电脑
          </button>
        </div>
        <p v-if="!device" class="study-note">选一下手边的设备，看看这段时间能完成什么。</p>
        <p v-if="info" role="alert" class="study-alert">{{ info }}</p>
        <div v-if="device" class="short-options" aria-live="polite">
          <p v-for="gap in gaps" :key="gap">{{ gap }}</p>
          <article v-for="choice in choices" :key="choice.recommendation_id || choice.task_id">
            <h3>{{ taskLabel(choice) }} · {{ choice.estimated_min }} 分钟</h3>
            <p>{{ choice.completion_rule }}</p>
            <p class="study-note">{{ choice.reason }}</p>
            <button class="secondary" :disabled="flow.busy" @click="flow.open(choice)">
              {{ buttonLabel(choice) }} <ArrowRight :size="15" />
            </button>
          </article>
        </div>
      </aside>
    </div>
    <div v-if="others.length" class="study-line other-activities">
      <span>也可以学</span>
      <button v-for="opt in others" :key="opt.task_id" class="study-link" :disabled="flow.busy" @click="flow.open(opt)">
        {{ taskLabel(opt) }} <ArrowRight :size="15" />
      </button>
    </div>
    <details v-if="today.length" class="study-panel today-tasks" open>
      <summary>今日任务 · 已完成 {{ today.filter(t => t.completed).length }} / {{ today.length }}</summary>
      <div v-for="item in today" :key="item.task_id" class="study-line">
        <span v-if="item.start_min !== null">{{ String(Math.floor(item.start_min / 60)).padStart(2,'0') }}:{{ String(item.start_min % 60).padStart(2,'0') }}</span>
        <span>{{ item.activity ? taskLabel(item.activity) : item.title }}</span>
        <span v-if="item.completed" class="badge">已完成</span>
        <button v-else-if="item.activity" class="study-link"
          :disabled="flow.busy" @click="item.activity && flow.open(item.activity)">前往练习</button>
        <span v-else>请核对前置步骤或材料</span>
      </div>
    </details>
    <ObstacleList :items="flow.study.difficulties" />
  </div>
</template>
