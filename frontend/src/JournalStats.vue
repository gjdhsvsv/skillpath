<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { explain } from './api'
import { levels, useJournalApi, timeLabel, type Options, type Stats } from './journal'
import { useActivityMode } from './study'
import { offsetDay } from './calendar'
import { intervalError } from './historySummary'

const props = defineProps<{ options: Options; revision: number; initialGoal?: string; initialStart?: string;
  initialEnd?: string; syncRange?: boolean }>()
const emit = defineEmits<{ filter: [value: { goal_id?: string; start_day?: string; end_day?: string }] }>()
const api = useJournalApi()
const { recordOnly } = useActivityMode()
const stats = ref<Stats>()
const goal = ref(props.initialGoal ?? '')
const start = ref(props.initialStart ?? '')
const end = ref(props.syncRange && props.initialEnd ? offsetDay(props.initialEnd, -1) : props.initialEnd ?? '')
const busy = ref(false)
const issue = ref('')
const states: Record<string, string> = {
  active: '学习中', paused: '已暂停', pending: '待规划', completed: '已达成', archived: '已归档',
}
let seq = 0
let applied: { goal_id?: string; start_day?: string; end_day?: string } = {}

async function load(apply = false) {
  if (props.syncRange && apply && start.value && end.value) {
    issue.value = intervalError(start.value, end.value)
    if (issue.value) return
  }
  const request = ++seq
  const params = apply ? { goal_id: goal.value || undefined, start_day: start.value || undefined,
    end_day: props.syncRange && end.value ? offsetDay(end.value, 1) : end.value || undefined } : applied
  busy.value = true
  issue.value = ''
  try {
    const value = await api.read<Stats>('/statistics', params)
    if (seq !== request) return
    if (props.syncRange && apply) {
      issue.value = intervalError(value.start_day, offsetDay(value.end_day, -1))
      if (issue.value) return
      start.value = params.start_day = value.start_day
      params.end_day = value.end_day
      end.value = offsetDay(value.end_day, -1)
    }
    stats.value = value
    if (apply) {
      applied = params
      emit('filter', applied)
    }
  } catch (err) { if (seq === request) issue.value = explain(err) }
  finally { if (seq === request) busy.value = false }
}
function reset() {
  goal.value = props.initialGoal ?? ''
  start.value = end.value = ''
  void load(true)
}
onMounted(() => load(props.syncRange || !!goal.value || !!start.value))
watch(() => props.revision, () => load())
</script>
<template>
  <details class="study-panel journal-stats" :open="!!initialGoal || (!!initialStart && !syncRange)">
    <summary>用时与进度统计{{ stats?.unknown_count ? ' · 时长未知 ' + stats.unknown_count + ' 次' : '' }}</summary>
    <form class="journal-fields" @submit.prevent="load(true)">
      <RouterLink v-if="initialGoal" class="study-link" to="/records">查看全部学习记录</RouterLink>
      <label v-else>统计范围<select v-model="goal">
        <option value="">我的全部学习</option>
        <option v-for="g in options.goals" :key="g.id" :value="g.id">{{ g.title }} · {{ states[g.state] }}</option>
      </select></label>
      <div class="journal-columns">
        <label>开始日（含）<input type="date" v-model="start" /></label>
        <label>结束日（{{ syncRange ? '含' : '不含' }}）<input type="date" v-model="end" max="9999-12-30" /></label>
      </div>
      <p v-if="syncRange" class="study-note">不填日期时查看本周。仅填开始日时查看 7 天，最多查看 366 天。</p>
      <p v-else class="study-note">不填日期时，统计看本周，记录列表显示最近 100 条。仅填开始日时统计 7 天。</p>
      <div class="study-line">
        <button class="secondary" :disabled="busy">查看统计与记录</button>
        <button type="button" class="quiet" :disabled="busy" @click="reset">重置筛选</button>
      </div>
    </form>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}</p>
    <template v-if="stats">
      <p class="caption">{{ stats.start_day }} 至 {{ syncRange ? offsetDay(stats.end_day, -1) : stats.end_day + ' 前' }} · {{ applied.goal_id ? stats.goals[0]?.title : '全部目标与独立学习' }}</p>
      <dl class="journal-metrics">
        <div><dt>已知用时</dt><dd>{{ syncRange && stats.record_count === stats.unknown_count ? stats.record_count ? '用时未知' : '—' : timeLabel(stats.duration_sec) }}</dd></div>
        <div><dt>学习次数</dt><dd>{{ stats.record_count }} 次</dd></div>
        <div><dt>其中时长未知</dt><dd>{{ stats.unknown_count }} 次</dd></div>
      </dl>
      <details v-if="stats.days.length" class="journal-extra">
        <summary>按天查看</summary>
        <p v-for="day in stats.days" :key="day.day">{{ day.day }} · {{ day.record_count }} 次 · 已知 {{ timeLabel(day.duration_sec) }}</p>
      </details>
      <h3>{{ syncRange ? '全部日期累计' : '当前进度' }}</h3>
      <p>任务完成 {{ stats.completed_count }} / {{ stats.task_count }} · 待复核 {{ stats.needs_review_count }} 项 · 成果 {{ stats.outcome_count }} 份</p>
      <p v-if="stats.needs_review_count" class="study-note">部分任务的完成依据已变化。复核前仍计入任务总数，暂不计入已完成数。</p>
      <div v-for="g in stats.goals" :key="g.id" class="journal-goal">
        <span>{{ g.title }} · {{ states[g.state] }}</span>
        <span>{{ g.completed_count }} / {{ g.task_count }}{{ g.needs_review_count ? ' · 待复核 ' + g.needs_review_count : '' }}{{ g.skipped_count ? ' · 跳过 ' + g.skipped_count : '' }}</span>
        <progress v-if="g.task_count" :value="g.completed_count" :max="g.task_count" :aria-label="g.title + '完成进度'"></progress>
      </div>
      <p class="study-note">共享任务在个人合计中只算一次，跳过的任务不计入分母。达成状态以本人确认为准。</p>
      <template v-if="!recordOnly">
        <h3>当前知识状态</h3>
        <dl class="journal-metrics journal-levels">
          <div v-for="(label, level) in levels" :key="level"><dt>{{ label }}</dt><dd>{{ stats.knowledge[level] }}</dd></div>
        </dl>
        <p>待确认 {{ stats.knowledge.needs_review }} 项 · 主动复习 {{ stats.knowledge.review_requested }} 项</p>
        <p class="study-note">选定日期内新增知识依据 {{ stats.knowledge.evidence_count }} 条。知识点按本人去重，标记与等级分开统计，学习时长不会提升等级。</p>
      </template>
    </template>
  </details>
</template>
