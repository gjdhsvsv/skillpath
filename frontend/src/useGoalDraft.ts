import { onScopeDispose, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { explain, status } from './api'
import type { Draft, Form, learning } from './learning'
import { useAccount } from './store'

/** Serialize saves so the next keystrokes always use the previous response's ETag. */
export function useGoalDraft(api: ReturnType<typeof learning>, form: Form) {
  const route = useRoute()
  const router = useRouter()
  const account = useAccount()
  const owner = account.session
  const existing = route.query.draft
  const key = typeof existing === 'string' ? existing : crypto.randomUUID()
  const draft = ref<Draft>()
  const message = ref('')
  const conflict = ref(false)
  const error = ref('')
  let tag = '*'
  let saved = ''
  let active = false
  let leaving = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let pending: Promise<void> | undefined

  async function open() {
    if (existing !== undefined) {
      if (typeof existing !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(existing)) {
        throw new Error('无效草稿')
      }
      const restored = await api.draft(key)
      draft.value = restored.draft
      tag = restored.tag
      Object.assign(form, restored.draft.content)
      message.value = '草稿已恢复'
    }
    saved = JSON.stringify(form)
    active = true
  }

  async function save() {
    while (active && account.session === owner && !account.locked) {
      const content = JSON.stringify(form)
      if (content === saved && draft.value) return
      message.value = '正在保存…'
      const result = await api.save(key, JSON.parse(content), tag)
      tag = result.tag
      saved = content
      draft.value = result.draft
      message.value = '草稿已保存'
      if (active && account.session === owner && !account.locked && !leaving && !route.query.draft) {
        await router.replace({ query: { draft: key } })
      }
    }
  }

  async function flush(required = false): Promise<boolean> {
    clearTimeout(timer)
    if (!active) return true
    if (conflict.value || account.locked || account.session !== owner) return false
    if (!pending && saved === JSON.stringify(form) && (!required || draft.value)) return true
    try {
      error.value = ''
      pending ??= save().finally(() => { pending = undefined })
      await pending
      return account.session === owner && !account.locked
    } catch (err) {
      message.value = '更改未保存'
      conflict.value = status(err) === 412 || status(err) === 409
      error.value = explain(err)
      return false
    }
  }

  function scheduleSave() {
    clearTimeout(timer)
    if (!active || conflict.value || account.locked || account.session !== owner) return
    message.value = '等待保存…'
    timer = setTimeout(() => void flush(), 550)
  }
  watch(form, scheduleSave, { flush: 'sync' })
  watch(() => account.locked, (locked) => {
    if (locked) clearTimeout(timer)
    else if (saved !== JSON.stringify(form)) scheduleSave()
  })

  function close() {
    active = false
    unregister()
    clearTimeout(timer)
    message.value = ''
  }

  async function discard() {
    clearTimeout(timer)
    if (pending) await pending
    if (draft.value) await api.discard(key, tag)
    close()
  }

  async function prepareLeave() {
    if (!active || account.session !== owner) return true
    if (account.locked || leaving) return false
    leaving = true
    try {
      if (await flush()) return true
      if (account.locked || account.session !== owner) return false
      return window.confirm('当前更改未保存。确定要放弃未保存的更改并离开吗？取消可继续编辑。')
    } finally {
      leaving = false
    }
  }
  const unregister = account.onBeforeLogout(prepareLeave)
  // A later session check can still cancel navigation. Only unmount closes the editor.
  onBeforeRouteLeave(prepareLeave)
  onScopeDispose(close)
  return { draft, message, error, conflict, open, flush, discard, close }
}
