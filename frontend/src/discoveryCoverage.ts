import { contextualTitle, hasLessonExample } from './lessonContent'
import type { Preview, Step } from './learning'

export type Availability = 'chapter' | 'example' | 'missing'
export const availabilityText: Record<Availability,string> = {
  chapter:'配套章节', example:'仅站内示例', missing:'章节和示例待补',
}
const media: Record<string,string> = {
  tutorial:'教程', reference:'参考资料', video:'视频', document:'文档',
  book:'教材', course:'课程', project:'项目',
}
export function chapterFormat(item: NonNullable<Step['material']>) {
  const language = item.language === 'zh-CN' ? '中文' : item.language === 'en' ? '英文' : item.language
  return [language, item.kind && media[item.kind]].filter(Boolean).join(' · ')
}

// Work from the filtered plan. A discovery card or an unselected alternative
// does not count as either reading material or an in-lesson example.
export function routeCoverage(preview?: Preview, s4 = false) {
  const template = preview?.goal.template_id
  const stages = preview?.plan?.stages || []
  const steps = stages.flatMap(stage => stage.steps).map((step,index) => {
    const example = hasLessonExample(template, step.topic_id, s4)
    const availability: Availability = step.material ? 'chapter' : example ? 'example' : 'missing'
    return {
      step, example, availability, index:index+1,
      title:contextualTitle(template,step.topic_id,step.title),
    }
  })
  const chapters = steps.filter(s => s.availability === 'chapter')
  const examples = steps.filter(s => s.availability === 'example')
  const missing = steps.filter(s => s.availability === 'missing')
  const counts = { chapter:chapters.length, example:examples.length, missing:missing.length }
  const first = steps[0]
  const firstUsable = steps.find(s => s.availability !== 'missing')
  const firstChapter = chapters[0]
  const skipped = stages.flatMap(stage => stage.skipped)
  const english = chapters.filter(s => s.step.material?.language === 'en').length
  const byTopic = new Map(steps.map(s => [s.step.topic_id,s]))
  return { s4, stages, steps, chapters, examples, missing, counts, first, firstUsable, firstChapter,
    skipped, english, byTopic, hasChapters:chapters.length>0,
    startUnavailable:first?.availability === 'missing',
    chapterMinutes:chapters.reduce((t,s) => t+s.step.minutes,0) }
}
export type Coverage = ReturnType<typeof routeCoverage>
export function scopeDescription(info: Coverage) {
  if (!info.first) return ''
  const start = '从“' + info.first.title + '”开始，共 ' + info.steps.length + ' 步。'
  return (info.skipped.length ? '本次略过' + info.skipped.join('、') + '。' : '') + start
}
