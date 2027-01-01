import type { LearningMode } from './api'
import type { Goal, GoalState } from './learning'

// A pending goal can open the preview. After a direct exit even a template
// does not imply a saved route. Older servers do not return has_route.
export function canVisitRoute(goal: Pick<Goal, 'state' | 'has_route' | 'template_id' | 'options'>) {
  if (goal.state !== 'pending' && goal.has_route !== undefined) return goal.has_route
  return !!(goal.template_id || goal.options.target_topic_ids.length)
}

export function canExitPending(state: GoalState | undefined, mode?: LearningMode) {
  return state === 'pending' && !!mode?.member && mode.features.includes('goal_state')
}

export function confirmExit(action: string, pending: boolean, ask: (message: string) => boolean) {
  if (action === 'complete') return ask(pending
    ? '确认你已经达成这个目标？将记下达成日期，不会创建路线或日程。'
    : '即使还有未做的练习，也由你决定是否达成。确认完成这个目标？')
  if (action === 'archive') return ask(pending
    ? '直接归档这个目标？不会记录达成日期，也不会创建路线或日程。'
    : '归档后退出日常安排，保留已有的达成状态和记录。确认归档？')
  return true
}
