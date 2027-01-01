import { isAxiosError } from 'axios'
import { onScopeDispose, ref } from 'vue'
import { client, explain, status, type Result } from './api'
import { offsetDay } from './calendar'
import { validDate } from './historySummary'
import { useAccount } from './store'

export const kinds = {
  goal: '目标', journal: '日志', note: '笔记', summary: '总结', record: '学习记录', outcome: '成果',
  use: '使用经历',
}
export type Kind = keyof typeof kinds

export const categories = {
  profile: '学习档案', goals: '学习目标', routes: '学习路线', tasks: '任务',
  sessions: '学习会话', records: '学习记录', journals: '日志', notes: '笔记',
  reports: '已有总结', outcomes: '成果', knowledge: '知识判断', difficulties: '困难',
  uses:'使用经历',
  resources: '资料引用', calendar: '周计划',
  learning_items: '主线位置、步骤笔记、练习版本、收藏与回看标记', browsing: '可见的浏览记录',
  material_feedback: '对公开材料的单独评价',
}
export type Category = keyof typeof categories

export const recoveryAdvice = '这条内容在回收站，导出包不包含它。如需副本，请先恢复，再导出并打开文件核对内容。'

export function exportRangeError(start: string, end: string) {
  if ((start && !validDate(start)) || (end && !validDate(end))) return '日期无效，请重新选择。'
  if (end === '9999-12-31') return '这个日期超出可选范围，请清空结束日以取消上限。'
  return start && end && start > end ? '结束日不能早于开始日。' : ''
}

// The learner picks inclusive civil days. V1 accepts a half-open range.
export function exportDays(start: string, end: string) {
  const error = exportRangeError(start, end)
  if (error) throw new Error(error)
  return { start_day: start || undefined, end_day: end ? offsetDay(end, 1) : undefined }
}

export interface Entry {
  id: string
  kind: Kind
  title: string
  version: number
  local_day?: string
  state?: string
  archived?: boolean
  deleted_at?: string
  expires_at?: string
}
export interface Impact extends Entry {
  etag: string
  impact_etag: string
  counts: Record<string, number>
  impact: string
  recoverable: boolean
}
export interface PendingTask {
  id: string; title: string; version: number; goal_count: number
  review_goals?: { id: string; title: string; node_id: string }[]
}
interface Bin extends Result<Entry[]> {
  meta: { has_more: boolean; review_tasks: number; review_topics: number; pending_tasks: PendingTask[] }
}
interface Restored { restored: string[]; not_restored: string[] }
interface List { items: Entry[]; has_more?: boolean; next_cursor?: string | null }

export const countNames: Record<string, string> = {
  tasks: '任务', shared_tasks: '共享任务', records: '学习记录', outcomes: '成果',
  uses:'使用经历', editions:'成果历史版本',
  resources: '私人资料', plans: '周计划版本', goals: '目标', journals: '日志与笔记',
  difficulties: '困难', open_sessions: '未结束的复习', evidence: '知识依据',
  review_topics: '待复核知识点', review_tasks: '待复核任务', drafts: '编辑草稿', practice_drafts: '练习草稿',
}

export function usePrivacyRequest() {
  const account = useAccount()
  const busy = ref(false)
  const error = ref('')
  const message = ref('')
  const controller = new AbortController()
  const signal = controller.signal
  onScopeDispose(() => controller.abort())

  async function run(action: (token: string, signal: AbortSignal) => Promise<void>, write = false) {
    const token = account.session?.csrf_token
    if (!token || busy.value || account.locked || signal.aborted) return
    busy.value = true
    error.value = message.value = ''
    try {
      await action(token, signal)
    } catch (err) {
      if (signal.aborted || token !== account.session?.csrf_token) return
      // Binary exports can carry a JSON error. Do not log an Axios request or retain its body.
      if (isAxiosError(err) && err.response?.data instanceof Blob) {
        try {
          const data = JSON.parse(await err.response.data.text())
          if (data?.error?.code === 'CSRF_INVALID') void account.revalidate()
          if (typeof data?.error?.message === 'string') {
            error.value = data.error.message
            return
          }
        } catch { /* Show a generic failure. */ }
      }
      error.value = write && (!status(err) || (status(err) ?? 0) >= 500)
        ? '操作结果暂时无法确认。请刷新列表核对，避免重复提交。' : explain(err)
    } finally {
      busy.value = false
    }
  }
  function valid(token: string) {
    return !signal.aborted && !account.locked && account.session?.csrf_token === token
  }
  return { run, valid, error, message, busy }
}

