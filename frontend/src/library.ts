import { ref } from 'vue'
import { client, explain, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

export const kinds = {
  course: '课程', video: '视频', book: '教材', document: '文档',
  project: '实践项目', tutorial: '教程', reference: '参考文档',
}
export type Kind = keyof typeof kinds
export const locators: Record<Kind, string> = {
  course: '第 2 章 · 第 3 节', video: '第 2 集 05:30', book: '第 38–42 页',
  document: '第三章 · 读取表格', project: '第 3 步 · 核对金额',
  tutorial: '第 1 节 · 安装', reference: '第二节 · 参数说明',
}
export const states = { published: '可用', preview: '待核对', withdrawn: '已下架' }
export type Topics = Record<string, string>
export interface Context {
  topics: Topics
  goals: { id: string; title: string; state: string; version: number }[]
  stages: { goal_id: string; ordinal: number; title: string; resource_id: string | null }[]
  difficulties: { id: string; title: string | null; topic_id: string | null }[]
}
type Numeric = number | string | null
interface Metadata {
  author: string | null
  source: string | null
  audience: string | null
  language: string | null
  cost: Numeric
  currency: string | null
  difficulty: Numeric
  minutes: Numeric
}
interface Match { topic_id: string; coverage: 'concept' | 'practice'; guidance: string }
export interface Chapter {
  id?: string | null
  title: string
  location: string | null
  url: string | null
  minutes: Numeric
  device: 'any' | 'computer'
  topics: Match[]
}
export interface Draft {
  title: string
  kind: Kind
  url: string | null
  metadata: Metadata
  items: Chapter[]
}
export interface Summary extends Omit<Draft, 'items'> {
  id: string
  scope: 'private' | 'public'
  status: keyof typeof states
  version: number
  checked_on: string | null
  goal_ids: string[]
  used_goal_ids: string[]
  history: boolean
  topic_ids: string[]
  item_count: number
}
export interface Document extends Summary {
  etag: string
  items: (Chapter & { id: string; position: number; unmapped: string[]
    saved_position: string | null; position_etag: string; task_titles: string[] })[]
}
export interface History {
  versions: { version: number; title: string; items: Pick<Chapter,'id'|'title'|'location'>[] }[]
  records: { id: string; local_day: string; title: string; position: string | null; location: string | null }[]
  positions: { title: string; position: string }[]
  changes: { goal: string; old_title: string | null; new_title: string | null; start_title: string | null; reason: string | null }[]
}
export interface Impact {
  id: string; impact_etag: string; stages: number; sessions: number; difficulties: number; changes: number
  version: number; goals: number; route_goals: number; tasks: number; records: number
  open_sessions: number; positions: number; versions: number
}
export interface Page<T> { items: T[]; more: boolean }
export interface Review {
  id: string
  version: number
  operation: 'create' | 'update' | 'withdraw'
  state: 'pending' | 'published' | 'rejected'
  reason: string | null
  titles: string[]
  target?: Document
  items: Draft[]
  issues: string[]
  etag: string
  base_version: number | null
}
export interface Suggestion extends Omit<Chapter,'topics'> {
  position: number
  resource_id: string
  resource_title: string
  item_id: string
  topic_id: string
  guidance: string
  prerequisite?: boolean
  cost?: Numeric
  currency?: string | null
}
export interface Candidate {
  code: string
  title: string
  kind: Kind
  cost: Numeric
  currency: string | null
  language: string | null
  difficulty: Numeric
  personal: boolean
  status: keyof typeof states
  reason: string
  gaps: string[]
  chapters: Suggestion[]
  supplements: Suggestion[]
}
export interface Recommendations {
  items: Candidate[]
  current: Omit<Candidate,'reason'|'gaps'|'chapters'|'supplements'> | null
  remaining: number
  free_only: boolean
  language: string
  gaps: string[]
}
export interface Comparison extends Recommendations {
  input_revision: string
  suggested_start: string | null
  choices: (Suggestion & { focus_topic_ids: string[]; prerequisites: string[] })[]
  familiar: { item_id: string; position: number; topic_id: string }[]
  blocked: string[]
  uncovered: { title: string; previously_covered: boolean; supplement: Suggestion | null }[]
  requirements: { task_id: string; topic_id: string; old_item: string | null; title: string
    repair_shared: boolean; separate?: boolean; option_ids: string[]; schedule_warnings: Record<string, string>
    chapter: Suggestion | null; shared: boolean; shared_goals: string[]; busy: boolean; change: boolean }[]
}
export function emptyMaterial(): Draft {
  return {
    kind: 'book', title: '', url: null, items: [],
    metadata: { source: null, author: null, audience: null, language: null,
      cost: null, currency: null, minutes: null, difficulty: null },
  }
}

function numeric(value: Numeric) {
  return value === null || value === '' ? null : Number(value)
}

// The same allowlist is used when submitting a human correction or editing a personal copy.
export function material(draft: Draft): Draft {
  const m = draft.metadata
  return {
    title: draft.title.trim(), kind: draft.kind, url: draft.url?.trim() || null,
    metadata: {
      source: m.source?.trim() || null, author: m.author?.trim() || null, audience: m.audience?.trim() || null,
      language: m.language?.trim() || null, cost: numeric(m.cost), currency: m.currency?.trim().toUpperCase() || null,
      difficulty: numeric(m.difficulty), minutes: numeric(m.minutes),
    },
    items: draft.items.map(i => ({
      id: i.id || undefined, title: i.title.trim(), minutes: numeric(i.minutes),
      location: i.location?.trim() || null, url: i.url?.trim() || null, device: i.device,
      topics: i.topics.map(t => ({ topic_id: t.topic_id, coverage: t.coverage, guidance: t.guidance.trim() })),
    })),
  }
}

export function price(data: {cost?: Numeric; currency?: string | null}) {
  if (data.cost == null || data.cost === '') return '费用未注明'
  return Number(data.cost) === 0 ? '免费' : [data.cost, data.currency].filter(Boolean).join(' ')
}
export function describe(data: Pick<Metadata, 'language'|'currency'|'cost'|'difficulty'>) {
  return [data.language === 'zh-CN' ? '中文' : data.language === 'en' ? '英文' : data.language || '语言未注明',
    price(data), data.difficulty ? '难度 ' + data.difficulty + '/5' : '难度未注明'].join(' · ')
}

export function useLibrary() {
  const account = useAccount()
  const headers = { 'X-CSRF-Token': account.session!.csrf_token }
  const write = requestWriter(headers['X-CSRF-Token'])
  const busy = ref(false)
  const issue = ref('')
  const notice = ref('')
  async function perform(action: () => Promise<void>) {
    if (busy.value) return
    issue.value = notice.value = ''
    busy.value = true
    try { await action() }
    catch (err) { issue.value = explain(err) }
    finally { busy.value = false }
  }
  async function read<T>(path: string, params?: object): Promise<T> {
    return (await client.get<Result<T>>(path, { headers, params })).data.data
  }
  async function save<T>(path: string, body: object, tag?: string): Promise<T> {
    return (await write<T>(tag ? 'patch' : 'post', path, body, tag)).data.data
  }
  async function remove(impact: Impact, password: string) {
    // Never retain a password in the retry map.
    await client.post('/resources/' + impact.id + '/deletions',
      { version: impact.version, current_password: password, confirm: true },
      { headers: { ...headers, 'Idempotency-Key': crypto.randomUUID(), 'If-Match': impact.impact_etag } })
  }
  return { busy, issue, notice, perform, read, save, remove }
}
