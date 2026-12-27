<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, Check, Clock3, ExternalLink, Laptop, Play, Smartphone } from '@lucide/vue'
import { explain } from './api'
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
const choices = ref<Activity[]>([])
const gaps = ref<string[]>([])
const tasks = computed(() => flow.study?.tasks ?? [])
const next = computed(() => tasks.value.find(a => !a.recommendation_id))
const others = computed(() => tasks.value.filter(a => !a.recommendation_id &&
  (flow.active ? !sameTask(a, flow.active) : a !== next.value)))
const allDone = computed(() => account.workspace?.goals.every(g => g.task_count && g.completed_count === g.task_count))
const reset = () => {
  device.value = undefined
  choices.value = []
  gaps.value = []
}
watch(() => flow.study, reset)
watch(() => flow.active?.id, (id, old) => { if (id && !old) result.value = undefined })

async function suggest(forDevice: 'phone' | 'computer') {
  if (busy.value) return
  if (forDevice === device.value) { reset(); return }
  busy.value = true
  info.value = ''
  try {
    const response = await flow.api.write<{items: Activity[]; gaps: string[]}>('post', '/recommendations',
      { scene: 'fragment', available_min: 15, device: forDevice })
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
          <h2>{{ next.title }}</h2>
          <p class="study-rule">{{ next.completion_rule }}</p>
          <p v-if="next.position" class="saved-position">上次手动记录 · {{ next.position }}</p>
          <p class="study-note">{{ next.reason }}</p>
          <div class="study-line">
            <button class="primary" :disabled="flow.busy" @click="flow.open(next)"><Play :size="17" />{{ buttonLabel(next) }}</button>
            <a v-if="next.material" :href="next.material.url" target="_blank" rel="noopener noreferrer" class="study-link">
              先看材料 <ExternalLink :size="15" />
            </a>
          </div>
        </template>
        <template v-else-if="allDone">
          <h2>路线上的练习都完成了</h2>
          <p class="study-rule">换一组从未见过的门店月报，独立核对明细和总额。</p>
          <RouterLink to="/exercises" class="secondary">查看练习素材 <ArrowRight :size="16" /></RouterLink>
        </template>
        <p v-else>暂无可开始的任务。请核对路线、前置进度或可用材料。</p>
      </section>
      <aside class="study-panel short-study" aria-label="碎片学习">
        <RouterLink to="/records" class="study-summary">
          <Clock3 :size="18" />本周 {{ duration(flow.study.duration_sec) }} · {{ flow.study.record_count }} 次 <ArrowRight :size="16" />
        </RouterLink>
        <h3>现在只有 15 分钟？</h3>
        <div class="study-line">
          <button class="secondary" :disabled="busy" :aria-pressed="device === 'phone'" @click="suggest('phone')">
            <Smartphone :size="17" />手机 15 分钟
          </button>
          <button class="secondary" :disabled="busy" :aria-pressed="device === 'computer'" aria-label="电脑 15 分钟" @click="suggest('computer')">
            <Laptop :size="17" />电脑
          </button>
        </div>
        <p v-if="!device" class="study-note">选一下手边的设备，看看这段时间能完成什么。</p>
        <p v-if="info" role="alert" class="study-alert">{{ info }}</p>
        <div v-if="device" class="short-options" aria-live="polite">
          <p v-for="gap in gaps" :key="gap">{{ gap }}</p>
          <article v-for="choice in choices" :key="choice.recommendation_id || choice.task_id">
            <h3>{{ choice.title }} · {{ choice.estimated_min }} 分钟</h3>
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
        {{ opt.title }} <ArrowRight :size="15" />
      </button>
    </div>
    <ObstacleList :items="flow.study.difficulties" />
  </div>
</template>
