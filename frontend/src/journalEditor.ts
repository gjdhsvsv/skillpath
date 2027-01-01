import { computed, onMounted, onScopeDispose, ref, watch, type Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useWorkingDraft, type DraftKind } from './journalDraft'
import { useAccount } from './store'

// One instance per open editor. Keep the last acknowledged snapshot apart from the form.
export function useJournalEditor<T extends object>(
  kind: DraftKind, form: Ref<T>, key: string | undefined, base: number | null, recover = false,
  baseEtag?: string,
) {
  const account = useAccount()
  const owner = account.session
  const work = useWorkingDraft<T & { base_etag?: string }>(kind, key ?? crypto.randomUUID())
  const baseline = JSON.stringify(form.value)
  const acknowledged = ref(baseline)
  const ready = ref(!key)
  const awaiting = ref(false)
  const stale = computed(() => {
    const copy = work.draft.value
    return !!copy && (copy.base_version !== base ||
      (baseEtag !== undefined && copy.content.base_etag !== baseEtag))
  })
  const changed = computed(() => acknowledged.value !== JSON.stringify(form.value))
  const blocked = computed(() => !ready.value || awaiting.value || !!work.conflict.value || stale.value)
  const pending = ref(false)
  let active = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let saving: Promise<boolean> | undefined

  function restore() {
    const copy = work.draft.value
    if (!copy || stale.value) return
    // Working drafts accept arbitrary JSON objects. Check this editor's shape before replacing any text.
    const initial = JSON.parse(baseline) as Record<string, unknown>
    for (const [field, value] of Object.entries(copy.content)) {
      if (field === 'base_etag' && baseEtag !== undefined) continue
      const compatible = Array.isArray(initial[field])
        ? Array.isArray(value) && value.every(v => typeof v === 'string')
        : typeof value === 'string' || (field === 'goal_id' && value === null)
      if (!Object.hasOwn(initial, field) || !compatible) {
        work.error.value = '草稿格式与当前编辑器不一致，请展开查看并保留需要的文字。'
        return
      }
      initial[field] = value
    }
    form.value = JSON.parse(JSON.stringify(initial))
    acknowledged.value = JSON.stringify(form.value)
    awaiting.value = false
  }
  async function open() {
    ready.value = false
    const saved = await work.load()
    if (!active || owner !== account.session || work.error.value) return
    ready.value = true
    awaiting.value = !!saved
    if (saved && recover && !changed.value) restore()
  }

  async function persist(required: boolean) {
    if (!active || owner !== account.session || blocked.value || account.locked) return false
    while (changed.value || (required && !work.draft.value)) {
      const content = JSON.stringify(form.value)
      const snapshot = JSON.parse(content)
      if (baseEtag !== undefined) snapshot.base_etag = baseEtag
      if (!await work.save(snapshot, base) || !active || owner !== account.session) return false
      acknowledged.value = content
    }
    return true
  }
  async function flush(required = false) {
    clearTimeout(timer)
    if (saving && !await saving) return false
    if (!required && !changed.value) return true
    if (!saving) {
      pending.value = true
      saving = persist(required).finally(() => { saving = undefined; pending.value = false })
    }
    return saving
  }
  function schedule() {
    clearTimeout(timer)
    if (active && !blocked.value && !account.locked && changed.value) {
      timer = setTimeout(() => void flush(), 650)
    }
  }
  watch(form, schedule, { deep: true })
  watch(() => account.locked, schedule)
  async function discard() {
    clearTimeout(timer)
    if (saving) await saving
    if (!active || (work.draft.value && !await work.discard())) return false
    form.value = JSON.parse(baseline)
    acknowledged.value = baseline
    awaiting.value = false
    return true
  }
  async function leave() {
    if (!active || owner !== account.session || !changed.value || await flush()) return true
    return window.confirm('更改尚未上传。仍要离开吗？只能找回上一次保存成功的内容。')
  }
  function warn(event: BeforeUnloadEvent) {
    if (!active || !changed.value) return
    event.preventDefault()
    event.returnValue = true
  }
  function done() {
    active = false
    clearTimeout(timer)
    unregister()
    window.removeEventListener('beforeunload', warn)
  }
  const unregister = account.onBeforeLogout(leave)
  onBeforeRouteLeave(leave)
  onBeforeRouteUpdate((to, from) => to.query.goal_id === from.query.goal_id || leave())
  onMounted(() => {
    window.addEventListener('beforeunload', warn)
    if (key) void open()
  })
  onScopeDispose(done)
  return { ...work, ready, awaiting, pending, stale, changed, blocked, restore, open, flush, discard, leave, done }
}
