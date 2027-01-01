<script setup lang="ts">
import { computed } from 'vue'
import { Check, Circle, CircleDot, Lightbulb } from '@lucide/vue'
import { clock, type Calendar } from './calendar'
import { duration, useStudy, type Activity } from './study'

const props = defineProps<{
  week?: Calendar; issue: string; tasks: Activity[]; next?: Activity; taskLabel: (activity: Activity) => string
}>()
const flow = useStudy()
const scheduled = computed(() => props.week?.current?.items.filter(t => t.change !== 'unplaced') ?? [])
const finished = computed(() => scheduled.value.filter(t => t.completed).length)
const current = computed(() => flow.active?.task_id || props.next?.task_id)
const independent = computed(() => (flow.study?.today ?? []).filter(t => !t.scheduled))
const today = computed(() => {
  const byId = new Map(props.tasks.map(t => [t.task_id, t]))
  return (flow.study?.today ?? []).filter(t => t.scheduled).map(item => {
    const planned = scheduled.value.find(t => t.task_id === item.task_id && !t.recommendation_id)
    return { ...item, activity: byId.get(item.task_id), minutes: planned?.minutes }
  })
})
const review = computed(() => flow.study?.tasks.find(t => t.recommendation_id))
</script>

<template>
  <div v-if="flow.study" class="home-plan">
    <section aria-label="今日计划" class="study-panel day">
      <header>
        <h2>今日计划</h2>
        <span v-if="today.length">已完成 {{ today.filter(t => t.completed).length }} / {{ today.length }}</span>
      </header>
      <ul v-if="today.length">
        <li v-for="item in today" :key="item.task_id" :class="{ chosen: !item.completed && item.task_id === current }">
          <span v-if="item.completed" class="done"><Check :size="16" /></span>
          <CircleDot v-else-if="item.task_id === current" :size="25" />
          <Circle v-else :size="25" :stroke-width="1.25" />
          <div>
            <button v-if="!item.completed && item.activity" :disabled="flow.busy"
              :aria-label="'前往练习：' + taskLabel(item.activity)" @click="item.activity && flow.open(item.activity)">
              {{ taskLabel(item.activity) }}
            </button>
            <span v-else>{{ item.title }}</span>
            <small v-if="item.start_min !== null">{{ clock(item.start_min) }}</small>
          </div>
          <span class="tag">{{ item.completed ? '已完成' : item.task_id === flow.active?.task_id ? '当前学习' :
            item.task_id === current ? '下一步' : item.activity ? '待学习' : '待核对' }}</span>
          <span v-if="item.minutes" class="duration">{{ item.minutes }} 分钟</span>
        </li>
      </ul>
      <div v-else class="day-empty">
        <p>今天还没有安排任务。</p>
        <p v-if="!independent.length">可以直接开始学习，也可以先为自己留一段时间。</p>
        <RouterLink class="study-link" to="/calendar">安排学习时间</RouterLink>
      </div>
      <section v-if="independent.length" class="independent" aria-label="今日自主学习">
        <div class="totals">
          <h3>今日自主学习</h3>
          <span>已完成 {{ independent.filter(t => t.completed).length }} / {{ independent.length }}</span>
        </div>
        <p>{{ independent.map(t => t.title).join('、') }}</p>
        <RouterLink class="study-link" to="/records">查看学习记录</RouterLink>
      </section>
    </section>
    <section aria-label="本周学习" class="study-panel week">
      <header>
        <h2>本周学习</h2>
        <RouterLink to="/calendar" class="study-link">查看日历</RouterLink>
      </header>
      <div class="totals">
        <RouterLink to="/records">本周 {{ duration(flow.study.duration_sec) }} · {{ flow.study.record_count }} 次</RouterLink>
        <span v-if="scheduled.length">完成 {{ finished }} / {{ scheduled.length }} 项</span>
      </div>
      <progress v-if="scheduled.length" :value="finished" :max="scheduled.length" aria-label="本周已排任务完成进度" />
      <p v-else-if="issue" role="status" class="study-note">本周计划暂不可用。{{ issue }}</p>
      <p v-else-if="week" class="study-note">本周尚未排入任务，直接学习也会计入统计。</p>
      <div class="hint" v-if="flow.study.difficulties.length">
        <h3><Lightbulb :size="21" />{{ review ? '有一条补充练习建议' : '有待处理的学习困难' }}</h3>
        <div><p>{{ review?.title || flow.study.difficulties[0].title }}</p><a class="study-link" href="#obstacles">查看建议</a></div>
      </div>
      <div v-else class="hint">
        <h3>回顾这周的学习</h3>
        <div><p>查看每天的用时与知识进展</p><RouterLink to="/analysis" class="study-link">学习分析</RouterLink></div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.home-plan { display: grid; grid-template-columns: minmax(0,1.54fr) minmax(0,1fr); gap: 20px; }
