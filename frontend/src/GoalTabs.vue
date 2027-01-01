<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowLeft, ChevronDown, Ellipsis } from '@lucide/vue'
import { explain } from './api'
import type { Goal } from './learning'
import { canVisitRoute as hasRoute } from './goalActions'
import { read, stateNames } from './progress'
import { destination as scopedLink } from './navigation'
import { useAccount } from './store'

const tabs = {
  overview: '概览', route: '学习路线', knowledge: '相关知识',
  resources: '学习资源', records: '学习记录', outcomes: '学习成果',
} as const
type Tab = keyof typeof tabs
const props = defineProps<{ goalId: string; active: Tab; goal?: Goal; goals?: Goal[] }>()
const route = useRoute()
const account = useAccount()
const fetched = ref<Goal[]>()
const goals = computed(() => props.goals ?? fetched.value)
const current = computed(() => props.goal ?? goals.value?.find(g => g.id === props.goalId))
const allGoals = computed(() => ({ path: '/goals', hash: current.value ? '#goal-' + current.value.id : '' }))
const switcher = ref<HTMLDetailsElement>()
const loading = ref(false)
const error = ref('')

function destination(tab: Tab, id: string) {
  if (tab === 'overview') return { path: '/goals', query: { id } }
  if (tab === 'route') return { path: '/goals/' + id }
  if (account.session?.learning_mode?.member) return scopedLink(route, '/' + tab, id)
  return { path: '/' + tab, query: { goal_id: id } }
}
async function loadChoices() {
  if (goals.value || loading.value) return
  loading.value = true
  error.value = ''
  try { fetched.value = await read<Goal[]>('/goals') }
  catch (err) { error.value = explain(err) }
  finally { loading.value = false }
}
function close(restore = false) {
  if (!switcher.value?.open) return
  switcher.value.open = false
  if (restore) switcher.value.querySelector('summary')?.focus()
}
function leave(event: FocusEvent) {
  if (!switcher.value?.contains(event.relatedTarget as Node | null)) close()
}
watch(() => props.goalId, () => {
  close()
  if (!props.goal) void loadChoices()
}, { immediate: true })
</script>

<template>
  <div class="goal-space">
    <div class="space-heading">
      <div class="space-title">
        <template v-if="goal">
          <h1>{{ goal.title }}</h1>
          <p><span>最终成果</span>{{ goal.criteria }}</p>
        </template>
        <p v-else-if="current"><span>当前目标</span><strong>{{ current.title }}</strong></p>
        <p v-else-if="loading" role="status">正在读取目标…</p>
        <p v-else role="alert">{{ error || '当前目标不可用，请重新选择。' }}</p>
      </div>
      <div class="space-controls">
        <details ref="switcher" @toggle="switcher?.open && loadChoices()" @focusout="leave"
          @keydown.esc.prevent="close(true)">
          <summary class="secondary"><ChevronDown :size="18" />切换目标</summary>
          <div class="space-choices">
            <p v-if="loading" role="status">正在读取目标…</p>
            <p v-else-if="error" role="alert">{{ error }} <button class="quiet" @click="loadChoices">重试</button></p>
            <template v-for="item in goals" :key="item.id">
              <RouterLink v-if="active !== 'route' || hasRoute(item)" :to="destination(active, item.id)"
                :aria-current-value="item.id === goalId ? 'page' : 'false'" :class="{ chosen: item.id === goalId }" @click="close()">
                <span>{{ item.title }}</span><small>{{ stateNames[item.state] }}</small>
              </RouterLink>
            </template>
            <RouterLink :to="allGoals" class="all-goals" @click="close()">查看全部目标</RouterLink>
          </div>
        </details>
        <RouterLink v-if="current && active !== 'overview'" class="secondary" :to="destination('overview', goalId)"
          aria-label="管理目标与任务"><Ellipsis :size="20" />管理</RouterLink>
        <RouterLink v-else-if="!loading" class="secondary" :to="allGoals"><ArrowLeft :size="17" />返回全部目标</RouterLink>
      </div>
    </div>
    <nav v-if="current" aria-label="目标导航" class="space-tabs">
      <template v-for="(label, tab) in tabs" :key="tab">
        <RouterLink v-if="tab !== 'route' || hasRoute(current)" :to="destination(tab, goalId)"
          :class="{ selected: tab === active }" :aria-current="tab === active ? 'page' : undefined">{{ label }}</RouterLink>
      </template>
    </nav>
  </div>
</template>

<style scoped>
.goal-space { min-width: 0; margin-bottom: 26px; overflow-wrap: anywhere; container: goal-space / inline-size; }
.goal-space:has(details[open]) { position: relative; z-index: 3; }
.space-heading, .space-controls, .space-tabs, .space-choices a {
  display: flex; gap: 12px; align-items: center;
}
.space-heading { justify-content: space-between; align-items: start; gap: 18px 28px; flex-wrap: wrap; }
.space-title { min-width: 0; flex: 1 1 340px; }
.space-title h1 { font: 600 var(--text-page)/1.35 var(--font-ui); }
.space-title p { color: var(--muted); font-size: var(--text-body); margin-top: 8px; white-space: pre-line; }
.space-title p span { margin-right: 14px; font-size: var(--text-label); }
.space-title strong { color: var(--ink); }
.space-controls { flex-wrap: wrap; }
.space-controls .secondary { font-size: var(--text-body); font-weight: 600; padding-inline: 24px; gap: 14px; }
.space-controls details { position: relative; }
.space-controls summary { list-style: none; }
.space-controls summary::-webkit-details-marker { display: none; }
.space-controls details[open] summary svg { transform: rotate(180deg); }
.space-choices {
  position: absolute; top: calc(100% + 6px); right: 0; z-index: 5; width: min(340px, 100cqi);
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  max-height: min(48vh, 380px); overflow: auto; padding: 6px; box-shadow: 0 6px 20px #19211e12;
}
.space-choices a, .space-choices p { justify-content: space-between; padding: 10px 12px; min-height: 44px; }
.space-choices small { flex: none; color: var(--muted); font-size: var(--text-label); }
.space-choices :is(a:hover, .chosen) { background: var(--soft); color: var(--green); }
.space-choices .all-goals { border-top: 1px solid var(--line); color: var(--green); font-weight: 600; }
.space-tabs { gap: clamp(22px, 3vw, 42px); margin-top: 18px; border-bottom: 1px solid var(--line); }
.space-tabs a { padding-block: 9px; min-height: 46px; color: var(--muted); font-size: var(--text-body); position: relative; }
.space-tabs a:hover, .space-tabs .selected { color: var(--green); }
.space-tabs .selected { font-weight: 600; }
.space-tabs .selected::after {
  position: absolute; content: ''; inset: auto 0 -1px; height: 4px; border-radius: 2px; background: currentColor;
}
@container goal-space (max-width: 690px) {
  .space-heading { display: grid; grid-template-columns: minmax(0,1fr); gap: 12px; }
  .space-controls { gap: 8px; }
  .space-controls .secondary { padding-inline: 13px; gap: 8px; min-height: 44px; }
  .space-choices { left: 0; right: auto; }
  .space-tabs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0 4px; margin-top: 12px; }
  .space-tabs a { text-align: center; }
}
</style>
