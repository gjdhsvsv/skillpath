<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowLeftRight, ArrowRight, BookOpen, ChevronRight, Clock3, ExternalLink, Play } from '@lucide/vue'
import type { Calendar } from './calendar'
import LessonVideo from './LessonVideo.vue'
import TodayPlan from './TodayPlan.vue'
import FragmentStrip from './FragmentStrip.vue'
import { completedPractice, MONTHLY, type Goal } from './learning'
import { read } from './progress'
import { useAccount } from './store'
import { sameTask, useStudy, type Activity } from './study'
import ObstacleList from './ObstacleList.vue'

defineProps<{ week?: Calendar; calendarIssue: string }>()
const account = useAccount()
const flow = useStudy()
const tasks = computed(() => flow.study?.tasks.filter(t => !t.recommendation_id) ?? [])
const previewId = ref<string>()
const next = computed(() => tasks.value.find(t => t.task_id === previewId.value) ?? tasks.value[0])
const others = computed(() => tasks.value.filter(t => flow.active ? !sameTask(t, flow.active) : t !== next.value))

const goals = computed(() => account.workspace?.goals.filter(g => next.value?.goal_ids.includes(g.id)) ?? [])
const detail = ref(false)
watch(next, () => { detail.value = false })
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

watch(() => flow.active?.id, id => { if (id) previewId.value = undefined })

function buttonLabel(activity: Activity) {
  if (activity.recommendation_id) return '开始复习'
  if (activity.scope_kind === 'step') return '开始短步骤'
  return activity.position || activity.estimate_source !== 'initial' ? '继续学习' : '开始学习'
}
</script>

<template>
  <div v-if="flow.study" class="study-board">
    <section v-if="!flow.active" class="next-task" aria-label="下一步">
      <template v-if="next">
        <div class="task-info">
          <p class="task-label"><strong>下一步</strong><span>{{ goals.map(g => g.title).join('、') }}</span></p>
          <h2 aria-live="polite">{{ taskLabel(next) }}</h2>
          <p class="rule">{{ next.completion_rule }}</p>
          <p v-if="next.position" class="prior">上次手动记录 · {{ next.position }}</p>
          <p v-if="next.reason" class="reason">{{ next.reason }}</p>
          <div class="task-actions">
            <button class="primary" :disabled="flow.busy" @click="flow.open(next)">
              <Play :size="17" fill="currentColor" />{{ buttonLabel(next) }}
            </button>
            <button v-if="others.length" class="task-switch" :disabled="flow.busy" @click="changeTask">
              <ArrowLeftRight :size="18" />换一项
            </button>
            <button class="task-more" :aria-expanded="detail" @click="detail = !detail">
              {{ detail ? '收起详情' : '查看详情' }}<ChevronRight :size="17" />
            </button>
          </div>
        </div>
        <div class="task-material">
          <p class="book-label"><BookOpen :size="18" />本次材料</p>
          <template v-if="next.material">
            <a v-if="next.material.url" :href="next.material.url" target="_blank" rel="noopener noreferrer"
              aria-label="先看材料" class="chapter" :title="next.material.title">
              <span>{{ next.material.title }}</span><ExternalLink :size="16" />
            </a>
            <strong v-else class="chapter">{{ next.material.title }}</strong>
            <p class="book-position">{{ next.material.location || next.material.resource_title }}</p>
            <LessonVideo :material="next.material" />
          </template>
          <p v-else>按任务要求练习</p>
          <p class="task-estimate"><Clock3 :size="20" />
            {{ next.estimated_min ? (next.estimate_source === 'user' ? '自估剩余 ' : '约 ') + next.estimated_min + ' 分钟' : '剩余时间待定' }}
            · {{ next.device === 'computer' ? '需要电脑' : '设备不限' }}
          </p>
        </div>
        <div v-if="detail" class="task-detail">
          <p v-if="next.material">{{ next.material.resource_title }} · {{ next.material.title }}</p>
          <p v-if="next.stop_at">本次做到 {{ next.stop_at }}</p>
          <RouterLink v-for="goal in goals" :key="goal.id" :to="{ path: '/goals', query: { id: goal.id } }">
            查看目标 · {{ goal.title }}<ChevronRight :size="16" />
          </RouterLink>
          <RouterLink :to="{ path: '/knowledge', query: { topic_id: next.topic_id } }">查看相关知识<ChevronRight :size="16" /></RouterLink>
        </div>
      </template>
      <div v-else-if="completed" class="all-done">
        <h2>路线上的练习都完成了</h2>
        <p v-for="goal in completed.goals" :key="goal.id" class="study-rule">
          <strong v-if="completed.goals.length > 1">{{ goal.title }} · </strong>{{ goal.criteria }}
        </p>
        <RouterLink v-if="completed.monthly || monthlyFromDetail" to="/exercises" class="secondary">
          查看练习素材 <ArrowRight :size="16" />
        </RouterLink>
        <RouterLink v-else to="/outcomes" class="secondary">登记学习成果 <ArrowRight :size="16" /></RouterLink>
      </div>
      <div v-else class="all-done">
        <h2>暂时没有可开始的任务</h2>
        <p>请核对路线、前置进度或可用材料。</p>
        <RouterLink class="secondary" to="/goals">查看学习目标 <ArrowRight :size="16" /></RouterLink>
      </div>
    </section>
    <FragmentStrip :button-label="buttonLabel" :task-label="taskLabel" />
    <TodayPlan :week="week" :issue="calendarIssue" :tasks="tasks" :next="next" :task-label="taskLabel" />
    <div v-if="others.length" class="study-line other-activities">
      <span>也可以学</span>
      <button v-for="opt in others" :key="opt.task_id" class="study-link" :disabled="flow.busy" @click="flow.open(opt)">
        {{ taskLabel(opt) }} <ArrowRight :size="15" />
      </button>
    </div>
    <div id="obstacles" v-if="flow.study.difficulties.length">
      <ObstacleList :items="flow.study.difficulties" />
    </div>
  </div>
