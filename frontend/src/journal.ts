import { computed } from 'vue'
import { client, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'
import { duration, type Category, type RecordEntry, type Outcome } from './study'
export type { Category, ReportDetails, RecordEntry } from './study'

export const labels = {
  knowledge: '知识没弄懂', environment: '设备不方便', practice: '独立操作困难',
  prerequisite: '缺少前置基础', resource: '材料不合适', time: '时间不够',
  condition: '状态不佳', motivation: '缺少动力', other: '其他困难',
}
export const categoryKeys = Object.keys(labels) as Category[]
export interface Choice { id: string; title: string }
export interface Options {
  today: string
  goals: (Choice & { state: string })[]
  tasks: Choice[]
  topics: Choice[]
  materials: Choice[]
}
export interface ActivityForm {
  title: string
  local_day: string
  duration_sec: number | null
  topic_ids: string[]
  goal_ids: string[]
  task_id: string | null
  item_id: string | null
  position: string | null
  result: Outcome | null
}
export function activity(day: string, recordOnly = false): ActivityForm {
  return { title: '', local_day: day, duration_sec: null, topic_ids: [], goal_ids: [],
    task_id: null, item_id: null, position: null, result: recordOnly ? null : 'completed' }
}
export function activityBody(form: ActivityForm, recordOnly: boolean) {
  return recordOnly ? { ...form, intent: 'record_only', result: null } : { ...form }
}
export const timeLabel = duration
export const entryLabel = (r: RecordEntry) => [r.local_day, r.title, timeLabel(r.duration_sec)].join(' · ')
export const moment = (stamp: string) => new Date(stamp).toLocaleString('zh-CN', { hour12: false })
export const kinds = { journal: '日志', note: '笔记', summary: '自动摘要' }
export type WrittenKind = 'journal' | 'note'
export interface JournalSummary {
  id: string
  title: string | null
  local_day: string
  kind: keyof typeof kinds
  record_count: number
  version: number
}
export interface Journal extends JournalSummary {
  body: string
  record_ids: string[]
  source: string
  extraction_id: string | null
  etag: string
}
export interface Candidate {
  item_id: string
  title: string
  local_day: string | null
  duration_sec: number | null
  topic_ids: string[]
  evidence: string
  position: string | null
  difficulty: string | null
  category: Category | null
}
export interface Decision { item_id: string; decision: 'create' | 'link' | 'ignore'; record_id: string | null }
export interface Preview {
  extraction_id: string
  source_version: number
  service_job_id: string | null
  ability_hints: string[]
  items: Candidate[]
  decisions: Decision[]
}
export const artifactKinds = { project: '项目作品', exam: '考试', milestone: '阶段里程碑' }
export interface ArtifactFields {
  kind: keyof typeof artifactKinds
  title: string
  checklist?: string | null
  script_location?: string | null
  local_day: string
  description: string | null
  url: string | null
  origin: 'self' | 'reference'
  goal_id: string | null
  topic_ids: string[]
}
export interface Artifact extends ArtifactFields {
  id: string
  version: number
  goal_title: string | null
  archived: boolean
  etag: string
}
export const levels = { unknown: '未学习', learning: '学习中', struggling: '存在困难',
  understood: '基本理解', applied: '能够应用' }
export interface Stats {
  fact_rev: string
  start_day: string
  end_day: string
  duration_sec: number
  record_count: number
  unknown_count: number
  task_count: number
  completed_count: number
  needs_review_count: number
  outcome_count: number
  knowledge: Record<keyof typeof levels, number> & {
    needs_review: number; review_requested: number; evidence_count: number
  }
  days: { day: string; duration_sec: number; record_count: number }[]
  goals: (Choice & { state: string; task_count: number; completed_count: number; needs_review_count: number; skipped_count: number })[]
}
export function useJournalApi() {
  const account = useAccount()
  const writer = computed(() => requestWriter(account.session?.csrf_token ?? ''))
  const activityWriter = computed(() => requestWriter(account.session?.csrf_token ?? '', '/api/v2'))
  async function read<T>(url: string, params?: object): Promise<T> {
    const owner = account.session?.csrf_token
    if (!owner) throw new Error('请重新登录。')
    const response = await client.get<Result<T>>(url, { params, headers: { 'X-CSRF-Token': owner } })
    if (owner !== account.session?.csrf_token) throw new Error('登录已变化。')
    return response.data.data
  }
  async function write<T>(method: 'post' | 'patch' | 'delete', url: string, data?: object, etag?: string, v2 = false) {
    const owner = account.session?.csrf_token
    if (!owner) throw new Error('请重新登录。')
    const response = await (v2 ? activityWriter : writer).value<T>(method, url, data, etag)
    if (owner !== account.session?.csrf_token) throw new Error('登录已变化。')
    return response.data?.data
  }
  function record<T>(url: string, data: object) {
    return write<T>('post', url, data, undefined, true)
  }
  return { read, write, record }
}
