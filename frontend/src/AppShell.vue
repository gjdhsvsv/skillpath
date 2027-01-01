<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BookOpen, CalendarDays, ChartColumn, Compass, FileText, History, House, Menu, Network, PanelLeft, SlidersHorizontal, Target } from '@lucide/vue'
import AccountMenu from './AccountMenu.vue'
import Brand from './Brand.vue'
import GoalTabs from './GoalTabs.vue'
import SessionCard from './SessionCard.vue'
import S2Timer from './S2Timer.vue'
import StudyReceipt from './StudyReceipt.vue'
import WorkspaceTools from './WorkspaceTools.vue'
import { currentGoal, destination, sectionLinks, sectionOf } from './navigation'
import { useAccount } from './store'
import { useStudy } from './study'
import './shell.css'

defineEmits<{ logout: [] }>()
const account = useAccount()
const route = useRoute()
const flow = useStudy()
const receipt = ref<InstanceType<typeof StudyReceipt>>()
const pilot = computed(() => !!account.session?.learning_mode?.member)
const paused = computed(() => pilot.value && !account.session?.learning_mode?.features.length)
const entries = computed(() => pilot.value ? [
  { to: '/workspace', text: '首页', icon: House },
  { to: '/explore', text: '发现与探索', icon: Compass },
  { to: '/goals', text: '我的学习', icon: Target },
  { to: '/resources', text: '学习资源', icon: BookOpen },
  { to: '/history', text: '回顾与成长', icon: History },
  { to: '/settings', text: '个人设置', icon: SlidersHorizontal },
] : [
  { to: '/workspace', text: '学习首页', icon: House },
  { to: '/goals', text: '学习目标', icon: Target },
  { to: '/calendar', text: '学习日历', icon: CalendarDays },
  { to: '/knowledge', text: '知识图谱', icon: Network },
  { to: '/resources', text: '资源库', icon: BookOpen },
  { to: '/profile', text: '学习档案', icon: FileText },
  { to: '/analysis', text: '学习分析', icon: ChartColumn },
  { to: '/settings', text: '个人设置', icon: SlidersHorizontal },
])
const drawer = ref(false)
const rail = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const content = ref<HTMLElement>()
const links = computed(() => pilot.value ? sectionLinks(route.path) : [])
const goal = computed(() => pilot.value && currentGoal(route))
function linkTo(path: string) {
  if (!pilot.value) return path
  return path === route.path ? route.fullPath : destination(route, path)
}
function jump() {
  content.value?.focus({preventScroll:true})
  window.scrollTo({top:0})
}
// The session check briefly hides this shell. Restore keyboard focus only
// for navigation initiated here, never on browser Back or a canceled edit.
let fromMenu = false
function rememberClick(e: MouseEvent) {
  if (e.button || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || !(e.target instanceof Element)) return
  const a = e.target.closest('a[href]')
  fromMenu = !!a?.closest('nav, .app-rail, .personal-links, .breadcrumb, .space-choices')
}
const removeFocus = useRouter().afterEach((_to, _from, failure) => {
  const focus = fromMenu
  fromMenu = false
  if (focus && !failure) void nextTick(() => content.value?.focus({preventScroll:true}))
})
onUnmounted(removeFocus)
function toggleDrawer(open: boolean) {
  drawer.value = open
  void nextTick(() => {
    if (open) (rail.value?.querySelector<HTMLElement>('a.current') ?? rail.value?.querySelector<HTMLElement>('.rail-logo'))?.focus()
    else trigger.value?.focus()
  })
}
watch(() => route.fullPath, () => {
  drawer.value = false
  flow.lessonChoice = undefined
  flow.timerMessage = ''
})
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
  if (pilot.value) return sectionOf(route.path)
  if (route.path.startsWith('/goals/') || scope.value) return '/goals'
  if (['/account', '/services', '/privacy'].includes(route.path)) return '/settings'
  if (extra[route.path]) return '/profile'
  return route.path
})
const selected = computed(() => entries.value.find(item => item.to === section.value))
const pageTitle = computed(() => route.path === '/calendar' ? '学习日历' : extra[route.path] || route.meta.title || '学习路线')
const viewKey = computed(() => {
  if (route.path.endsWith('/learn') && route.query.lookback === '1') return route.fullPath
  if (route.path === '/explore') return route.fullPath
  if (route.path === '/records') return JSON.stringify([route.path, route.query.goal_id, route.query.day, route.query.manual, route.query.start, route.query.end])
  if (route.path === '/journals') return JSON.stringify([route.path, route.query.id, route.query.record_id, route.query.start, route.query.end, route.query.goal_id])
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
  <div class="shell" :class="{ compact, pilot, 'has-session': flow.active && !flow.lesson }" @click.capture="rememberClick">
    <a class="jump-content" href="#content" @click.prevent="jump">跳到页面内容</a>
    <div v-if="drawer" class="rail-backdrop" @click="toggleDrawer(false)" />
    <aside ref="rail" class="app-rail" :class="{ visible: drawer }" @keydown.esc="drawer && toggleDrawer(false)"
      @focusout="e => { if (drawer && e.relatedTarget && !rail?.contains(e.relatedTarget as Node)) drawer = false }">
      <RouterLink class="rail-logo" to="/workspace" aria-label="SkillPath 首页"><Brand /></RouterLink>
      <div class="rail-heading">
        <span>学习工作台</span>
        <button :aria-label="compact ? '展开侧栏' : '折叠侧栏'" :aria-expanded="!compact" aria-controls="rail-links"
          :title="compact ? '展开侧栏' : '折叠侧栏'" @click="toggleNav"><PanelLeft :size="19" /></button>
      </div>
      <nav id="rail-links" aria-label="主导航">
        <RouterLink v-for="item in entries" :key="item.to" :to="linkTo(item.to)" :title="item.text" @click="drawer = false"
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
            <RouterLink :to="linkTo(selected.to)">{{ selected.text }}</RouterLink><span aria-hidden="true">/</span>
          </template>
          <strong>{{ selected?.to === $route.path ? selected.text : pageTitle }}</strong>
        </div>
        <WorkspaceTools />
        <AccountMenu @logout="$emit('logout')" />
      </div>
    </header>
    <main ref="content" id="content" tabindex="-1" class="wrap content">
      <p v-if="paused" class="read-status" role="status">新版学习功能已暂停写入，可继续查看已保存的资料。</p>
      <nav v-if="links.length" :aria-label="selected?.text + '分区'" class="task-links">
        <RouterLink v-for="[path, text] in links" :key="path" :to="linkTo(path)" :aria-current="path === route.path ? 'page' : undefined"
          :class="{ chosen: path === route.path }">{{ path === '/goals' && goal ? '当前目标' : text }}</RouterLink>
        <RouterLink v-if="goal" class="task-all" :to="route.path">{{ route.path === '/goals' ? '全部目标' : '查看全部内容' }}</RouterLink>
      </nav>
      <div v-if="flow.message" role="alert" class="study-alert">{{ flow.message }}
        <button class="quiet" @click="flow.message = ''; account.revalidate(true)">刷新核对</button>
      </div>
      <StudyReceipt ref="receipt" />
      <S2Timer v-if="flow.lesson" global />
      <SessionCard v-else-if="flow.active" :key="flow.active.id" :session="flow.active"
        @saved="(entry, conflict) => receipt?.saved(entry, conflict)" />
      <GoalTabs v-if="scope" :goal-id="scope.id" :active="scope.tab" />
      <RouterView v-if="account.workspace" :key="viewKey" />
      <p v-else role="status">正在加载学习内容…</p>
    </main>
  </div>
</template>
