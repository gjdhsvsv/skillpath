import { computed, onScopeDispose, ref, shallowRef, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

export type DraftKind = 'journal' | 'note' | 'calendar' | 'outcome'
export interface WorkingBrief {
  kind: DraftKind
  key: string
  saved_at: string
  version: number
  base_version: number | null
}
export interface WorkingDraft<T> extends WorkingBrief {
  id: string
  etag: string
  content: T
}

export async function listWorkingDrafts(kind?: DraftKind, cursor?: string) {
  const account = useAccount()
  const token = account.session?.csrf_token
  if (!token) throw new Error('请重新登录。')
  const response = await client.get<Result<WorkingBrief[]> & { meta: { next_cursor: string | null } }>(
    '/working-drafts', { params: { kind, cursor }, headers: { 'X-CSRF-Token': token } },
  )
  if (token !== account.session?.csrf_token) throw new Error('登录已变化。')
  return response.data
}

// Load on entry or when the selected week changes. Consumers decide when to restore the copy.
// Save with the version of the original object, then discard only after the formal write succeeds.
export function useWorkingDraft<T extends object>(
  kind: MaybeRefOrGetter<DraftKind>, key: MaybeRefOrGetter<string>,
) {
  const account = useAccount()
  const owner = computed(() => account.session?.csrf_token)
  const path = computed(() => '/working-drafts/' + toValue(kind) + '/' + encodeURIComponent(toValue(key)))
  const draft = shallowRef<WorkingDraft<T> | null>(null)
  const conflict = shallowRef<WorkingDraft<T> | null>(null)
  const busy = ref(false)
  const error = ref('')
  const source = computed(() => draft.value ? { key: draft.value.key, etag: draft.value.etag } : undefined)
  let writer = requestWriter(owner.value ?? '')
  let generation = 0

  function reset() {
    generation++
    writer = requestWriter(owner.value ?? '')
    draft.value = conflict.value = null
    busy.value = false
    error.value = ''
  }
  watch([owner, path], reset, { flush: 'sync' })
  onScopeDispose(reset)

  async function read() {
    try {
      const response = await client.get<Result<WorkingDraft<T>>>(path.value, {
        headers: { 'X-CSRF-Token': owner.value },
      })
      return response.data.data
    } catch (err) {
      if (status(err) === 404) return null
      throw err
    }
  }

  async function run<R>(operation: () => Promise<R>, fallback: R): Promise<R> {
    if (!owner.value || busy.value) return fallback
    const current = generation
    busy.value = true
    error.value = ''
    try {
      const result = await operation()
      return current === generation ? result : fallback
    } catch (err) {
      if (current !== generation) return fallback
      error.value = explain(err)
      if (status(err) === 412 || status(err) === 409) {
        try {
          const latest = await read()
          if (current === generation) {
            conflict.value = latest
            if (!latest) error.value = '这份草稿已被提交或放弃，请先核对正式内容。'
          }
        } catch { /* Keep the original error and the editor contents. */ }
      }
      return fallback
    } finally {
      if (current === generation) busy.value = false
    }
  }

  async function load() {
    const current = generation
    return run(async () => {
      const saved = await read()
      if (current === generation) {
        draft.value = saved
        conflict.value = null
      }
      return saved
    }, null)
  }

  async function save(content: T, baseVersion: number | null = null) {
    const current = generation
    return run(async () => {
      const response = await writer<WorkingDraft<T>>('put', path.value,
        { content, base_version: baseVersion }, draft.value?.etag ?? '*')
      if (current === generation) {
        draft.value = response.data.data
        conflict.value = null
      }
      return response.data.data
    }, null)
  }

  async function discard() {
    const saved = draft.value
    if (!saved) return false
    const current = generation
    return run(async () => {
      await writer('delete', path.value, undefined, saved.etag)
      if (current === generation) draft.value = conflict.value = null
      return true
    }, false)
  }

  return { draft, source, busy, error, conflict, load, save, discard, reset }
}
