<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router'
import { startSearch } from './historySearch'
import { Bell, ChevronRight, Search, Sparkles, X } from '@lucide/vue'
import { explain } from './api'
import { useJournalApi } from './journal'
import type { Context, Page, Summary } from './library'
import { useAccount } from './store'

const account = useAccount()
const route = useRoute()
const router = useRouter()
const history = computed(() => !!account.session?.learning_mode?.member)
const api = useJournalApi()
type Tool = 'search' | 'reminders' | 'assistant'
type Link = { label: string; to: RouteLocationRaw; kind: string }
const root = ref<HTMLElement>()
const input = ref<HTMLInputElement>()
const panel = ref<Tool>()
const query = ref('')
const links = ref<Link[]>([])
const loading = ref(false)
const error = ref('')
const searched = ref(false)
let request = 0
let trigger: HTMLElement | null = null
const reminders = computed<Link[]>(() => {
  const data = account.workspace
  if (!data) return []
  const list: Link[] = data.goals.filter(g => g.state === 'pending' && !g.is_sample)
    .map(g => ({ label: g.title, kind: '路线待确认', to: '/goals/' + g.id }))
  const due = data.study.today?.filter(t => t.scheduled && !t.completed).length
  if (due) list.push({ label: '还有 ' + due + ' 项未完成', kind: '今日计划', to: '/calendar' })
  const open = data.study.difficulties.filter(d => d.state === 'open').length
  if (open) list.push({ label: open + ' 条困难待处理', kind: '查看建议', to: '/analysis?tab=difficulties' })
  return list
})
const tools: Link[] = [
  { label: '描述想学的内容', kind: '目标解析', to: '/goals/new' },
  { label: '从学习日志中整理活动', kind: '日志提取', to: '/journals' },
  { label: '查看权限与调用记录', kind: 'AI 授权', to: '/services' },
]
function reset() {
  ++request
  loading.value = searched.value = false
  error.value = ''
  links.value = []
}
function close(restore = false) {
  if (!panel.value) return
  panel.value = undefined
  query.value = ''
  reset()
  if (restore) trigger?.focus()
}
function open(tool: Tool) {
  if (panel.value === tool && tool !== 'search') { close(); return }
  trigger = document.activeElement as HTMLElement
  panel.value = tool
  if (tool === 'search') void nextTick(() => input.value?.focus())
}
function shortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
    account.locked || account.busy || event.key !== '/' || !(event.target instanceof HTMLElement) ||
    event.target.closest('input, textarea, select, [contenteditable], dialog[open]')) return
  event.preventDefault()
  open('search')
}
function outside(event: Event) {
  if (event.target instanceof Node && !root.value?.contains(event.target)) close()
}
document.addEventListener('keydown', shortcut)
document.addEventListener('focusin', outside)
document.addEventListener('pointerdown', outside)
onUnmounted(() => {
  document.removeEventListener('keydown', shortcut)
  document.removeEventListener('focusin', outside)
  document.removeEventListener('pointerdown', outside)
})
watch(() => route.fullPath, () => close())
async function search() {
  if (history.value && account.session) {
    const phrase = query.value.trim()
    close()
    return startSearch(router,account.session.csrf_token,phrase)
  }
  const q = query.value.trim().toLowerCase()
  if (!q || loading.value) return
  const id = ++request
  loading.value = true
  error.value = ''
  try {
    const [context, documents] = await Promise.all([
      api.read<Context>('/library/context'),
      api.read<Page<Summary>>('/resources', { scope: 'all', q }),
    ])
    if (request !== id) return
    links.value = [
      ...context.goals.filter(g => g.title.toLowerCase().includes(q)).map(g => ({
        kind: '目标', label: g.title, to: { path: '/goals', query: { id: g.id } },
      })),
      ...Object.entries(context.topics).filter(([, name]) => name.toLowerCase().includes(q)).map(([id, name]) => ({
        kind: '知识点', label: name, to: { path: '/knowledge', query: { topic_id: id } },
      })),
      ...documents.items.map(doc => ({
        kind: '资源', label: doc.title, to: { path: '/resources', query: { resource_id: doc.id } },
      })),
    ]
    searched.value = true
  } catch (err) { if (id === request) error.value = explain(err) }
  finally { if (id === request) loading.value = false }
}
</script>

