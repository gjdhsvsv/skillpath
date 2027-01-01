import { computed, ref } from 'vue'
import { checkPracticeTabs } from './practiceTabs'
import { defineStore } from 'pinia'
import { api, explain, status, type Session, type Workspace } from './api'

// Broadcast only invalidations. Always read personal content from the authenticated API.
export const tabs = typeof window !== 'undefined' && 'BroadcastChannel' in window
  ? new BroadcastChannel('skillpath-session') : null

export const useAccount = defineStore('account', () => {
  const session = ref<Session | null>(null)
  const workspace = ref<Workspace | null>(null)
  const error = ref('')
  const busy = ref(false)
  // Both checks pause edits. Only navigation may keep the current page visible.
  const gate = ref<'open' | 'navigation' | 'private'>('open')
  const locked = computed(() => gate.value !== 'open')
  const concealed = computed(() => gate.value === 'private')
  const beforeLogout = new Set<() => Promise<boolean>>()
  let version = 0
  let latestCheck = 0

  function onBeforeLogout(guard: () => Promise<boolean>) {
    beforeLogout.add(guard)
    return () => { beforeLogout.delete(guard) }
  }

  function clear() {
    version++
    beforeLogout.clear()
    gate.value = 'open'
    session.value = null
    workspace.value = null
    error.value = ''
    busy.value = false
  }

  // Keep a live editor mounted while rechecking the same session.
  async function revalidate(refresh = false, reason: 'security' | 'navigation' = 'security') {
    const previous = session.value
    if (!previous) return
    const request = version
    const check = ++latestCheck
    gate.value = reason === 'navigation' && !locked.value && workspace.value?.account_id === previous.account.id
      ? 'navigation' : 'private'
    error.value = ''
    try {
      const current = await api.session()
      if (request !== version || check !== latestCheck) return
      if (current.account.id !== previous.account.id || current.csrf_token !== previous.csrf_token) {
        clear()
        error.value = '登录状态已变化，请重新登录。'
        return
      }
      // Rollback keeps the same login while changing which writes are available.
      const modeChanged = JSON.stringify(current.learning_mode) !== JSON.stringify(previous.learning_mode)
      if (modeChanged) {
        gate.value = 'private'
        previous.learning_mode = current.learning_mode
      }
      if (modeChanged || refresh || !workspace.value) {
        const data = await api.workspace()
        if (request !== version || check !== latestCheck) return
        if (data.account_id !== previous.account.id) {
          clear()
          return
        }
        workspace.value = data
      }
      gate.value = 'open'
    } catch (err) {
      if (request !== version || check !== latestCheck) return
      if (status(err) !== 401) {
        gate.value = 'private'
        error.value = explain(err)
        return
      }
      clear()
      error.value = '会话已过期，请重新登录。'
    }
  }

  async function enter(credentials?: { username: string; password: string }) {
    clear()
    const request = version
    busy.value = true
    try {
      const current = credentials
        ? await api.login(credentials.username, credentials.password)
        : await api.session()
      if (request !== version) return
      session.value = current
      const data = await api.workspace()
      if (request !== version) return
      if (data.account_id !== current.account.id) {
        clear()
        error.value = '登录账号已变化，请刷新页面。'
        return
      }
      workspace.value = data
    } catch (err) {
      if (request !== version) return
      const expired = status(err) === 401
      const authorized = !!session.value
      if (expired) clear()
      if (expired && !credentials && !authorized) return
      if (!expired && (!credentials || authorized)) gate.value = 'private'
      error.value = explain(err)
    } finally {
      if (request === version) busy.value = false
    }
  }

  async function logout() {
    const token = session.value?.csrf_token
    if (!token || busy.value || locked.value) return false
    if (beforeLogout.size) {
      const owner = version
      busy.value = true
      try {
        for (const guard of [...beforeLogout]) {
          if (!(await guard()) || owner !== version || locked.value) return false
        }
      } finally {
        if (owner === version) busy.value = false
      }
    }
    const free = checkPracticeTabs()
    if (free) {
      const owner = version
      busy.value = true
      try {
        const ready = await free
        if (owner !== version || locked.value) return false
        if (!ready && !window.confirm('其他窗口还有练习未保存。取消退出可先回到该窗口保留草稿。仍要退出并放弃未保存的输入吗？')) return false
      } finally {
        if (owner === version) busy.value = false
      }
    }
    clear()
    const request = version
    busy.value = true
    try {
      await api.logout(token)
    } catch (err) {
      if (request === version && status(err) !== 401) {
        error.value = '未能确认退出，请刷新页面核对登录状态。'
      }
    } finally {
      if (request === version) busy.value = false
    }
    return request === version
  }

  return { session, workspace, error, busy, locked, concealed, enter, logout, onBeforeLogout, revalidate }
})
