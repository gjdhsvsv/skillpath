<script setup lang="ts">
import { computed, ref } from 'vue'
import { CalendarDays, Check, Layers, LockKeyhole, MoveRight, Timer } from '@lucide/vue'
import { clock, days, offsetDay, shortDate, weekday, type Calendar, type Entry, type Plan } from './calendar'
import StartStudy from './StartStudy.vue'

const props = defineProps<{ cal: Calendar; plan?: Plan | null; readonly: boolean }>()
const emit = defineEmits<{ cancel: [day: number]; edit: [] }>()
const focus = ref<number>()
const preview = computed(() => props.plan?.status === 'candidate')
const calendarDays = computed(() => days.map((name, index) => {
  const date = offsetDay(props.cal.week_start, index)
  const tasks = props.plan?.items.filter(item => item.day === date) ?? []
  return {
    name, index, date, tasks, minutes: tasks.reduce((n, t) => n + t.minutes, 0),
    free: props.cal.slots.filter(s => s.weekday === index + 1),
    cut: props.cal.cancelled.some(s => s.weekday === index + 1),
  }
}))
const shown = computed(() => calendarDays.value.filter(d =>
  focus.value === undefined ? d.tasks.length > 0 || d.cut : d.index === focus.value))
const unplaced = computed(() => props.plan?.items.filter(e => !e.day) ?? [])
function fits(task: Entry) {
  if (!task.day || task.start_min === null) return false
  const begin = task.start_min
  return props.cal.slots.some(s => s.weekday === weekday(task.day!) + 1 &&
    s.start_min <= begin && s.end_min >= begin + task.minutes)
}
</script>

<template>
  <div class="week-agenda">
    <section class="week-panel">
      <div class="day-strip" aria-label="按日期查看">
        <button v-for="d in calendarDays" :key="d.date"
          :aria-label="d.name + shortDate(d.date) + '，已排' + d.minutes + '分钟'"
          :aria-pressed="focus === d.index" :class="{ today: d.date === cal.today }"
          @click="focus = focus === d.index ? undefined : d.index">
          <span>{{ d.name }}</span>
          <strong>{{ Number(d.date.slice(-2)) }}</strong>
          <small v-if="d.cut && !d.free.length" class="cut-label">取消</small>
          <small v-else>{{ d.minutes ? d.minutes + '分' : '—' }}</small>
        </button>
      </div>
      <div v-if="focus !== undefined" class="agenda-focus">
        <button class="quiet" @click="focus = undefined">查看整周</button>
      </div>
      <div v-if="!shown.length" class="week-empty">
        <CalendarDays :size="34" />
        <h2>{{ unplaced.length ? '本周还没有合适的时段' : readonly ? '这周没有学习安排' : '把学习放进一周' }}</h2>
        <p v-if="unplaced.length">可查看下方原因，或给本周多留一些时间。</p>
        <p v-else-if="!readonly && !cal.active_tasks">确认一条学习路线后，就可以安排每周任务。</p>
        <p v-else-if="!readonly && !cal.rules.length">先点选每周方便学习的时间。你可以随时取消某一天。</p>
        <p v-else-if="!readonly">已保存作息。预览后，再选择是否采用这份计划。</p>
        <RouterLink v-if="!readonly && !cal.active_tasks" class="secondary" to="/workspace">回工作台查看目标</RouterLink>
        <button v-else-if="!readonly && !cal.rules.length" class="secondary" @click="emit('edit')">选择空闲时间</button>
      </div>
      <section v-for="d in shown" :key="d.date" class="agenda-day" :aria-label="d.name + '安排'">
        <header>
          <b>{{ d.name }}</b><span>{{ shortDate(d.date) }}</span>
          <small v-if="d.date === cal.today">今天</small>
          <span v-if="d.cut" class="cut-label">{{ d.free.length ? '部分取消' : '当天已取消' }}</span>
          <button v-if="!readonly && !preview && d.free.length && d.date >= cal.today"
            class="cut-action" :aria-label="'取消本' + d.name" @click="emit('cancel', d.index)">这天没空</button>
        </header>
        <p v-if="!d.tasks.length" class="no-tasks">
          {{ d.free.length ? '可用 ' + d.free.map(s => clock(s.start_min) + '–' + clock(s.end_min)).join('、')
          : d.cut ? '当天不安排学习，其他周的作息不变。' : '没有设置可用时间。' }}
        </p>
        <article v-for="task in d.tasks" :key="task.task_id" class="agenda-item"
          :class="{ completed: task.completed, locked: task.locked, outside: !task.completed && !fits(task) }">
          <div class="task-clock">
            <strong>{{ clock(task.start_min!) }}</strong>
            <span>{{ task.minutes }} 分钟</span>
          </div>
          <div class="item-copy">
            <div class="item-title">
              <h3>{{ task.title }}</h3>
              <span v-if="task.completed"><Check :size="13" />已完成</span>
              <span v-if="task.locked"><LockKeyhole :size="13" />已锁定</span>
              <span v-if="task.goal_titles.length > 1"><Layers :size="13" />共享</span>
              <span v-if="!task.completed && !fits(task)" class="cut-label">时段冲突</span>
              <span v-if="preview && task.change === 'added'">新增</span>
            </div>
            <p>{{ task.goal_titles.join(' · ') }}</p>
            <p v-if="preview && task.change === 'moved' && task.old_day" class="movement">
              {{ days[weekday(task.old_day)] }} {{ clock(task.old_start_min!) }}
              <MoveRight :size="16" />{{ d.name }} {{ clock(task.start_min!) }}
            </p>
            <p v-if="preview">{{ task.reason }}</p>
            <p v-if="task.deadline_impact" class="cut-label">{{ task.deadline_impact }}</p>
            <StartStudy v-if="!preview && !readonly && !task.completed" :task-id="task.task_id" :title="task.title" compact />
          </div>
        </article>
      </section>
    </section>
    <section v-if="unplaced.length" class="week-panel backlog" aria-label="待安排任务">
      <h2><Timer :size="19" />待安排 · {{ unplaced.length }}</h2>
      <article v-for="task in unplaced" :key="task.task_id">
        <strong>{{ task.title }}</strong> · {{ task.minutes }} 分钟
        <span v-if="preview && task.old_day">（原{{ days[weekday(task.old_day)] }}）</span>
        <p>{{ task.goal_titles.join(' · ') }} · {{ task.reason }}</p>
        <p v-if="task.deadline_impact">{{ task.deadline_impact }}</p>
      </article>
      <p>可以调整可用时间，或在下周重新安排。</p>
    </section>
  </div>
</template>
