import { isAxiosError } from 'axios'
import { computed, onMounted, onScopeDispose, ref, watch, type Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { explain } from './api'
import { DiscoveryChanged, discoveryApi, type Discovery, type Idea } from './discovery'
import { useAccount } from './store'

// The server owns the revision. A draft is one slot, never silently replaced by browsing.
export function useDiscoveryDraft(api: ReturnType<typeof discoveryApi>, idea: Ref<Idea>, state: Ref<Discovery | undefined>) {
  const account = useAccount()
  const token = account.session!.csrf_token
  const owned = ref(false)
  const saved = ref('')
  const saving = ref(false)
  const problem = ref('')
  const stale = ref(false)
  const committing = ref(false)
  const dirty = computed(() => owned.value && saved.value !== JSON.stringify(idea.value))
  let active = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let pending: Promise<void> | null = null
  const valid = () => active && account.session?.csrf_token === token
  function failed(e: unknown) {
    if (!valid()) return
    const code = isAxiosError(e) ? e.response?.data?.error?.code : undefined
    if (code === 'FEATURE_DISABLED') {
      if (state.value) state.value.writable = false
      stale.value = true
      problem.value = '当前仅可查看，未保存此次更改。请先保留需要的文字，再重新读取。'
      return
    }
    stale.value = e instanceof DiscoveryChanged || code === 'VERSION_MISMATCH'
    problem.value = stale.value ? '另一窗口已更新探索内容。请先保留需要的文字，再重新读取。' : explain(e)
  }
  async function save() {
    while (valid() && dirty.value && state.value?.writable && !stale.value && !account.locked) {
      const content = JSON.stringify(idea.value)
      const result = await api.patch(state.value.version, { draft: JSON.parse(content) })
      if (!valid()) return
      state.value = result
      saved.value = content
    }
  }
  async function flush() {
    clearTimeout(timer)
    if (!valid() || stale.value) return false
    if (!pending && !dirty.value) return true
    try {
      saving.value = true
      problem.value = ''
      pending ??= save().finally(() => { pending = null })
      await pending
      return !dirty.value && valid()
    } catch (e) {
      failed(e)
      return false
    } finally { saving.value = false }
  }
  function schedule() {
    clearTimeout(timer)
    if (dirty.value && !problem.value && !account.locked) timer = setTimeout(() => void flush(), 450)
  }
  watch(() => [JSON.stringify(idea.value), account.locked], schedule)
  function claim(restored = false) {
    stale.value = false
    problem.value = ''
    owned.value = true
    saved.value = restored ? JSON.stringify(idea.value) : ''
    schedule()
  }
  function release() {
    clearTimeout(timer)
    owned.value = false
    saved.value = ''
    problem.value = ''
    stale.value = false
  }
  async function patch(change: Partial<Pick<Discovery,'favorites'|'draft'|'dismissed'>>) {
    if (!state.value?.writable || !(await flush())) return false
    try {
      const updated = await api.patch(state.value.version, change)
      if (!valid()) return false
      state.value = updated
      return true
    } catch (err) { failed(err); return false }
  }
  function guard() {
    if (!account.session) return true
    if (committing.value) return false
    return !dirty.value || flush()
  }
  function warn(e: BeforeUnloadEvent) {
    if (!dirty.value && !committing.value) return
    e.preventDefault()
    e.returnValue = true
  }
  const unregister = account.onBeforeLogout(async () => guard())
  onBeforeRouteLeave(guard)
  onBeforeRouteUpdate(guard)
  onMounted(() => window.addEventListener('beforeunload', warn))
  onScopeDispose(() => {
    active = false
    unregister()
    clearTimeout(timer)
    window.removeEventListener('beforeunload', warn)
  })
  return { claim, release, owned, flush, patch, dirty, saving, problem, stale, committing, valid }
}
