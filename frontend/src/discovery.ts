import { client, type Result } from './api'
import type { Domain, Goal, GoalKind, Options, Preview } from './learning'
import type { DiscoveryKind } from './discoverySamples'
import { optionsOf, requestWriter } from './learning'
import type { Profile } from './accounts'

export interface Example {
  id: string
  kind: DiscoveryKind
  label: string
  title: string
  outcome: string
}

export const cases: Example[] = [
  { id: 'excel-monthly', kind: 'append', label: '办公自动化', title: '把门店月报合成一张表', outcome: '两份 Excel，三笔销售，看看那 50 元去了哪里。' },
  { id: 'file-organize', kind: 'files', label: '文件整理', title: '批量去掉文件名里的编号', outcome: '先看五份副本，找出能安全改名的那一份。' },
  { id: 'python-basics', kind: 'basics', label: '基础入门', title: '用 Python 算一笔购物账', outcome: '改一下数量，看看第一行代码怎样得出总价。' },
  { id: 'sales-analysis', kind: 'analysis', label: '销售分析', title: '从销售明细里找出异常', outcome: '分清空值和零，核对每家店的销售额。' },
  { id: 'sales-chart', kind: 'chart', label: '绘图', title: '把销售额画成柱状图', outcome: '看出三家门店的差异，保留并列的结果。' },
  { id: 'python-fast', kind: 'fast', label: '快速上手', title: '处理一组格式不一的金额', outcome: '练习用字典和函数处理缺失值、错误和零。' },
  { id: 'case-match', kind: 'match', label: '按编号匹配', title: '按工号给花名册补一列', outcome: '两张表的顺序不同，先找到同一个人。' },
  { id: 'case-group', kind: 'group', label: '分组汇总', title: '按门店统计销售额', outcome: '五笔销售，汇总成每家店一行。' },
  { id: 'case-rename', kind: 'rename', label: '脚本排错', title: '为什么合计少了 50 元？', outcome: '从表头的差异入手，只处理眼下这一个问题。' },
]
export const findCase = (key?: string | null) => cases.find(c => c.id === key)
export const byKind = (kind: string) => cases.find(c => c.kind === kind)
export const firstThree = ['py.files', 'py.read', 'py.dict']
export type View = 'start' | 'uses' | 'choices' | 'sample' | 'plan' | 'presets' | 'saved'
export type Starting = 'default' | 'new' | 'simple' | 'read' | 'fix'
export interface Idea {
  phrase: string
  original: string
  tried: string[]
  source: string
  return_to: View
  title: string
  kind: GoalKind
  template_id: string | null
  criteria: string
  domain_id: string
  preferences: Options
  start: Starting
  // Draft-only overrides of the suggested start. A false value explicitly adds a step back.
  step_overrides?: Record<string, boolean>
  experience: string
  priority: number
  deadline: string | null
}
export interface Discovery {
  version: number
  dismissed: boolean
  favorites: string[]
  draft: Idea | null
  available_templates: string[]
  writable: boolean
}
export interface Intent {
  text: string
  kind: 'append'|'match'|'group'|'clarify'|'files'|'rename'|'python'|'preset'|'unknown'
  template_id: string | null
  related_template_id?: string | null
  available: boolean
}
export function initialIdea(defaults?: Domain['defaults']): Idea {
  return {
    phrase: '', original: '', tried: [], source: '', return_to: 'start', title: '',
    kind: 'skill', template_id: null, criteria: '', domain_id: 'python',
    preferences: {
      language: 'any', preferred_language: defaults?.preferred_language ?? null,
      free_only: defaults?.free_only ?? true, session_min: defaults?.session_min ?? null,
      excluded_media_types: [], media_types: [...(defaults?.media_types ?? [])], selected_resources: {},
      target_topic_ids: [], known_topic_ids: [], required_level: 'applied', reuse_confirmed: false,
    },
    start: 'default', experience: defaults?.foundation ?? '', priority: 3, deadline: null,
  }
}
export function savedIdea(g: Goal): Idea {
  return { ...initialIdea(), title: g.title, criteria: g.criteria, template_id: g.template_id, source: g.template_id ||
    (g.options.focus_only ? 'case-rename' : ''), kind: g.kind, preferences: structuredClone(JSON.parse(JSON.stringify(g.options))),
    domain_id: g.domain_id, priority: g.priority, deadline: g.deadline, experience: g.experience,
    start: g.options.focus_only ? 'fix' : g.template_id === 'excel-monthly' &&
      firstThree.every(id => g.options.known_topic_ids.includes(id)) ? 'read' : 'default' }
}
const strings = (value: unknown) => Array.isArray(value) && value.every(v => typeof v === 'string')
function validPreferences(p: Options) {
  return p && ['any','zh-CN','en'].includes(p.language)
    && (p.preferred_language === null || p.preferred_language === 'zh-CN' || p.preferred_language === 'en')
    && (p.session_min === null || (Number.isSafeInteger(p.session_min) && p.session_min > 0))
    && typeof p.free_only === 'boolean' && typeof p.reuse_confirmed === 'boolean'
    && (p.focus_only === undefined || typeof p.focus_only === 'boolean')
    && (p.required_level === 'understood' || p.required_level === 'applied')
    && strings(p.target_topic_ids) && strings(p.known_topic_ids) && strings(p.excluded_media_types)
    && (p.media_types === undefined || strings(p.media_types))
    && p.selected_resources && typeof p.selected_resources === 'object' && !Array.isArray(p.selected_resources)
    && Object.values(p.selected_resources).every(id => typeof id === 'string')
}
export function restoreIdea(draft: Idea | null): Idea | undefined {
  if (!draft || ![draft.phrase, draft.original, draft.title, draft.source, draft.criteria,
    draft.domain_id, draft.experience].every(v => typeof v === 'string')
    || !strings(draft.tried) || !['skill','project','course'].includes(draft.kind)
    || !['start','uses','choices','presets','saved'].includes(draft.return_to)
    || !['default','new','simple','read','fix'].includes(draft.start)
    || (draft.step_overrides !== undefined && (!draft.step_overrides ||
      typeof draft.step_overrides !== 'object' || Array.isArray(draft.step_overrides) ||
      !Object.entries(draft.step_overrides).every(([id,v]) => /^py[.][a-z_]+$/.test(id) && typeof v === 'boolean')))
    || (draft.template_id !== null && typeof draft.template_id !== 'string')
    || (draft.deadline !== null && typeof draft.deadline !== 'string')
    || !Number.isInteger(draft.priority) || draft.priority < 1 || draft.priority > 5
    || !validPreferences(draft.preferences)) return
  // Only route options can be carried from a saved draft into a goal request.
  return JSON.parse(JSON.stringify({ ...draft, preferences: optionsOf(draft.preferences) }))
}
function overridesFor(idea: Idea): Record<string, boolean> {
  if (idea.step_overrides) return { ...idea.step_overrides }
  // Older drafts only stored the effective list.
  const before = idea.start === 'read' ? firstThree : []
  const known = idea.preferences.known_topic_ids
  return Object.fromEntries([...new Set([...before, ...known])]
    .filter(id => before.includes(id) !== known.includes(id)).map(id => [id, known.includes(id)]))
}
export function toggleStep(idea: Idea, id: string) {
  const known = new Set(idea.preferences.known_topic_ids)
  idea.step_overrides = { ...overridesFor(idea), [id]: !known.has(id) }
  if (known.has(id)) known.delete(id)
  else known.add(id)
  idea.preferences.known_topic_ids = [...known]
}
export function scopeFor(idea: Idea, start: Starting) {
  const p = idea.preferences
  const overrides = overridesFor(idea)
  const prior = idea.template_id
  p.known_topic_ids = []
  p.target_topic_ids = []
  delete p.focus_only
  idea.start = start
  idea.step_overrides = overrides
  if (start === 'fix') {
    idea.template_id = null
    p.focus_only = true
    p.target_topic_ids = ['py.rename']
  } else {
    if (['excel-monthly','case-rename'].includes(idea.source)) idea.template_id = 'excel-monthly'
    const known = new Set(start === 'read' && idea.template_id === 'excel-monthly' ? firstThree : [])
    for (const [id, skip] of Object.entries(overrides)) {
      if (skip) known.add(id)
      else known.delete(id)
    }
    p.known_topic_ids = [...known]
  }
  // Different scopes have different stage numbers. The caller reconciles eligible materials.
  if (prior !== idea.template_id) p.selected_resources = {}
}
export function goalBody(i: Idea) {
  return { ...i.preferences, title: i.title.trim(), kind: i.kind, template_id: i.template_id,
    criteria: i.criteria.trim() || undefined, experience: i.experience, priority: i.priority, deadline: i.deadline || null,
    domain_id: i.domain_id }
}
export const canPlan = (i: Idea) => !!(i.template_id || i.preferences.target_topic_ids.length)
export function planBody(i: Idea, goal: Goal) {
  return { ...i.preferences, goal_version: goal.version,
    ...(!goal.template_id && !goal.options.target_topic_ids.length && i.template_id ? { template_id: i.template_id } : {}) }
}
export function minutes(steps: {material: unknown; minutes: number}[]) {
  return steps.reduce((t, s) => {
    if (s.material) t.chapters += s.minutes
    else t.missing += s.minutes
    return t
  }, { chapters: 0, missing: 0 })
}
const baseURL = '/api/v2'
const statePath = '/me/discovery'
export class DiscoveryChanged extends Error {}
export async function getDiscovery() {
  return (await client.get<Result<Discovery>>(statePath, { baseURL })).data.data
}
export function discoveryApi(token: string) {
  const write = requestWriter(token, baseURL)
  const legacy = requestWriter(token)
  const headers = { 'X-CSRF-Token': token }
  return {
    async patch(version: number, patch: Partial<Pick<Discovery,'favorites'|'draft'|'dismissed'>>) {
      const current = (await write<Discovery>('put', statePath, { version, ...patch })).data.data
      // Replaying a lost response returns today's state, possibly another window's draft.
      if (current.version !== version + 1) throw new DiscoveryChanged()
      return current
    },
    async intent(text: string) {
      return (await client.post<Result<Intent>>('/discovery/intent', { text }, { baseURL, headers })).data.data
    },
    async preview(i: Idea, goal?: Goal) {
      return (goal
        ? await client.post<Result<Preview>>('/goals/' + goal.id + '/route-previews', planBody(i,goal), { baseURL, headers })
        : await client.post<Result<Preview>>('/goal-previews', goalBody(i), { headers })).data.data
    },
    async create(i: Idea, version: number) {
      return (await legacy<Goal>('post','/goals', { ...goalBody(i), discovery_version: version })).data.data
    },
    async confirm(goal: Goal, i: Idea, shown: Preview) {
      return (await write('post','/goals/' + goal.id + '/routes', {
        ...planBody(i,goal), input_revision: shown.input_revision, accept_gaps: !!shown.plan?.gaps.length,
      })).data.data
    },
    async makeDefault(p: Options) {
      const res = await client.get<Result<Profile>>('/me/profile')
      const profile = res.data.data
      const prior = profile.manual.media_types ?? []
      const filtered = prior.filter(kind => !p.excluded_media_types.includes(kind))
      const media = p.media_types ?? []
      // A temporary exclusion can hide the saved priority, without asking to clear it.
      const keepMedia = prior.length !== filtered.length && filtered.length === media.length
        && filtered.every((item, index) => item === media[index])
      await legacy('put','/me/profile', { ...profile.manual,
        ...(p.language === 'any' ? { preferred_language: p.preferred_language ?? undefined } : {}),
        ...(!keepMedia ? { media_types: media.length ? media : undefined } : {}),
        free_only: p.free_only, session_min: p.session_min || undefined,
        disabled_inferences: profile.disabled_inferences }, profile.exists ? String(res.headers.etag) : '*')
    },
  }
}
