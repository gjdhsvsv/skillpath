<script setup lang="ts">
import { onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { LogOut, RefreshCw } from '@lucide/vue'
import Brand from './Brand.vue'
import { useAccount } from './store'

const account = useAccount()
const router = useRouter()
const tabs = 'BroadcastChannel' in window ? new BroadcastChannel('skillpath-session') : null

async function sync() {
  await account.enter()
  if (!account.session) await router.replace('/login')
  else if (router.currentRoute.value.path === '/login') await router.replace('/workspace')
}

async function signOut() {
  await account.logout()
  tabs?.postMessage('changed')
  await router.replace('/login')
}

function resume(event: PageTransitionEvent) {
  if (event.persisted) void sync()
}

if (tabs) tabs.onmessage = sync
window.addEventListener('pageshow', resume)
onUnmounted(() => {
  window.removeEventListener('pageshow', resume)
  tabs?.close()
})

watch(() => router.currentRoute.value.path, (path) => {
  const name = path === '/login' ? '登录' : path === '/exercises' ? '练习素材' : '我的工作台'
  document.title = name + ' · SkillPath'
})
</script>

<template>
  <div v-if="!$route.name && !$route.matched.length" role="status" class="loading">正在打开 SkillPath…</div>
  <RouterView v-else-if="$route.path === '/login'" @signed-in="tabs?.postMessage('changed')" />
  <div v-else-if="account.session" class="shell">
    <header class="app-bar">
      <div class="wrap bar-inner">
        <RouterLink to="/workspace" aria-label="SkillPath 首页"><Brand /></RouterLink>
        <nav aria-label="主导航">
          <RouterLink to="/workspace">工作台</RouterLink>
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
      <div v-if="account.error" class="retry" role="alert">
        {{ account.error }}
        <button class="secondary" @click="sync"><RefreshCw :size="16" />重新加载</button>
      </div>
      <RouterView v-else-if="account.workspace" />
      <p v-else role="status">正在加载工作台…</p>
    </main>
  </div>
  <p v-else role="status" class="loading">正在核对登录状态…</p>
</template>
