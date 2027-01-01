import { clock, type Calendar, type Entry, type Plan } from './calendar'
import { goalLabels } from './calendarProgress'

export interface HomePlan {
  item: Entry
  goalIds: string[]
  context: string
  when: string
}

// Read the confirmed version only. A check on one goal doesn't clear the
// reservation for a different goal. Unplaced tasks have no appointment.
export function homePlan(cal?: Pick<Calendar, 'today' | 'task_progress' | 'sample_clock'> & {
  current: Pick<Plan, 'mode' | 'items' | 'status'> | null
}): HomePlan | undefined {
  const plan = cal?.current
  if (!cal || plan?.status !== 'current') return
  const weekly = plan.mode === 'weekly'
  const next = plan.items.filter(e => e.change !== 'unplaced' &&
    (weekly ? e.list_order != null : e.day === cal.today))
  const order = (e: Entry) => e.start_min ?? e.list_order ?? Infinity
  next.sort((a,b) => order(a) - order(b))
  const labels = goalLabels(cal.task_progress ?? {})
  for (const item of next) {
    const progress = cal.task_progress?.[item.recommendation_id ?? item.task_id]
    const open = progress?.goals.filter(g => g.state === 'active' && !g.skipped &&
      g.mark !== 'checked' && g.mark !== 'legacy')
    if (progress && !open?.length) continue
    if (item.completed && !open?.some(g => g.mark === 'unchecked')) continue
    const when = weekly ? '本周清单 · 未指定日期' : item.start_min == null
      ? '今日清单 · 未指定时刻' : '今日 ' + clock(item.start_min) + '–' + clock(item.start_min + item.minutes)
    return {
      item, goalIds: open?.map(g => g.goal_id) ?? [],
      context: (open?.map(g => labels.get(g.goal_id)) ?? item.goal_titles).join('、'),
      when: (cal.sample_clock ? '示例时间 · ' : '') + when + ' · 预计 ' + item.minutes + ' 分钟' +
        (item.locked ? ' · 已锁定' : ''),
    }
  }
}

export function samePlanStep(next: HomePlan, goal: string, task: string | null) {
  return !next.item.recommendation_id && next.item.task_id === task && next.goalIds.includes(goal)
}
