import { client, type Result } from './api'

export const stateNames = { pending: '待确认', active: '学习中', paused: '已暂停', completed: '已完成', archived: '已归档' }
export const kinds = { course: '课程', skill: '技能', project: '成果' }
export const levels = { unknown: '未学习', learning: '学习中', struggling: '存在困难', understood: '基本理解', applied: '能够应用' }
export type Level = keyof typeof levels
export type Topic = {
  id: string; name: string; domain_id: string; description: string; level: Level
  review_requested: boolean; needs_review: boolean; progress_version: number; difficulty: number; minutes: number
}
export type Graph = {
  nodes: Topic[]; edges: { source: string; target: string; kind: 'contains' | 'related' | 'shared' | 'required' }[]
}
export type TopicDetail = Topic & {
  links: (Graph['edges'][number] & { name: string })[]
  tasks: { id: string; title: string; goal: string; goal_id: string; skipped: boolean; state: string }[]
  records: { id: string; local_day: string; title: string; feeling: string | null; result: string }[]
  evidence: { id: string; created_at: string; level: Level; reason: string; evidence_refs: string[] }[]
  materials: { item_id: string; resource_title: string; title: string; location: string | null; url: string | null }[]
}
export async function read<T>(path: string, params?: object) {
  return (await client.get<Result<T>>(path, { params })).data.data
}
