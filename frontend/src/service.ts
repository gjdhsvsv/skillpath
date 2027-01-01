import { client, type Result } from './api'

export const purposes = {
  goal_parse: '整理目标',
  difficulty_review: '分析知识困难',
  journal_extract: '提取日志活动',
  resource_mapping: '解析章节目录',
  resource_recommendation: '比较候选材料',
  profile_review: '分析单次学习时长',
} as const
export type Purpose = keyof typeof purposes
export type ServicePurpose = Exclude<Purpose, 'goal_parse' | 'difficulty_review'>
export const scopes: Record<Purpose, string> = {
  goal_parse: '你主动提交的目标描述和 Python 方向',
  difficulty_review: '保存时自动提交知识困难描述和固定主题。月报预设使用“Python 合并 Excel 月报”，其余使用“自主学习练习”。不附带目标名称或笔记。',
  journal_extract: '你确认的日志片段和公共知识点名称',
  resource_mapping: '你确认的目录文字和公共知识点名称',
  resource_recommendation: '你填写的学习需求与所选公共章节的标题、时长、语言、设备和学习说明',
  profile_review: '仅在你确认后发送有效会话次数、用时中位数和四分位区间。不会发送记录正文和档案内容。',
}
const states: Record<string, string> = {
  queued: '排队中', reserved: '已预留', running: '分析中', succeeded: '已完成', stale: '已失效',
  needs_review: '等待核对', uncertain: '等待核对', failed: '未完成', cancelled: '已取消',
  invalid: '校验未通过', unchecked: '尚无有效结果', valid: '校验通过', accept: '已确认', reject: '已放弃',
  AI_DISABLED: '用途已关闭或部署已变化', AI_INVALID_OUTPUT: '候选格式、引用或内容未通过校验',
  AI_OUTPUT_LIMIT: '回复达到长度上限，未采用截断内容，也未重新发送',
  INSUFFICIENT_SAMPLES: '需要至少 3 次符合条件的学习会话',
  AI_NOT_SENT: '确认未发送', AI_TIMEOUT: '响应超时', AI_UNAVAILABLE: '服务暂不可用',
  AI_CALL_BUDGET_EXCEEDED: '超出单次额度，请缩短提交内容或使用本机功能',
  AI_BUDGET_EXHAUSTED: '本月剩余额度不足', AI_BUSY: '服务繁忙', CONSENT_REQUIRED: '授权已变化',
  WORKER_INTERRUPTED: '后台处理中断', SOURCE_CHANGED: '资料已变化或已过期',
  FORBIDDEN: '权限已变化', PRIVATE_INPUT: '输入可能含有隐私', STATE_CONFLICT: '任务状态已变化',
}
export function serviceStatus(status: string) {
  return states[status] ?? '请重新核对'
}
export function serviceTime(stamp: string) {
  return new Date(stamp).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
}
export function cost(price: string | null) {
  return price === null ? '暂无估价' : Number(price) > 0 && Number(price) < .000001
    ? '不足 ¥0.000001' : '¥' + Number(price).toLocaleString('zh-CN', { maximumFractionDigits: 6 })
}

