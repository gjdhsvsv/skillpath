import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api, explain, status, type Session, type Workspace } from './api'

export const useAccount = defineStore('account', () => {
  const session = ref<Session | null>(null)
  const workspace = ref<Workspace | null>(null)
  const error = ref('')
  const busy = ref(false)
  let version = 0

  function clear() {
    version++
    session.value = null
    workspace.value = null
    error.value = ''
    busy.value = false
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
      error.value = explain(err)
    } finally {
      if (request === version) busy.value = false
    }
  }

  async function logout() {
    const token = session.value?.csrf_token
    clear()
    if (!token) return
    const request = version
    busy.value = true
    try {
      await api.logout(token)
    } catch (err) {
      if (request !== version || status(err) === 401) return
      error.value = '未能确认退出，请刷新页面核对登录状态。'
    } finally {
      if (request === version) busy.value = false
    }
  }

  return { session, workspace, error, busy, enter, logout }
})
