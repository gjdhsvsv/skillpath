import { client, type Result } from './api'
import { requestWriter } from './learning'

export type Scope = 'future' | 'once'
export type Decision = 'confirm' | 'reject'
export interface Slot {
  weekday: number
  start_min: number
  end_min: number
}

export interface Entry {
  task_id: string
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

export interface Calendar {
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
    async save(cal: Calendar, scope: Scope, slots: Slot[]) {
      return (await post<Calendar>('post', '/calendar/rules', {
        input_revision: cal.input_revision, week_start: cal.week_start, scope, slots,
      })).data.data
    },
    async preview(cal: Calendar) {
      return (await post<Plan>('post', '/plans/previews', {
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
