import { expect, test, vi } from 'vitest'
import { createSSRApp, defineComponent, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { canExitPending, canVisitRoute, confirmExit } from './goalActions'
import type { Goal, Options, Step } from './learning'
import LearningStages from './LearningStages.vue'

const fixture = vi.hoisted(() => ({ member: false, open: vi.fn() }))
vi.mock('./store', () => ({ useAccount: () => ({ session: { learning_mode: { member: fixture.member } } }) }))
vi.mock('./study', () => ({ useStudy: () => ({ busy: false, open: fixture.open }) }))

const options: Options = {
  target_topic_ids: [], known_topic_ids: [], excluded_media_types: [],
  required_level: 'applied', reuse_confirmed: false, language: 'any', free_only: true,
  preferred_language: null, session_min: null, selected_resources: {},
}
const preset = { template_id: 'excel-monthly', options }

test('只向已开放待规划退出功能的本人展示直接达成或归档', () => {
  const mode = { member: true, features: ['goal_state'] }
  expect(canExitPending('pending', mode)).toBe(true)
  expect(canExitPending('active', mode)).toBe(false)
  expect(canExitPending('pending')).toBe(false)
  expect(canExitPending('pending', { member: true, features: [] })).toBe(false)
  expect(canExitPending('pending', { member: false, features: ['goal_state'] })).toBe(false)
})

test('待规划退出先解释日期影响，取消不执行', () => {
  const ask = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
  expect(confirmExit('archive', true, ask)).toBe(false)
  expect(ask).toHaveBeenLastCalledWith(expect.stringContaining('不会记录达成日期'))
  expect(confirmExit('complete', true, ask)).toBe(true)
  expect(ask).toHaveBeenLastCalledWith(expect.stringContaining('将记下达成日期'))
})

test('待规划可预览，全缺口路线可回看，直接退出后不再显示空路线入口', () => {
  expect(canVisitRoute({ ...preset, state: 'pending', has_route: false })).toBe(true)
  expect(canVisitRoute({ ...preset, state: 'active', has_route: true })).toBe(true)
  expect(canVisitRoute({ ...preset, state: 'archived', has_route: true })).toBe(true)
  expect(canVisitRoute({ ...preset, state: 'archived', has_route: false })).toBe(false)
  expect(canVisitRoute({ ...preset, state: 'completed', has_route: false })).toBe(false)
  expect(canVisitRoute({ ...preset, state: 'active' })).toBe(true)
})

async function stage(member: boolean, state: Goal['state'] = 'active') {
  fixture.member = member
  const goal: Goal = {
    ...preset, id: 'monthly', state, kind: 'project', domain_id: 'python', version: 1,
    title: '汇总月报', criteria: '合并明细', experience: '', deadline: null, priority: 1,
  }
  const base: Step = {
    title: '先读表格', task_id: 'read', topic_id: 'py.read', minutes: 10,
    completion_rule: '读取工作表', reason: '', device: 'computer', state: 'pending',
    material: { item_id: 'read-excel', title: '读表', resource_title: '教程', language: 'zh-CN', url: null },
  }
  const steps: Step[] = [
    base,
    { ...base, title: '未匹配', task_id: 'gap', material: null },
    { ...base, title: '稍后练习', task_id: 'later' },
    { ...base, title: '旧依据', task_id: 'old', node_id: 'review-id', state: 'review' },
    { ...base, title: '已勾练习', task_id: 'marked', state: 'completed' },
    { ...base, title: '不再练习', task_id: 'skipped', state: 'skipped' },
  ]
  const app = createSSRApp(LearningStages, {
    goal, stages: [{ ordinal: 1, title: '第一阶段', primary_title: null, milestone: '练习', steps }],
  })
  app.component('RouterLink', defineComponent({
    props: ['to'],
    setup(props, { slots }) {
      return () => h('a', { href: JSON.stringify(props.to) }, slots.default?.())
    },
  }))
  return renderToString(app)
}

test('试点的后续和已勾步骤可主动启动，缺口与略过项没有入口，整页不会自动计时', async () => {
  const html = await stage(true)
  expect(html).toContain('开始学习：稍后练习')
  expect(html).toContain('开始学习：已勾练习')
  expect(html).not.toContain('开始学习：未匹配')
  expect(html).not.toContain('开始学习：不再练习')
  expect(html).toContain('review_node')
  expect(html).toContain('review-id')
  expect(await stage(false)).not.toContain('开始学习：稍后练习')
  expect(await stage(true, 'paused')).not.toContain('开始学习')
  expect(fixture.open).not.toHaveBeenCalled()
})
