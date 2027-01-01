<script setup lang="ts">
import { computed } from 'vue'
import { goalState, loggedLabel, markSummary, selectedGoal, type TaskProgress } from './calendarProgress'

const props = defineProps<{ task:TaskProgress; labels:Map<string,string>; goal:string; review:boolean }>()
const selected = computed(() => selectedGoal(props.task, props.goal))
const rows = computed(() => selected.value
  ? [selected.value, ...props.task.goals.filter(g => g.goal_id !== props.goal)] : props.task.goals)
const summary = computed(() => markSummary(rows.value))
const logged = computed(() => selected.value?.logged ?? props.task.logged)
</script>

<template>
  <div class="calendar-progress">
    <strong v-if="!review && summary">{{ summary }}</strong>
    <div v-for="g in rows" :key="g.goal_id" class="goal-state" :data-goal="g.goal_id">
      <span v-if="g.goal_id === goal" class="selected-goal">本目标</span>
      <span>{{ labels.get(g.goal_id) || g.title }}</span>
      <b v-if="!review" :class="{ checked:g.mark === 'checked' }">{{ goalState(g) }}</b>
    </div>
    <span v-if="!rows.length">暂无可核对的目标关联</span>
    <span v-if="logged.records" class="task-logged">
      {{ selected ? '本目标本周' : '本周' }}{{ loggedLabel(logged) }}{{ !selected && rows.length > 1 ? ' · 共享用时只计一次' : '' }}
    </span>
    <span v-else-if="selected && task.logged.records">本目标本周没有关联记录</span>
  </div>
</template>

<style scoped>
.calendar-progress { display:grid; gap:4px; margin-top:5px; color:var(--muted); font-size:var(--text-aux); }
.calendar-progress strong { color:var(--ink); font-weight:550; }
.goal-state { display:flex; flex-wrap:wrap; align-items:baseline; gap:3px 8px; }
.goal-state b { font-weight:500; }
.checked,.selected-goal { color:var(--green); }
.selected-goal { font-size:var(--text-label); font-weight:600; }
.task-logged { color:var(--ink); }
@container calendar (min-width:740px) {
  .week-matrix .goal-state { justify-content:center; }
}
</style>
