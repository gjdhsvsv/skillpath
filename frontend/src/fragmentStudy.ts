import { computed, onScopeDispose, ref } from 'vue'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

export type Device = 'phone' | 'computer'
export interface FragmentCard {
  node_id: string; goal_id: string; task_id: string | null
  title: string; goal_title: string; topic_id: string
  device: 'computer' | 'any'; current_step: boolean; has_memo: boolean
  scope_kind: 'example' | 'task' | 'step'
  estimate_source: 'example' | 'initial' | 'user' | 'step'
  estimated_min: number; estimate_tag?: string
  example?: string; reason: string; stop_at: string
  material?: { title: string; resource_title: string; language: string }
}
export type Results = { items: FragmentCard[]; gaps: string[] }
export const cardKey = (card: FragmentCard) => card.node_id + ':' + card.scope_kind

export function validTime(text: string) {
  const n = Number(text)
  return Number.isInteger(n) && n >= 1 && n <= 1440 ? n : null
}

export function useFragments() {
  const account = useAccount()
  const token = account.session!.csrf_token
  const write = requestWriter(token)
  const record = requestWriter(token, '/api/v2')
  const selected = ref<Device>()
  const minutes = ref<number | null>(null)
  const custom = ref('')
  const issue = ref('')
  const loading = ref(false)
  const saving = ref(false)
  const results = ref<Results>()
  const showAll = ref(false)
  const shown = computed(() => {
    const items = results.value?.items || []
    if (showAll.value || items.length < 4) return items
    // Keep both a short option and a full chapter in reach on the desktop.
    const first = items.slice(0,3)
    const short = items.find(i => i.scope_kind === 'step')
    if (short && !first.includes(short)) first[2] = short
    return first
  })
  const memos = ref<Record<string,string>>({})
  const notes = ref<Record<string,string>>({})
  const pendingMemo = ref('')
  const recorded = ref(new Set<string>())
  const expired = ref(new Set<string>())
  const origins = new Map<string,string>()
  let revision = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  const valid = (seq:number) => seq === revision && account.session?.csrf_token === token
  onScopeDispose(() => { revision++; clearTimeout(timer) })

  async function request(seq: number) {
    if (!selected.value || !minutes.value || !valid(seq)) return
    loading.value = true
    try {
      const result = await write<Results>('post','/recommendations',{
        scene: 'fragment', short_view: true, device: selected.value, available_min: minutes.value,
      })
      if (valid(seq)) results.value = result.data.data
    } catch (err) {
      if (valid(seq)) issue.value = explain(err)
    } finally { if (valid(seq)) loading.value = false }
  }

  function refresh(delay = false) {
    clearTimeout(timer)
    const seq = ++revision
    results.value = undefined
    loading.value = showAll.value = false
    memos.value = {}
    notes.value = {}
    pendingMemo.value = issue.value = ''
    if (custom.value && !minutes.value) {
      issue.value = '请填写 1 到 1440 之间的整数分钟。'
      return
    }
    if (!selected.value || !minutes.value) return
    if (delay) timer = setTimeout(() => void request(seq), 330)
    else return request(seq)
  }
  function device(value: Device) {
    if (saving.value) return
    selected.value = value
    return refresh()
  }
  function duration(value: number) {
    if (saving.value) return
    custom.value = ''
    minutes.value = validTime(String(value))
    return refresh()
  }
  function enter(value: string) {
    if (saving.value) return
    custom.value = value
    minutes.value = validTime(value)
    return refresh(true)
  }

  async function memo(card: FragmentCard) {
    const key = cardKey(card)
    if (memos.value[key]) { delete memos.value[key]; return }
    if (pendingMemo.value) return
    const seq = revision
    pendingMemo.value = key
    try {
      const path = '/goals/' + card.goal_id + '/route/nodes/' + card.node_id + '/memo'
      const res = await client.get<Result<{text:string} | null>>(path, { baseURL:'/api/v2' })
      if (valid(seq)) memos.value[key] = res.data.data?.text || '这一步还没有备忘。'
    } catch (err) {
      if (valid(seq)) memos.value[key] = explain(err)
    } finally {
      if (valid(seq)) pendingMemo.value = ''
    }
  }

  async function save(card: FragmentCard) {
    const tag = card.estimate_tag
    if (!tag || !card.task_id || card.scope_kind !== 'step' || saving.value || recorded.value.has(tag)
      || expired.value.has(tag) || !results.value?.items.includes(card) || !selected.value || !minutes.value) return
    const seq = revision
    const origin = origins.get(tag) || crypto.randomUUID()
    origins.set(tag, origin)
    saving.value = true
    notes.value[tag] = ''
    try {
      const res = await record<{ duration_sec: number }>('post','/fragment-activities',{
        goal_id:card.goal_id, node_id:card.node_id, task_id:card.task_id,
        device:selected.value, available_min:minutes.value, estimate_tag:tag, origin_key:origin,
      })
      if (valid(seq)) {
        recorded.value.add(tag)
        notes.value[tag] = '已按估时记录 ' + res.data.data.duration_sec / 60 + ' 分钟。原任务和学习位置没有改变。'
      }
    } catch (err) {
      if (!valid(seq)) return
      if (status(err) === 409 || status(err) === 404) expired.value.add(tag)
      notes.value[tag] = explain(err)
    } finally { saving.value = false }
  }
  return { selected, minutes, custom, issue, loading, saving, results, showAll, shown, memos, notes,
    pendingMemo, recorded, expired, refresh, device, duration, enter, memo, save }
}
