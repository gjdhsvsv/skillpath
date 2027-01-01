import { isAxiosError } from 'axios'
import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { useRouter } from 'vue-router'
import { client, explain, type Result } from './api'
import { requestWriter, type Step } from './learning'
import { useAccount } from './store'

export interface Target {
  task_id: string
  goal_ids?: string[]
  material?: { item_id: string } | null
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
  blocking_goal_ids?: string[]
}
// A restored pause can have a frozen, uncredited segment awaiting confirmation.
export function needsTimerAction(session: Attempt) {
  return session.state === 'running' || (session.state === 'paused' && session.segment_sec > 0)
}
export type Outcome = 'completed' | 'partial' | 'unfinished'
export const outcomes = { completed: '已完成', partial: '部分完成', unfinished: '未完成' }
export const outcomeLabel = (result: Outcome | null) => result === null ? '只记录' : outcomes[result]

export function useActivityMode() {
  const account = useAccount()
  const recordOnly = computed(() => account.session?.learning_mode?.member === true)
  const paused = computed(() => recordOnly.value &&
    !account.session?.learning_mode?.features.includes('record_only'))
  return { recordOnly, paused }
}

export interface RecordEntry extends Omit<Target, 'task_id'> {
  id: string
  etag: string
  task_id: string | null
  session_id: string | null
  source: 'session' | 'manual' | 'journal'
  goal_ids: string[]
  topic_ids: string[]
  item_id: string | null
  goal_count: number
  result: Outcome | null
  duration_sec: number | null
  duration_mode: 'measured' | 'corrected' | 'estimated'
  position: string | null
  remaining_min: number | null
  local_day: string
  scope_kind: 'task' | 'step'
  note: string | null
  feeling: string | null
}
// A confirmed session always has an actual duration and a task, including a short step.
export interface Entry extends RecordEntry {
  source: 'session'
  task_id: string
  duration_sec: number
}
export type Category = 'knowledge' | 'environment' | 'practice' | 'prerequisite' | 'resource' |
  'time' | 'condition' | 'motivation' | 'other'
export interface ReportDetails {
  id: string
  job_id: string | null
  source_version: number
  task_id: string | null
  title: string
  category: Category
  categories: Category[]
  topic_id: string | null
  item_id: string | null
  item_title: string | null
  actions: { action: string | null; result: string | null; created_at: string }[]
  resolution: string | null
  advice_rejected: boolean
  description: string
  advice: string | null
  reviewed: boolean
  state: 'open' | 'resolved'
  etag: string
  session_id: string | null
  record_id: string | null
}
export interface Difficulty extends ReportDetails {
  task_id: string
  session_id: string
}
export interface Study {
  today?: { task_id: string; title: string; start_min: number | null; scheduled: boolean; completed: boolean }[]
  week_start: string
  record_count: number
  duration_sec: number
  tasks: Activity[]
  sessions: Attempt[]
  difficulties: ReportDetails[]
}
export interface Feedback {
  category: Difficulty['category']
  categories?: Category[]
  description: string
  review_auth_rev: number
  session_id?: string
  record_id?: string
}

export function reportRequest(body: Feedback, previous?: { body: Feedback; key: string }) {
  const prior = previous?.body
  if (!previous || !prior || body.category !== prior.category || body.description !== prior.description ||
    JSON.stringify(body.categories) !== JSON.stringify(prior.categories) ||
    body.session_id !== prior.session_id || body.record_id !== prior.record_id) {
    return { body, key: crypto.randomUUID() }
  }
  // A retry can narrow permission but can never upgrade a local report to an external one.
  return prior.review_auth_rev === body.review_auth_rev
    ? previous : { key: previous.key, body: { ...prior, review_auth_rev: 0 } }
}

export function duration(sec: number | null) {
  if (sec === null) return '时长未知'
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
    ...(target.material ? { item_id: target.material.item_id } : {}),
  }
}

export function studyApi(token: string) {
  const write = requestWriter(token)
  return {
    write,
    async list<T>(path: string, params?: object) {
      return (await client.get<Result<{items: T[]}>>(path, { params })).data.data.items
    },
    async link(d: ReportDetails, record: RecordEntry) {
      return (await write<ReportDetails>('patch', '/difficulties/' + d.id, { record_id: record.id }, d.etag)).data.data
    },
  }
}

