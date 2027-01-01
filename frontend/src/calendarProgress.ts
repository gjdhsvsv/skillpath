export interface LoggedTime {
  records: number
  actual_sec: number | null
  estimated_sec: number | null
  unknown: number
}

export interface CalendarGoal {
  goal_id: string
  title: string
  state: string
  skipped: boolean
  mark: 'checked' | 'unchecked' | 'legacy' | 'review' | 'unknown'
  logged: LoggedTime
}

export interface TaskProgress {
  goals: CalendarGoal[]
  logged: LoggedTime
}

export type ProgressByEntry = Record<string, TaskProgress>

// Retain the public ID as the value even if a title becomes unique again.
// Disambiguate same-name entries with the shortest distinct ID prefix.
export function goalLabels(progress: ProgressByEntry) {
  const goals = new Map<string, string>()
  const names = new Map<string, string[]>()
  for (const task of Object.values(progress)) {
    for (const g of task.goals) {
      if (goals.has(g.goal_id)) continue
      goals.set(g.goal_id, g.title)
      if (!names.has(g.title)) names.set(g.title, [])
      names.get(g.title)!.push(g.goal_id)
    }
  }
  for (const [name, ids] of names) {
    if (ids.length <= 1) continue
    let width = 4
    while (new Set(ids.map(id => id.slice(0,width))).size !== ids.length) width++
    for (const id of ids) goals.set(id, name + ' · ' + id.slice(0,width))
  }
  return goals
}

export function selectedGoal(progress:TaskProgress | undefined, id:string) {
  return progress?.goals.find(g => g.goal_id === id)
}

export function goalState(g:CalendarGoal) {
  const status = g.state === 'paused' ? '已暂停' : g.state === 'completed' ? '目标已达成' :
    g.state === 'archived' ? '已归档' : ''
  const mark = { checked:'已勾选', unchecked:'未勾选', legacy:'旧记录完成', review:'依据待核对', unknown:'未留存单独勾选信息' }
  return [status, g.skipped ? '已略过' : '', mark[g.mark]].filter(Boolean).join(' · ')
}

export function markSummary(goals:CalendarGoal[]) {
  const active = goals.filter(g => g.state === 'active' && !g.skipped)
  if (goals.length < 2 || !active.length) return ''
  const explicit = active.filter(g => g.mark === 'checked').length
  const other = active.filter(g => !['checked','unchecked'].includes(g.mark)).length
  const count = active.length + (active.length === goals.length ? ' 个目标' : ' 个在学目标')
  if (other) return count + '中明确勾选 ' + explicit + ' 个，另有 ' + other + ' 个需查看来源'
  return count + '中已勾 ' + explicit + ' 个'
}

function duration(seconds:number) {
  if (seconds === 0) return '0 秒'
  const rest = seconds % 60
  return [seconds >= 60 ? Math.floor(seconds / 60) + ' 分钟' : '', rest ? rest + ' 秒' : ''].filter(Boolean).join(' ')
}

export function loggedLabel(time:LoggedTime) {
  if (!time.records) return ''
  return [
    time.actual_sec === null ? '' : '实记 ' + duration(time.actual_sec),
    time.estimated_sec === null ? '' : '估算记录 ' + duration(time.estimated_sec),
    time.unknown ? time.unknown + ' 次未计时' : '',
  ].filter(Boolean).join(' · ')
}
