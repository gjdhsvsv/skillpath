import { client, type Result } from './api'
import type { GoalState, Step } from './learning'
import { contextualTitle, hasLessonExample } from './lessonContent'

export type Chapter = NonNullable<Step['material']> & { material_version: number; resource_id: string }
export type LessonNode = {
  node_id: string; topic_id: string; title: string; stage: number; stage_title: string
  checked: boolean; needs_review?: boolean; bookmarked?: boolean; task_id: string | null
  gap: string | null; material: Chapter | null
}
export type ExercisePosition = { exercise_code:string|null; stamp:string|null }
export type Mainline = {
  id?: string
  node_id: string | null; position?: string; position_version: number; in_trash?: boolean; unavailable?: boolean
}
export type Lesson = {
  chart_sample?: 'monthly'
  available_exercises?: string[]
  practice_position?: ExercisePosition
  goal_id: string; goal_title: string; goal_state: GoalState; goal_version: number
  template_id: string | null; criteria: string; achieved_at: string | null
  route_version: number; nodes: LessonNode[]; selected: string; resume: Mainline; today: string
  notes: { id: string; node_id: string; text: string; created_at: string }[]
  has_memo?: boolean
}
export const lessonPath = (goal: string) => '/goals/' + goal + '/learn'
export const reviewPath = (goal: string) => '/goals/' + goal + '/review'
export async function loadLesson(goal?: string, params?: { step?: string; task?: string; summary?: boolean }) {
  const path = goal ? '/goals/' + goal + '/lesson' : '/me/next-lesson'
  const plan = (await client.get<Result<Lesson | null>>(path, { baseURL: '/api/v2', params })).data.data
  for (const step of plan?.nodes ?? []) {
    step.title = contextualTitle(plan?.template_id, step.topic_id, step.title)
  }
  return plan
}

export function lessonAccess(template: string | null, step: Pick<LessonNode, 'topic_id' | 'material'>, s4 = false) {
  const example = hasLessonExample(template, step.topic_id, s4)
  const chapter = !!step.material
  const label = chapter ? (example ? '示例和章节' : '配套章节') : example ? '站内示例' : '暂无内容'
  return { example, chapter, available: chapter || example, label }
}

// Suggest a named destination without ever selecting it. Keep empty steps
// manually accessible for notes and preserve the user's current position.
export function lessonChoices(plan: Lesson, index: number, s4 = false) {
  const choices = plan.nodes.map((step, i) => ({
    ...lessonAccess(plan.template_id, step, s4), step, index: i,
  }))
  const later = choices.slice(index + 1)
  const next = later.find(n => n.available)
  const alternative = !choices[index]?.available && !next
    ? choices.slice(0, index).reverse().find(n => n.available) : undefined
  const chapter = !choices[index]?.chapter ? later.find(n => n.chapter) : undefined
  return { next, alternative, chapter: chapter === next ? undefined : chapter }
}
export function cardPath(plan: Lesson) {
  return ['completed', 'archived'].includes(plan.goal_state) ? reviewPath(plan.goal_id) : lessonPath(plan.goal_id)
}

// Preserve the original in-app destination without copying search terms to a login URL.
export function bookmark(path: string, query: Record<string, unknown>, hash: string) {
  const keys = ['id','draft','goal_id','day','week','tab','topic_id','resource_id','record_id',
    'manual','review_node','step','task','difficulty_id','domain_id','case','resume','favorites','presets','explore','exercise',
    'period','start','end','kind','page','item','reuse','outcome','lookback']
  const selected: Record<string, string> = {}
  for (const k of keys) {
    const value = query[k]
    if (typeof value === 'string' && value.length <= 180) selected[k] = value
  }
  return { path, query: selected, hash: /^#[a-z0-9-]{1,100}$/i.test(hash) ? hash : '' }
}
let pending: ReturnType<typeof bookmark> | undefined
export function rememberBookmark(path: string, query: Record<string, unknown>, hash: string) {
  pending = bookmark(path, query, hash)
}
export function afterLogin() {
  const target = pending
  pending = undefined
  return target || '/workspace'
}
