<script setup lang="ts">
import { computed, ref } from 'vue'
import { CalendarDays, Check, Layers, LockKeyhole, MoveRight } from '@lucide/vue'
import { clock, days, entryKey, modeName, offsetDay, position, shortDate, weekday,
  type Calendar, type Entry, type Plan } from './calendar'
import { useStudy } from './study'
import StartStudy from './StartStudy.vue'
import CalendarProgress from './CalendarProgress.vue'
import { selectedGoal, type ProgressByEntry } from './calendarProgress'

const props = defineProps<{
  cal: Calendar; plan?: Plan | null; entries: Entry[]; list: boolean; readonly: boolean; locks: Set<string>
  progress: ProgressByEntry; labels: Map<string,string>; goal:string; showProgress:boolean
}>()
const emit = defineEmits<{ cancel: [day: number]; edit: []; toggle: [task: Entry] }>()
const flow = useStudy()
const focus = ref<number>()
const preview = computed(() => props.plan?.status === 'candidate')
const calendarDays = computed(() => days.map((name, index) => {
  const date = offsetDay(props.cal.week_start, index)
  const tasks = props.entries.filter(item => item.day === date && item.change !== 'unplaced')
  return {
    name, index, date, tasks, minutes: tasks.reduce((n, t) => n + t.minutes, 0),
    free: props.cal.slots.filter(s => s.weekday === index + 1),
    cut: props.cal.cancelled.some(s => s.weekday === index + 1),
  }
}))
const mode = computed(() => props.plan?.mode ?? props.cal.mode)
const dated = computed(() => !props.list && mode.value !== 'weekly')
const matrix = computed(() => dated.value && focus.value === undefined)
const unplaced = computed(() => props.entries.some(e => e.change === 'unplaced'))
const hasSchedule = computed(() => props.entries.some(e => e.change !== 'unplaced') || props.cal.cancelled.length > 0)
const shown = computed(() => {
  if (dated.value && focus.value !== undefined) return [calendarDays.value[focus.value]]
  const groups = calendarDays.value.filter(d => matrix.value || d.tasks.length || d.cut)
  const tasks = props.entries.filter(t => !t.day && t.change !== 'unplaced')
  if (tasks.length) groups.push({
    name: '本周清单', index: -1, date: '', tasks, minutes: 0, free: [], cut: false,
  })
  return groups
})

function moveDay(event: KeyboardEvent, index: number) {
  if (event.altKey || event.ctrlKey || event.metaKey) return
  const offset = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
  if (!offset) return
  event.preventDefault()
  const strip = (event.currentTarget as HTMLButtonElement).parentElement
  strip?.querySelectorAll('button')[index + offset]?.focus()
}

const details = (task:Entry) => props.showProgress ? props.progress[entryKey(task)] : undefined
function shared(task:Entry) {
  return (details(task)?.goals.length ?? task.goal_titles.length) > 1
}
function description(task:Entry) {
  return details(task)?.goals.map(g => props.labels.get(g.goal_id)).join(' · ') ?? task.goal_titles.join(' · ')
}
function canStart(task:Entry) {
  const current = selectedGoal(details(task), props.goal)
  return !current || (current.state === 'active' && !current.skipped)
}

function fits(task: Entry) {
  if (task.start_min === null) return props.cal.mode === (task.day ? 'daily' : 'weekly')
  if (!task.day) return false
  const begin = task.start_min
  return props.cal.slots.some(s => s.weekday === weekday(task.day!) + 1 &&
    s.start_min <= begin && s.end_min >= begin + task.minutes)
}
</script>

