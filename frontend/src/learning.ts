import { isAxiosError } from 'axios'
import { client, type Result, type Workspace } from './api'

export interface TopicOption { id: string; name: string; description: string }
export const MONTHLY = 'excel-monthly'
export interface Preset { id: string; title: string; criteria: string; topic_ids?: string[] }
export interface Domain {
  defaults?: { foundation?: string; preferred_language?: 'en' | 'zh-CN'; media_types?: string[]; session_min?: number; free_only?: boolean }
  id: string
  title: string
  topics: TopicOption[]
  presets: Preset[]
  starting_points: TopicOption[]
}
export type GoalKind = 'course' | 'skill' | 'project'
export type GoalState = 'pending' | 'active' | 'paused' | 'completed' | 'archived'
export interface Options {
  chart_sample?: 'monthly'
  focus_only?: boolean
  media_types?: string[]
  excluded_media_types: string[]
  target_topic_ids: string[]
  required_level: 'understood' | 'applied'
  reuse_confirmed: boolean
  known_topic_ids: string[]
  language: 'any' | 'zh-CN' | 'en'
  preferred_language: 'zh-CN' | 'en' | null
  free_only: boolean
  session_min: number | null
  selected_resources: Record<string, string>
}
export interface Form extends Options {
  kind: GoalKind
  domain_id: string
  priority: number
  experience: string
  mode: 'preset' | 'manual' | 'sentence'
  template_id?: string | null
  analysis_id: string | null
  title: string
  criteria: string
  description: string
  deadline: string | null
}
export interface DraftLabel { code: string; alias: string | null; etag: string }
export interface DraftBrief { key: string; saved_at: string; label?: DraftLabel }
export interface Draft extends DraftBrief {
  content: Form
  source_ref: { kind: 'goal_draft'; id: string }
  source_version: number
}
export interface Candidate {
  analysis_id: string
  title: string
  criteria: string | null
  missing: string[]
}
type GoalAnalysis = { analysis_id: string } & (
  { candidate: Omit<Candidate, 'analysis_id'> } | { status: 'pending' }
)
export interface Consents {
  provider_name: string
  model: string | null
  available: boolean
  review_available: boolean
  auth_rev: number
  ai_enabled: boolean
  items: [
    { purpose: 'goal_parse'; category: 'goal_draft'; allowed: boolean },
    { purpose: 'difficulty_review'; category: 'difficulty'; allowed: boolean },
  ]
}
interface GoalInfo {
  kind: GoalKind
  domain_id: string
  priority: number
  experience: string
  title: string
  criteria: string
  template_id: string | null
  deadline: string | null
  options: Options
}
export interface Goal extends GoalInfo {
  id: string
  version: number
  state: GoalState
  has_route?: boolean
}
interface ResourcePick { resource_id: string; title: string; reason: string }
export interface Step {
  task_id?: string
  node_id?: string | null
  state?: 'pending' | 'completed' | 'skipped' | 'review'
  topic_id: string
  title: string
  minutes: number
  device: string
  completion_rule: string
  reason: string
  material: { item_id: string; title: string; resource_title: string; url: string | null; location?: string | null; language: string; kind?: string | null } | null
}
interface Stage {
  ordinal: number
  title: string
  milestone: string
  steps: Step[]
}
export interface PreviewStage extends Stage {
  primary: ResourcePick | null
  alternatives: ResourcePick[]
  skipped: string[]
  gaps: string[]
}
export interface Preview {
  goal: GoalInfo
  plan: { stages: PreviewStage[]; gaps: string[] } | null
  missing: string[]
  input_revision: number | null
}
export type GoalSuggestion =
  | { source: 'local'; goal: Pick<GoalInfo, 'template_id' | 'title' | 'criteria'> }
  | { source: 'ai'; goal: Candidate }

export interface Route {
  goal_id: string
  stages: (Stage & { primary_title: string | null })[]
}

export function completedPractice(goals: (Workspace['goals'][number] & { template_id?: string | null })[]) {
  const active = goals.filter(goal => goal.state === 'active')
  if (!active.length || active.some(goal => !goal.task_count || goal.completed_count !== goal.task_count)) return
  const single = active.length === 1 ? active[0] : undefined
  return {
    goals: active,
    monthly: active.every(goal => goal.template_id === MONTHLY),
    lookupGoalId: single && !single.is_sample && single.template_id === undefined ? single.id : undefined,
  }
}

export async function listDrafts(cursor?: string, labels = false) {
  return (await client.get<Result<DraftBrief[]> & { meta: { next_cursor: string | null } }>(
    '/drafts', { params: { kind: 'goal', cursor, ...(labels ? { with_labels:true } : {}) } },
  )).data
}

export function optionsOf(form: Options): Options {
  return {
    ...(form.focus_only ? { focus_only: true } : {}),
    target_topic_ids: form.target_topic_ids,
    required_level: form.required_level,
    reuse_confirmed: form.reuse_confirmed,
    media_types: form.media_types ?? [],
    excluded_media_types: form.excluded_media_types ?? [],
    known_topic_ids: form.known_topic_ids,
    language: form.language,
    preferred_language: form.preferred_language,
    free_only: form.free_only,
    session_min: form.session_min || null,
    selected_resources: form.selected_resources,
  }
}

