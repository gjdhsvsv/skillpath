<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowRight, BookOpen, Check, Layers, Clock3, Compass, Plus, PencilLine, ExternalLink } from '@lucide/vue'
import { useAccount } from './store'
import { isPilotReadOnly } from './pilot'
import { listDrafts, type DraftBrief } from './learning'
import { explain } from './api'
import StudyBoard from './StudyBoard.vue'
import LessonEntry from './LessonEntry.vue'
import DiscoveryHome from './DiscoveryHome.vue'
import { lessonPath } from './lesson'
import LessonVideo from './LessonVideo.vue'
import { duration, useStudy } from './study'
import { calendarApi, days, weekday, type Calendar } from './calendar'

const account = useAccount()
const discovery = computed(() => {
  const mode = account.session?.learning_mode
  return isPilotReadOnly(mode) || mode?.features?.includes('discovery_v2')
})
const lessons = computed(() => account.session?.learning_mode?.features.includes('lesson_v2'))
const noLesson = ref(false)
const flow = useStudy()
const week = ref<Calendar>()
const calendarIssue = ref('')
const greeting = computed(() => {
  if (!week.value) return '你好'
  const minute = week.value.now_min % 1440
  return minute < 360 ? '夜深了' : minute < 720 ? '上午好' : minute < 1080 ? '下午好' : '晚上好'
})
const dayLabel = computed(() => {
  const day = week.value?.today
  if (!day) return ''
  const [, month, date] = day.split('-').map(Number)
  return month + ' 月 ' + date + ' 日 · ' + days[weekday(day)]
})
watch(() => account.workspace, async (_, __, cleanup) => {
  if (discovery.value) return
  let current = true
  cleanup(() => { current = false })
  calendarIssue.value = ''
  try {
    const data = await calendarApi(account.session!.csrf_token).load()
    if (current) week.value = data
  } catch (error) {
    if (current) { week.value = undefined; calendarIssue.value = explain(error) }
  }
}, { immediate: true })
const drafts = ref<DraftBrief[]>([])
const cursor = ref<string | null>(null)
const issue = ref('')
const loading = ref(false)

async function loadDrafts() {
  loading.value = true
  try {
    const page = await listDrafts(cursor.value || undefined)
    drafts.value.push(...page.data)
    cursor.value = page.meta.next_cursor
    issue.value = ''
  } catch (err) {
    issue.value = explain(err)
  } finally {
    loading.value = false
  }
}
onMounted(() => { if (!discovery.value) void loadDrafts() })
</script>

