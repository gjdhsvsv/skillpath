import type { LocationQuery, RouteLocationNormalizedLoaded } from 'vue-router'
import { offsetDay, weekday } from './calendar'
import { intervalError, validDate } from './historySummary'

type Location = Pick<RouteLocationNormalizedLoaded, 'path' | 'query'>
const sections: Record<string, Record<string, string>> = {
  '/workspace': {},
  '/explore': {},
  '/goals': { '/goals': '学习目标', '/calendar': '学习日历', '/profile': '学习档案' },
  '/resources': { '/resources': '资源库', '/knowledge': '知识图谱', '/exercises': '练习素材' },
  '/history': {
    '/history': '学习回顾', '/records': '学习记录', '/journals': '日志与补录',
    '/outcomes': '学习成果', '/analysis': '学习分析', '/search': '检索学习内容',
  },
  '/settings': { '/settings': '个人设置', '/account': '我的账号', '/services': 'AI 授权与活动', '/privacy': '数据与回收站' },
}

export function sectionOf(path: string) {
  if (path === '/goals/new') return '/explore'
  if (path.startsWith('/goals/')) return '/goals'
  return Object.keys(sections).find(parent => path in sections[parent]) || path
}

export function sectionLinks(path: string) {
  // Settings already has dedicated shortcuts. Keep the lesson and route focused.
  if (path === '/settings' || path.startsWith('/goals/')) return []
  return Object.entries(sections[sectionOf(path)] ?? {})
}

const goalPages = ['/knowledge','/resources','/records','/outcomes','/journals','/search','/history','/analysis']
const topicPages = ['/knowledge','/resources','/search']
const datePages = ['/knowledge','/records','/journals','/history','/search','/analysis']
export function currentGoal({path, query}: Location) {
  const id = path === '/goals' ? query.id : goalPages.includes(path) ? query.goal_id
    : /^\/goals\/([^/]+)(?:\/(?:learn|review))?$/.exec(path)?.[1]
  return typeof id === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id) ? id : undefined
}

function period({path,query}: Location) {
  const { start, end, day, week } = query
  if (path === '/records' && validDate(day)) return {start:day,end:day}
  if (validDate(start) && validDate(end) && !intervalError(start,end)) return {start,end}
  if (path === '/history' && query.period === 'month' && validDate(day)) {
    const first = day.slice(0,8) + '01'
    const last = new Date(first + 'T00:00:00Z')
    last.setUTCMonth(last.getUTCMonth()+1, 0)
    return {start:first,end:last.toISOString().slice(0,10)}
  }
  const ref = path === '/history' ? day : week
  if (validDate(ref) && ref <= '9999-12-26') {
    const monday = offsetDay(ref, -weekday(ref))
    return {start:monday,end:offsetDay(monday,6)}
  }
}

// Only transfer filters understood by the destination. Never copy an editor ID,
// a search phrase, a private history slot, or the parameters of a write action.
export function destination(from: Location, path: string, id = currentGoal(from)) {
  const query: LocationQuery = {}
  if (id && path === '/goals') query.id = id
  if (id && goalPages.includes(path)) query.goal_id = id
  if (id === currentGoal(from) && topicPages.includes(from.path) && topicPages.includes(path)) {
    const topic = from.query.topic_id
    if (typeof topic === 'string' && /^[\w.-]{1,100}$/.test(topic)) query.topic_id = topic
  }
  if (datePages.includes(from.path) && datePages.includes(path)) {
    const range = period(from)
    if (range && path === '/analysis') {
      if (!weekday(range.start) && offsetDay(range.start,6) === range.end) query.week = range.start
    } else if (range && (range.end < '9999-12-31' || !['/records','/journals'].includes(path))) {
      Object.assign(query, range)
    }
  }
  return { path, query }
}