function templateOf(form: Form) {
  if (form.mode === 'preset') return form.template_id ?? MONTHLY
  // Explicit null prevents the server from binding edited or AI-proposed text by title.
  if (form.mode === 'manual' && (form.analysis_id || form.description.trim())) return null
  return undefined
}

export function requestWriter(token: string, baseURL?: '/api/v2') {
  const csrf = { 'X-CSRF-Token': token }
  // Reuse a key only for the same command when the response was lost.
  const requests = new Map<string, { input: string; key: string }>()
  async function write<T>(method: 'put' | 'post' | 'delete' | 'patch', url: string, data?: object, tag?: string, savedKey?: string) {
    const version = tag === '*' ? { 'If-None-Match': '*' } : tag ? { 'If-Match': tag } : {}
    const input = JSON.stringify([method, data, tag])
    const prior = requests.get(url)
    const key = savedKey ?? (prior?.input === input ? prior.key : crypto.randomUUID())
    requests.set(url, { input, key })
    try {
      const response = await client.request<Result<T>>({
        ...(baseURL ? { baseURL } : {}),
        method, url, data, headers: {
          ...csrf, ...version, 'Idempotency-Key': key,
          ...(url === '/analyses' ? { Prefer: 'respond-async' } : {}),
        },
        timeout: url === '/analyses' ? 20000 : 10000,
      })
      requests.delete(url)
      return response
    } catch (err) {
      // Only a new, explicit click may retry a call confirmed never sent.
      if (url === '/analyses' && isAxiosError(err) && err.response) requests.delete(url)
      throw err
    }
  }
  return write
}

export function learning(token: string) {
  const csrf = { 'X-CSRF-Token': token }
  const write = requestWriter(token)
  async function read<T>(path: string) {
    return (await client.get<Result<T>>(path)).data.data
  }
  async function preview(path: string, data: object) {
    return (await client.post<Result<Preview>>(path, data, { headers: csrf })).data.data
  }
  return {
    domains: () => read<Domain[]>('/domains'),
    goal: (id: string) => read<Goal>(`/goals/${id}`),
    route: (id: string) => read<Route>(`/goals/${id}/route`),
    async draft(key: string) {
      const res = await client.get<Result<Draft>>('/drafts/goal/' + key)
      return { draft: res.data.data, tag: String(res.headers.etag) }
    },
    async save(key: string, content: Form, tag: string) {
      const res = await write<Draft>('put', '/drafts/goal/' + key, {
        content: { ...content, template_id: templateOf(content) }, base_version: null,
      }, tag)
      return { draft: res.data.data, tag: String(res.headers.etag) }
    },
    discard: (key: string, tag: string) => write('delete', '/drafts/goal/' + key, undefined, tag),
    preview(form: Form) {
      return preview('/goal-previews', {
        ...optionsOf(form), deadline: form.deadline || null, kind: form.kind,
        priority: form.priority, experience: form.experience, domain_id: form.domain_id,
        title: form.title.trim() || undefined, criteria: form.criteria.trim() || undefined,
        description: form.mode === 'sentence' ? form.description.trim() : undefined,
        template_id: templateOf(form),
      })
    },
    async create(info: GoalInfo, draft: Draft) {
      const { options, ...fields } = info
      const res = await write<Goal>('post', '/goals', {
        ...fields, ...options, source_ref: draft.source_ref, source_version: draft.source_version,
        analysis_id: draft.content.analysis_id,
      })
      return res.data.data
    },
    previewSaved: (goal: Goal, options: Options) => preview(
      `/goals/${goal.id}/route-previews`, { ...options, goal_version: goal.version },
    ),
    async confirm(id: string, revision: number, options: Options) {
      const res = await write<Route>('post', `/goals/${id}/routes`, {
        ...options, input_revision: revision,
      })
      return res.data.data
    },
    async consents() {
      const res = await client.get<Result<Consents>>('/me/consents')
      return { value: res.data.data, tag: String(res.headers.etag) }
    },
    async permit(enabled: boolean, allowed: boolean, tag: string, purpose: 'goal_parse' | 'difficulty_review' = 'goal_parse') {
      const category = purpose === 'goal_parse' ? 'goal_draft' : 'difficulty'
      const res = await client.put<Result<Consents>>('/me/consents', {
        ai_enabled: enabled, items: [{ purpose, category, allowed }],
      }, { headers: { ...csrf, 'If-Match': tag } })
      return { value: res.data.data, tag: String(res.headers.etag) }
    },
    async analyse(draft: Pick<Draft, 'source_ref' | 'source_version'>, consentTag: string, current: () => boolean) {
      const res = await write<GoalAnalysis>('post', '/analyses', {
        purpose: 'goal_parse', source_ref: draft.source_ref, source_version: draft.source_version,
      }, consentTag)
      const { analysis_id } = res.data.data
      let result = res.data.data
      // Poll only the existing call. Never repeat a chargeable POST on a timeout.
      for (let i = 0; i < 20 && !('candidate' in result) && current(); i++) {
        await new Promise(resolve => setTimeout(resolve, 1000))
        if (!current()) return
        const next = await client.get<Result<GoalAnalysis>>('/analyses/' + encodeURIComponent(analysis_id), { headers: csrf })
        result = next.data.data
        if (result.analysis_id !== analysis_id) return
      }
      if (current() && 'candidate' in result) return { ...result.candidate, analysis_id }
    },
  }
}
