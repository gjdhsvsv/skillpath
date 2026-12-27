import { isAxiosError } from 'axios'
import { client, type Result } from './api'

export interface Domain {
  id: string
  presets: { id: string; title: string; criteria: string }[]
  starting_points: { id: string; name: string; description: string }[]
}
export interface Options {
  known_topic_ids: string[]
  language: 'any' | 'zh-CN' | 'en'
  preferred_language: 'zh-CN' | 'en' | null
  free_only: boolean
  session_min: number | null
  selected_resources: Record<string, string>
}
export interface Form extends Options {
  mode: 'preset' | 'manual' | 'sentence'
  analysis_id: string | null
  title: string
  criteria: string
  description: string
  deadline: string | null
}
export interface DraftBrief { key: string; saved_at: string }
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
  title: string
  criteria: string
  template_id: string | null
  deadline: string | null
  options: Options
}
export interface Goal extends GoalInfo {
  id: string
  version: number
  state: 'pending' | 'active'
}
interface Pick { resource_id: string; title: string; reason: string }
export interface Step {
  task_id?: string
  state?: 'pending' | 'completed'
  topic_id: string
  title: string
  minutes: number
  device: string
  completion_rule: string
  reason: string
  material: { title: string; resource_title: string; url: string; language: string } | null
}
interface Stage {
  ordinal: number
  title: string
  milestone: string
  steps: Step[]
}
export interface PreviewStage extends Stage {
  primary: Pick | null
  alternatives: Pick[]
  skipped: string[]
  gaps: string[]
}
export interface Preview {
  goal: GoalInfo
  plan: { stages: PreviewStage[]; gaps: string[] } | null
  missing: string[]
  input_revision: number | null
}
export interface Route {
  goal_id: string
  stages: (Stage & { primary_title: string | null })[]
}

export async function listDrafts(cursor?: string) {
  return (await client.get<Result<DraftBrief[]> & { meta: { next_cursor: string | null } }>(
    '/drafts', { params: { kind: 'goal', cursor } },
  )).data
}

export function optionsOf(form: Options): Options {
  return {
    known_topic_ids: form.known_topic_ids,
    language: form.language,
    preferred_language: form.preferred_language,
    free_only: form.free_only,
    session_min: form.session_min || null,
    selected_resources: form.selected_resources,
  }
}

export function requestWriter(token: string) {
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
        method, url, data, headers: { ...csrf, ...version, 'Idempotency-Key': key },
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
    domain: async () => (await read<Domain[]>('/domains'))[0],
    goal: (id: string) => read<Goal>(`/goals/${id}`),
    route: (id: string) => read<Route>(`/goals/${id}/route`),
    async draft(key: string) {
      const res = await client.get<Result<Draft>>('/drafts/goal/' + key)
      return { draft: res.data.data, tag: String(res.headers.etag) }
    },
    async save(key: string, content: Form, tag: string) {
      const res = await write<Draft>('put', '/drafts/goal/' + key, { content, base_version: null }, tag)
      return { draft: res.data.data, tag: String(res.headers.etag) }
    },
    discard: (key: string, tag: string) => write('delete', '/drafts/goal/' + key, undefined, tag),
    preview(form: Form, template: string) {
      return preview('/goal-previews', {
        ...optionsOf(form), deadline: form.deadline || null,
        title: form.title.trim() || undefined, criteria: form.criteria.trim() || undefined,
        description: form.mode === 'sentence' ? form.description.trim() : undefined,
        template_id: form.mode === 'preset' ? template : undefined,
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
    async analyse(draft: Draft) {
      const res = await write<{ analysis_id: string; candidate: Omit<Candidate, 'analysis_id'> }>('post', '/analyses', {
        purpose: 'goal_parse', source_ref: draft.source_ref, source_version: draft.source_version,
      })
      const { candidate, analysis_id } = res.data.data
      return { ...candidate, analysis_id }
    },
  }
}
