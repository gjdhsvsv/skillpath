import { offsetDay, weekday } from './calendar'

export type Period = 'week' | 'month' | 'custom'
export interface Activities {
  duration_sec: number
  record_count: number
  unknown_count: number
  zero_count: number
}
export interface Counts extends Activities {
  active_days: number
  journal_count: number
  note_count: number
  correction_count: number
  bookmark_count: number
  outcome_count: number
  reuse_count: number
}
export interface Overview {
  period: Period
  today: string
  start: string
  end: string
  goal_id: string | null
  goals: { id: string; title: string; state: string }[]
  selected: Counts
  cumulative: Counts
  days: (Counts & {day: string})[]
  earlier: { kind: 'bookmark' | 'outcome'; key: string; title: string; day: string }[]
}

export function validDate(iso: unknown): iso is string {
  return typeof iso === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(iso) && iso >= '0001-01-01'
    && Number.isFinite(Date.parse(iso)) && offsetDay(iso, 0) === iso
}
export function intervalError(start: string, end: string) {
  if (!validDate(start) || !validDate(end)) return '请选择完整的起止日期。'
  if (start > end) return '结束日期不能早于开始日期。'
  return Date.parse(end) - Date.parse(start) >= 366 * 86400000 ? '一次最多查看 366 天。' : ''
}
export function activityTime(counts: Activities) {
  if (!counts.record_count) return '—'
  if (counts.unknown_count === counts.record_count) return '用时未知'
  const mins = Math.floor(counts.duration_sec / 60)
  const secs = counts.duration_sec % 60
  return [mins || !secs ? mins + ' 分钟' : '', secs ? secs + ' 秒' : ''].filter(Boolean).join(' ')
}
export function qualifiers(counts: Activities) {
  return [counts.unknown_count && counts.unknown_count + ' 次用时未知',
    counts.zero_count && counts.zero_count + ' 次记为 0 分钟'].filter(Boolean).join(' · ')
}
export function previousOrNext(period: Period, start: string, end: string, next: boolean) {
  if (next && end === '9999-12-31' || !next && start === '0001-01-01') return
  if (period === 'custom') return
  const day = next ? offsetDay(end, 1) : offsetDay(start, -1)
  if (period === 'week' && day > '9999-12-26') return
  return day
}

export interface Bucket extends Activities { start: string; end: string }
export function buckets(days: (Activities & { day: string })[]) {
  // Partial weeks/months include only selected dates. Each activity belongs to exactly one bar.
  const group = days.length <= 14 ? 'day' as const : days.length <= 84 ? 'week' as const : 'month' as const
  const rows: Bucket[] = []
  for (const d of days) {
    let bar = rows[rows.length - 1]
    if (!bar || group === 'day' || (group === 'week' ? weekday(d.day) === 0 : d.day.endsWith('-01'))) {
      bar = { start: d.day, end: d.day, record_count: 0, duration_sec: 0, unknown_count: 0, zero_count: 0 }
      rows.push(bar)
    }
    bar.end = d.day
    bar.duration_sec += d.duration_sec
    bar.record_count += d.record_count
    bar.unknown_count += d.unknown_count
    bar.zero_count += d.zero_count
  }
  return { group, rows, max: Math.max(1, ...rows.map(r => r.duration_sec)) }
}