export interface ServiceInput {
  purpose: Exclude<ServicePurpose, 'profile_review'>
  text: string
  confirmed: boolean
  item_codes?: string[]
  public_review?: boolean
}
export interface ServiceActivity {
  label: string
  duration_min: number | null
  difficulty: string | null
  topic_codes: string[]
  topic_names: string[]
  evidence: string
}
export interface ServiceChapter {
  title: string
  topic_codes: string[]
  topic_names: string[]
  unknown_topics: string[]
}
export interface ServiceChoice { item_code: string; title: string; reason: string }
export interface DurationSummary {
  sample_count: number
  median_sec: number
  lower_min: number
  upper_min: number
}
export interface ServiceResult {
  activities?: ServiceActivity[]
  questions?: string[]
  chapters?: ServiceChapter[]
  gaps?: string[]
  choices?: ServiceChoice[]
  missing_topics?: string[]
  statistics?: DurationSummary
  basis?: 'lower' | 'median' | 'upper'
  session_min?: number
}
export interface ServiceJob {
  id: string
  version: number
  purpose: ServicePurpose
  public_review: boolean
  status: 'queued' | 'running' | 'failed' | 'needs_review' | 'cancelled' | 'stale' | 'succeeded'
  error_code: string | null
  decision: 'accept' | 'reject' | null
  expires_at: string
  result: ServiceResult | null
  etag: string
}
export interface ServiceMaterial { item_code: string; title: string; resource_title: string; minutes: number }
export interface Permission { purpose: Purpose; category: string; allowed: boolean }
export interface Consent {
  provider_name: string
  model: string | null
  ai_enabled: boolean
  items: Permission[]
  extensions: Permission[]
  availability: Record<Purpose, boolean>
  auth_rev: number
}
export interface Usage {
  month: string
  calls: number
  active: number
  input_tokens: number
  output_tokens: number
  reserved_tokens: number
  accounted_tokens: number
  estimated_cny: string | null
  over_reserve: number
  unpriced: number
  fallback_calls: number
  errors: Record<string, number>
}
export interface Activity {
  id: string
  job_id: string | null
  public_review: boolean
  purpose: Purpose
  category: string
  status: string
  validation: string
  error_code: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  template_version: string | null
  auth_rev: number
  model: string | null
  input_tokens: number | null
  output_tokens: number | null
  estimated_cny: string | null
  decision: string | null
  reconciled: boolean
}
export interface History { items: Activity[]; usage: Usage; next_cursor: string | null }
export interface ServiceSettings {
  version: number
  provider_name: string
  model: string | null
  enabled: boolean
  switches: Record<Purpose, boolean>
  deployed: Record<Purpose, boolean>
  monthly_tokens: number
  effective_limit: number
  input_price: string | null
  output_price: string | null
  credential_present: boolean
  rotation_pending: boolean
  rotation_changed: boolean
}
export interface Template { id: string; purpose: Purpose; active: boolean; body: string }
export interface Audit {
  id: string
  actor: string | null
  action: string
  created_at: string
  detail: {
    version?: number; decision?: string; from?: string; to?: string; purpose?: Purpose
    input_tokens?: number; output_tokens?: number; monthly_tokens?: number; enabled?: boolean
    input_price?: string | null; output_price?: string | null; switches?: Record<Purpose, boolean>
    call_id?: string; reason?: string; trace_id: string
  }
}
export interface Pending {
  id: string; purpose: Purpose; state: string; created_at: string; reserved_tokens: number; error_code: string | null
}
export interface UsageReport { usage: Usage; global_active: number; pending: Pending[] }

export async function serviceGet<T>(token: string, path: string, params?: Record<string, string | undefined>, tag?: string) {
  const response = await client.get<Result<T>>(path, {
    headers: { 'X-CSRF-Token': token, ...(tag ? { 'If-Match': tag } : {}) }, params,
  })
  return { data: response.data.data, etag: String(response.headers.etag ?? '') }
}

export async function serviceWrite<T>(token: string, method: 'post' | 'put', path: string,
  data: object, etag?: string, key: string = crypto.randomUUID()) {
  const response = await client.request<Result<T>>({
    method, url: path, data,
    headers: { 'X-CSRF-Token': token, 'Idempotency-Key': key, ...(etag ? { 'If-Match': etag } : {}) },
  })
  return { data: response.data.data, etag: String(response.headers.etag ?? '') }
}

// The caller supplies a confirmed, standalone draft. Never include credentials or private URLs.
export async function submitService(token: string, input: ServiceInput, consentTag: string): Promise<ServiceJob> {
  const { data, etag } = await serviceWrite<ServiceJob>(token, 'post', '/service-jobs', input, consentTag)
  return { ...data, etag }
}

export async function submitProfileReview(token: string, previewTag: string): Promise<ServiceJob> {
  const { data, etag } = await serviceWrite<ServiceJob>(token, 'post', '/service-jobs',
    { purpose: 'profile_review', confirmed: true }, previewTag)
  return { ...data, etag }
}

export async function readService(token: string, id: string): Promise<ServiceJob> {
  const { data, etag } = await serviceGet<ServiceJob>(token, '/service-jobs/' + encodeURIComponent(id))
  return { ...data, etag }
}

export async function decideService(token: string, job: ServiceJob, decision: 'accept' | 'reject', key?: string) {
  const { data, etag } = await serviceWrite<ServiceJob>(token, 'post',
    '/service-jobs/' + encodeURIComponent(job.id) + '/decisions',
    { version: job.version, decision }, job.etag, key)
  return { ...data, etag }
}
