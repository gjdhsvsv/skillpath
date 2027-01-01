import { computed, onScopeDispose, ref, watch, type Ref } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { explain, status } from './api'
import { MONTHLY, type Domain, type Draft, type Form, type GoalSuggestion, type learning } from './learning'
import { useAccount } from './store'

function presetRank(id: string) {
  if (id === 'python-basics') return 0
  return id === MONTHLY ? 1 : 2
}

export function useGoalPresets(form: Form, domain: Ref<Domain | undefined>) {
  const presets = computed(() => [...(domain.value?.presets ?? [])].sort(
    (a, b) => presetRank(a.id) - presetRank(b.id),
  ))
  const preset = computed(() => presets.value.find(item => item.id === form.template_id))
  const startingPoints = computed(() => {
    const current = preset.value
    if (!current || !domain.value || form.target_topic_ids.length) return []
    // Legacy monthly packs only supplied starting_points. Other presets need their own scope.
    return domain.value.starting_points.filter(point =>
      current.topic_ids?.includes(point.id) ?? (current.id === MONTHLY))
  })

  function filterKnown() {
    const known = form.known_topic_ids.filter(id => startingPoints.value.some(point => point.id === id))
    if (known.length !== form.known_topic_ids.length) {
      form.known_topic_ids = known
      form.selected_resources = {}
    }
  }

  function changeMode(mode: Form['mode'], id = presets.value[0]?.id) {
    const unbind = mode === 'manual' && form.mode === 'preset' && form.description.trim()
    form.analysis_id = null
    form.mode = mode
    form.domain_id = 'python'
    form.target_topic_ids = []
    form.required_level = 'applied'
    form.template_id = mode === 'preset' ? id : null
    if (!unbind) {
      form.title = preset.value?.title ?? ''
      form.criteria = preset.value?.criteria ?? ''
    }
    form.selected_resources = {}
    filterKnown()
  }

  function editSuggestion(suggestion: GoalSuggestion) {
    const id = suggestion.source === 'local' ? suggestion.goal.template_id : null
    if (id && presets.value.some(item => item.id === id)) changeMode('preset', id)
    else changeMode('manual')
    form.analysis_id = suggestion.source === 'ai' ? suggestion.goal.analysis_id : null
    form.title = suggestion.goal.title
    form.criteria = suggestion.goal.criteria ?? ''
  }

  function restore() {
    form.template_id = form.mode === 'preset' ? form.template_id ?? MONTHLY : null
    if (form.template_id && !preset.value) {
      // Keep the edited text if this installation no longer has the original preset.
      form.mode = 'manual'
      form.template_id = null
      form.selected_resources = {}
    } else if (preset.value && form.target_topic_ids.length) {
      form.target_topic_ids = []
      form.selected_resources = {}
    }
    filterKnown()
  }
  return { presets, preset, startingPoints, changeMode, editSuggestion, restore }
}

/** Serialize saves so the next keystrokes always use the previous response's ETag. */
export function useGoalDraft(api: ReturnType<typeof learning>, form: Form, newDraftKey?: string) {
  const route = useRoute()
  const router = useRouter()
  const account = useAccount()
  const owner = account.session
  const existing = route.query.draft
  const key = typeof existing === 'string' ? existing : newDraftKey ?? crypto.randomUUID()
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

  async function open(restore?: () => void) {
    if (existing !== undefined) {
      if (typeof existing !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(existing)) {
        throw new Error('无效草稿')
      }
      const restored = await api.draft(key)
      draft.value = restored.draft
      tag = restored.tag
      // Drafts from before template_id belong to the monthly preset, regardless of the new default.
      Object.assign(form, { template_id: null }, restored.draft.content)
      restore?.()
      message.value = form.mode === restored.draft.content.mode ? '草稿已恢复' : '原预设未安装，已保留草稿供手动填写'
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
    // A missing preset may have reopened as manual. Sync the source mode before preview, never just on open.
    if (required && draft.value && draft.value.content.mode !== form.mode) saved = ''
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