export async function downloadArchive(
  token: string, signal: AbortSignal, selected: Category[], password: string,
  start: string, end: string, conversations: boolean,
) {
  const response = await client.post<Blob>('/me/exports', {
    categories: selected, current_password: password, ...exportDays(start, end), include_conversations: conversations,
  }, { signal, headers: { 'X-CSRF-Token': token }, responseType: 'blob', timeout: 60000 })
  if (response.data.type !== 'application/zip') throw new Error('下载格式错误')
  return response.data
}

export async function readBin(kind: Kind | '', page: number, signal: AbortSignal) {
  return (await client.get<Bin>('/recycle-bin', { signal, params: { kind: kind || undefined, page } })).data
}

export async function reviewTask(token: string, signal: AbortSignal, item: PendingTask, reopen: boolean) {
  await client.post('/me/task-reviews/' + item.id + '/decisions', {
    version: item.version, decision: reopen ? 'reopen' : 'keep_completed',
  }, { signal, headers: { 'X-CSRF-Token': token, 'Idempotency-Key': crypto.randomUUID() } })
}

export async function readPersonal(
  kind: Kind, page: number, cursor: string | undefined, day: string, signal: AbortSignal,
): Promise<List> {
  if (kind === 'goal') {
    const goals = (await client.get<Result<Entry[]>>('/goals', { signal })).data.data
    return { items: goals.map(({ id, title, state, version }) => ({ id, title, kind, state, version })) }
  }
  const path = kind === 'record' ? '/records' : kind === 'outcome' ? '/outcomes' : '/journals'
  const params = kind === 'record' ? { limit: 100, ...exportDays(day, day) }
    : kind === 'outcome' ? { page } : { kind, cursor }
  const list = (await client.get<Result<List>>(path, { params, signal })).data.data
  return { ...list, items: list.items.map(({ id, title, version, local_day, archived }) =>
    ({ id, title: title || '未命名' + kinds[kind], kind, version, local_day, archived })) }
}

export async function deletionImpact(kind: Kind, id: string, signal?: AbortSignal) {
  return (await client.get<Result<Impact>>('/deletion-impact', { signal, params: { kind, id } })).data.data
}

export async function organize(token: string, signal: AbortSignal, item: Impact, archive: boolean) {
  const headers = { 'X-CSRF-Token': token, 'Idempotency-Key': crypto.randomUUID() }
  const path = item.kind === 'goal' ? 'goals' : item.kind === 'record' ? 'records'
    : item.kind === 'outcome' ? 'outcomes' : 'journals'
  const url = '/' + path + '/' + item.id
  if (archive && item.kind === 'goal') {
    await client.post(url + '/transitions', { version: item.version, action: 'archive' }, { headers, signal })
    return
  }
  const options = { signal, headers: { ...headers, 'If-Match': item.etag } }
  if (archive && item.kind === 'outcome') await client.patch(url, { archived: true }, options)
  else if (!archive) await client.delete(url, options)
}

export async function recover(token: string, signal: AbortSignal, item: Impact, password?: string) {
  // Each explicit confirmation has a new key. Never cache credentials to infer a retry.
  const body = password === undefined ? { decision: 'restore', version: item.version } :
    { decision: 'purge', version: item.version, current_password: password, confirm: true }
  const result = await client.post<Result<Restored>>(
    '/recycle-bin/' + item.kind + '/' + item.id + '/decisions', body,
    { signal, headers: { 'X-CSRF-Token': token, 'Idempotency-Key': crypto.randomUUID(),
      'If-Match': item.impact_etag } },
  )
  return result.status === 204 ? null : result.data.data
}
