import axios from 'axios'
import type { Study } from './study'
import type { Step } from './learning'

export interface LearningMode {
  member: boolean
  features: string[]
}

export interface Session {
  account: { id: string; username: string; role: 'learner' | 'admin' }
  csrf_token: string
  learning_mode?: LearningMode
}

export interface Workspace {
  account_id: string
  study: Study
  starter?: Step['material']
  demo_videos?: boolean
  goals: {
    id: string
    title: string
    criteria: string
    state: 'pending' | 'active'
    version: number
    is_sample: boolean
    task_count: number
    completed_count: number
  }[]
  recent: {
    title: string
    local_day: string
    duration_sec: number | null
    goal_count: number
  } | null
}

export interface Result<T> {
  data: T
  trace_id: string
}

export const client = axios.create({
  baseURL: '/api/v1', timeout: 10000,
  headers: { 'X-SkillPath-Compatibility': '2' },
})

// The authenticated API is the only source of pilot membership. A missing or
// malformed list of grants cannot turn a member into a legacy writable account.
function checkedSession(session: Session): Session {
  const mode = session.learning_mode
  if (mode == null) return session
  if (mode.member !== true) return { ...session, learning_mode: undefined }
  if (Array.isArray(mode.features) && mode.features.every(f => typeof f === 'string')) return session
  return { ...session, learning_mode: { member: true, features: [] } }
}

export const api = {
  async session() {
    return checkedSession((await client.get<Result<Session>>('/auth/session')).data.data)
  },
  async login(username: string, password: string) {
    return checkedSession((await client.post<Result<Session>>('/auth/session', { username, password }, {
      headers: { 'X-SkillPath-Client': 'web' },
    })).data.data)
  },
  async logout(token: string) {
    await client.delete('/auth/session', { headers: { 'X-CSRF-Token': token } })
  },
  async workspace() {
    return (await client.get<Result<Workspace>>('/workspace')).data.data
  },
}

export function status(err: unknown): number | undefined {
  return axios.isAxiosError(err) ? err.response?.status : undefined
}

export function explain(err: unknown) {
  if (axios.isAxiosError(err)) {
    const message = err.response?.data?.error?.message
    if (typeof message === 'string') return message
  }
  return '暂时连不上学习服务，请检查本机服务后重试。'
}
