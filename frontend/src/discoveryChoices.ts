import type { Idea } from './discovery'
import type { Preview, PreviewStage } from './learning'

function includes(stage: PreviewStage, id: string) {
  return [stage.primary, ...stage.alternatives].some(candidate => candidate?.resource_id === id)
}

/** Use the server's actual set of eligible materials. Do not infer eligibility from a label. */
export function compareChoices(before: Idea, after: Idea, oldView?: Preview, candidate?: Preview) {
  const oldStages = oldView?.plan?.stages ?? []
  const stages = candidate?.plan?.stages ?? []
  const kept: Record<string,string> = {}
  const removed: string[] = []
  const sameScope = before.template_id === after.template_id
    && !!before.preferences.focus_only === !!after.preferences.focus_only
    && before.domain_id === after.domain_id
  for (const [index, id] of Object.entries(before.preferences.selected_resources)) {
    const current = oldStages.find(stage => stage.ordinal === Number(index))
    const picked = current && [current.primary, ...current.alternatives].find(pick => pick?.resource_id === id)
    const target = stages.find(stage => includes(stage,id) && (sameScope
      ? stage.ordinal === Number(index)
      : current?.steps.some(step => stage.steps.some(next => next.topic_id === step.topic_id))))
    if (target && (!kept[target.ordinal] || kept[target.ordinal] === id)) {
      kept[target.ordinal] = id
    } else {
      const title = picked ? '《' + picked.title + '》' : '的手选材料'
      const chapter = current?.steps.find(step => step.material?.resource_title === picked?.title)
      const language = chapter?.material?.language
      const detail = [current?.title, language === 'en' ? '英文' : language === 'zh-CN' ? '中文' : ''].filter(Boolean)
      removed.push('第 ' + index + ' 阶段' + title + (detail.length ? '（' + detail.join(' · ') + '）' : ''))
    }
  }
  const previous = before.preferences
  const p = after.preferences
  const cause = p.language !== previous.language && p.language !== 'any'
    ? '改为' + (p.language === 'zh-CN' ? '仅中文' : '仅英文') + '后'
    : p.free_only && !previous.free_only ? '改为仅免费后'
    : p.excluded_media_types.some(kind => !previous.excluded_media_types.includes(kind)) ? '排除这种资料形式后'
    : before.start !== after.start || String(previous.known_topic_ids) !== String(p.known_topic_ids)
      ? '调整起点或略过步骤后' : '按当前范围和选材条件'
  return {
    kept,
    prompt: removed.length
      ? cause + '，以下手选材料不能继续作为本次路线的主材料。\n' + removed.join('\n') +
        '\n\n确定后只移出以上选择，按新条件重新匹配。取消将保留原来的设置和材料。'
      : '',
  }
}
