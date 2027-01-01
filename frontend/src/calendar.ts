import { client, type Result } from './api'
import { requestWriter } from './learning'
import type { ProgressByEntry } from './calendarProgress'

export type Scope = 'future' | 'once'
export type Mode = 'slots' | 'daily' | 'weekly'
export type RangeScope = Scope | 'range'
export const modeName = { slots: '弹性时段', daily: '日预算清单', weekly: '周预算清单' }
export type Decision = 'confirm' | 'reject'
export interface Slot {
  weekday: number
  start_min: number
  end_min: number
}

export interface Entry {
  task_id: string
  recommendation_id: string | null
  list_order: number | null
  old_list_order: number | null
  title: string
  goal_titles: string[]
  day: string | null
  start_min: number | null
  old_day: string | null
  old_start_min: number | null
  minutes: number
  locked: boolean
  completed: boolean
  change: 'added' | 'retained' | 'moved' | 'unplaced'
  reason: string
  deadline_impact: string | null
}

export interface Plan {
  id: string
  mode: Mode
  source: string
  restore_from_id: string | null
  version_no: number
  base_plan_id: string | null
  input_revision: number
  week_start: string
  status: 'candidate' | 'current' | 'history' | 'rejected'
  strategy: 'initial' | 'local' | 'week'
  available_min: number
  cap_min: number
  scheduled_min: number
  conflicts: string[]
  items: Entry[]
}

export interface TimeChange {
  scope: RangeScope
  operation?: 'add' | 'cancel' | 'replace'
  start_date?: string | null
  end_date?: string | null
  slots?: Slot[]
  daily_min?: number[] | null
  weekly_min?: number | null
  copy_from_week?: string
}

export interface Rule extends TimeChange {
  id: string
  version: number
  week_start: string
  slots: Slot[]
}

export interface EditRef {
  id: string
  etag: string
}

export interface TimeSelection {
  input_revision: number
  week_start: string
  rule_id?: string
  change?: TimeChange & {
    input_revision: number
    week_start: string
    timezone: string
    source?: {key: string; etag: string}
  }
}

export interface TimeSummary {
  available_min: number
  cap_min: number
  mode: Mode
  slots: Slot[]
  daily_min: number[] | null
  weekly_min: number | null
}

export interface TimeDifference {
  week_start: string
  plan_id: string | null
  version_no: number | null
  scheduled_min: number
  locked_count: number
  affected: { entry: Entry; reasons: string[] }[]
  conflicts_before: string[]
  conflicts_after: string[]
  before: TimeSummary
  after: TimeSummary
}

export interface TimeProposal {
  preview_id: string
  weeks: TimeDifference[]
  selection: TimeSelection
  etag?: string
}

export function timeSelection(cal: Calendar, change?: TimeChange, edit?: EditRef,
  source?: {key: string; etag: string}): TimeSelection {
  const version = {input_revision: cal.input_revision, week_start: cal.week_start}
  // A retry must send the exact proposal, not live arrays from the time grid or draft.
  return JSON.parse(JSON.stringify({
    ...version, rule_id: edit?.id, change: change && {...change, ...version, timezone: cal.timezone, source},
  }))
}

export function describeTime(time: TimeSummary) {
  if (time.weekly_min !== null) return '周预算 ' + time.weekly_min + ' 分钟'
  if (time.daily_min !== null) return '周一至周日（分钟） ' + time.daily_min.join(' / ')
  return time.slots.map(s => days[s.weekday - 1] + ' ' + clock(s.start_min) + '–' + clock(s.end_min)).join('、')
    || '没有可用时段'
}

export interface CalendarDraft {
  panel: 'grid' | 'daily' | 'weekly' | 'exception' | 'copy'
  grid: { scope: Scope; slots: Slot[] }
  daily: number[]
  weekly: number
  repeat: boolean
  scope: RangeScope
  first: string
  last: string
  operation: 'add' | 'cancel'
  start: number
  end: number
  from: string
  edit?: EditRef
}

export interface LockChange {
  task_id: string
  recommendation_id: string | null
  locked: boolean
}

export interface Proposal {
  restore_from_id?: string
  lock_changes?: LockChange[]
  adjustments?: { recommendation_id: string }[]
  reorder?: boolean
}

export interface Calendar {
  task_progress?: ProgressByEntry
  mode: Mode
  daily_min: number[] | null
  weekly_min: number | null
  rule_items: Rule[]
  reviews: { task_id: string; recommendation_id: string; title: string; estimated_min: number }[]
  unavailable: string[]
  week_start: string
  today: string
  now_min: number
  sample_clock: boolean
  timezone: string
  input_revision: number
  rules: Slot[]
  cancelled: Slot[]
  slots: Slot[]
  available_min: number
  cap_min: number
  active_tasks: number
  current: Plan | null
  conflicts: string[]
}

