<script setup lang="ts">
import { onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { RefreshCw } from '@lucide/vue'
import AppShell from './AppShell.vue'
import { tabs, useAccount } from './store'
import { useStudy } from './study'
import { afterLogin } from './lesson'
import { setSearchOwner } from './historySearch'

const account = useAccount()
const flow = useStudy()
const router = useRouter()
watch(() => account.session?.csrf_token, token => setSearchOwner(token), { immediate:true, flush:'sync' })

async function sync() {
  await account.enter()
  if (account.locked) return
  if (!account.session) await router.replace('/login')
  else if (router.currentRoute.value.path === '/login') await router.replace(afterLogin())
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
  if (document.hidden && flow.lesson) flow.live = undefined
  if (document.hidden || account.busy) return
  if (!account.session) {
    if (account.locked) await sync()
    return
  }
  await account.revalidate(true)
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
  document.title = (router.currentRoute.value.meta.title || name) + ' · SkillPath'
})
</script>

<template>
  <div v-if="account.concealed" class="loading">
    <div v-if="account.error" class="wrap retry" role="alert">
      {{ account.error }} 已隐藏个人内容，请重试以核对登录状态。
      <button class="secondary" @click="checkSession"><RefreshCw :size="16" />重试</button>
    </div>
    <p v-else role="status">正在核对登录状态…</p>
  </div>
  <div v-else-if="account.locked" class="nav-pending" role="status" aria-label="正在切换页面"></div>
  <div v-if="!$route.name && !$route.matched.length" role="status" class="loading">正在打开 SkillPath…</div>
  <template v-else-if="$route.path === '/login'">
    <RouterView v-if="!account.locked" @signed-in="tabs?.postMessage('changed')" />
  </template>
  <AppShell v-else-if="account.session" v-show="!account.concealed" :key="account.session.account.id"
    :inert="account.busy || account.locked" @logout="signOut" />
  <p v-else-if="!account.locked" role="status" class="loading">正在核对登录状态…</p>
</template>
