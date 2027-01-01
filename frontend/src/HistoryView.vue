<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronLeft, ChevronRight, Search, PencilLine } from '@lucide/vue'
import { client, explain, type Result } from './api'
import { useAccount } from './store'
import { activityTime, intervalError, previousOrNext, qualifiers, type Overview, type Period } from './historySummary'
import HistoryTimeline from './HistoryTimeline.vue'
import HistoryChart from './HistoryChart.vue'

const route = useRoute()
const router = useRouter()
const account = useAccount()
const issue = ref('')
const data = ref<Overview>()
const busy = ref(false)
const editingRange = ref(false)
const start = ref('')
const end = ref('')
const error = ref('')
const active = computed(() => account.session?.learning_mode?.features?.includes('s5_history'))
const goalId = computed(() => data.value?.goal_id || undefined)
const scope = computed(() => ({ start: data.value?.start, end: data.value?.end, goal_id: goalId.value }))
const tabs = { week: '按周', month: '按月', custom: '自定义' }
const states: Record<string, string> = {
  active: '学习中', paused: '已暂停', pending: '待规划', completed: '已达成', archived: '已归档',
}
const evidence = [
  ['note_count', '笔记', 'note'], ['journal_count', '日志与笔记', 'journal'],
  ['correction_count', '订正', 'correction'], ['bookmark_count', '收藏', 'bookmark'],
  ['outcome_count', '成果', 'outcome'], ['reuse_count', '再次使用', 'use'],
] as const
const selected = computed(() => data.value?.selected)
const cumulative = computed(() => data.value?.cumulative)
const scopeName = computed(() => data.value?.goals.find(g => g.id === goalId.value)?.title || '全部目标与独立学习')
const day = computed(() => {
  const value = data.value
  if (!value) return
  if (typeof route.query.day === 'string') return route.query.day
  return value.start <= value.today && value.today <= value.end ? value.today : value.start
})
const adjacent = (next: boolean) => data.value &&
  previousOrNext(data.value.period, data.value.start, data.value.end, next)
function go(period: Period, day?: string, id = goalId.value) {
  const dates = period === 'custom' ? { start: start.value, end: end.value } : { day }
  void router.push({path: '/history', query: {period, ...dates, goal_id: id || undefined}})
}
function changeGoal(event: Event) {
  const id = (event.target as HTMLSelectElement).value
  void router.push({path: '/history', query: {...route.query, goal_id: id || undefined}})
}
function switchTo(period: Period) {
  error.value = ''
  editingRange.value = period === 'custom'
  if (period !== 'custom') go(period, day.value)
}
function apply() {
  error.value = intervalError(start.value, end.value)
  if (!error.value) go('custom')
}

let revision = 0
async function load(soft = false) {
  const token = account.session?.csrf_token
  const request = ++revision
  if (!soft) data.value = undefined
  if (!token) return
  busy.value = true
  issue.value = ''
  try {
    const { period, start: from, end: to, day, goal_id } = route.query
    const result = await client.get<Result<Overview>>('/history/summary', {
      baseURL: '/api/v2', headers: {'X-CSRF-Token': token},
      params: {period, start: from, end: to, day, goal_id},
    })
    if (request !== revision || account.session?.csrf_token !== token) return
    data.value = result.data.data
    if (!soft) {
      start.value = data.value.start
      end.value = data.value.end
      editingRange.value = data.value.period === 'custom'
      error.value = ''
    }
  } catch (err) {
    if (request === revision) {
      issue.value = explain(err)
      data.value = undefined
    }
  } finally { if (request === revision) busy.value = false }
}
function refresh() {
  if (!document.hidden && !busy.value && data.value) void load(true)
}
watch([() => route.fullPath, () => account.session?.csrf_token], () => load(), {immediate: true})
onMounted(() => {
  window.addEventListener('focus', refresh)
  document.addEventListener('visibilitychange', refresh)
})
onBeforeUnmount(() => {
  revision++
  window.removeEventListener('focus', refresh)
  document.removeEventListener('visibilitychange', refresh)
})
</script>

