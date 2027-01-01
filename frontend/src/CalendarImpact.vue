<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ArrowRight } from '@lucide/vue'
import { describeTime, entryKey, offsetDay, position, type TimeProposal } from './calendar'

const props = defineProps<{ proposal: TimeProposal; busy: boolean; stale: boolean; canPlan: boolean }>()
defineEmits<{ back: []; cancel: []; save: [plan: boolean] }>()
const title = ref<HTMLElement>()
const change = computed(() => props.proposal.selection.change)
const scope = computed(() => {
  const input = change.value
  if (!input) return '移除这条规则。已过去的周保持原样。'
  if (input.scope === 'future') return '从 ' + (input.start_date || props.proposal.selection.week_start) + ' 起每周重复'
  if (input.scope === 'range') return input.start_date + ' 至 ' + input.end_date
  return input.start_date ? '仅 ' + input.start_date : '只调整所选周'
})
onMounted(() => title.value?.focus())
</script>

<template>
  <section class="week-panel time-impact" aria-labelledby="time-impact-heading">
    <header>
      <h2 id="time-impact-heading" tabindex="-1" ref="title">{{ change ? '先看看作息变化' : '移除作息规则前核对' }}</h2>
      <p>{{ scope }}</p>
    </header>
    <p class="calendar-hint">尚未保存。周计划默认最多安排可用时间的 80%，余下的时间留作缓冲。</p>
    <p v-if="proposal.weeks.length > 1" class="calendar-hint">除所选周外，下方也列出了其他受影响的已确认周计划。</p>
    <article v-for="week in proposal.weeks" :key="week.week_start" class="ti-week">
      <h3>{{ week.week_start }} 至 {{ offsetDay(week.week_start, 6) }}</h3>
      <div class="ti-grid">
        <div>可用时间（分钟）<p>{{ week.before.available_min }} <ArrowRight :size="16" /> <strong>{{ week.after.available_min }}</strong></p></div>
        <div>安排上限（分钟）<p>{{ week.before.cap_min }} <ArrowRight :size="16" /> <strong>{{ week.after.cap_min }}</strong></p></div>
        <div>留作缓冲（分钟）<p>{{ week.before.available_min - week.before.cap_min }} <ArrowRight :size="16" /> <strong>{{ week.after.available_min - week.after.cap_min }}</strong></p></div>
      </div>
      <p><b>原作息</b> {{ describeTime(week.before) }}</p>
      <p><b>调整后</b> {{ describeTime(week.after) }}</p>
      <template v-if="week.plan_id">
        <p>原计划第 {{ week.version_no }} 版 · 已排 {{ week.scheduled_min }} 分钟 · 锁定 {{ week.locked_count }} 项</p>
        <div v-if="week.affected.length" class="ti-conflict">
          <b>按新作息需要核对 {{ week.affected.length }} 项</b>
          <div v-for="{entry,reasons} in week.affected" :key="entryKey(entry)">
            <strong>{{ entry.title }}</strong> · {{ position(entry) }} · {{ entry.minutes }} 分钟
            <b v-if="entry.locked"> · 已锁定</b>
            <p>{{ entry.goal_titles.join('、') }} · {{ reasons.join('，') }}</p>
          </div>
        </div>
        <p v-if="!week.conflicts_after.length">按新作息检查，已有安排没有时间冲突。</p>
        <details v-else :open="!week.affected.length">
          <summary>核对调整后的冲突（{{ week.conflicts_after.length }}）</summary>
          <p v-for="(message,i) in week.conflicts_after" :key="i">{{ message }}</p>
        </details>
        <details v-if="week.conflicts_before.length">
          <summary>查看原有冲突（{{ week.conflicts_before.length }}）</summary>
          <p v-for="(message,i) in week.conflicts_before" :key="i">{{ message }}</p>
        </details>
      </template>
      <p v-else>这周还没有已确认的安排。</p>
    </article>
    <p class="calendar-hint">保存作息不会移动任务或解除锁定。只有另行确认周计划，才会改变这一周的安排。</p>
    <footer class="calendar-actions">
      <button v-if="canPlan" class="primary" :disabled="busy || stale" @click="$emit('save',true)">保存作息并看周计划建议</button>
      <button :class="canPlan ? 'secondary' : 'primary'" :disabled="busy || stale" @click="$emit('save',false)">
        {{ change ? '只保存作息' : '仅移除规则' }}
      </button>
      <button class="quiet" :disabled="busy" @click="$emit('back')">返回修改</button>
      <button class="quiet" :disabled="busy" @click="$emit('cancel')">取消，不改作息</button>
    </footer>
  </section>
</template>

<style scoped>
.time-impact, .ti-week { display: grid; gap: 10px; min-width: 0; overflow-wrap: anywhere; }
.time-impact { padding: clamp(16px, 3vw, 30px); }
.time-impact header, .time-impact footer { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.time-impact header p { color: var(--muted); }
.ti-week { padding-block: 14px; border-block: 1px solid var(--line); font-size: var(--text-aux); }
.ti-grid { display: grid; gap: 8px; grid-template-columns: repeat(auto-fit,minmax(min(100%,136px),1fr)); }
.ti-grid div { background: var(--subtle); padding: 12px; border-radius: var(--radius); color: var(--muted); }
.ti-grid p { display: flex; align-items: center; gap: 8px; font-size: var(--text-card); }
.ti-grid strong { color: var(--green); }
.ti-conflict { background: var(--amber-soft); color: var(--amber); padding: 12px 16px; border-radius: var(--radius); }
.ti-conflict div { padding-block: 5px; }
.ti-week b { margin-right: 6px; }
@media (max-width: 540px) {
  .ti-grid { grid-template-columns: 1fr; }
  .ti-grid div { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 5px; }
  .time-impact footer button { width: 100%; }
}
</style>
