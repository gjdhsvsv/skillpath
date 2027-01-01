import { onBeforeUnmount } from 'vue'
import type { LocationQuery, Router } from 'vue-router'
import { client, type Result } from './api'
import { tabs } from './store'

export const filters = {
  all: '全部类型', record: '学习活动', note: '笔记与订正', journal: '日志、笔记和总结', difficulty: '问题',
  exercise: '题目', solution: '解法与办法', correction: '订正', bookmark: '收藏', outcome: '成果',
  use: '再次使用', browse: '最近浏览', goal: '目标', topic: '知识点', resource: '资源',
}
export type Filter = keyof typeof filters
const captions = { ...filters, note: '笔记', journal: '日志', summary: '总结', method: '我的办法',
  solution: '个人解法', exercise: '收藏的题目', browse: '打开过' }
export type Facet = { record: number; note: number; outcome: number; bookmark: number; total: number }
export type Hit = {
  key: string; id: string; source: string; kind: keyof typeof captions; title: string; body: string
  day: string | null; at_time: string | null; goals: string[]; topics: string[]
  related?: { key:string; title:string; kind:keyof typeof captions; day:string }[] | null
  extra: null | {
    material?: { item_id: string; resource_id: string; version: number; title?: string; resource_title?: string;
      location?: string; personal?: boolean } | null
    exercise?: string; edition?: number; node_id?: string; node_goal?: string; seconds?: number | null; duration_mode?: string
    origin?: 'unknown' | 'external' | 'peek'; item_id?: string; resource_id?: string; version?: number
    records?: string[]; record?: string; goal_state?: string; outcome?: string
  }
}
export function hitLabel<T extends Pick<Hit,'kind'>>(i: T) { return captions[i.kind] }
export type Matches = { total: number; page: number; checked_at: string; expires: string | null
  items: Hit[]; facets: Record<string, Facet> | null }
export type Range = { start?: string; end?: string; goal_id?: string; topic_id?: string }
export type Criteria = Range & { q?: string; kind?: Filter; page?: number; item?: string; facets?: boolean }

export async function findHistory(token: string, body: Criteria) {
  return (await client.post<Result<Matches>>('/history/search', body,
    { baseURL: '/api/v2', headers: { 'X-CSRF-Token':token } })).data.data
}

export function validDay(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000')) return false
  const day = new Date(value+'T00:00:00Z')
  return Number.isFinite(day.valueOf()) && day.toISOString().startsWith(value)
}
export function dates(query: LocationQuery) {
  const { start, end, week } = query
  for (const d of [start,end,week]) {
    if (d !== undefined && (typeof d !== 'string' || !validDay(d))) throw Error('日期无效，请重新选择。')
  }
  if (start && end && start > end) throw Error('开始日期不能晚于结束日期。')
  if (typeof week === 'string' && !start && !end) {
    const finish = new Date(week+'T00:00:00Z')
    finish.setUTCDate(finish.getUTCDate()+6)
    return { start: week, end: finish.toISOString().slice(0,10) }
  }
  return { start: typeof start === 'string' ? start : undefined, end: typeof end === 'string' ? end : undefined }
}
export function parseScope(query: LocationQuery): Criteria {
  const invalid = (label:string): never => { throw Error(label+'无效，请修改筛选后重试。') }
  for (const key of ['topic_id','goal_id','kind','page','item']) {
    if (query[key] !== undefined && (typeof query[key] !== 'string' || !query[key])) invalid('筛选参数')
  }
  const {goal_id,topic_id,kind,page,item} = query as Record<string,string | undefined>
  if (goal_id && !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(goal_id)) invalid('目标')
  if (kind && !Object.hasOwn(filters,kind)) invalid('类型')
  if (page && (!/^[1-9]\d*$/.test(page) || Number(page)>1000000)) invalid('页码')
  if (item && !/^[a-z]+~[^~\s]{1,180}$/.test(item)) invalid('条目')
  return { ...dates(query),goal_id,topic_id,kind:kind as Filter|undefined,page:Number(page||1),item }
}