<template>
  <div class="week-agenda" :class="{ 'week-matrix': matrix, 'preview-week': preview }">
    <p v-if="mode !== 'slots'" class="calendar-hint list-note">
      {{ modeName[mode] }} · {{ mode === 'weekly' ? '按顺序完成，自行选择日期和时间。' : '按天安排，具体时间由你决定。' }}
    </p>
    <div v-if="dated" class="day-strip" role="group" aria-label="按日期查看">
      <button v-for="d in calendarDays" :key="d.date"
        :aria-label="d.name + shortDate(d.date) + '，已排' + d.minutes + '分钟'"
        :aria-pressed="focus === d.index" :aria-current="d.date === cal.today ? 'date' : undefined"
        :class="{ today: d.date === cal.today, 'off-day': d.cut && !d.free.length }"
        @keydown="moveDay($event, d.index)"
        @click="focus = focus === d.index ? undefined : d.index">
        <span>{{ d.name }}</span>
        <strong>{{ Number(d.date.slice(-2)) }}</strong>
        <small v-if="d.cut && !d.free.length" class="cut-label">取消</small>
        <small v-else>{{ d.minutes ? d.minutes + '分' : '—' }}</small>
      </button>
    </div>
    <div v-if="dated && focus !== undefined" class="agenda-focus">
      <button class="quiet" @click="focus = undefined">查看整周</button>
    </div>
    <div v-if="!hasSchedule && (!dated || focus === undefined)" class="week-empty">
      <CalendarDays :size="34" />
      <h2>{{ unplaced ? '本周还没有合适的时段' : readonly ? '这周没有学习安排' : '把学习放进一周' }}</h2>
      <p v-if="unplaced">可查看下方原因，或给本周多留一些时间。</p>
      <p v-else-if="!readonly && !cal.active_tasks">确认一条学习路线后，就可以安排每周任务。</p>
      <p v-else-if="!readonly && !cal.rule_items.length">先点选每周方便学习的时间，或填写日预算、周预算。</p>
      <p v-else-if="!readonly">已保存作息。预览后，再选择是否采用这份计划。</p>
      <RouterLink v-if="!readonly && !cal.active_tasks" class="secondary" to="/workspace">回工作台查看目标</RouterLink>
      <button v-else-if="!readonly && !cal.rule_items.length" class="secondary" @click="emit('edit')">选择空闲时间</button>
    </div>
    <div v-else class="agenda-days">
      <section v-for="d in shown" :key="d.date" :aria-label="d.name + '安排'"
        :class="{ 'agenda-day': d.tasks.length || d.cut || !matrix, 'week-free': !d.tasks.length && !d.cut && matrix,
          'off-day': d.cut && !d.free.length }">
        <header>
          <b>{{ d.name }}</b><span v-if="d.date">{{ shortDate(d.date) }}</span>
          <small v-if="cal.daily_min && d.date">可用 {{ cal.daily_min[d.index] }} 分钟</small>
          <small v-if="d.date === cal.today" class="agenda-today">今天</small>
          <span v-if="d.cut" class="cut-label">{{ d.free.length ? '部分取消' : '当天已取消' }}</span>
          <button v-if="!readonly && !preview && d.free.length && d.date >= cal.today"
            class="cut-action" :aria-label="'取消本' + d.name" @click="emit('cancel', d.index)">这天没空</button>
        </header>
        <p v-if="!d.tasks.length && cal.daily_min" class="no-tasks">当天没有安排任务。</p>
        <p v-else-if="!d.tasks.length" class="no-tasks">
          {{ d.free.length ? '可用 ' + d.free.map(s => clock(s.start_min) + '–' + clock(s.end_min)).join('、')
          : d.cut ? '无可用时段' : '未开放' }}
        </p>
        <article v-for="task in d.tasks" :key="entryKey(task)" class="agenda-item"
          :aria-description="position(task) + ' · ' + description(task)"
          :class="{ completed: task.completed, locked: task.locked, outside: !task.completed && !fits(task) }">
          <div class="task-clock">
            <strong v-if="task.start_min !== null">{{ clock(task.start_min) }}</strong>
            <strong v-else>第 {{ task.list_order }} 项</strong>
            <span>{{ showProgress ? '计划 ' : '' }}{{ task.minutes }} 分钟</span>
          </div>
          <div class="item-copy">
            <div class="item-title">
              <h3>{{ task.title }}</h3>
              <div class="item-status">
                <span v-if="task.completed && (!showProgress || task.recommendation_id)"><Check :size="13" />已完成</span>
                <span v-if="task.locked"><LockKeyhole :size="13" />已锁定</span>
                <span v-if="shared(task)"><Layers :size="13" />共享</span>
                <span v-if="task.recommendation_id">补学</span>
                <span v-if="!task.completed && !fits(task)" class="cut-label">{{ task.start_min !== null ? '时段冲突' : '清单冲突' }}</span>
                <span v-if="preview && task.change === 'added'">新增</span>
                <span v-if="preview && task.change === 'retained' && !task.completed && !task.locked">保留</span>
                <span v-if="preview && task.change === 'moved'" class="from-day">
                  {{ task.old_day && task.old_day !== task.day ? '由' + days[weekday(task.old_day)] + '移入' : '已移动' }}
                </span>
              </div>
            </div>
            <CalendarProgress v-if="showProgress && progress[entryKey(task)]" :task="progress[entryKey(task)]"
              :goal="goal" :labels="labels" :review="!!task.recommendation_id" />
            <p v-else>{{ task.goal_titles.join(' · ') }}</p>
            <p v-if="preview && task.change === 'moved'" class="movement">
              {{ position(task, true) }} <MoveRight :size="16" />{{ position(task) }}
            </p>
            <p v-if="preview" class="task-reason">{{ task.reason }}</p>
            <p v-if="task.deadline_impact" class="cut-label">{{ task.deadline_impact }}</p>
            <div v-if="!preview && !readonly && !task.completed" class="calendar-actions">
              <StartStudy v-if="!task.recommendation_id && canStart(task) && !cal.unavailable.includes(entryKey(task))"
                :task-id="task.task_id" :title="task.title" compact />
              <button v-else-if="task.recommendation_id && canStart(task) && !cal.unavailable.includes(entryKey(task))" class="quiet"
                :disabled="flow.busy" :aria-label="'开始学习：' + task.title"
                @click="flow.open({ task_id: task.task_id, recommendation_id: task.recommendation_id, title: task.title })">
                开始学习
              </button>
              <button class="quiet" :aria-pressed="locks.has(entryKey(task))"
                :aria-label="(task.locked ? '解除锁定：' : '锁定：') + task.title" @click="emit('toggle', task)">
                <LockKeyhole :size="14" />
                {{ locks.has(entryKey(task)) ? (task.locked ? '待解除锁定' : '待锁定') : (task.locked ? '解除锁定' : '锁定') }}
              </button>
            </div>
          </div>
        </article>
      </section>
    </div>
  </div>
</template>