<template>
  <div ref="root" class="workspace-tools" @keydown.esc="close(true)">
    <button class="tool-search" :aria-label="history ? '搜索学习内容、目标、知识或资源' : '搜索目标、知识或资源'" aria-keyshortcuts="/" :aria-expanded="panel === 'search'" @click="open('search')">
      <Search :size="20" /><span>{{ history ? '搜索笔记、活动或资源' : '搜索目标、知识或资源' }}</span><kbd>/</kbd>
    </button>
    <button class="tool-bell" aria-label="学习提醒" :aria-expanded="panel === 'reminders'" @click="open('reminders')">
      <Bell :size="22" /><i v-if="reminders.length" />
    </button>
    <button class="tool-ai" aria-label="AI 助手" :aria-expanded="panel === 'assistant'" @click="open('assistant')">
      <Sparkles :size="19" /><span>AI 助手</span>
    </button>
    <section v-if="panel" class="tool-panel">
      <div class="tool-title">
        <h2>{{ panel === 'search' ? '搜索' : panel === 'reminders' ? '学习提醒' : 'AI 助手' }}</h2>
        <button aria-label="关闭面板" @click="close(true)"><X :size="18" /></button>
      </div>
      <form v-if="panel === 'search'" role="search" @submit.prevent="search">
        <input ref="input" v-model="query" @input="reset" type="search" maxlength="200" :placeholder="history ? '笔记、订正、成果、目标或资源' : '目标、知识点或资源名称'" aria-label="搜索关键词" autocomplete="off" />
        <button class="primary" :disabled="loading || (!history && !query.trim())">搜索</button>
      </form>
      <p v-if="loading" role="status">正在查找…</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <p v-else-if="panel === 'search' && searched && !links.length" role="status">没有匹配项，试试更短的关键词。</p>
      <p v-else-if="panel === 'reminders' && !reminders.length">目前没有待处理的学习提醒。</p>
      <p v-else-if="panel === 'assistant'">选择学习场景，在对应页面确认授权。这里不会发送学习内容。</p>
      <RouterLink v-for="(link, i) in (panel === 'search' ? links : panel === 'reminders' ? reminders : tools)"
        :key="i" :to="link.to" @click="close()">
        <small>{{ link.kind }}</small><span>{{ link.label }}</span><ChevronRight :size="16" />
      </RouterLink>
    </section>
  </div>
</template>

<style scoped>
.workspace-tools, .workspace-tools button, .tool-panel a, .tool-title, .tool-panel form { display: flex; align-items: center; gap: 12px; }
.workspace-tools { position: relative; gap: 18px; }
.workspace-tools button { height: 44px; min-width: 44px; border-radius: 5px; justify-content: center; }
.workspace-tools button:hover, .tool-panel a:hover { background: var(--soft); color: var(--green); }
.tool-search { color: var(--muted); border: 1px solid var(--line); background: var(--paper); padding-inline: 16px; width: clamp(246px, 21.25vw, 305px); }
.tool-search kbd { margin-left: auto; font-size: var(--text-aux); }
.tool-bell { position: relative; }
.tool-bell i { width: 10px; height: 10px; background: var(--green); border: 2px solid var(--surface); border-radius: 50%; position: absolute; right: 7px; top: 7px; }
.tool-ai { width: 132px; font-size: var(--text-body); color: var(--green); background: var(--soft); font-weight: 600; }
.tool-ai:hover { box-shadow: inset 0 0 0 1px currentColor; }
.tool-panel {
  position: absolute; top: calc(100% + 8px); right: 0; width: min(440px, 90vw); max-height: calc(100dvh - 110px);
  overflow: auto; padding: 12px 16px 16px; border: 1px solid var(--border); border-radius: var(--radius);
  background: var(--surface); color: var(--ink); box-shadow: 0 12px 30px #19211e1c; overflow-wrap: anywhere;
}
.tool-title { justify-content: space-between; }
.tool-title h2 { font-size: var(--text-card); }
.tool-panel form { margin-block: 8px; }
.tool-panel input { flex: 1; min-width: 0; height: 46px; padding: 8px 12px; border: 1px solid var(--field); border-radius: var(--radius); background: var(--surface); }
.tool-panel p, .tool-panel a { min-height: 44px; padding: 10px 4px; }
.tool-panel a { border-top: 1px solid var(--line); }
.tool-panel small, .tool-panel p { color: var(--muted); font-size: var(--text-aux); }
.tool-panel small { white-space: nowrap; }
.tool-panel a svg { margin-left: auto; }
@media (max-width: 1160px) {
  .workspace-tools { gap: 10px; }
  .tool-ai { width: 112px; }
}
@media (max-width: 900px) {
  .tool-search { padding-inline: 0; border: 0; width: 44px; background: transparent; color: inherit; }
  .tool-search :is(span, kbd) { display: none; }
}
@media (max-width: 767px) {
  .workspace-tools { position: static; gap: 0; }
  .tool-panel { right: var(--gutter); top: 100%; width: calc(100% - var(--gutter) * 2); }
  .workspace-tools .tool-ai { display: none; }
  .tool-bell i { border-color: var(--nav); background: #acd9b7; }
}
</style>