<template>
  <section class="history" aria-labelledby="history-title">
    <header class="hv-row">
      <h1 id="history-title">学习回顾</h1>
      <div v-if="data" class="hv-row">
        <RouterLink v-if="active" class="secondary" :to="{path:'/journals', query:scope}">
          <PencilLine :size="17" />日志与笔记
        </RouterLink>
        <RouterLink class="primary" :to="{path:'/search', query:scope}"><Search :size="17" />查找内容</RouterLink>
      </div>
    </header>
    <p v-if="issue" role="alert">{{ issue }}
      <button class="quiet" @click="load()">重试</button>
      <RouterLink to="/history">回到本周全部目标</RouterLink>
    </p>
    <p v-else-if="busy && !data" role="status">正在读取学习记录…</p>
    <template v-if="data && selected && cumulative">
      <section class="hv-filters" aria-label="回顾范围">
        <div class="hv-row">
          <select aria-label="回顾目标" :value="goalId || ''" @change="changeGoal">
            <option value="">全部目标与独立学习</option>
            <option v-for="g in data.goals" :key="g.id" :value="g.id">{{ g.title }} · {{ states[g.state] || g.state }}</option>
          </select>
          <div class="hv-tabs">
            <button v-for="(label, key) in tabs" :key="key" :aria-pressed="editingRange ? key === 'custom' : key === data.period"
              @click="switchTo(key)">{{ label }}</button>
          </div>
          <div v-if="!editingRange" class="hv-row hv-move">
            <button class="quiet" :aria-label="data.period === 'week' ? '上一周' : '上个月'"
              :disabled="!adjacent(false)" @click="go(data.period, adjacent(false))"><ChevronLeft :size="18" /></button>
            <input type="date" aria-label="选择期间内任一天" :value="day"
              @change="($event.target as HTMLInputElement).value && go(data.period, ($event.target as HTMLInputElement).value)" />
            <button class="quiet" :aria-label="data.period === 'week' ? '下一周' : '下个月'"
              :disabled="!adjacent(true)" @click="go(data.period, adjacent(true))"><ChevronRight :size="18" /></button>
            <button class="quiet" @click="go(data.period)">{{ data.period === 'week' ? '本周' : '本月' }}</button>
          </div>
        </div>
        <form v-if="editingRange" class="hv-row hv-custom" @submit.prevent="apply">
          <label>开始日<input type="date" v-model="start" required /></label>
          <label>结束日<input type="date" v-model="end" required /></label>
          <button class="secondary">查看范围</button>
          <small>含首尾两天，最多 366 天。</small>
          <span v-if="error" role="alert">{{ error }}</span>
        </form>
      </section>
      <section class="hv-panel" aria-labelledby="selected-title">
        <div class="hv-top">
          <div>
            <h2 id="selected-title">{{ data.start }}<template v-if="data.start !== data.end"> 至 {{ data.end }}</template></h2>
            <small>{{ scopeName }}</small>
            <dl class="hv-totals">
              <div><dt>已知用时</dt><dd>{{ activityTime(selected) }}</dd></div>
              <div><dt>学习活动</dt><dd>{{ selected.record_count }} 次</dd></div>
              <div><dt>有活动的日子</dt><dd>{{ selected.active_days }} 天</dd></div>
            </dl>
            <p v-if="qualifiers(selected)" class="hv-qualifiers">{{ qualifiers(selected) }}</p>
            <p v-if="!selected.record_count">这段时间没有学习活动记录。</p>
          </div>
          <HistoryChart v-if="selected.record_count" :data="data" />
          <div v-else-if="data.earlier.length" class="hv-earlier">
            <h3>这段时间以前保存的内容</h3>
            <RouterLink v-for="item in data.earlier" :key="item.key"
              :to="{path:'/search',query:{goal_id:goalId, kind:item.kind, item:item.key, start:item.day, end:item.day}}">
              <small>{{ item.day }} · {{ item.kind === 'bookmark' ? '收藏' : '成果' }}</small>
              {{ item.title }}
            </RouterLink>
          </div>
        </div>
        <nav class="hv-facts" aria-label="所选日期内的内容">
          <RouterLink v-for="[key, title, kind] in evidence" :key="key" :to="{path:'/search', query:{...scope,kind}}">
            {{ title }} <strong>{{ selected[key] }}</strong>
          </RouterLink>
          <RouterLink :to="{path:'/knowledge', query:scope}">查看知识点</RouterLink>
          <RouterLink :to="{path:'/records',query:scope}">核对或补录活动</RouterLink>
        </nav>
        <details class="hv-how">
          <summary>日期和用时怎么算？</summary>
          <p>计时记在结算当天，补录按指定日期。每条活动在同一范围内只算一次。共享活动在各目标下都能找到，跨目标合计时去重。</p>
          <p>用时未知和明确填 0 分钟都算一次活动。单独写日志、关联已有记录、添加成果或再次使用都不增加用时。</p>
          <p>日志与笔记含单独保存的日志、笔记和摘要。笔记还包括活动备注、步骤备忘、个人解法与订正。分类可能重叠，点名称可核对原文。</p>
        </details>
      </section>
      <details class="hv-total">
        <summary>全部日期累计 · {{ cumulative.record_count }} 次活动 · {{ activityTime(cumulative) }}</summary>
        <p>{{ scopeName }} · {{ cumulative.active_days }} 天有活动{{ qualifiers(cumulative) ? ' · ' + qualifiers(cumulative) : '' }}</p>
        <div class="hv-row">
          <span v-for="[key, title] in evidence" :key="key">{{ title }} {{ cumulative[key] }}</span>
        </div>
      </details>
      <HistoryTimeline :key="[goalId,data.start,data.end].join('/')" :start="data.start" :end="data.end" :goal-id="goalId" />
    </template>
  </section>
