import { onBeforeUnmount, ref } from 'vue'
import { client, explain, status, type Result } from './api'
import { useAccount } from './store'

// Session transition messages only. Credentials and invitations stay in their own forms.
export const loginNotice = ref('')

export function useAccountRequests() {
  const account = useAccount()
  const owner = account.session?.csrf_token
  const controller = new AbortController()
  const busy = ref(false)
  const error = ref('')
  const message = ref('')
  const stale = ref(false)
  const current = () => !!owner && account.session?.csrf_token === owner && !controller.signal.aborted
  onBeforeUnmount(() => controller.abort())

  async function request<T>(url: string, method: 'GET' | 'POST' | 'PUT' | 'PATCH' = 'GET',
      data?: unknown, version?: string, retryKey?: string) {
    if (!owner || !current()) throw new Error('请重新登录。')
    const headers: Record<string, string> = { 'X-CSRF-Token': owner }
    if (method === 'POST' || method === 'PATCH') headers['Idempotency-Key'] = retryKey ?? crypto.randomUUID()
    if (version) headers[version === '*' ? 'If-None-Match' : 'If-Match'] = version
    const response = await client.request<Result<T>>({ url, method, data, headers, signal: controller.signal })
    if (!current()) throw new Error('登录状态已变化。')
    return { value: response.data?.data, tag: String(response.headers.etag || '') }
  }

  async function run(action: () => Promise<void>) {
    if (busy.value || !current() || account.locked || account.busy) return
    busy.value = true
    error.value = message.value = ''
    stale.value = false
    try {
      await action()
    } catch (err) {
      if (!current()) return
      stale.value = status(err) === 412 || status(err) === 409
      error.value = status(err) ? explain(err) : '未能确认操作结果，请刷新核对后再操作。'
    } finally {
      busy.value = false
    }
  }
  return { request, run, busy, error, message, stale }
}

export const preferences = {
  preferred_language: '语言', media_types: '资源形式', free_only: '费用', session_min: '单次时长',
}
export type Preference = keyof typeof preferences
export const media = {
  course: '课程', video: '视频', book: '书籍', document: '文档', project: '实践项目',
  tutorial: '教程', reference: '参考资料',
}
export type Medium = keyof typeof media
export type Choices = {
  preferred_language?: 'zh-CN' | 'en'
  media_types?: Medium[]
  free_only?: boolean
  session_min?: number
}
export type Manual = Choices & {
  background?: string
  major?: string
  long_term_goal?: string
  foundation?: string
}
export interface Profile {
  exists: boolean
  version: number | null
  manual: Manual
  effective: Manual
  sources: Partial<Record<Preference, 'manual' | 'statistics' | 'model' | 'edited'>>
  disabled_inferences: Preference[]
  statistics: { record_count: number; total_sec: number; sample_count: number; unknown_count: number }
}
export interface Suggestion {
  id: string
  preference_key: Preference
  source: 'model' | 'statistics'
  proposed_value: Choices[Preference]
  basis: { description: string; count?: number; first_day?: string; last_day?: string; median_sec?: number }
  scope: string
  state: 'pending' | 'accepted' | 'edited' | 'rejected' | 'superseded'
  version: number
}
export function displayPreference(key: Preference, value: Choices[Preference]) {
  if (value == null) return '未指定'
  if (Array.isArray(value)) return value.map(item => media[item]).join('、')
  if (key === 'session_min') return String(value) + ' 分钟'
  if (key === 'preferred_language') return value === 'en' ? '英语' : '中文'
  return value ? '仅限免费' : '也可付费'
}
