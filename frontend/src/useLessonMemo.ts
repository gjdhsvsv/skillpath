import { computed, onScopeDispose, ref, watch } from 'vue'
import { isAxiosError } from 'axios'
import { client, explain, type Result } from './api'
import { memoCache, type MemoDraft } from './lessonMemoDraft'
import { useAccount } from './store'

export interface LessonNote {
  id: string | null
  goal_id: string
  node_id: string
  version: number
  text: string
  writable: boolean
  created_at: string | null
  updated_at: string | null
}

export function useLessonMemo(goal: string, node: string, saved: (note: LessonNote) => void) {
  const account = useAccount()
  const owner = account.session!
  const token = owner.csrf_token
  const cache = memoCache(owner.account.id, goal, node, token)
  const url = '/goals/' + goal + '/route/nodes/' + node + '/memo'
  const csrf = { 'X-CSRF-Token': token }
  const current = ref<LessonNote>()
  const value = ref('')
  const draft = ref<MemoDraft>()
  const conflict = ref(false)
  const recovered = ref(false)
  const issue = ref('')
  const saving = ref(false)
  const loading = ref(false)
  const cached = ref(false)
  const memoryOnly = ref(false)
  const acknowledged = ref(false)
  const dirty = computed(() => !!draft.value)
  const writable = computed(() => {
    const flags = account.session?.learning_mode?.features
    return !!(current.value?.writable && flags?.includes('lesson_v2') && flags.includes('resume_v2'))
  })
  let active = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let sending: Promise<boolean> | undefined
  const valid = () => active && token === account.session?.csrf_token &&
    owner.account.id === account.session.account.id

  function clearDraft() {
    clearTimeout(timer)
    cache.clear()
    draft.value = undefined
    cached.value = memoryOnly.value = recovered.value = conflict.value = false
    issue.value = ''
  }

  async function retain(next: MemoDraft) {
    draft.value = next
    cached.value = false
    const persisted = await cache.save(next)
    if (!valid() || persisted === undefined || draft.value?.request !== next.request) return
    cached.value = persisted
    memoryOnly.value = !persisted
  }

  function newDraft(note: LessonNote): MemoDraft {
    return { note_id: note.id, version: note.version, text: value.value, request: crypto.randomUUID() }
  }

  function accept(note: LessonNote) {
    current.value = note
    value.value = note.text
    clearDraft()
  }

  async function read() {
    const response = await client.get<Result<LessonNote>>(url, { baseURL: '/api/v2', headers: csrf })
    const note = response.data.data
    if (!valid() || note.goal_id !== goal || note.node_id !== node) throw new Error('Memo scope changed')
    return note
  }

  async function open() {
    if (!valid() || loading.value || dirty.value) return
    loading.value = true
    issue.value = ''
    try {
      // Check visibility before showing any cached text, including after a purge.
      const note = await read()
      const local = await cache.read()
      if (!valid()) return
      if (local && local.text !== note.text) {
        if (local.note_id && local.note_id !== note.id) {
          accept(note)
          issue.value = '原笔记已移除或更换，已清除本页旧副本。'
          return
        }
        current.value = note
        value.value = local.text
        recovered.value = true
        conflict.value = local.version !== note.version || local.note_id !== note.id
        cached.value = true
        draft.value = local
      } else accept(note)
    } catch (err) {
      if (valid()) issue.value = explain(err)
    } finally {
      loading.value = false
    }
  }

  const text = computed({
    get: () => value.value,
    set: (next: string) => {
      if (!current.value || !valid() || !writable.value) return
      clearTimeout(timer)
      value.value = next
      acknowledged.value = false
      if (!sending && !issue.value && !conflict.value && next === current.value.text) {
        clearDraft()
        return
      }
      if (conflict.value && draft.value) {
        void retain({ ...draft.value, text: next, request: crypto.randomUUID() })
        return
      }
      void retain(newDraft(current.value))
      if (!recovered.value && !issue.value && !sending && next.trim()) {
        timer = setTimeout(() => void flush(), 900)
      }
    },
  })

  async function persist() {
    while (draft.value) {
      if (!valid() || !writable.value || conflict.value || account.locked) return false
      if (!value.value.trim()) {
        issue.value = '备忘不能留空。删除已保存的笔记请前往数据管理。'
        return false
      }
      const { request, ...body } = draft.value
      issue.value = ''
      try {
        const response = await client.put<Result<LessonNote>>(url, body, {
          baseURL: '/api/v2', headers: { ...csrf, 'Idempotency-Key': request },
        })
        const note = response.data.data
        if (!valid() || note.goal_id !== goal || note.node_id !== node) return false
        current.value = note
        if (value.value === note.text) {
          accept(note)
          acknowledged.value = true
        } else {
          // An edit made during the request belongs to the newly saved version.
          void retain(newDraft(note))
        }
        saved(note)
      } catch (err) {
        if (!valid()) return false
        if (isAxiosError(err) && err.response?.data?.error?.code === 'SOURCE_CHANGED') {
          try {
            const latest = await read()
            if (latest.text === value.value) {
              accept(latest)
              acknowledged.value = true
              saved(latest)
              return true
            }
            current.value = latest
            conflict.value = true
            return false
          } catch { /* No authoritative copy yet. Retry with the original key. */ }
        }
        issue.value = '尚未保存。' + explain(err)
        return false
      }
    }
    return true
  }

  function flush(confirmRecovery = false): Promise<boolean> {
    clearTimeout(timer)
    if (sending) return sending
    if (!dirty.value) return Promise.resolve(true)
    if (recovered.value && !confirmRecovery) return Promise.resolve(false)
    recovered.value = false
    saving.value = true
    sending = persist().finally(() => {
      saving.value = false
      sending = undefined
    })
    return sending
  }

  function reconcile() {
    if (!conflict.value || !current.value || !writable.value || !valid()) return
    if (draft.value?.note_id && draft.value.note_id !== current.value.id) return
    conflict.value = false
    recovered.value = true
    void retain(newDraft(current.value))
  }

  function discard() {
    if (!current.value || saving.value) return
    accept(current.value)
    acknowledged.value = false
    void open()
  }

  watch(() => account.session?.csrf_token, () => {
    if (!valid()) {
      clearDraft()
      current.value = undefined
      value.value = ''
    }
  }, { flush: 'sync' })
  onScopeDispose(() => {
    active = false
    clearTimeout(timer)
  })
  return {
    text, current, draft, dirty, loading, saving, writable, conflict, issue, recovered,
    acknowledged, cached, memoryOnly, open, flush, reconcile, discard,
  }
}
