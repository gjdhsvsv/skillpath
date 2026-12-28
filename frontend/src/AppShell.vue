<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { BookOpen, CalendarDays, ChartColumn, FileText, House, Menu, Network, PanelLeft, SlidersHorizontal, Target } from '@lucide/vue'
import AccountMenu from './AccountMenu.vue'
import Brand from './Brand.vue'
import GoalTabs from './GoalTabs.vue'
import SessionCard from './SessionCard.vue'
import StudyReceipt from './StudyReceipt.vue'
import WorkspaceTools from './WorkspaceTools.vue'
import { useAccount } from './store'
import { useStudy } from './study'
import './shell.css'

defineEmits<{ logout: [] }>()
const account = useAccount()
const route = useRoute()
const flow = useStudy()
const receipt = ref<InstanceType<typeof StudyReceipt>>()
const entries = [
  { to: '/workspace', text: '学习首页', icon: House },
  { to: '/goals', text: '学习目标', icon: Target },
  { to: '/calendar', text: '学习日历', icon: CalendarDays },
  { to: '/knowledge', text: '知识图谱', icon: Network },
  { to: '/resources', text: '资源库', icon: BookOpen },
  { to: '/profile', text: '学习档案', icon: FileText },
  { to: '/analysis', text: '学习分析', icon: ChartColumn },
  { to: '/settings', text: '个人设置', icon: SlidersHorizontal },
]
const drawer = ref(false)
const rail = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
function toggleDrawer(open: boolean) {
  drawer.value = open
  void nextTick(() => {
    if (open) rail.value?.querySelector<HTMLElement>('a.current, .rail-logo')?.focus()
    else trigger.value?.focus()
  })
}
watch(() => route.fullPath, () => { drawer.value = false })
const extra: Record<string, string> = {
  '/records': '学习记录', '/exercises': '练习素材', '/journals': '日志与补录', '/outcomes': '学习成果',
  '/account': '我的账号', '/services': 'AI 授权与活动', '/privacy': '数据与回收站',
}
const scoped = { '/knowledge': 'knowledge', '/resources': 'resources', '/records': 'records', '/outcomes': 'outcomes' } as const
const scope = computed(() => {
  const tab = scoped[route.path as keyof typeof scoped]
  const id = route.query.goal_id
  return tab && typeof id === 'string' && id ? { tab, id } : null
})
const section = computed(() => {
  if (route.path.startsWith('/goals/') || scope.value) return '/goals'
  if (['/account', '/services', '/privacy'].includes(route.path)) return '/settings'
  if (extra[route.path]) return '/profile'
  return route.path
})
const selected = computed(() => entries.find(item => item.to === section.value))
const pageTitle = computed(() => extra[route.path] || route.meta.title || '学习路线')
const viewKey = computed(() => {
  if (route.path === '/records') return JSON.stringify([route.path, route.query.goal_id, route.query.day, route.query.manual])
  return route.path === '/outcomes' ? route.path + (scope.value?.id ?? '') : route.path
})
const compact = ref(false)
try { compact.value = localStorage.getItem('skillpath.nav') === 'compact' } catch { /* Storage may be disabled. */ }
function toggleNav() {
  compact.value = !compact.value
  try { localStorage.setItem('skillpath.nav', compact.value ? 'compact' : 'open') } catch { /* Tab only. */ }
}
</script>

<template>
  <div class="shell" :class="{ compact, 'has-session': flow.active }">
    <a class="jump-content" href="#content">跳到页面内容</a>
    <div v-if="drawer" class="rail-backdrop" @click="toggleDrawer(false)" />
    <aside ref="rail" class="app-rail" :class="{ visible: drawer }" @keydown.esc="toggleDrawer(false)"
      @focusout="e => { if (drawer && e.relatedTarget && !rail?.contains(e.relatedTarget as Node)) drawer = false }">
      <RouterLink class="rail-logo" to="/workspace" aria-label="SkillPath 首页"><Brand /></RouterLink>
      <div class="rail-heading">
        <span>学习工作台</span>
        <button :aria-label="compact ? '展开侧栏' : '折叠侧栏'" :aria-expanded="!compact" aria-controls="rail-links"
          :title="compact ? '展开侧栏' : '折叠侧栏'" @click="toggleNav"><PanelLeft :size="19" /></button>
      </div>
      <nav id="rail-links" aria-label="主导航">
        <RouterLink v-for="item in entries" :key="item.to" :to="item.to" :title="item.text" @click="drawer = false"
          :aria-current="section === item.to ? 'page' : undefined" :class="{ current: section === item.to }">
          <component :is="item.icon" :size="22" :stroke-width="1.75" /><span>{{ item.text }}</span>
        </RouterLink>
      </nav>
    </aside>
    <header class="top-bar">
      <div class="wrap bar-inner">
        <button ref="trigger" class="nav-trigger" aria-label="打开导航" aria-controls="rail-links"
          :aria-expanded="drawer" @click="toggleDrawer(!drawer)"><Menu :size="22" /></button>
        <div class="breadcrumb">
          <template v-if="selected && selected.to !== $route.path">
            <RouterLink :to="selected.to">{{ selected.text }}</RouterLink><span aria-hidden="true">/</span>
          </template>
          <strong>{{ selected?.to === $route.path ? selected.text : pageTitle }}</strong>
        </div>
        <WorkspaceTools />
        <AccountMenu @logout="$emit('logout')" />
      </div>
    </header>
    <main id="content" tabindex="-1" class="wrap content">
      <div v-if="flow.message" role="alert" class="study-alert">{{ flow.message }}
        <button class="quiet" @click="flow.message = ''; account.revalidate(true)">刷新核对</button>
      </div>
      <StudyReceipt ref="receipt" />
      <SessionCard v-if="flow.active" :key="flow.active.id" :session="flow.active"
        @saved="(entry, conflict) => receipt?.saved(entry, conflict)" />
      <GoalTabs v-if="scope" :goal-id="scope.id" :active="scope.tab" />
      <RouterView v-if="account.workspace" :key="viewKey" />
      <p v-else role="status">正在加载学习内容…</p>
    </main>
  </div>
</template>
