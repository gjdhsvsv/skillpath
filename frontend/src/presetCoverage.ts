import { client, type Result } from './api'
import { firstThree, initialIdea, type Idea, type Starting } from './discovery'
import { contextualTitle, hasLessonExample } from './lessonContent'
import type { Options } from './learning'

export type PresetStep = { topic_id: string; title: string; language: string | null }
export type PresetSummary = { steps: PresetStep[]; removed: string[] }
export type Comparison = {
  routes: Record<string, PresetSummary | null>
  s4_learning: boolean
  writable: boolean
}
export type Proposal = Pick<Idea,'preferences'|'start'|'step_overrides'>
export type StartChoice = 'current' | 'default' | 'read'
export function filterValues(options: Options) {
  const {language, preferred_language, free_only, session_min, excluded_media_types, media_types} = options
  return { language, preferred_language, free_only, session_min,
    excluded_media_types:[...excluded_media_types], media_types:[...(media_types ?? [])] }
}

// Only carry topic and material IDs within their own template. A comparison
// never edits the original idea, including when the user leaves via Back.
export function proposal(id: string, source: Idea, filters: Options, choice: StartChoice): Proposal {
  const same = source.template_id === id
  const base = same ? source : initialIdea()
  const preferences: Options = {
    ...base.preferences, ...filterValues(filters), reuse_confirmed:filters.reuse_confirmed,
    target_topic_ids:[], required_level:'applied',
    known_topic_ids:[...base.preferences.known_topic_ids],
    selected_resources:{...base.preferences.selected_resources},
  }
  delete preferences.focus_only
  if (id !== 'sales-chart') delete preferences.chart_sample
  if (id === 'excel-monthly' && choice !== 'current') {
    preferences.known_topic_ids = choice === 'read' ? [...firstThree] : []
    return { preferences, start:choice, step_overrides:{} }
  }
  const start: Starting = base.start === 'fix' ? 'default' : base.start
  return { preferences, start,
    step_overrides:base.step_overrides ? {...base.step_overrides} : undefined }
}
export function confirmedProposal(proposed: Proposal, removed: string[]) {
  if (!removed.length) return proposed
  const selected_resources = {...proposed.preferences.selected_resources}
  for (const stage of removed) delete selected_resources[stage]
  return { ...proposed, preferences:{ ...proposed.preferences, selected_resources } }
}
export function level(counts: { chapter:number; example:number; missing:number }) {
  if (!counts.chapter && !counts.example) return '内容待补'
  if (counts.missing) return '部分步骤待补'
  return counts.chapter > counts.example ? '可跟练' : '主要靠示例'
}
export function coverageFor(id:string, summary:PresetSummary, s4:boolean) {
  const steps = summary.steps.map(s => ({
    title:contextualTitle(id,s.topic_id,s.title),
    example:hasLessonExample(id,s.topic_id,s4),
    chapter:s.language !== null,
    english:s.language === 'en',
  }))
  const counts = {
    chapter:steps.filter(s => s.chapter).length,
    example:steps.filter(s => !s.chapter && s.example).length,
    missing:steps.filter(s => !s.chapter && !s.example).length,
  }
  return { counts, grade:level(counts), english:steps.filter(s=>s.english).length,
    total:steps.length, first:steps[0]?.title, firstUsable:steps.find(s=>s.example || s.chapter)?.title,
    allExamples:steps.length > 0 && steps.every(s => s.example), removed:summary.removed }
}

const outcomes: Record<string,string> = {
  'python-basics':'从购物算账开始，拆分输入并累计有效金额。',
  'python-fast':'用函数和字典处理金额，分辨空值、错误和零。',
  'excel-monthly':'合并甲乙两张月报，查出少算的 50 元，写出后重新核对。',
  'file-organize':'先列改名清单，找出重名冲突，再用副本练习。',
  'sales-analysis':'区分零和缺失值，筛选销售明细并按门店汇总。',
  'sales-chart':'按门店读数，画出柱状图并检查导出的 PNG。',
  'html-tables':'从离线 HTML 提取静态表格，写出 CSV 并读回核对。',
  'public-api':'读模拟响应，分清缺失值和零，筛选 JSON 字段并复查 CSV。',
}
export function outcome(id:string, info:ReturnType<typeof coverageFor>, s4:boolean) {
  if (!info.firstUsable) return '暂时没有可直接学习的步骤。可以调整偏好，或先保留想法。'
  if (info.counts.missing)
    return '可先看「' + info.firstUsable + '」。仍有步骤缺少内容，暂不能连续跟练。'
  if (!s4 && id !== 'python-basics')
    return '可从「' + info.firstUsable + '」开始。当前只提供符合条件的章节和基础示例。'
  return outcomes[id] || '从「' + info.firstUsable + '」开始。'
}
export async function comparePresets(routes:Record<string,Options>, token:string, signal:AbortSignal) {
  return (await client.post<Result<Comparison>>('/discovery/preset-coverage',{ routes },{
    baseURL:'/api/v2', headers:{ 'X-CSRF-Token':token }, signal,
  })).data.data
}