</template>

<style scoped>
.study-board { grid-template-columns: minmax(0,1fr); gap: 20px; }
.next-task {
  display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(280px, 1fr); gap: 20px 36px; align-items: stretch;
  color: white; background: #284d3e; border-radius: 5px; padding: 30px 32px 32px; overflow-wrap: anywhere;
}
:root[data-theme=dark] .next-task { background: #214034; border: 1px solid #496a5a; }
.next-task :focus-visible { outline-color: white; }
.task-info, .task-material { display: flex; flex-direction: column; align-items: flex-start; min-width: 0; }
.task-info { min-height: 223px; }
.task-label, .book-label, .task-estimate, .task-actions, .task-actions button, .task-detail a { display: flex; align-items: center; gap: 12px; }
.task-label { font-size: var(--text-aux); gap: 24px; color: #f0f6f1; }
.task-label strong { flex-shrink: 0; background: #e5efe7; padding: 3px 12px; font-size: var(--text-label); color: #234736; border-radius: 4px; }
.next-task h2 { margin-block: 14px 8px; font-size: var(--text-card); letter-spacing: 0; }
.rule { font-size: var(--text-body); }
.prior { font-weight: 600; }
.reason { color: #d5e5da; font-size: var(--text-aux); margin-top: 4px; }
.task-actions { margin-top: auto; padding-top: 23px; flex-wrap: wrap; gap: 14px; }
.task-actions button { min-height: 52px; font-size: var(--text-body); font-weight: 600; padding: 10px 18px; border-radius: 4px; }
.task-actions .primary { background: white; color: #204834; min-width: 160px; }
.task-actions .primary:hover { background: #e5f1e9; }
.task-switch { border: 1px solid #9db4a6; }
.task-switch:hover, .task-more:hover { background: #ffffff1a; }
.task-more[aria-expanded=true] svg { transform: rotate(90deg); }
.task-material { padding: 18px 22px; border-radius: 5px; border: 1px solid #729180; background: #ffffff10; gap: 6px; }
.book-label { font-size: var(--text-label); font-weight: 600; color: #ebf0e8; }
.book-label svg { color: #f4d590; }
.chapter { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; line-height: 1.5; }
a.chapter:hover { text-decoration: underline; text-underline-offset: 4px; }
.book-position { font-size: var(--text-aux); color: #e4ede6; margin-bottom: 10px; }
.task-estimate { align-self: stretch; margin-top: auto; padding-top: 12px; border-top: 1px solid #759081; font-size: var(--text-aux); }
.task-detail, .all-done { grid-column: 1/-1; }
.task-detail { padding-top: 16px; border-top: 1px solid #779180; }
.task-detail a { display: inline-flex; font-weight: 600; min-height: 44px; margin-right: 24px; }
.all-done .secondary { margin-top: 16px; }
@media (max-width: 1180px) {
  .next-task { padding: 24px; grid-template-columns: minmax(0,1.6fr) minmax(230px,1fr); gap: 22px; }
  .task-actions { gap: 7px; }
  .task-actions button { min-height: 46px; padding: 10px 12px; gap: 6px; }
  .task-actions .primary { min-width: 120px; }
  .task-material { padding: 18px; }
  .task-label { gap: 12px; }
}
@media (max-width: 767px) {
  .study-board { gap: 22px; }
  .next-task { grid-template-columns: minmax(0,1fr); padding: 20px; gap: 8px; }
  .task-info { display: contents; }
  .task-label { order: 0; gap: 10px; }
  .task-label strong { padding: 1px 7px; }
  .next-task h2 { order: 1; margin: 4px 0; }
  .prior { order: 2; }
  .task-material { display: contents; }
  .task-estimate { order: 3; border: 0; padding: 0; gap: 7px; }
  .task-actions { order: 4; display: grid; grid-template-columns: 1fr 1fr; padding-top: 8px; gap: 6px; }
  .task-actions button { justify-content: center; }
  .task-actions .primary { grid-column: 1/-1; font-size: var(--text-body); min-height: 50px; }
  .task-actions button:not(.primary) { min-height: 44px; padding: 4px; }
  .task-actions .task-more:nth-child(2) { grid-column: 1/-1; }
  .book-label, .rule, .reason, .book-position { display: none; }
  .chapter, .task-material .intro-video { order: 5; min-height: 40px; margin-top: 6px; }
  .next-task:has(.task-detail) :is(.rule, .reason, .book-position) { display: block; order: 5; font-size: var(--text-aux); }
  .task-detail { order: 6; }
}
</style>
