<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, useId, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ChevronDown, Clock3, Pause, Play } from '@lucide/vue'
import { explain, status } from './api'
import { timerAge, timerBody, timerParts, useLessonTimer } from './lessonTimer'
import { duration, needsTimerAction, sameTask, timer, useStudy, type Attempt, type Target } from './study'
import { useAccount } from './store'
import TimeInput from './TimeInput.vue'

const props = defineProps<{
  global?: boolean
  goalId?: string
  taskId?: string | null
  title?: string
  material?: { item_id: string } | null
}>()
const emit = defineEmits<{ settled: [] }>()
const flow = useStudy()
const account = useAccount()
const route = useRoute()
const tool = useLessonTimer()
const id = useId()
const root = ref<HTMLElement>()
const choice = computed(() => props.global ? flow.lessonChoice : undefined)
const target = computed<Target | undefined>(() => props.taskId ? {
  task_id: props.taskId, title: props.title || '这一步', material: props.material,
} : choice.value && !choice.value.goals.length ? choice.value.target : undefined)
const goal = computed(() => !props.taskId ? props.goalId : undefined)
const sessions = computed(() => flow.study?.sessions ?? [])
const blockers = computed(() => sessions.value.filter(s => goal.value && s.blocking_goal_ids?.includes(goal.value)))
const mine = computed(() => target.value ? sessions.value.find(s => sameTask(s, target.value!)) : undefined)
const other = computed(() => target.value
  ? sessions.value.find(s => needsTimerAction(s) && !sameTask(s, target.value!)) : undefined)
const switching = ref(false)
const open = ref(false)
const issue = ref('')
const settled = ref('')
const override = ref(false)
const total = ref<number | null>(null)
const extra = ref<number | null>(0)
const segment = ref<number | null>(null)
const tick = ref(0)
const item = computed(() => {
  if (goal.value) return blockers.value[0]
  if (switching.value && other.value) return other.value
  if (target.value) return mine.value
  if (props.global && flow.active?.id !== flow.inlineTimer) return flow.active
})
const show = computed(() => flow.lesson && (props.global
  ? !!item.value || !!choice.value || !!flow.timerMessage || !!issue.value
  : goal.value ? !!item.value : !!target.value))

// Hide the duplicate global strip while an inline tool covers the same clock.
watch(() => !props.global && !goal.value ? item.value?.id : undefined, (value, _, cleanup) => {
  if (!value) return
  flow.inlineTimer = value
  cleanup(() => { if (flow.inlineTimer === value) flow.inlineTimer = undefined })
}, { immediate: true })
// The lesson may remove its initial ?step bookmark when the position is saved.
// That background replace must not collapse an already opened time editor.
watch(() => route.path, () => {
  open.value = switching.value = false
  issue.value = settled.value = ''
})
watch(choice, async value => {
  if (value) {
    await nextTick()
    root.value?.focus()
  }
})
watch(() => item.value?.id, () => { open.value = false })
watch(item, (s, before, cleanup) => {
  tick.value = 0
  if (s?.id !== before?.id || s?.version !== before?.version) {
    segment.value = total.value = null
    extra.value = 0
    override.value = false
  }
  if (s?.state !== 'running') return
  tick.value = timerAge(s)
  const interval = window.setInterval(() => {
    tick.value = timerAge(s)
  }, 1000)
  cleanup(() => window.clearInterval(interval))
}, { immediate: true })
onUnmounted(() => { if (props.global) flow.lessonChoice = undefined })
const parts = computed(() => item.value ? timerParts(item.value, flow.live, tick.value) : undefined)
const span = computed(() => {
  const seconds = parts.value?.segment ?? 0
  const hours = Math.floor(seconds / 3600)
  if (!hours) return duration(seconds)
  const minutes = Math.floor((seconds % 3600) / 60)
  return hours + ' 小时' + (minutes ? ' ' + minutes + ' 分钟' : '')
})
const expanded = computed(() => open.value || !!goal.value || switching.value)
const validSegment = computed(() => !!parts.value && (!parts.value.recheck ||
  (segment.value !== null && segment.value >= 0 && segment.value <= Math.min(parts.value.segment, 86400))))
const body = computed(() => item.value && parts.value
  ? timerBody(item.value, parts.value, segment.value, extra.value, override.value ? total.value : undefined) : null)
const credited = computed(() => {
  if (!parts.value || !body.value) return null
  if (override.value) return total.value
  return parts.value.display + (parts.value.recheck ? segment.value! : 0) + (extra.value ?? 0)
})
const unavailable = computed(() => flow.busy || !tool.writable)
const oldSession = computed(() => flow.active && !target.value && !goal.value &&
  sessions.value.length > 1 && !sessions.value.some(needsTimerAction))

function dismiss() {
  open.value = switching.value = false
}
function chooseSwitch() {
  switching.value = true
  issue.value = settled.value = ''
}

