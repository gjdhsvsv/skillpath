<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ChevronDown, BookOpen, Goal, Network, NotebookPen, Award, UserRound, Sparkles, ShieldCheck, Settings, Moon, Sun, LogOut, Clock3, Files, SlidersHorizontal, FileText } from '@lucide/vue'
import { destination } from './navigation'
import { dark, theme } from './theme'
import { useAccount } from './store'

defineEmits<{ logout: [] }>()
const account = useAccount()
const route = useRoute()
const menu = ref<HTMLDetailsElement>()
function shortcut(e: KeyboardEvent) {
  if (!menu.value || e.defaultPrevented || e.isComposing || e.repeat || !e.altKey || !e.shiftKey || e.code !== 'KeyM') return
  e.preventDefault()
  menu.value.open = !menu.value.open
  menu.value.querySelector('summary')?.focus()
}
window.addEventListener('keydown', shortcut)
onUnmounted(() => window.removeEventListener('keydown', shortcut))
const links = [
  { path: '/goals', label: '全部目标', icon: Goal },
  { path: '/knowledge', label: '知识图谱', icon: Network },
  { path: '/resources', label: '学习资源库', icon: BookOpen },
  account.session?.learning_mode?.member
    ? { path: '/history', label: '学习回顾', icon: Clock3 }
    : { path: '/records', label: '学习记录', icon: Clock3 },
  { path: '/exercises', label: '练习素材', icon: Files },
  { path: '/journals', label: '日志与补录', icon: NotebookPen },
  { path: '/outcomes', label: '学习成果', icon: Award },
  ...(account.session?.learning_mode?.member ? [{ path: '/profile', label: '学习档案', icon: FileText }] : []),
  { path: '/settings', label: '个人设置', icon: SlidersHorizontal },
  { path: '/account', label: '我的账号', icon: UserRound },
  { path: '/services', label: 'AI 授权与活动', icon: Sparkles },
  { path: '/privacy', label: '数据与回收站', icon: ShieldCheck },
]
function linkTo(path: string) {
  return account.session?.learning_mode?.member && path !== '/goals' ? destination(route, path) : path
}
function close() {
  if (menu.value) menu.value.open = false
}
function escape() {
  close()
  menu.value?.querySelector('summary')?.focus()
}
function blur(e: FocusEvent) {
  if (e.relatedTarget && !menu.value?.contains(e.relatedTarget as Node)) close()
}
watch(() => route.fullPath, close)
</script>

<template>
  <details v-if="account.session" ref="menu" class="personal" @focusout="blur" @keydown.esc="escape">
    <summary aria-label="学习与账号菜单" aria-keyshortcuts="Alt+Shift+M" title="学习与账号菜单 · Alt + Shift + M">
      <span class="avatar" aria-hidden="true">{{ account.session.account.username[0].toUpperCase() }}</span>
      <ChevronDown :size="15" />
    </summary>
    <div class="menu-overlay" @click="close"></div>
    <div class="personal-links" @click="close">
      <p class="username">{{ account.session.account.username }}</p>
      <RouterLink v-for="link in links" :key="link.path" :to="linkTo(link.path)">
        <component :is="link.icon" :size="17" />{{ link.label }}
      </RouterLink>
      <RouterLink v-if="account.session.account.role === 'admin'" to="/admin"><Settings :size="17" />管理中心</RouterLink>
      <button type="button" @click="theme"><Sun v-if="dark" :size="17" /><Moon v-else :size="17" />{{ dark ? '切换浅色' : '切换深色' }}</button>
      <button type="button" @click="$emit('logout')"><LogOut :size="17" />退出登录</button>
    </div>
  </details>
</template>

<style scoped>
.personal { position: relative; min-width: 0; }
.personal summary { display: flex; gap: 8px; align-items: center; list-style: none; min-height: 44px; }
.personal summary::-webkit-details-marker { display: none; }
.personal[open] summary { position: relative; z-index: 42; }
.personal[open] summary svg { transform: rotate(180deg); }
.menu-overlay { position: fixed; inset: 0; z-index: 40; }
.personal-links {
  position: absolute; z-index: 41; top: calc(100% + 6px); right: 0;
  min-width: 206px; max-height: calc(100dvh - 92px); overflow: auto;
  border: 1px solid var(--border); background: var(--surface); color: var(--ink);
  box-shadow: 0 10px 30px #19211e1c; border-radius: var(--radius); padding: 6px;
}
.personal-links a, .personal-links button { display: flex; align-items: center; gap: 10px; padding: 10px 14px; min-height: 44px; font-weight: 500; }
.personal-links button { width: 100%; border-top: 1px solid var(--line); }
.personal-links button:hover { color: var(--green); background: var(--soft); }
.personal-links a[href="/settings"] { border-top: 1px solid var(--line); }
.personal-links a:hover, .personal-links a:focus-visible, .personal-links a.router-link-active { background: var(--soft); color: var(--green); }
.personal-links :focus-visible { outline-color: var(--green); outline-offset: -3px; }
.personal-links a.router-link-active { font-weight: 600; box-shadow: inset 3px 0 var(--green); }
.username { padding: 8px 14px; max-width: 225px; font-weight: 600; overflow-wrap: anywhere; border-bottom: 1px solid var(--line); }
.avatar { display: grid; place-items: center; background: #356b55; color: #fff; width: 42px; height: 42px; border-radius: 50%; font-size: var(--text-body); font-weight: 600; }
@media (max-width: 767px) {
  .personal summary { justify-content: center; min-width: 44px; }
  .personal summary svg { display: none; }
  .avatar { width: 34px; height: 34px; }
}
</style>
