<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronRight, Play } from '@lucide/vue'
import { explain } from './api'
import { kinds, read } from './progress'
import { useStudy, type RecordEntry } from './study'
import type { Goal, Route } from './learning'

const props = defineProps<{ goal: Goal }>()
const router = useRouter()
const flow = useStudy()
const overview = computed(() => ({ path: '/goals', query: { id: props.goal.id } }))
const routePath = computed(() => '/goals/' + props.goal.id)
const hasRoute = computed(() => !!(props.goal.template_id || props.goal.options.target_topic_ids.length))
const stages = ref<Route['stages']>()
const recent = ref<RecordEntry>()
const error = ref('')
const tasks = computed(() => stages.value?.flatMap(s => s.steps).filter(t => t.state !== 'skipped'))
const sample = ref<{ completed: number; total: number }>()
const summary = computed(() => tasks.value ? {
  total: tasks.value.length,
  completed: tasks.value.filter(t => t.state === 'completed').length,
} : sample.value)
const next = computed(() => {
  const activities = flow.study?.tasks.filter(t => !t.recommendation_id && t.goal_ids.includes(props.goal.id))
  const ongoing = activities?.find(t => flow.study?.sessions.some(s => !s.recommendation_id && s.task_id === t.task_id))
  if (ongoing && (!tasks.value || tasks.value.some(t => t.task_id === ongoing.task_id
    && t.state === 'pending' && t.material?.item_id === ongoing.material?.item_id))) return ongoing
  if (!tasks.value) return activities?.[0]
  const task = tasks.value.find(t => t.state !== 'completed')
  if (task?.state === 'pending' && task.task_id && task.material) return { ...task, task_id: task.task_id }
})
const stage = computed(() => stages.value?.find(s => s.steps.some(t => t.task_id === next.value?.task_id))
  ?? stages.value?.find(s => s.steps.some(t => t.state !== 'completed' && t.state !== 'skipped')))

async function load() {
  const { id, state } = props.goal
  if (state === 'pending') return
  error.value = ''
  try {
    const [progress, history] = await Promise.all([
      hasRoute.value ? read<Route>(routePath.value + '/route')
        : read<{ completed: number; total: number }>(routePath.value + '/progress'),
      read<{ items: RecordEntry[] }>('/records', { goal_id: id, limit: 1 }),
    ])
    recent.value = history.items[0]
    if ('stages' in progress) stages.value = progress.stages
    else sample.value = progress
  } catch (err) { error.value = explain(err) }
}
onMounted(load)
</script>

<template>
  <article class="goal-sheet goal-card">
    <div class="goal-line">
      <span class="goal-kind">{{ kinds[goal.kind] }}型目标</span>
      <small>优先级 {{ goal.priority }}</small>
    </div>
    <h3><button :id="'goal-' + goal.id" class="card-title" @click="router.push(overview)">{{ goal.title }}</button></h3>
    <p class="card-criteria">{{ goal.criteria }}</p>
    <p v-if="goal.deadline">目标日期　{{ goal.deadline }}</p>
    <p v-if="goal.state === 'pending'" class="card-progress">已保存目标，路线待确认</p>
    <div v-else-if="error" class="card-progress" role="alert">{{ error }} <button class="goal-text" @click="load">重试</button></div>
    <div v-else-if="summary" class="card-progress">
      <p v-if="stage">第 {{ stage.ordinal }} 阶段 · {{ stage.title }}</p>
      <p v-if="recent">最近学习　{{ recent.local_day }} · {{ recent.title }}</p>
      <p v-else>暂无学习记录</p>
      <strong v-if="summary.total">已完成 {{ summary.completed }} / {{ summary.total }} 项练习</strong>
      <strong v-else>暂无计入进度的练习</strong>
      <progress v-if="summary.total" :value="summary.completed" :max="summary.total" :aria-label="goal.title + '练习进度'"></progress>
    </div>
    <p v-else class="card-progress" role="status">正在读取进度…</p>
    <div class="card-actions">
      <button v-if="goal.state === 'active' && summary && next?.material" class="primary" :disabled="flow.busy"
        @click="flow.open(next)"><Play :size="16" />{{ recent || flow.study?.sessions.some(s => s.task_id === next?.task_id) ? '继续学习' : '开始学习' }}</button>
      <RouterLink v-if="hasRoute" :to="routePath" class="goal-text">{{ goal.state === 'pending' ? '继续选材' : '查看路线' }}</RouterLink>
      <RouterLink :to="overview" class="goal-text">管理目标 <ChevronRight :size="16" /></RouterLink>
    </div>
  </article>
</template>
