<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ArrowRight, BookOpen, NotebookPen } from '@lucide/vue'
import { explain, status } from './api'
import { cardPath, lessonAccess, loadLesson, type Lesson } from './lesson'
import { exerciseTitle } from './practiceMonthly'
import { samePlanStep, type HomePlan } from './homePlan'
import { useAccount } from './store'

const props = defineProps<{ goalId?: string; home?: boolean; schedule?: HomePlan; readOnly?: boolean }>()
const emit = defineEmits<{ selected: [node: string]; goal: [id: string]; absent: [] }>()
const account = useAccount()
const token = account.session!.csrf_token
const plan = ref<Lesson | null>()
const current = computed(() => plan.value?.nodes.find(n => n.node_id === plan.value?.selected))
const merged = computed(() => props.schedule && plan.value && current.value &&
  samePlanStep(props.schedule, plan.value.goal_id, current.value.task_id))
const exercise = computed(() => {
  const p = plan.value
  const code = p?.practice_position?.exercise_code
  if (!p || !code || !(props.readOnly || account.session?.learning_mode?.features.includes('s4_learning'))) return ''
  return exerciseTitle(code, p.available_exercises)
})
const description = computed(() => {
  const p = plan.value, n = current.value
  if (!p || !n) return ''
  const access = lessonAccess(p.template_id, n, account.session?.learning_mode?.features.includes('s4_learning'))
  if (!access.available) return '站内示例和配套章节都待补，可查看路线或留备忘'
  if (!access.chapter) return '可直接看中文示例，配套章节暂缺'
  return (access.example ? '站内示例 · ' : '') + n.material!.title + (n.material!.language === 'en' ? '（英文）' : '')
})
const review = computed(() => ['archived', 'completed'].includes(plan.value?.goal_state ?? ''))
const issue = ref('')
let present = true
onUnmounted(() => { present = false })
async function load() {
  if (!present || token !== account.session?.csrf_token) return
  issue.value = ''
  try {
    const data = await loadLesson(props.goalId, { summary: true })
    if (!present || token !== account.session?.csrf_token) return
    plan.value = data
    if (data) {
      emit('selected', data.selected)
      emit('goal', data.goal_id)
    }
    else emit('absent')
  } catch (err) {
    if (!present || token !== account.session?.csrf_token) return
    if (!props.home && status(err) === 404) emit('absent')
    else issue.value = explain(err)
  }
}
onMounted(load)
defineExpose({ load })
</script>

<template>
  <section v-if="plan && current" class="lesson-entry" :data-home-action="home ? 'active' : undefined" :data-topic="current.topic_id" :class="{ feature: home }" aria-label="继续上次学习">
    <div>
      <p class="entry-context"><BookOpen :size="16" /><span v-if="home">{{ plan.resume.node_id ? '上次位置' : '从这里开始' }} · {{ plan.goal_title }}</span><span>第 {{ current.stage }} 阶段 · {{ current.stage_title }}</span></p>
      <h2>{{ current.title }}<template v-if="exercise"> · {{ exercise }}</template></h2>
      <span>{{ plan.resume.node_id === current.node_id && plan.resume.position || description }}</span>
      <p v-if="plan.has_memo" class="memo-cue"><NotebookPen :size="15" />这一步有备忘</p>
    </div>
    <RouterLink class="primary" :to="cardPath(plan)">
      {{ readOnly ? '查看上次学习' : review ? '回看学习' : plan.resume.node_id ? '继续学习' : '开始学习' }}<ArrowRight :size="17" />
    </RouterLink>
    <aside v-if="merged && schedule" class="next-plan merged" aria-label="这一步的安排">
      <strong>{{ schedule.when }}</strong>
      <RouterLink to="/calendar">查看安排</RouterLink>
    </aside>
  </section>
  <p v-else-if="issue" class="issue" role="alert">
    {{ home ? '暂时无法读取上次学习的位置。' : issue }}
    <button type="button" class="quiet" @click="load">{{ home ? '重试读取学习位置' : '重新读取' }}</button>
  </p>
  <p v-else-if="home && plan === undefined" role="status">正在读取上次学习的位置…</p>
  <aside v-if="schedule && !merged" class="next-plan separate" aria-label="下一项安排">
    <div>
      <p>下一项安排 · {{ schedule.when }}</p>
      <strong>{{ schedule.item.title }}</strong>
      <span v-if="schedule.context"> · {{ schedule.context }}</span>
    </div>
    <RouterLink to="/calendar">查看安排</RouterLink>
  </aside>
</template>

<style scoped>
.next-plan { display:flex; align-items:center; flex-wrap:wrap; gap:8px; justify-content:space-between; font-size:var(--text-aux); overflow-wrap:anywhere; }
.next-plan a { color:var(--green); text-decoration:underline; text-underline-offset:3px; }
.merged { flex-basis:100%; border-top:1px solid var(--line); padding-top:12px; }
.separate { margin:0 0 18px; padding:14px 22px; background:var(--surface); border:1px solid var(--line); border-radius:var(--radius); }
.separate p, .separate span { color:var(--muted); }
.separate strong { font-size:var(--text-body,16px); }
.lesson-entry { background:var(--soft); color:var(--green); border-radius:var(--radius); display:flex; flex-wrap:wrap; align-items:center; gap:18px; justify-content:space-between; margin-block:18px; padding:20px 24px; }
.lesson-entry > div { min-width:0; flex:1 1 270px; overflow-wrap:anywhere }
.lesson-entry h2 { color:var(--ink); font-size:22px; margin:5px 0 2px; }
.lesson-entry p { display:flex; align-items:center; gap:8px; font-size:var(--text-aux); }
.lesson-entry span { color:var(--muted); font-size:var(--text-aux); }
.entry-context { flex-wrap:wrap; }
.entry-context span { color:inherit; }
.entry-context span + span::before { content:'/'; margin-right:8px; }
@media (max-width:560px) {
  .entry-context span + span { flex-basis:100%; }
  .entry-context span + span::before { content:none; }
}
.memo-cue { margin-top:8px; font-weight:500; }
.feature { padding:clamp(20px,3.2vw,38px); }
.feature h2 { font-size:clamp(23px,2.1vw,30px); }
</style>
