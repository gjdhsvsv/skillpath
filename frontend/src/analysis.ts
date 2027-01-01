import { days, offsetDay, weekday } from './calendar'
import type { Stats } from './journal'
import { duration, type RecordEntry, type ReportDetails } from './study'

export function studyTime(sec: number) {
  if (sec < 3600) return duration(sec)
  return Math.floor(sec / 3600) + ' 小时' + (sec % 3600 ? ' ' + duration(sec % 3600) : '')
}

export function weekDays(data: Pick<Stats, 'start_day' | 'days'>) {
  return Array.from({ length: 7 }, (_, i) => {
    const day = offsetDay(data.start_day, i)
    const value = data.days.find(row => row.day === day)
    const seconds = value?.duration_sec ?? 0
    return { day, label: days[weekday(day)], seconds, count: value?.record_count ?? 0 }
  })
}

// A report may reference both the record and its session. Count each learning activity once.
export function activityReports<T extends Pick<ReportDetails, 'record_id' | 'session_id'>>(
  records: Pick<RecordEntry, 'id' | 'session_id'>[], reports: T[],
) {
  const byRecord = new Set(records.map(r => r.id))
  const bySession = new Map(records.filter(r => r.session_id).map(r => [r.session_id, r.id]))
  const groups = new Map<string, T[]>()
  for (const report of reports) {
    const id = report.record_id ?? bySession.get(report.session_id)
    if (!id || !byRecord.has(id)) continue
    if (!groups.has(id)) groups.set(id, [])
    groups.get(id)!.push(report)
  }
  return Array.from(groups.values())
}