async function run(work: (owner: string) => Promise<void>) {
  const owner = account.session?.csrf_token
  if (!owner || unavailable.value) return
  flow.busy = true
  issue.value = settled.value = flow.timerMessage = ''
  try {
    await work(owner)
  } catch (error) {
    if (owner !== account.session?.csrf_token) return
    issue.value = status(error) ? explain(error) : '暂未确认保存结果。请重试相同操作，或查看学习记录。'
    try { await tool.conflict(error, owner) } catch { /* Keep the original error and input. */ }
  } finally {
    if (owner === account.session?.csrf_token) flow.busy = false
  }
}
function begin() {
  if (!target.value) return
  if (other.value) return chooseSwitch()
  const next = target.value
  return run(owner => tool.start(next, owner))
}
function change(s: Attempt, action: 'pause' | 'resume' | 'hold' | 'abandon', swap = false) {
  if (action === 'abandon' && !window.confirm('放弃这次计时？不会增加活动或学习时长。已保存的笔记和学习位置仍保留。')) return
  const next = swap ? target.value : undefined
  const seconds = parts.value?.recheck && (action === 'pause' || action === 'resume') ? segment.value ?? undefined : undefined
  return run(async owner => {
    const updated = await tool.move(s, action, owner, seconds)
    if (owner !== account.session?.csrf_token) return
    if (action === 'abandon') {
      dismiss()
      emit('settled')
      return
    }
    if (next && updated.state === 'paused') {
      switching.value = false
      await tool.start(next, owner)
    } else if (action === 'resume') dismiss()
    else if (action === 'hold') {
      dismiss()
      settled.value = '已停下计时，可稍后核对。'
    }
  })
}
function save(s: Attempt) {
  const input = body.value
  if (!input) return
  return run(async owner => {
    const record = await tool.save(s, input, owner)
    if (!record || owner !== account.session?.csrf_token) return
    const text = '已记录「' + s.title + '」' + duration(record.duration_sec) + '，步骤勾选不变。'
    if (props.global || goal.value) flow.timerMessage = text
    else settled.value = text
    dismiss()
    emit('settled')
    await account.revalidate(true)
  })
}
function editTotal() {
  override.value = !override.value
  total.value = override.value && !parts.value?.recheck ? parts.value?.display ?? null : null
}
</script>