export const days = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
export const cellsPerDay = 48

export function entryKey(item: Entry) {
  return item.recommendation_id ?? item.task_id
}

export function position(item: Entry, old = false) {
  const date = old ? item.old_day : item.day
  const minute = old ? item.old_start_min : item.start_min
  const rank = old ? item.old_list_order : item.list_order
  const label = date ? days[weekday(date)] : '周清单'
  if (rank != null) return label + ' 第 ' + rank + ' 项'
  return date && minute != null ? label + ' ' + clock(minute) : '待安排'
}

// Calendar dates are local civil days. Never reinterpret them in the browser's time zone.
export function offsetDay(day: string, offset: number) {
  const value = new Date(day + 'T00:00:00Z')
  value.setUTCDate(value.getUTCDate() + offset)
  return value.toISOString().slice(0, 10)
}

export function weekday(day: string) {
  return (new Date(day + 'T00:00:00Z').getUTCDay() + 6) % 7
}

export function clock(minutes: number) {
  return [Math.floor(minutes / 60), minutes % 60].map(n => String(n).padStart(2, '0')).join(':')
}

export function shortDate(iso: string) {
  return Number(iso.slice(5, 7)) + '月' + Number(iso.slice(-2)) + '日'
}

export function cells(slots: Slot[]) {
  const selected = new Set<number>()
  for (const s of slots) {
    for (let m = s.start_min; m < s.end_min; m += 30) {
      selected.add((s.weekday - 1) * cellsPerDay + m / 30)
    }
  }
  return selected
}

export function ranges(selected: Set<number>) {
  const slots: Slot[] = []
  for (const id of [...selected].sort((a, b) => a - b)) {
    const weekday = 1 + Math.floor(id / cellsPerDay)
    const start_min = (id % cellsPerDay) * 30
    const last = slots.at(-1)
    if (last && last.weekday === weekday && last.end_min === start_min) last.end_min += 30
    else slots.push({ weekday, start_min, end_min: start_min + 30 })
  }
  return slots
}

export function effective(fixed: Set<number>, cancelled: Set<number>) {
  return new Set([...fixed].filter(id => !cancelled.has(id)))
}

export function calendarApi(token: string) {
  const post = requestWriter(token)
  return {
    async load(week?: string) {
      return (await client.get<Result<Calendar>>('/calendar', { params: { start_day: week } })).data.data
    },
    async rule(id: string) {
      const response = await client.get<Result<Rule>>('/calendar/rules/' + id)
      return { rule: response.data.data, etag: String(response.headers.etag) }
    },
    async save(cal: Calendar, change: TimeChange, edit?: EditRef, source?: { key: string; etag: string }) {
      const path = edit ? '/calendar/rules/' + edit.id : '/calendar/rules'
      return (await post<Calendar>(edit ? 'patch' : 'post', path, {
        ...change, input_revision: cal.input_revision, week_start: cal.week_start,
        timezone: cal.timezone, source,
      }, edit?.etag)).data.data
    },
    async remove(edit: EditRef) {
      await post('delete', '/calendar/rules/' + edit.id, undefined, edit.etag)
    },
    async previewTime(selection: TimeSelection, etag?: string): Promise<TimeProposal> {
      const { data } = await post<Pick<TimeProposal,'preview_id'|'weeks'>>(
        'post', '/calendar/rule-previews', selection, etag)
      return { ...data.data, selection, etag }
    },
    async confirmTime(proposal: TimeProposal) {
      const {selection, preview_id, etag} = proposal
      return (await post<Calendar>('post','/calendar/rule-decisions',
        {selection, preview_id, decision:'confirm'}, etag)).data.data
    },
    async preview(cal: Calendar, changes: Proposal = {}) {
      return (await post<Plan>('post', '/plans/previews', {
        ...changes,
        week_start: cal.week_start, input_revision: cal.input_revision,
        base_plan_id: cal.current?.id ?? null,
      })).data.data
    },
    async decide(plan: Plan, decision: Decision) {
      return (await post<Plan>('post', '/plans/' + plan.id + '/decisions', {
        base_plan_id: plan.base_plan_id, input_revision: plan.input_revision, decision,
      })).data.data
    },
    async history(week: string) {
      return (await client.get<Result<{ plans: Plan[] }>>('/plans', {
        params: { week_start: week, view: 'history' },
      })).data.data.plans
    },
  }
}
