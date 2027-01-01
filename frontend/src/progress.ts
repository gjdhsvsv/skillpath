import { client, type Result } from './api'

export const stateNames = { pending: '待确认', active: '学习中', paused: '已暂停', completed: '已完成', archived: '已归档' }
export const kinds = { course: '课程', skill: '技能', project: '成果' }
export const levels = { unknown: '未学习', learning: '学习中', struggling: '存在困难', understood: '基本理解', applied: '能够应用' }
export type Level = keyof typeof levels
export type Topic = {
  id: string; name: string; domain_id: string; description: string; difficulty: number; minutes: number
  level?: Level; review_requested?: boolean; needs_review?: boolean; progress_version?: number
  marked?: boolean; marked_at?: string | null
  counts?: import('./historySearch').Facet
}
export type Graph = {
  nodes: Topic[]; edges: { source: string; target: string; kind: 'contains' | 'related' | 'shared' | 'required' }[]
}
type Evidence = { id: string; created_at: string; level: Level; reason: string; evidence_refs: string[] }
export type TopicDetail = Topic & {
  links: (Graph['edges'][number] & { name: string })[]
  tasks: { id: string; title: string; goal: string; goal_id: string; skipped: boolean; state: string }[]
  records: { id: string; local_day: string; title: string; feeling: string | null; result: string | null }[]
  evidence?: Evidence[]
  history?: { status: { level: Level; updated_at: string } | null; evidence: Evidence[] }
  materials: { item_id: string; resource_title: string; title: string; location: string | null; url: string | null }[]
}

export function topicCaption(topic: Topic, facts: boolean) {
  if (facts && topic.counts) {
    const c = topic.counts
    return [topic.marked && '想再看',c.record && '有记录',c.note && '笔记 '+c.note,
      c.bookmark && '收藏 '+c.bookmark,c.outcome && '作品 '+c.outcome,
      !c.total && '暂无相关记录',c.total && !c.record && !c.note && !c.bookmark && !c.outcome && '相关内容 '+c.total,
    ].filter(Boolean).join(' · ')
  }
  if (facts) return topic.marked ? '想再看' : ''
  return [topic.level && levels[topic.level], topic.needs_review && '待复核',
    topic.review_requested && '待复习'].filter(Boolean).join(' · ')
}

export function firstTopic(nodes: Topic[], middle: string | undefined, facts: boolean) {
  const initial = middle ?? nodes[0]?.id
  if (facts) return initial
  return nodes.find(t => t.needs_review)?.id ?? nodes.find(t => t.level === 'struggling')?.id
    ?? nodes.find(t => t.level === 'learning')?.id ?? initial
}

export async function read<T>(path: string, params?: object) {
  return (await client.get<Result<T>>(path, { params })).data.data
}
