<script setup lang="ts">
import { onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { LogOut, RefreshCw } from '@lucide/vue'
import Brand from './Brand.vue'
import { tabs, useAccount } from './store'
import { useStudy } from './study'

const account = useAccount()
const flow = useStudy()
const router = useRouter()

async function sync() {
  await account.enter()
  if (account.locked) return
  if (!account.session) await router.replace('/login')
  else if (router.currentRoute.value.path === '/login') await router.replace('/workspace')
}

async function signOut() {
  if (!(await account.logout())) return
  tabs?.postMessage('changed')
  await router.replace('/login')
}

function resume(event: PageTransitionEvent) {
  if (event.persisted) void checkSession()
}

async function checkSession() {
  if (document.hidden || account.busy) return
  if (!account.session) {
    if (account.locked) await sync()
    return
  }
  await account.revalidate(router.currentRoute.value.path === '/workspace')
  if (!account.session) await router.replace('/login')
}

if (tabs) tabs.onmessage = ({ data }) => {
  if (data === 'changed') void sync()
  else if (data === 'review' || data === 'consents') flow.reviewRevision++
}
window.addEventListener('pageshow', resume)
document.addEventListener('visibilitychange', checkSession)
onUnmounted(() => {
  window.removeEventListener('pageshow', resume)
  document.removeEventListener('visibilitychange', checkSession)
  tabs?.close()
})

watch(() => router.currentRoute.value.path, (path) => {
  const name = path === '/login' ? '登录' : path === '/exercises' ? '练习素材'
    : path === '/calendar' ? '学习日历' : path === '/records' ? '学习记录' : path.startsWith('/goals/') ? '学习路线' : '我的工作台'
  document.title = name + ' · SkillPath'
})
</script>

<template>
  <div v-if="account.locked" class="loading">
    <div v-if="account.error" class="wrap retry" role="alert">
      {{ account.error }} 已隐藏个人内容，请重试以核对登录状态。
      <button class="secondary" @click="checkSession"><RefreshCw :size="16" />重试</button>
    </div>
    <p v-else role="status">正在核对登录状态…</p>
  </div>
  <div v-if="!$route.name && !$route.matched.length" role="status" class="loading">正在打开 SkillPath…</div>
  <template v-else-if="$route.path === '/login'">
    <RouterView v-if="!account.locked" @signed-in="tabs?.postMessage('changed')" />
  </template>
  <div v-else-if="account.session" v-show="!account.locked" :inert="account.busy" class="shell">
    <header class="app-bar">
      <div class="wrap bar-inner">
        <RouterLink to="/workspace" aria-label="SkillPath 首页"><Brand /></RouterLink>
        <nav aria-label="主导航">
          <RouterLink to="/workspace">工作台</RouterLink>
          <RouterLink to="/calendar">学习日历</RouterLink>
          <RouterLink to="/records">学习记录</RouterLink>
          <RouterLink to="/exercises">练习素材</RouterLink>
        </nav>
        <div class="account">
          <span class="avatar" aria-hidden="true">{{ account.session.account.username[0].toUpperCase() }}</span>
          <span>{{ account.session.account.username }}</span>
          <button class="quiet" @click="signOut" aria-label="退出登录" title="退出登录">
            <LogOut :size="18" /> <span>退出</span>
          </button>
        </div>
      </div>
    </header>
    <main class="wrap content">
      <div v-if="flow.message" role="alert" class="study-alert">{{ flow.message }}
        <button class="quiet" @click="flow.message = ''; account.revalidate(true)">刷新核对</button>
      </div>
      <RouterLink v-if="$route.path !== '/workspace' && flow.active" class="study-banner" to="/workspace">
        {{ flow.active.state === 'running' ? '计时中' : '已暂停' }} · {{ flow.active.title }}　返回学习
      </RouterLink>
      <RouterView v-if="account.workspace" :key="account.session.account.id + $route.path" />
      <p v-else role="status">正在加载工作台…</p>
    </main>
  </div>
  <p v-else-if="!account.locked" role="status" class="loading">正在核对登录状态…</p>
</template>