.study-panel { padding: 22px 30px; border-radius: 5px; }
header, .totals, .hint > div, .hint h3 { display: flex; align-items: center; gap: 12px; }
header, .totals, .hint > div { justify-content: space-between; }
header { min-height: 40px; }
header h2 { font-size: var(--text-card); }
header span, .totals span, .hint p, .day-empty, li { color: var(--muted); }
.independent { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); }
.independent h3 { font-size: var(--text-card); }
.independent p { margin-block: 5px; color: var(--muted); }
ul { padding: 0; margin: 10px -12px 0; list-style: none; display: grid; gap: 5px; }
li { display: grid; grid-template-columns: 27px minmax(0,1fr) auto 84px; gap: 16px; min-height: 56px; align-items: center; padding: 5px 12px; }
li.chosen { background: var(--paper); border-radius: 4px; color: var(--ink); }
li.chosen svg { color: #34637c; }
:root[data-theme=dark] li.chosen svg { color: #a1d2ed; }
li.chosen button { font-weight: 600; }
li .done { width: 26px; height: 26px; background: var(--green); color: var(--surface); }
li small { margin-left: 8px; color: var(--muted); }
li button { min-height: 44px; text-align: left; padding: 0; font-size: var(--text-body); color: var(--ink); }
li button:hover, .totals a:hover { text-decoration: underline; text-underline-offset: 4px; }
li .duration { text-align: right; }
.day-empty { margin-top: 20px; }
.day-empty p:first-child { color: var(--ink); margin-bottom: 4px; font-size: var(--text-body); }
.day-empty a { margin-top: 12px; }
.totals { margin: 10px 0 8px; flex-wrap: wrap; gap: 4px 10px; }
.totals a { font-size: var(--text-body); font-weight: 600; }
progress { height: 9px; border-radius: 5px; }
.hint { border-top: 1px solid var(--line); margin-top: 22px; padding-top: 19px; }
.hint h3 { margin-bottom: 6px; font-size: var(--text-card); }
.hint svg { color: var(--amber); }
.study-link { flex-shrink: 0; }
@media (max-width: 1200px) {
  .home-plan { grid-template-columns: minmax(0,1.24fr) minmax(0,1fr); gap: 16px; }
  .study-panel { padding: 18px 20px; }
  li { grid-template-columns: 22px minmax(0,1fr) auto; gap: 10px; }
  li .duration { display: none; }

}
@media (max-width: 767px) {
  .home-plan { grid-template-columns: minmax(0,1fr); gap: 20px; }
  .study-panel { padding: 0; background: transparent; border: none; }
  .week { padding-top: 16px; border-top: 1px solid var(--border); border-radius: 0; }
  .day-empty { margin-top: 8px; }
  ul { gap: 0; margin-top: 4px; }
  li { min-height: 48px; padding-block: 2px; }
  .hint { border-top: 0; margin-top: 12px; padding-top: 0; }
}
</style>