<template>
  <section v-if="show" ref="root" tabindex="-1" class="timer-tool" :class="{ strip: global }"
    :data-testid="global ? 'global-timer' : goal ? 'goal-timer' : 'lesson-timer'"
    :aria-label="goal ? '结束目标前处理计时' : '可选计时'" :aria-busy="flow.busy">
    <div v-if="choice" class="timer-chooser">
      <strong>{{ choice.target.title }}</strong>
      <p v-if="choice.goals.length">这个步骤属于多个目标。想从哪条路线继续？</p>
      <p v-else-if="choice.target.stop_at">{{ choice.target.stop_at }}</p>
      <div class="timer-line">
        <RouterLink v-for="g in choice.goals" :key="g" class="secondary"
          :to="{ path: '/goals/' + g + '/learn', query: { task: choice.target.task_id } }">
          {{ account.workspace?.goals.find(row => row.id === g)?.title || '查看目标' }}
        </RouterLink>
        <button class="quiet" type="button" @click="flow.lessonChoice = undefined">收起选择</button>
      </div>
    </div>
    <template v-if="target && (!mine || other) && !switching">
      <button class="quiet" type="button" :disabled="unavailable" @click="begin">
        <Clock3 :size="16" />{{ other ? '切换计时' : '开始计时' }}
      </button>
      <span class="subtle">{{ other ? '「' + other.title + '」还有计时，可先看这里的内容。' : '可选，直接阅读也可以。' }}</span>
    </template>
    <template v-if="item && parts">
      <p v-if="goal" class="subtle">先处理「{{ item.title }}」的时间，再确认目标。也可以取消，稍后回来。</p>
      <p v-else-if="switching" class="subtle">正准备为「{{ target?.title }}」计时。先暂停「{{ item.title }}」，原进度会保留。</p>
      <div class="timer-line">
        <Clock3 :size="16" aria-hidden="true" />
        <strong v-if="global && !target" class="timer-title">{{ item.title }}</strong>
        <span>{{ parts.recheck ? '待核对 · 已计' : parts.running ? '计时中' : '已暂停' }}</span>
        <strong role="timer" class="digits">{{ timer(parts.display) }}</strong>
        <button type="button" v-if="parts.running && !parts.recheck && !switching" class="quiet" :disabled="unavailable"
          @click="change(item, 'pause')"><Pause :size="14" />暂停</button>
        <button type="button" v-if="!parts.running && !parts.recheck && item.material && !goal && !switching && !other"
          class="quiet" :disabled="unavailable" @click="change(item, 'resume')"><Play :size="14" />继续计时</button>
        <button v-if="!switching && !goal" type="button" class="quiet" :aria-controls="id" :aria-expanded="expanded"
          @click="open = !open">
          {{ expanded ? '稍后处理' : parts.recheck ? '核对用时' : '结束计时' }}<ChevronDown :size="14" />
        </button>
      </div>
      <p v-if="parts.recheck && !expanded" class="subtle">离开期间的时间还未计入，可以先阅读。</p>
      <div v-if="expanded" :id="id" class="timer-editor">
        <p v-if="parts.recheck" class="subtle">本段经过{{ parts.segment >= 3600 ? '约' : '' }} {{ span }}，尚未计入。请扣除离开的时间。{{ !switching && !override ? '另有用时可单独补入。' : '' }}</p>
        <p v-else-if="!parts.running && !switching" class="subtle">已计 {{ duration(parts.verified) }}，另有实际学习用时可以补在下面。</p>
        <template v-if="!override">
          <TimeInput v-if="parts.recheck" :key="item.id + '-part-' + item.version" v-model="segment" label="中断前实际" :max="Math.min(86400, parts.segment)" />
          <TimeInput v-if="!switching && (parts.recheck || !parts.running)" :key="item.id + '-extra-' + item.version" v-model="extra" label="另补实际" />
        </template>
        <TimeInput v-else v-model="total" label="修正总用时" />
        <p v-if="!switching && !body && extra !== null && !override && validSegment" role="alert" class="study-alert">请核对时长，总用时应在 24 小时以内。</p>
        <div v-if="switching" class="timer-line">
          <button class="secondary" type="button" :disabled="unavailable || !validSegment" @click="change(item, 'pause', true)">暂停后切换</button>
          <button class="quiet" type="button" :disabled="flow.busy" @click="dismiss">保留原计时</button>
        </div>
        <div v-else class="timer-line">
          <button type="button" class="secondary" :disabled="unavailable || !body" @click="save(item)">
            结束并记录{{ credited === null ? '' : ' ' + duration(credited) }}
          </button>
          <button type="button" class="quiet" :disabled="flow.busy" @click="editTotal">{{ override ? '按原分段' : '修正总用时' }}</button>
          <template v-if="parts.recheck && !goal && !override">
            <button type="button" class="quiet" v-if="item.material && !other" :disabled="unavailable || !validSegment || extra !== 0" @click="change(item, 'resume')">核对并继续</button>
            <button type="button" class="quiet" :disabled="unavailable || !validSegment || extra !== 0" @click="change(item, 'pause')">核对并暂停</button>
            <button type="button" class="quiet" v-if="parts.running" :disabled="unavailable" @click="change(item, 'hold')">先停下，稍后核对</button>
          </template>
          <button type="button" class="quiet discard" :disabled="unavailable" @click="change(item, 'abandon')">放弃计时</button>
        </div>
      </div>
      <label v-if="oldSession" class="timer-line">其他暂停的计时
        <select :value="item.id" :disabled="flow.busy" @change="flow.selected = ($event.target as HTMLSelectElement).value">
          <option v-for="s in sessions" :key="s.id" :value="s.id">{{ s.title }}</option>
        </select>
      </label>
    </template>
    <p v-if="!tool.writable" class="subtle">暂时无法保存计时，你仍可继续阅读。</p>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
    <p v-if="settled || (global && flow.timerMessage)" role="status" class="subtle">
      {{ settled || flow.timerMessage }}
      <button v-if="global" type="button" class="quiet" @click="flow.timerMessage = settled = ''">收起</button>
    </p>
  </section>
</template>

<style scoped>
.timer-tool { min-width: 0; font-size: var(--text-aux); overflow-wrap: anywhere; color: var(--ink); }
.timer-tool.strip { margin-bottom: 14px; border-bottom: 1px solid var(--line); padding-bottom: 8px; }
.timer-line { display: flex; align-items: center; gap: 6px 12px; flex-wrap: wrap; }
.timer-title { max-width: 26ch; text-overflow: ellipsis; overflow: hidden; white-space: nowrap; }
.timer-tool button { min-height: 38px; font-size: inherit; }
.timer-editor { margin-top: 6px; padding: 12px; background: var(--soft); border-radius: var(--radius); }
.timer-editor .time-input { margin: 8px 0; max-width: 100%; }
.timer-editor :deep(.time-input label) { min-width: 85px; font-size: var(--text-aux); }
.timer-editor :deep(input), .timer-tool select {
  display: block; max-width: 100%; width: 100%; min-width: 0; min-height: 42px;
  padding: 8px; margin-top: 4px; border: 1px solid var(--field); border-radius: var(--radius);
  background: var(--surface); color: var(--ink);
}
.timer-tool p { margin: 4px 0; }
.digits { font-variant-numeric: tabular-nums; }
.subtle { color: var(--muted); }
.discard { color: var(--danger); }
@media (max-width: 767px) {
  .timer-tool button { min-height: 44px; }
  .timer-title { max-width: 100%; }
}
</style>