// Keep proof that this page started the running segment only in memory.
// A refresh or a different tab must ask the learner how long they actually studied.
export const useStudy = defineStore('study', () => {
  const account = useAccount()
  const router = useRouter()
  const study = computed(() => account.workspace?.study)
  const lesson = computed(() => account.session?.learning_mode?.features.includes('lesson_v2') === true)
  const lessonChoice = ref<{ target: Target; goals: string[] }>()
  const inlineTimer = ref<string>()
  const timerMessage = ref('')
  const api = computed(() => studyApi(account.session?.csrf_token ?? ''))
  const busy = ref(false)
  const message = ref('')
  const reviewRevision = ref(0)
  const switchTo = ref<Target>()
  const selected = ref<string>()
  const feedbackFor = ref<string>()
  const live = ref<string>()
  const opened = ref(0)
  const recordRevision = ref(0)
  // A paused session can return after another task. Never persist its private text in the browser.
  const sessionNotes = ref<Record<string, string>>({})
  const feedbackDrafts = ref<Record<string, {
    version: number; position: string; result?: Outcome; feeling: string; remaining: number | ''
    mode: Entry['duration_mode']; actual: number | null
  }>>({})
  const reporting = ref<Record<string, boolean>>({})
  const unsent = ref<Record<string, { body: Feedback; key: string }>>({})
  const active = computed(() => study.value?.sessions.find(s => s.id === feedbackFor.value) ??
    study.value?.sessions.find(needsTimerAction) ??
    study.value?.sessions.find(s => s.id === selected.value) ?? study.value?.sessions[0])
  function mark(session: Attempt) {
    live.value = session.state === 'running' ? session.id + session.segment_started_at : undefined
    selected.value = session.id
  }
  watch(() => account.session?.csrf_token, () => {
    switchTo.value = selected.value = live.value = feedbackFor.value = undefined
    busy.value = false
    message.value = ''
    lessonChoice.value = undefined
    inlineTimer.value = undefined
    timerMessage.value = ''
    reviewRevision.value++
    sessionNotes.value = {}
    feedbackDrafts.value = {}
    reporting.value = {}
    unsent.value = {}
  }, { flush: 'sync' })

  async function report(input: Feedback) {
    const id = input.session_id ?? input.record_id!
    if (reporting.value[id]) throw new Error('正在保存这条困难。')
    const { body, key } = reportRequest(input, unsent.value[id])
    const token = account.session?.csrf_token
    // Keep the same key and submission state if the editor is remounted mid-request.
    reporting.value[id] = true
    unsent.value[id] = { body, key }
    try {
      const response = await api.value.write<ReportDetails>('post', '/difficulties', body, undefined, key)
      if (token === account.session?.csrf_token) delete unsent.value[id]
      return response.data.data
    } finally {
      if (token === account.session?.csrf_token) delete reporting.value[id]
    }
  }

  // A paused timer can still have an unsaved feedback form in any view.
  function focusFeedback() {
    if (!feedbackFor.value || feedbackFor.value !== active.value?.id) return false
    opened.value++
    return true
  }

  async function open(target: Target) {
    if (busy.value || !account.session || focusFeedback()) return
    if (lesson.value) {
      // Legacy launch buttons ask to study. Only an explicit timer control starts the clock.
      const here = router.currentRoute.value
      const goals = target.goal_ids ?? study.value?.tasks.find(item => sameTask(item, target))?.goal_ids ?? []
      const scope = here.params.goalId ?? here.params.id ?? here.query.goal_id ?? here.query.id
      const goal = typeof scope === 'string' && goals.includes(scope) ? scope : goals.length === 1 ? goals[0] : null
      lessonChoice.value = undefined
      if (goal && !target.recommendation_id && !target.stop_at) {
        await router.push({ path: '/goals/' + goal + '/learn', query: { task: target.task_id } })
      } else {
        lessonChoice.value = { target, goals: target.recommendation_id || target.stop_at ? [] : goals }
      }
      return
    }
    busy.value = true
    message.value = ''
    const token = account.session.csrf_token
    try {
      if (active.value && needsTimerAction(active.value) && !sameTask(active.value, target)) {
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
    opened.value++
    if (router.currentRoute.value.path !== '/workspace') await router.push('/workspace')
    else await account.revalidate(true)
    window.scrollTo(0, 0)
  }
  return { study, api, busy, active, selected, live, feedbackFor, focusFeedback, opened, recordRevision, switchTo, mark, open, message, sessionNotes, feedbackDrafts, unsent, reporting, report, reviewRevision,
    lesson, lessonChoice, inlineTimer, timerMessage }
})