<template>
  <DiscoveryHome v-if="discovery" :key="account.session?.account.id" />
  <section v-else-if="account.workspace" aria-label="学习首页" class="home">
    <header v-if="lessons || !flow.active" class="home-heading">
      <div>
        <h1 id="workspace">{{ greeting }}，{{ account.session?.account.username }}</h1>
        <p v-if="week"><time :datetime="week.today">{{ dayLabel }}</time>
          <span v-if="week.sample_clock"> · 示例时间</span>
        </p>
      </div>
      <RouterLink class="secondary" to="/records?manual=1"><Plus :size="19" />补录学习</RouterLink>
    </header>
    <LessonEntry v-if="lessons" home @absent="noLesson = true" />
    <StudyBoard v-if="(!lessons || noLesson) && (flow.active || account.workspace.goals.some(g => g.state === 'active'))" :week="week" :calendar-issue="calendarIssue" />
    <section v-if="drafts.length || issue" aria-label="目标草稿" class="drafts">
      <article v-for="draft in drafts" :key="draft.key">
        <PencilLine :size="18" />目标草稿
        <time :datetime="draft.saved_at">{{ new Date(draft.saved_at).toLocaleString('zh-CN') }}</time>
        <RouterLink :to="{ path: '/goals/new', query: { draft: draft.key } }">继续编辑 <ArrowRight :size="16" /></RouterLink>
      </article>
      <p v-if="issue" role="alert">{{ issue }}</p>
      <button v-if="cursor || issue" class="quiet" :disabled="loading" @click="loadDrafts">{{ issue ? '重试' : '更多草稿' }}</button>
    </section>
    <div v-if="!account.workspace.goals.length && !flow.active" class="empty">
      <div>
        <h2 class="starter-label"><Compass :size="18" />还没有学习目标</h2>
        <template v-if="account.workspace.starter?.url">
          <h3>Python 基础语法 · 写出第一个程序</h3>
          <p>新建 first.py，用 print 输出一句话。改一改这句话，再运行一次，看看结果有什么变化。</p>
          <div class="starter-links" role="group" aria-label="Python 入门材料">
            <LessonVideo :material="account.workspace.starter" />
            <a :href="account.workspace.starter.url" target="_blank" rel="noopener noreferrer">
              <BookOpen :size="18" />阅读 · {{ account.workspace.starter.resource_title }} <ExternalLink :size="14" />
            </a>
          </div>
        </template>
        <p v-else>从一个想学的目标开始，选好材料就能直接学习，稍后再安排时间。</p>
        <div class="welcome-actions">
          <RouterLink class="primary" to="/goals/new">新建学习目标 <ArrowRight :size="18" /></RouterLink>
          <RouterLink class="quiet" to="/exercises">查看练习素材 · Excel 月报</RouterLink>
        </div>
      </div>
      <img src="/path.svg" alt="" />
    </div>
    <div v-if="account.workspace.goals.length || flow.active" class="home-goals">
      <RouterLink to="/goals" class="study-link">全部目标<ArrowRight :size="16" /></RouterLink>
      <RouterLink v-if="flow.active" class="study-link" to="/records?manual=1">补录学习</RouterLink>
      <RouterLink class="secondary" to="/goals/new"><Plus :size="17" />新建学习目标</RouterLink>
    </div>
    <div v-if="account.workspace.goals.length" class="goals">
      <article v-for="goal in account.workspace.goals" :key="goal.id" class="goal">
        <div class="goal-description">
          <h2><BookOpen :size="20" aria-hidden="true" />{{ goal.title }}</h2>
          <p>{{ goal.criteria }}</p>
        </div>
        <div v-if="goal.state === 'active'" class="goal-progress">
          <div class="progress-label">
            <span>任务进度</span>
            <b>已完成 {{ goal.completed_count }} / {{ goal.task_count }}</b>
          </div>
          <progress :value="goal.completed_count" :max="goal.task_count || 1" :aria-label="goal.title + '任务进度'"></progress>
        </div>
        <p v-else class="pending">已保存目标，路线待确认</p>
        <div class="goal-actions">
          <RouterLink v-if="lessons && goal.state === 'active' && !goal.is_sample" class="study-link" :to="lessonPath(goal.id)">进入学习</RouterLink>
          <RouterLink v-if="!goal.is_sample" class="goal-link" :to="'/goals/' + goal.id">
            {{ goal.state === 'pending' ? '继续选材' : '查看路线' }} <ArrowRight :size="16" />
          </RouterLink>
          <span v-else class="badge example">双目标示例</span>
          <RouterLink class="study-link" :to="{ path: '/goals', query: { id: goal.id } }">管理目标</RouterLink>
        </div>
      </article>
    </div>
    <section v-if="account.workspace.recent" class="recent" aria-labelledby="recent">
      <h2 id="recent">最近学习</h2>
      <article>
        <span class="done"><Check :size="18" /></span>
        <div class="record-name">
          <h3>{{ account.workspace.recent.title }}</h3>
          <time :datetime="account.workspace.recent.local_day">{{ account.workspace.recent.local_day }}</time>
        </div>
        <span v-if="account.workspace.recent.goal_count > 1" class="association">
          <Layers :size="16" />{{ account.workspace.recent.goal_count }} 个目标共用
        </span>
        <strong><Clock3 :size="17" />{{ account.workspace.recent.duration_sec === null ? '用时未填' : duration(account.workspace.recent.duration_sec) }}</strong>
      </article>
      <p v-if="account.workspace.recent.goal_count > 1">{{ account.session?.learning_mode?.member ? '各目标分别勾选完成，这次学习的用时只计一次。' : '同一次学习会更新关联目标的进度，用时只计一次。' }}</p>
    </section>
  </section>
</template>

<style scoped>
.empty .starter-label { display: flex; gap: 8px; align-items: center; margin: 0 0 18px; color: var(--muted); font-size: var(--text-label); }
.empty h3 { margin: 0 0 10px; }
.starter-links { display: grid; justify-items: start; gap: 4px; margin-top: 20px; color: var(--green); }
.starter-links a:not(.intro-video) { display: inline-flex; align-items: center; gap: 9px; min-height: 40px; font-weight: 600; }
.starter-links a:hover { text-decoration: underline; text-underline-offset: 4px; }
.home-heading, .home-goals { display: flex; gap: 16px; align-items: center; justify-content: space-between; }
.home-heading { align-items: flex-start; margin: 0 0 23px; }
.home-heading h1 { font-size: var(--text-page); }
.home-heading p { margin-top: 6px; color: var(--muted); font-size: var(--text-aux); }
.home-heading .secondary { margin-top: 2px; min-width: 180px; font-size: var(--text-body); font-weight: 600; gap: 24px; }
.home-goals { margin: 24px 0 16px; flex-wrap: wrap; }
.home-goals a:first-child { margin-right: auto; font-size: var(--text-body); }
@media (max-width: 767px) {
  .home-heading { margin-bottom: 18px; align-items: center; }

  .home-heading p { margin-top: 3px; }
  .home-heading .secondary { padding: 4px 0; flex-shrink: 0; min-width: auto; min-height: 44px; color: var(--green); gap: 4px; background: transparent; border: none; }
  .home-heading .secondary svg { width: 16px; }
  .home-goals { gap: 10px; }
  .home-goals .secondary { padding: 8px 12px; }
}
</style>