export function searchFields(criteria:Criteria = {}): Fields {
  return { q:criteria.q?.trim() || '', goal_id:criteria.goal_id || '', topic_id:criteria.topic_id || '',
    kind:criteria.kind || 'all', start:criteria.start || '', end:criteria.end || '' }
}
type Fields = Record<'q'|'goal_id'|'topic_id'|'kind'|'start'|'end', string>
export function edited(fields:Fields, applied:Fields) {
  return fields.q.trim() !== applied.q || fields.goal_id !== applied.goal_id ||
    fields.topic_id !== applied.topic_id || fields.kind !== applied.kind ||
    fields.start !== applied.start || fields.end !== applied.end
}
export function searchRequest(fields:Fields, applied:Fields, target = 1) {
  // Only an unchanged filter set can reuse a page number, even on a stale click.
  const page = edited(fields,applied) ? 1 : target
  const query = { goal_id:fields.goal_id || undefined, topic_id:fields.topic_id || undefined,
    start:fields.start || undefined, end:fields.end || undefined,
    kind:fields.kind==='all' ? undefined : fields.kind, page:page===1 ? undefined : String(page) }
  const active:LocationQuery = {}
  for (const [key,value] of Object.entries(query)) if (value) active[key] = value
  parseScope(active)
  return { query, q:fields.q.trim() }
}

export type Place = { key?: string; index: number; y: number; control?: string }
type Frame = { q: string; anchor?: Place; edit?: Fields; detail?: Place }
// Browser history sees only an opaque ID. This module never persists text or results.
let owner = ''
const frames = new Map<string,Frame>()
export function setSearchOwner(token = '') {
  if (owner !== token) { frames.clear(); owner = token }
}
export function saveFrame(token: string, query: string) {
  setSearchOwner(token)
  const key = crypto.randomUUID()
  frames.set(key, {q:query})
  if (frames.size > 60) frames.delete(frames.keys().next().value!)
  return key
}
export function frame(token: string, id: string) {
  return owner === token && id ? frames.get(id) : undefined
}
export function startSearch(router: Router, token: string, q: string) {
  const lookup = saveFrame(token,q)
  return router.push({ path:'/search', hash:'#'+lookup, state:{lookup} })
}

// Broadcast invalidation only. Other tabs must obtain content under their own session.
const refresh = 'history-refresh'
const listeners = new Set<() => void>()
function invalidate() { for (const fn of listeners) fn() }
tabs?.addEventListener('message', e => { if (e.data === refresh) invalidate() })
client.interceptors.response.use(res => {
  const {method,url} = res.config
  if (method && method !== 'get' && url && /\/(browsing-events|me\/browsing-preferences|privacy|records|journals|goals|outcomes|resources|admin|me\/learning-items|me\/trash|me\/deletions|activities|fragment-activities|study-sessions|difficulties)(\/|$)/.test(url)
    && !url.endsWith('/previews')) {
    invalidate()
    tabs?.postMessage(refresh)
  }
  return res
})

export function useLiveSearch(reload: () => void) {
  let timer: ReturnType<typeof setTimeout> | undefined
  const visible = () => { if (!document.hidden) reload() }
  listeners.add(reload)
  document.addEventListener('visibilitychange', visible)
  window.addEventListener('pageshow', visible)
  onBeforeUnmount(() => {
    listeners.delete(reload)
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', visible)
    window.removeEventListener('pageshow', visible)
  })
  return (result: Pick<Matches,'expires'|'checked_at'>, since: number) => {
    clearTimeout(timer)
    if (result.expires) {
      const ms = Date.parse(result.expires)-Date.parse(result.checked_at)-(performance.now()-since)
      timer = setTimeout(reload,Math.min(2_100_000_000,Math.max(0,ms)))
    }
  }
}
