import { createPinia, setActivePinia } from 'pinia'
import { effectScope, type EffectScope } from 'vue'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { client } from './api'
import { initialIdea, restoreIdea, scopeFor, toggleStep } from './discovery'
import { compareChoices } from './discoveryChoices'
import type { Preview } from './learning'
import { useAccount } from './store'
import { useExploration } from './useExploration'

vi.mock('vue-router', () => ({
  onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn(),
  useRoute: () => ({ query: {} }), useRouter: () => ({ push: vi.fn() }),
}))
vi.mock('vue', async importOriginal => ({ ...await importOriginal<typeof import('vue')>(), onMounted: vi.fn() }))

const pins = { '1': 'pandas-start', '4': 'pandas-start' }
function monthly() {
  const i = initialIdea()
  i.source = i.template_id = 'excel-monthly'
  i.phrase = i.original = '合并月报'
  i.title = '我的月报'
  i.preferences.selected_resources = { ...pins }
  return i
}
function preview(available: number[], selected = false): Preview {
  const idea = monthly()
  const choice = { resource_id: 'pandas-start', title: 'pandas 入门', reason: '适用' }
  const stages = [1,2,3,4].map(ordinal => ({
    ordinal, title: '测试阶段', milestone: '', gaps: [], skipped: [],
    steps: [{ topic_id: 'py.step' + ordinal, title: '测试章节', minutes: 10, material: null,
      device: 'any', completion_rule: '', reason: '' }],
    primary: selected && available.includes(ordinal) ? choice : null,
    alternatives: !selected && available.includes(ordinal) ? [choice] : [],
  }))
  return { goal: { ...idea, options: idea.preferences }, missing: [], plan: { stages, gaps: [] }, input_revision: 1 }
}
let scope: EffectScope
const confirm = vi.fn()
beforeEach(() => {
  scope = effectScope()
  confirm.mockReset()
  vi.stubGlobal('window', Object.assign(new EventTarget(), { confirm }))
  setActivePinia(createPinia())
  useAccount().session = {
    account: { id: 'A', username: 'a', role: 'learner' }, csrf_token: 'synthetic',
    learning_mode: { member: true, features: ['discovery_v2'] },
  }
})
afterEach(() => {
  scope.stop()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function plan() {
  const e = scope.run(() => useExploration({}, vi.fn()))!
  e.state.value = { version: 1, dismissed: false, draft: monthly(), available_templates: [], favorites: [], writable: true }
  e.idea.value = monthly()
  e.view.value = 'plan'
  e.preview.value = preview([1,4],true)
  e.checking.value = false
  return e
}

test('只改时长、语言优先级与偏好形式，保留两处主材料', async () => {
  const e = plan()
  const post = vi.spyOn(client, 'post')
  await e.changePreferences({ ...e.idea.value.preferences, session_min: 15, preferred_language: 'zh-CN', media_types: ['tutorial'] })
  expect(e.idea.value.preferences.selected_resources).toEqual(pins)
  expect(confirm).not.toHaveBeenCalled()
  expect(post).not.toHaveBeenCalled()
})

test('先核对资格，取消不改草稿，确认保留候选中仍可用的第 4 阶段', async () => {
  const e = plan()
  const post = vi.spyOn(client, 'post').mockResolvedValue({ data: { data: preview([4]) } })
  confirm.mockReturnValueOnce(false).mockReturnValueOnce(true)
  const original = JSON.stringify(e.idea.value)
  await e.startAt('read')
  expect(e.controlVersion.value).toBe(1)
  expect(JSON.stringify(e.idea.value)).toBe(original)
  expect(confirm.mock.calls[0][0]).toMatch(/第 1 阶段《pandas 入门》/)
  expect(confirm.mock.calls[0][0]).not.toContain('第 4 阶段')
  await e.startAt('read')
  expect(e.idea.value.preferences.selected_resources).toEqual({ '4': 'pandas-start' })
  expect(e.idea.value.preferences.known_topic_ids).toEqual(['py.files','py.read','py.dict'])
  expect(post.mock.calls[0][1]).toMatchObject({ selected_resources: {}, known_topic_ids: ['py.files','py.read','py.dict'] })
})

test.each([
  { language: 'zh-CN' as const }, { language: 'en' as const }, { free_only: true }, { excluded_media_types: ['video'] },
])('严格条件不放宽，取消不清空用户材料 %j', async change => {
  const e = plan()
  e.idea.value.preferences.free_only = false
  const post = vi.spyOn(client, 'post').mockResolvedValue({ data: { data: preview([]) } })
  confirm.mockReturnValueOnce(false).mockReturnValueOnce(true)
  const original = JSON.stringify(e.idea.value)
  await e.changePreferences({ ...e.idea.value.preferences, ...change })
  expect(JSON.stringify(e.idea.value)).toBe(original)
  await e.changePreferences({ ...e.idea.value.preferences, ...change })
  expect(post.mock.calls[0][1]).toMatchObject(change)
  expect(e.idea.value.preferences).toMatchObject(change)
  expect(e.idea.value.preferences.selected_resources).toEqual({})
})

test('预览异常或等待期间编辑标题均不能提交旧选项', async () => {
  const e = plan()
  vi.spyOn(client, 'post').mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(async () => {
      e.idea.value.title = '新名称'
      return { data: { data: preview([]) } }
    })
  await e.startAt('read')
  expect(e.issue.value).toBeTruthy()
  await e.startAt('read')
  expect(e.idea.value.title).toBe('新名称')
  expect(e.idea.value.preferences.selected_resources).toEqual(pins)
  expect(e.idea.value.start).toBe('default')
  expect(confirm).not.toHaveBeenCalled()
})

test('手动加回字典、另选略过项，换起点与重开都保留，恢复全部才清空选择', async () => {
  const e = plan()
  vi.spyOn(client, 'post').mockResolvedValue({ data: { data: preview([4]) } })
  confirm.mockReturnValue(true)
  await e.startAt('read')
  await e.toggleSkipped('py.dict')
  e.idea.value = restoreIdea(e.idea.value)!
  await e.startAt('simple')
  await e.toggleSkipped('py.files')
  await e.startAt('read')
  expect(e.idea.value.preferences.known_topic_ids).toEqual(['py.files','py.read'])
  await e.startAt('default')
  expect(e.idea.value.preferences.known_topic_ids).toEqual(['py.files'])
  await e.resetSkipped()
  expect(e.idea.value.preferences.known_topic_ids).toEqual([])
  expect(e.idea.value.preferences.selected_resources).toEqual({ '4': 'pandas-start' })
})

test('老草稿按实际略过项还原，手动选择优先，单步排错不改标题', () => {
  const i = monthly()
  i.start = 'read'
  i.preferences.known_topic_ids = ['py.files','py.read']
  scopeFor(i,'fix')
  expect(i.preferences.known_topic_ids).toEqual([])
  expect(i.title).toBe('我的月报')
  scopeFor(i,'read')
  expect(i.preferences.known_topic_ids).toEqual(['py.files','py.read'])
  toggleStep(i,'py.dict')
  expect(i.preferences.known_topic_ids).toContain('py.dict')
})

test('单步排错阶段号变化时只保留覆盖同一学习内容的材料', () => {
  const old = monthly()
  const next = monthly()
  scopeFor(next,'fix')
  const trial = preview([1])
  trial.plan!.stages[0].steps[0].topic_id = 'py.step4'
  const match = compareChoices(old,next,preview([1,4],true),trial)
  expect(match.kept).toEqual({ '1': 'pandas-start' })
  expect(match.prompt).toContain('第 1 阶段')
  expect(match.prompt).not.toContain('第 4 阶段')
})

test('改学习方式保留有效选材，解除预设前必须允许取消', async () => {
  const e = plan()
  vi.spyOn(client, 'post').mockResolvedValue({ data: { data: preview([1,4]) } })
  await e.changeKind('course')
  expect(e.idea.value.preferences.selected_resources).toEqual(pins)
  expect(e.idea.value.kind).toBe('course')
  confirm.mockReturnValueOnce(false).mockReturnValueOnce(true)
  await e.editScope()
  expect(e.idea.value.template_id).toBe('excel-monthly')
  expect(e.idea.value.preferences.selected_resources).toEqual(pins)
  await e.editScope()
  expect(e.idea.value.template_id).toBeNull()
  expect(e.idea.value.preferences.selected_resources).toEqual({})
  expect(e.idea.value.title).toBe('我的月报')
})

test('已产生版本冲突时不提交材料、起点或偏好', async () => {
  const e = plan()
  const post = vi.spyOn(client, 'post')
  const original = JSON.stringify(e.idea.value)
  e.stale.value = true
  e.chooseResource(1, 'invalid')
  await e.changePreferences({ ...e.idea.value.preferences, language: 'zh-CN' })
  await e.toggleSkipped('py.dict')
  expect(post).not.toHaveBeenCalled()
  expect(JSON.stringify(e.idea.value)).toBe(original)
})

test('建目标成功后确认路线失败，仍使用原目标，不再创建另一个', async () => {
  const e = plan()
  e.claim(true)
  const pending = {
    ...e.idea.value, id: 'target', version: 1, state: 'pending', options: e.idea.value.preferences,
  }
  vi.spyOn(client, 'post').mockResolvedValueOnce({ data: { data: preview([1,4],true) } })
    .mockResolvedValue({ data: { data: { kind: 'append' } } })
  await e.evaluate(false)
  const write = vi.spyOn(client, 'request').mockResolvedValueOnce({ data: { data: pending } })
    .mockRejectedValue(new Error('lost'))
  e.finish(false)
  await vi.waitFor(() => expect(e.busy.value).toBe(false))
  expect(e.goal.value?.id).toBe('target')
  expect(e.issue.value).toContain('目标已保存')
  e.finish(false)
  await vi.waitFor(() => expect(e.busy.value).toBe(false))
  expect(write.mock.calls.map(c => c[0].url)).toEqual(['/goals','/goals/target/routes','/goals/target/routes'])
})
