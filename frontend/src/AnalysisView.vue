<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CalendarDays, ChevronLeft, ChevronRight, Lightbulb, Play } from '@lucide/vue'
import { explain } from './api'
import { useAccount } from './store'
import { offsetDay, shortDate, weekday } from './calendar'
import { levels, labels, useJournalApi, type Options, type Stats } from './journal'
import { duration, useStudy, type RecordEntry, type ReportDetails } from './study'
import { activityReports, studyTime, weekDays } from './analysis'
import ObstacleList from './ObstacleList.vue'
import './analysis.css'

const route = useRoute()
const router = useRouter()
const flow = useStudy()
const account = useAccount()
const facts = computed(() => !!account.session?.learning_mode?.member)
const history = computed(() => account.session?.learning_mode?.features?.includes('s5_history'))
const api = useJournalApi()
const tabs = { overview: '学习概览', knowledge: '知识进展', difficulties: '困难分析' }
const tab = computed(() => route.query.tab === 'difficulties' || route.query.tab === 'knowledge' ? route.query.tab : 'overview')
const goal = computed(() => typeof route.query.goal_id === 'string' ? route.query.goal_id : '')
const first = computed(() => {
  const day = route.query.week
  return typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day))
    ? offsetDay(day, -weekday(day)) : flow.study?.week_start
})
const stats = ref<Stats>()
const options = ref<Options>()
const records = ref<RecordEntry[]>([])
const topics = computed(() => {
  const names = new Map(options.value?.topics.map(t => [t.id, t.title]))
  const counts = new Map<string, number>()
  for (const record of records.value) {
    for (const id of new Set(record.topic_ids)) counts.set(id, (counts.get(id) ?? 0) + 1)
  }
  return [...counts].map(([id, count]) => ({ id, title: names.get(id) || id, count }))
})
const reports = ref<ReportDetails[]>([])
const issue = ref('')
const busy = ref(false)
const dismissed = ref(new Set<string>())
const chart = computed(() => stats.value ? weekDays(stats.value) : [])
const scale = computed(() => Math.max(10, ...chart.value.map(d => Math.ceil(d.seconds / 600) * 10)))
const groups = computed(() => activityReports(records.value, reports.value))
const selected = computed(() => groups.value.flat())
const otherOpen = computed(() => {
  if (goal.value || first.value !== flow.study?.week_start) return []
  const reported = new Set(selected.value.map(d => d.id))
  return (flow.study?.difficulties ?? []).filter(d => d.state === 'open' && !reported.has(d.id))
})
const categories = computed(() => Object.entries(labels).map(([key, label]) => ({
  label, count: groups.value.filter(items => items.some(d => d.categories.some(c => c === key))).length,
})).filter(item => item.count))
const reviews = computed(() => flow.study?.tasks.filter(t => t.recommendation_id &&
  selected.value.some(d => d.state === 'open' && d.id === t.recommendation_id)))
const review = computed(() => reviews.value?.find(t => !dismissed.value.has(t.recommendation_id!)))
const filter = computed(() => ({ goal_id: goal.value || undefined }))
const scope = computed(() => history.value && first.value ?
  {...filter.value, start: first.value, end: offsetDay(first.value, 6)} : filter.value)
const knowledgeLink = computed(() => ({ path: '/knowledge', query: scope.value }))
const weekName = computed(() => stats.value && stats.value.start_day.slice(0, 4) + '年' +
  shortDate(stats.value.start_day) + ' – ' + shortDate(offsetDay(stats.value.end_day, -1)))
let version = 0

function change(params: { week?: string; goal_id?: string; tab?: string }) {
  void router.replace({ query: { ...route.query, ...params } })
}
function pickDay(day: string) {
  if (day) change({ week: offsetDay(day, -weekday(day)) })
}
async function load() {
  const id = ++version
  busy.value = true
  issue.value = ''
  const params = { ...filter.value, start_day: first.value }
  try {
    const [summary, choices, list, feedback] = await Promise.all([
      api.read<Stats>('/statistics', params),
      api.read<Options>('/journal-options'),
      api.read<{ items: RecordEntry[] }>('/records', { ...params, limit: 100 }),
      api.read<{ items: ReportDetails[] }>('/difficulties'),
    ])
    if (id !== version) return
    while (history.value && list.items.length && list.items.length < summary.record_count) {
      const next = await api.read<{ items: RecordEntry[] }>('/records',
        { ...params, limit: 100, offset: list.items.length })
      if (id !== version) return
      if (!next.items.length) break
      list.items.push(...next.items)
    }
    stats.value = summary
    options.value = choices
    records.value = list.items
    reports.value = feedback.items
  } catch (err) {
    if (id === version) issue.value = explain(err)
  } finally {
    if (id === version) busy.value = false
  }
}
// Hide controls for the previous selection while a new goal or week loads.
watch([first, goal], () => { stats.value = undefined })
watch([first, goal, () => flow.study], load, { immediate: true })
</script>