</template>

<style scoped>
.history { display: grid; grid-template-columns: minmax(0,1fr); gap: 16px; overflow-wrap: anywhere; }
.hv-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
header.hv-row { justify-content: space-between; }
.history :is(select,input) { min-height: 44px; max-width: 100%; min-width: 0; padding: 6px 10px;
  border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); }
.hv-filters select { flex: 1 1 230px; min-width: min(230px, 100%); }
.hv-tabs { display: flex; background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 2px; }
.hv-tabs button { padding: 6px 15px; min-height: 38px; }
.hv-tabs button[aria-pressed=true] { background: var(--soft); color: var(--green); border-radius: 5px; font-weight: 600; }
.hv-custom { margin-top: 10px; }
.hv-custom label { display: flex; gap: 8px; align-items: center; }
.hv-move { gap: 2px; }
.hv-move input { flex: 1 1 146px; }
.history [role=alert] { color: var(--danger); }
.hv-panel { padding: clamp(14px, 2.4vw, 26px); background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--radius); }
.hv-top { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr); gap: 16px; }
.hv-earlier { padding: 14px; background: var(--subtle); border-radius: var(--radius); }
.hv-earlier h3 { font-size: var(--text-body); }
.hv-earlier a { display: block; padding-top: 8px; color: var(--green); }
.hv-earlier a:hover { text-decoration: underline; }
.hv-earlier small { margin-right: 8px; }
.hv-panel :is(small,p), .hv-how, .hv-total, .hv-custom small { font-size: var(--text-aux); color: var(--muted); }
.hv-totals { display: flex; gap: 12px 26px; margin: 18px 0 8px; flex-wrap: wrap; }
.hv-totals dt { color: var(--muted); font-size: var(--text-aux); }
.hv-totals dd { margin: 0; color: var(--green); font-size: 22px; font-weight: 600; }
.hv-panel .hv-qualifiers { color: var(--amber); }
.hv-facts { display: flex; flex-wrap: wrap; gap: 4px 22px; padding-top: 10px; border-top: 1px solid var(--line); margin-top: 10px; }
.hv-facts a { display: inline-flex; gap: 8px; min-height: 34px; align-items: center; color: var(--green); font-size: var(--text-aux); }
.hv-facts a:hover, .hv-total summary:hover, .hv-how summary:hover { text-decoration: underline; }
.hv-how p + p { margin-top: 5px; }
.hv-total { padding: 2px 16px; border-left: 3px solid var(--border); background: var(--subtle); }
.hv-total[open] { padding-bottom: 10px; }
@media (max-width: 920px) { .hv-top { grid-template-columns: minmax(0,1fr); } }
@media (max-width: 560px) {
  .history { gap: 12px; }
  .hv-filters select { flex-basis: 100%; }
  .hv-move { width: 100%; }
  .hv-tabs { width: 100%; }
  .hv-tabs button { flex-grow: 1; }
  .hv-totals { gap: 6px 15px; }
  .hv-totals dd { font-size: 18px; }
  header.hv-row a { padding-inline: 13px; }
}
</style>
