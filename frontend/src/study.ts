import { isAxiosError } from 'axios'
import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { useRouter } from 'vue-router'
import { client, explain, type Result } from './api'
import { requestWriter, type Step } from './learning'
import { useAccount } from './store'

export interface Target {
  task_id: string
  recommendation_id?: string | null
  stop_at?: string | null
  title: string
}
interface Content extends Target {
  position: string | null
  material: Step['material']
  completion_rule: string
  estimated_min: number | null
  scope_kind: 'task' | 'step'
}
export interface Activity extends Content {
  goal_ids: string[]
  topic_id: string
  reason: string
  device: 'computer' | 'any'
  estimate_source: 'unknown' | 'user' | 'initial' | 'step' | 'position'
}
export interface Attempt extends Content {
  id: string
  state: 'running' | 'paused' | 'abandoned' | 'settled'
  version: number
  started_at: string
  segment_started_at: string | null
  segment_sec: number
  elapsed_sec: number
  record_id: string | null
}
export type Outcome = 'completed' | 'partial' | 'unfinished'
export const outcomes = { completed: '已完成', partial: '部分完成', unfinished: '未完成' }
export interface Entry extends Target {
  id: string
  etag: string
  session_id: string | null
  goal_count: number
  result: Outcome
  duration_sec: number
  duration_mode: 'measured' | 'corrected' | 'estimated'
  position: string | null
  remaining_min: number | null
  local_day: string
  scope_kind: 'task' | 'step'
  note: string | null
  feeling: string | null
}
export interface Difficulty {
  id: string
  job_id: string | null
  source_version: number
  task_id: string
  title: string
  category: 'knowledge' | 'environment'
  description: string
  advice: string | null
  reviewed: boolean
  state: 'open' | 'resolved'
  etag: string
  session_id: string
  record_id: string | null
}
export interface Study {
  week_start: string
  record_count: number
  duration_sec: number
  tasks: Activity[]
  sessions: Attempt[]
  difficulties: Difficulty[]
}
export interface Feedback {
  category: Difficulty['category']
  description: string
  review_auth_rev: number
  session_id?: string
  record_id?: string
}

export function reportRequest(body: Feedback, previous?: { body: Feedback; key: string }) {
  const prior = previous?.body
  if (!previous || !prior || body.category !== prior.category || body.description !== prior.description ||
    body.session_id !== prior.session_id || body.record_id !== prior.record_id) {
    return { body, key: crypto.randomUUID() }
  }
  // A retry can narrow permission but can never upgrade a local report to an external one.
  return prior.review_auth_rev === body.review_auth_rev
    ? previous : { key: previous.key, body: { ...prior, review_auth_rev: 0 } }
}

export function duration(sec: number) {
  const mins = Math.floor(sec / 60)
  return (mins ? mins + ' 分钟' : '') + (sec % 60 || !mins ? (mins ? ' ' : '') + sec % 60 + ' 秒' : '')
}

export function timer(sec: number) {
  const fields = [Math.floor(sec / 60) % 60, sec % 60]
  if (sec >= 3600) fields.unshift(Math.floor(sec / 3600))
  return fields.map(n => String(n).padStart(2, '0')).join(':')
}

export const sameTask = (a: Target, b: Target) =>
  a.task_id === b.task_id && (a.recommendation_id ?? null) === (b.recommendation_id ?? null)

export function startBody(target: Target) {
  return {
    ...(target.recommendation_id ? { recommendation_id: target.recommendation_id } : { task_id: target.task_id }),
    ...(target.stop_at ? { stop_at: target.stop_at } : {}),
  }
}

export function studyApi(token: string) {
  const write = requestWriter(token)
  return {
    write,
    async list<T>(path: string, params?: object) {
      return (await client.get<Result<{items: T[]}>>(path, { params })).data.data.items
    },
    async link(d: Difficulty, record: Entry) {
      return (await write<Difficulty>('patch', '/difficulties/' + d.id, { record_id: record.id }, d.etag)).data.data
    },
  }
}

// Keep proof that this page started the running segment only in memory.
// A refresh or a different tab must ask the learner how long they actually studied.
export const useStudy = defineStore('study', () => {
  const account = useAccount()
  const router = useRouter()
  const study = computed(() => account.workspace?.study)
  const api = computed(() => studyApi(account.session?.csrf_token ?? ''))
  const busy = ref(false)
  const message = ref('')
  const reviewRevision = ref(0)
  const switchTo = ref<Target>()
  const selected = ref<string>()
  const live = ref<string>()
  const unsent = ref<Record<string, { body: Feedback; key: string }>>({})
  const active = computed(() => study.value?.sessions.find(s => s.state === 'running') ??
    study.value?.sessions.find(s => s.id === selected.value) ?? study.value?.sessions[0])
  function mark(session: Attempt) {
    live.value = session.state === 'running' ? session.id + session.segment_started_at : undefined
    selected.value = session.id
  }
  watch(() => account.session?.csrf_token, () => {
    switchTo.value = selected.value = live.value = undefined
    busy.value = false
    message.value = ''
    reviewRevision.value++
    unsent.value = {}
  }, { flush: 'sync' })

  async function report(input: Feedback) {
    const id = input.session_id ?? input.record_id!
    const { body, key } = reportRequest(input, unsent.value[id])
    const token = account.session?.csrf_token
    try {
      const response = await api.value.write<Difficulty>('post', '/difficulties', body, undefined, key)
      if (token === account.session?.csrf_token) delete unsent.value[id]
      return response.data.data
    } catch (err) {
      if (token && token === account.session?.csrf_token) unsent.value[id] = { body, key }
      throw err
    }
  }

  async function open(target: Target) {
    if (busy.value || !account.session) return
    busy.value = true
    message.value = ''
    const token = account.session.csrf_token
    try {
      if (active.value?.state === 'running' && !sameTask(active.value, target)) {
        switchTo.value = target
      } else {
        const response = await api.value.write<Attempt>('post', '/study-sessions', startBody(target))
        if (token !== account.session?.csrf_token) return
        const session = response.data.data
        selected.value = session.id
        if (response.status === 201) mark(session)
        switchTo.value = undefined
      }
    } catch (err) {
      if (token !== account.session?.csrf_token) return
      if (isAxiosError(err) && err.response?.data?.error?.code === 'SESSION_RUNNING') switchTo.value = target
      else {
        message.value = explain(err)
        return
      }
    } finally {
      if (token === account.session?.csrf_token) busy.value = false
    }
    if (router.currentRoute.value.path !== '/workspace') await router.push('/workspace')
    else await account.revalidate(true)
    window.scrollTo(0, 0)
  }
  return { study, api, busy, active, selected, live, switchTo, mark, open, message, unsent, report, reviewRevision }
})
