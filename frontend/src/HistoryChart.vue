<script setup lang="ts">
import { computed } from 'vue'
import { activityTime, buckets, qualifiers, type Bucket, type Overview } from './historySummary'

const props = defineProps<{ data: Overview }>()
const chart = computed(() => buckets(props.data.days))
const recorded = computed(() => props.data.days.filter(day => day.record_count > 0))
const grouping = { day: '每日', week: '每周', month: '每月' }
const range = (bar: Bucket) => bar.start === bar.end ? bar.start : bar.start + ' 至 ' + bar.end
const label = (bar: Bucket) => chart.value.group === 'month'
  ? Number(bar.start.slice(5, 7)) + ' 月' : bar.start.slice(5).replace('-', '/')
const detail = (bar: Bucket) => [range(bar), bar.record_count + ' 次', activityTime(bar), qualifiers(bar)]
  .filter(Boolean).join(' · ')
const link = (start: string, end = start) => ({
  path: '/history', query: { period: 'custom', start, end, goal_id: props.data.goal_id || undefined },
})
</script>

<template>
  <div class="hc">
    <div class="hc-title">
      <h3>{{ grouping[chart.group] }}已知用时</h3>
      <span>{{ chart.group === 'week' ? '横轴显示每段的起始日' : '按所选日期统计' }}</span>
    </div>
    <div class="hc-scroll">
      <div class="hc-plot" :style="{minWidth: chart.rows.length * 52 + 'px'}">
        <RouterLink v-for="bar in chart.rows" :key="bar.start" :title="detail(bar)" :aria-label="detail(bar)"
          :to="link(bar.start, bar.end)">
          <div class="hc-box">
            <em>{{ bar.record_count === bar.unknown_count ? bar.record_count ? '?' : '—' :
              bar.duration_sec > 0 && bar.duration_sec < 60 ? '&lt;1' : Math.floor(bar.duration_sec / 60) }}{{ bar.unknown_count && bar.unknown_count < bar.record_count ? '*' : '' }}</em>
            <i v-if="bar.duration_sec" :style="{height: bar.duration_sec / chart.max * 100 + '%'}"></i>
          </div>
          <span>{{ label(bar) }}</span>
        </RouterLink>
      </div>
    </div>
    <p>单位为分钟，点选可查看对应日期。横线表示没有活动。<template v-if="data.selected.unknown_count">问号表示用时全未知，星号表示另有未知用时。</template></p>
    <details>
      <summary>逐日核对 {{ recorded.length }} 个有活动的日期</summary>
      <RouterLink v-for="day in recorded" :key="day.day" class="hc-day" :to="link(day.day)">
        <span>{{ day.day }}</span>
        <span>{{ day.record_count }} 次 · {{ activityTime(day) }}{{ qualifiers(day) ? ' · ' + qualifiers(day) : '' }}</span>
      </RouterLink>
    </details>
  </div>
</template>

<style scoped>
.hc { min-width: 0; font-size: var(--text-aux); color: var(--muted); }
.hc-title, .hc-day { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 5px; }
.hc h3 { color: var(--ink); font-size: var(--text-body); }
.hc-scroll { overflow-x: auto; padding: 6px 4px; }
.hc-plot { display: flex; padding-top: 1.6em; text-align: center; font-size: 13px; }
.hc-plot a { flex: 1 1 0; }
.hc-box { height: 66px; display: flex; flex-direction: column; align-items: center; justify-content: end;
  border-bottom: 1px solid var(--border); background: linear-gradient(var(--line),var(--line)) 0 50% / 100% 1px no-repeat; }
.hc-box i { flex-shrink: 0; background: var(--green); width: 42%; max-width: 36px; border-radius: 4px 4px 0 0; }
.hc-box em { font-style: normal; color: var(--ink); }
.hc-plot a:hover .hc-box { background: var(--soft); }
.hc-plot span { line-height: 2; }
.hc-day { padding-block: 8px; border-top: 1px solid var(--line); }
.hc-day:hover, summary { color: var(--green); }
</style>