<template>
  <section class="analysis" aria-labelledby="analysis-title" :aria-busy="busy">
    <header>
      <h1 id="analysis-title">学习分析</h1>
      <div v-if="stats" class="analysis-range">
        <button class="quiet" aria-label="上一周" @click="change({ week: offsetDay(stats.start_day, -7) })"><ChevronLeft :size="18" /></button>
        <label class="analysis-picker">
          <CalendarDays :size="18" />{{ weekName }}
          <input aria-label="选择分析周内任一天" type="date" :value="stats.start_day" @change="pickDay(($event.target as HTMLInputElement).value)" />
        </label>
        <button class="quiet" aria-label="下一周" @click="change({ week: stats.end_day })"><ChevronRight :size="18" /></button>
      </div>
      <select v-if="options" :value="goal" aria-label="分析目标" @change="change({ goal_id: ($event.target as HTMLSelectElement).value || undefined })">
        <option value="">全部目标</option>
        <option v-for="item in options.goals" :key="item.id" :value="item.id">{{ item.title }}</option>
      </select>
    </header>
    <RouterLink v-if="history" class="study-link" :to="{path:'/history',query:{...filter,period:'week',day:first}}">
      查看这周的学习回顾
    </RouterLink>
    <nav aria-label="分析视图">
      <button v-for="(label, key) in tabs" :key="key" :aria-current="tab === key ? 'page' : undefined"
        @click="change({ tab: key })">{{ label }}</button>
    </nav>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}
      <button class="quiet" @click="load">重试</button>
      <RouterLink class="study-link" to="/analysis">返回本周全部目标</RouterLink>
    </p>
    <p v-else-if="busy && !stats" role="status">正在汇总学习记录…</p>
    <template v-else-if="stats">
      <template v-if="tab === 'overview'">
        <div class="analysis-metrics">
          <section class="study-panel">
            <h2>已记录用时</h2><strong>{{ history && stats.unknown_count === stats.record_count ? stats.record_count ? '用时未知' : '—' : studyTime(stats.duration_sec) }}</strong>
            <p>{{ stats.record_count }} 次 · 共享记录只计一次<span v-if="stats.unknown_count"> · 其中 {{ stats.unknown_count }} 次用时未知</span></p>
          </section>
          <section class="study-panel">
            <h2>完成任务</h2><strong>{{ stats.completed_count }} / {{ stats.task_count }} 项</strong>
            <p>当前累计进度<span v-if="stats.needs_review_count"> · {{ stats.needs_review_count }} 项待复核</span></p>
          </section>
          <section class="study-panel">
            <h2>{{ history ? '累计实践成果' : '实践成果' }}</h2><strong>{{ stats.outcome_count }} 项</strong>
            <RouterLink :to="{ path: '/outcomes', query: filter }">查看已保存的成果</RouterLink>
          </section>
        </div>
        <div class="analysis-pair">
          <section class="study-panel">
            <header><h2>每日学习用时</h2><span>分钟</span></header>
            <div class="week-chart" aria-label="每日已知学习用时">
              <div class="scale" aria-hidden="true"><span>{{ scale }}</span><span>{{ scale / 2 }}</span><span>0</span></div>
              <div v-for="d in chart" :key="d.day" class="bar-column" :title="d.day + ' · ' + d.count + ' 次 · ' + duration(d.seconds)">
                <div class="week-bar" :style="{height: d.seconds / 60 / scale * 100 + '%'}">
                  <strong>{{ d.seconds > 0 && d.seconds < 60 ? '&lt;1' : Math.floor(d.seconds / 60) }}</strong>
                </div>
                <span>{{ d.label }}</span>
              </div>
            </div>
            <details>
              <summary>查看每日明细</summary>
              <RouterLink v-for="d in chart" :key="d.day" :to="{ path: '/records', query: { ...filter, day: d.day } }">
                {{ d.day }} · {{ d.count }} 次 · 已知 {{ duration(d.seconds) }} <ChevronRight :size="15" />
              </RouterLink>
            </details>
          </section>
          <section v-if="facts" class="study-panel progress-summary">
            <h2>这一周学过的内容</h2>
            <p v-if="topics.length">已查看的 {{ records.length }} 条学习记录关联了 {{ topics.length }} 个知识点。</p>
            <p v-else>所选记录还没有关联知识点。</p>
            <p v-if="stats.record_count > records.length">此处仅列最近 {{ records.length }} 条记录。</p>
            <footer><button class="study-link" @click="change({ tab: 'knowledge' })">查看知识点</button></footer>
          </section>
          <section v-else class="study-panel progress-summary">
            <h2>当前知识进展</h2>
            <dl>
              <div v-for="(text, key) in levels" :key="key"><dt>{{ text }}</dt><dd>{{ stats.knowledge[key] }} 项</dd></div>
            </dl>
            <footer>所选周新增 {{ stats.knowledge.evidence_count }} 条知识依据
              <RouterLink class="study-link" :to="knowledgeLink">查看依据</RouterLink>
            </footer>
          </section>
        </div>
      </template>
      <template v-else-if="tab === 'knowledge'">
        <section v-if="facts" class="study-panel">
          <header><h2>本周记录中的知识点</h2><RouterLink :to="knowledgeLink" class="study-link">查看知识图谱</RouterLink></header>
          <p v-if="stats.record_count > records.length">以下按最近 {{ records.length }} 条记录统计。</p>
          <p v-if="!topics.length">所选记录还没有关联知识点。</p>
          <dl v-else>
            <div v-for="topic in topics" :key="topic.id">
              <dt><RouterLink class="study-link" :to="{path:'/knowledge',query:{...scope,topic_id:topic.id}}">{{ topic.title }}</RouterLink></dt>
              <dd>{{ topic.count }} 次</dd>
            </div>
          </dl>
        </section>
        <section v-else class="study-panel">
          <header><h2>知识掌握情况</h2><RouterLink :to="knowledgeLink" class="study-link">查看知识图谱</RouterLink></header>
          <p>所选周新增 {{ stats.knowledge.evidence_count }} 条依据。以下是当前状态，每个知识点计一次。</p>
          <dl class="levels">
            <div v-for="(text, key) in levels" :key="key"><dt>{{ text }}</dt><dd>{{ stats.knowledge[key] }} 项</dd></div>
          </dl>
          <p>有 {{ stats.knowledge.needs_review }} 项待确认，{{ stats.knowledge.review_requested }} 项已申请复习。</p>
        </section>
        <section class="study-panel">
          <h2>各目标当前进度</h2>
          <p v-if="!stats.goals.length">建立目标后可以在这里查看练习进度。</p>
          <div v-for="g in stats.goals" :key="g.id" class="analysis-goal">
            <RouterLink class="study-link" :to="{ path: '/goals', query: { id: g.id } }">{{ g.title }}</RouterLink>
            <span>{{ g.completed_count }} / {{ g.task_count }} 项</span>
            <progress v-if="g.task_count" :max="g.task_count" :value="g.completed_count" :aria-label="g.title + '完成进度'" />
          </div>
        </section>
      </template>
      <template v-else>
        <section class="study-panel">
          <header><h2>困难与处理结果</h2><RouterLink class="study-link" :to="{ path: '/records', query: scope }">查看学习记录</RouterLink></header>
          <p>{{ groups.length }} 次学习有困难反馈，同一活动内的多次反馈合计一次。</p>
          <p v-if="stats.record_count > records.length">所选周记录较多，困难统计仅覆盖最近 {{ records.length }} 条记录。</p>
          <ul v-if="categories.length">
            <li v-for="c in categories" :key="c.label">{{ c.label }} · {{ c.count }} 次</li>
          </ul>
          <p v-else>所选周的记录还没有关联的困难。</p>
        </section>
        <ObstacleList :items="selected" />
        <template v-if="otherOpen.length">
          <h2>本周统计以外的待处理困难</h2>
          <p>包括早前的反馈和还没关联记录的困难，不计入上面的学习次数。</p>
          <ObstacleList :items="otherOpen" />
        </template>
      </template>
      <aside v-if="!facts && review" class="advice">
        <h2><Lightbulb :size="22" />{{ review.title }}</h2>
        <p>{{ review.completion_rule }}</p>
        <div class="study-line">
          <button class="primary" :disabled="flow.busy" @click="flow.open(review)"><Play :size="16" />开始复习</button>
          <RouterLink class="secondary" to="/calendar">到日历安排</RouterLink>
          <button class="quiet" @click="dismissed.add(review.recommendation_id!)">暂不处理</button>
          <button v-if="tab !== 'difficulties'" class="study-link" @click="change({ tab: 'difficulties' })">查看相关反馈</button>
        </div>
      </aside>
      <aside v-else-if="!stats.record_count && tab === 'overview'" class="advice">
        <h2><Lightbulb :size="22" />所选周还没有学习记录</h2>
        <p>已在其他地方学过？可以补录时间和内容，或回到学习首页选择下一步。</p>
        <div class="study-line">
          <RouterLink class="primary" to="/records?manual=1">补录学习</RouterLink>
          <RouterLink class="secondary" to="/workspace">回到学习首页</RouterLink>
        </div>
      </aside>
      <aside v-else-if="tab === 'overview'" class="advice">
        <h2><Lightbulb :size="22" />{{ groups.length ? '回顾遇到的困难' : '接着上次的位置练习' }}</h2>
        <p v-if="groups.length">所选周有 {{ groups.length }} 次学习记录关联了困难反馈。</p>
        <p v-else>在学习记录中查看上次的材料和停止位置。</p>
        <div class="study-line">
          <button v-if="groups.length" class="primary" @click="change({ tab: 'difficulties' })">查看反馈</button>
          <RouterLink v-else class="primary" :to="{path: '/records', query: scope}">查看学习记录</RouterLink>
          <RouterLink class="secondary" to="/workspace">回到学习首页</RouterLink>
        </div>
      </aside>
    </template>
  </section>
</template>
