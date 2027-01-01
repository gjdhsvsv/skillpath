import { computed } from 'vue'
import { defineStore } from 'pinia'
import { isAxiosError } from 'axios'
import { client, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'
import { sameTask, startBody, useStudy, type Attempt, type Entry, type Target } from './study'

// The same server snapshot moves between the lesson, the top strip and the closing dialog.
// Mounting a second view must not reset elapsed seconds or store activity in browser storage.
const observed = new WeakMap<Attempt, number>()
export function timerAge(session: Attempt, now = Date.now()) {
  if (!observed.has(session)) observed.set(session, now)
  return Math.max(0, Math.floor((now - observed.get(session)!) / 1000))
}

export function timerParts(s: Attempt, live: string | undefined, tick = 0) {
  const running = s.state === 'running'
  const verified = s.elapsed_sec - (running ? s.segment_sec : 0)
  const segment = s.segment_sec + (running ? tick : 0)
  const recheck = running ? live !== s.id + s.segment_started_at || segment > 14400 : segment > 0
  return { running, recheck, verified, segment, display: verified + (recheck ? 0 : segment) }
}

export function timerBody(
  session: Attempt, parts: ReturnType<typeof timerParts>,
  segment: number | null, extra: number | null, override?: number | null,
) {
  const base = { version: session.version, intent: 'record_only', lesson_timer: true }
  const valid = (n: number | null): n is number =>
    n !== null && Number.isInteger(n) && n >= 0 && n <= 86400
  if (override !== undefined) {
    return valid(override) ? { ...base, duration_mode: 'corrected', duration_sec: override } : null
  }
  if (!parts.recheck && extra === 0) return { ...base, duration_mode: 'measured' }
  if (!valid(extra)) return null
  if (parts.recheck && (!valid(segment) || segment > parts.segment)) return null
  const actual = parts.recheck ? segment! : parts.segment
  if (parts.verified + actual + extra > 86400) return null
  return {
    ...base, duration_mode: 'corrected', additional_sec: extra,
    ...(parts.running || parts.recheck ? { segment_sec: actual } : {}),
  }
}

// One writer per login, shared by the inline tool, the global strip and the goal dialog.
// A failed write keeps its request key even if the learner changes views before retrying.
export const useLessonTimer = defineStore('lessonTimer', () => {
  const account = useAccount()
  const flow = useStudy()
  const finish = computed(() => requestWriter(account.session?.csrf_token ?? '', '/api/v2'))
  const writable = computed(() => flow.lesson &&
    account.session?.learning_mode?.features.includes('record_only') === true)

  function accept(s: Attempt, live: boolean) {
    if (!flow.study) return
    const sessions = flow.study.sessions.filter(item => item.id !== s.id)
    if (s.state === 'running' || s.state === 'paused') {
      sessions.unshift(s)
      flow.selected = s.id
    }
    flow.study.sessions = sessions
    if (live && s.state === 'running') flow.mark(s)
    else if (flow.live?.startsWith(s.id)) flow.live = undefined
  }

  async function start(target: Target, owner: string) {
    const existing = flow.study?.sessions.find(s => sameTask(s, target))
    if (existing) {
      if (existing.state === 'paused' && !existing.segment_sec && existing.material) {
        await move(existing, 'resume', owner)
      }
      return
    }
    const response = await flow.api.write<Attempt>('post', '/study-sessions', {
      ...startBody(target), lesson_timer: true,
    })
    if (owner === account.session?.csrf_token) accept(response.data.data, response.status === 201)
  }

  async function move(
    s: Attempt, action: 'pause' | 'resume' | 'hold' | 'abandon', owner: string, segment?: number,
  ) {
    const response = await flow.api.write<Attempt>('post', '/study-sessions/' + s.id + '/transitions', {
      action, version: s.version, lesson_timer: true, segment_sec: segment,
    })
    if (owner === account.session?.csrf_token) {
      accept(response.data.data, action === 'resume' && !response.headers['idempotency-replayed'])
    }
    return response.data.data
  }

  async function save(s: Attempt, body: object, owner: string) {
    const response = await finish.value<Entry>('post', '/study-sessions/' + s.id + '/finish', body)
    if (owner !== account.session?.csrf_token) return
    const record = response.data.data
    accept({ ...s, state: 'settled', record_id: record.id }, false)
    flow.recordRevision++
    return record
  }

  // Refresh just the timers on a concurrent edit. Never replace a written note or
  // unload an unrelated lesson on a failed timing request.
  async function conflict(error: unknown, owner: string) {
    if (!isAxiosError(error)) return
    const problem = error.response?.data?.error
    if (problem?.details?.missing === 'segment_sec' || problem?.code === 'VALIDATION_FAILED') {
      flow.live = undefined
    }
    if (error.response?.status !== 409 || problem?.code === 'FEATURE_DISABLED') return
    const result = await client.get<Result<{ items: Attempt[] }>>('/study-sessions')
    if (owner === account.session?.csrf_token && flow.study) flow.study.sessions = result.data.data.items
  }

  return { writable, start, move, save, conflict }
})
