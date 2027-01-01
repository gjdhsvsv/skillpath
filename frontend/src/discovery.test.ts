import { createPinia, setActivePinia } from 'pinia'
import { effectScope, ref, type EffectScope } from 'vue'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { client } from './api'
import { canPlan, discoveryApi, goalBody, initialIdea, minutes, planBody, restoreIdea, savedIdea,
  scopeFor, type Discovery, type Idea } from './discovery'
import type { Goal } from './learning'
import { useAccount } from './store'
import { useDiscoveryDraft } from './useDiscoveryDraft'

vi.mock('vue-router', () => ({ onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn() }))
vi.mock('vue', async importOriginal => ({ ...await importOriginal<typeof import('vue')>(), onMounted: vi.fn() }))

const token = 'pilot'
const response = (value: unknown) => ({ data: { data: value }, headers: {} })
const empty: Discovery = {
  version: 0, dismissed: false, favorites: [], draft: null, writable: true, available_templates: [],
}
let scope: EffectScope

beforeEach(() => {
  scope = effectScope()
  vi.stubGlobal('window', new EventTarget())
  setActivePinia(createPinia())
  useAccount().session = {
    account: { id: 'pilot', username: 'pilot', role: 'learner' }, csrf_token: token,
    learning_mode: { member: true, features: ['discovery_v2'] },
  }
})

afterEach(() => {
  scope.stop()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function edit() {
  const idea = ref(initialIdea())
  idea.value.title = '窗口甲的想法'
  const state = ref<Discovery>({ ...empty })
  const editor = scope.run(() => useDiscoveryDraft(discoveryApi(token), idea, state))!
  editor.claim()
  return { ...editor, state, idea }
}

test.each(['清空', '替换'])('丢回执后同键重放，另一窗口%s时阻止继续消费', async action => {
  const draft = action === '清空' ? null : { ...initialIdea(), title: '窗口乙的新草稿' }
  const send = vi.spyOn(client, 'request').mockRejectedValueOnce(new Error('lost'))
    .mockResolvedValueOnce(response({ ...empty, version: 2, draft }))
  const editor = edit()
  expect(await editor.flush()).toBe(false)
  expect(await editor.flush()).toBe(false)
  const keys = send.mock.calls.map(call => call[0].headers?.['Idempotency-Key'])
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
  expect(editor.stale.value).toBe(true)
  expect(editor.problem.value).toContain('另一窗口')
  expect(editor.state.value.version).toBe(0)
  expect(editor.idea.value.title).toBe('窗口甲的想法')
  expect(editor.dirty.value).toBe(true)
  expect(await editor.patch({ draft: null })).toBe(false)
  expect(send).toHaveBeenCalledTimes(2)
})

test('正常重试时只前进一个版本，再次保存不重复发请求', async () => {
  const editor = edit()
  const send = vi.spyOn(client, 'request').mockRejectedValueOnce(new Error('lost'))
    .mockResolvedValueOnce(response({ ...empty, version: 1, draft: editor.idea.value }))
  expect(await editor.flush()).toBe(false)
  expect(await editor.flush()).toBe(true)
  expect(await editor.flush()).toBe(true)
  expect(editor.dirty.value).toBe(false)
  expect(editor.state.value.version).toBe(1)
  expect(send).toHaveBeenCalledTimes(2)
})

test.each(['VERSION_MISMATCH', 'FEATURE_DISABLED'])('409 区分版本变化和停写，均保留输入 %s', async code => {
  const editor = edit()
  const send = vi.spyOn(client, 'request').mockRejectedValue({
    isAxiosError: true, response: { status: 409, data: { error: { code } } },
  })
  expect(await editor.flush()).toBe(false)
  expect(editor.dirty.value).toBe(true)
  expect(editor.problem.value).toContain(code === 'FEATURE_DISABLED' ? '仅可查看' : '另一窗口')
  expect(editor.state.value.writable).toBe(code !== 'FEATURE_DISABLED')
  expect(editor.idea.value.title).toBe('窗口甲的想法')
  expect(await editor.flush()).toBe(false)
  expect(send).toHaveBeenCalledTimes(1)
})

test('草稿只恢复可编辑字段，避免丢失条件、低版本异常或多余来源进入建目标请求', () => {
  const item = initialIdea({ preferred_language: 'en', media_types: ['book'] })
  item.preferences.selected_resources = { '1': 'chapter' }
  item.tried.push('file-organize')
  const found = restoreIdea(item)!
  expect(found).toEqual(item)
  found.tried.push('case-match')
  found.preferences.selected_resources['1'] = 'different'
  expect(item.preferences.selected_resources['1']).toBe('chapter')
  expect(item.tried).toEqual(['file-organize'])
  for (const bad of [
    { preferences: null }, { source: 1 }, { title: {} }, { criteria: null }, { tried: [1] },
    { return_to: '/foreign' }, { start: 'auto' }, { priority: 7 }, { kind: 'bad' },
  ]) expect(restoreIdea({ ...item, ...bad } as Idea)).toBeUndefined()
  for (const bad of [
    { media_types: {} }, { known_topic_ids: [null] }, { selected_resources: null },
    { selected_resources: { '1': 2 } }, { language: 'invalid' }, { target_topic_ids: 'py.rename' },
  ]) expect(restoreIdea({ ...item, preferences: { ...item.preferences, ...bad } } as Idea)).toBeUndefined()
  const extended = { ...item, preferences: { ...item.preferences, source_ref: 'foreign' } }
  expect(goalBody(restoreIdea(extended)!)).not.toHaveProperty('source_ref')
})

test.each(['zh-CN','en'] as const)('本次严格语言 %s 和排除视频不清除原全局优先项', async language => {
  const manual = { preferred_language: language === 'en' ? 'zh-CN' : 'en', media_types: ['video','book'], major: '设计' }
  const profile = { exists: true, manual, disabled_inferences: ['session_min'] }
  vi.spyOn(client, 'get').mockResolvedValue({ ...response(profile), headers: { etag: '"v3"' } })
  const send = vi.spyOn(client, 'request').mockResolvedValue(response({}))
  const p = initialIdea().preferences
  await discoveryApi(token).makeDefault({ ...p, language, excluded_media_types: ['video'], media_types: ['book'] })
  expect(send.mock.calls[0][0]).toMatchObject({ url: '/me/profile', headers: { 'If-Match': '"v3"' },
    data: { ...manual, disabled_inferences: ['session_min'] } })
  expect(send.mock.calls[0][0].data).not.toHaveProperty('excluded_media_types')
})

test('明确优先项可以保存至此前为空的档案', async () => {
  vi.spyOn(client, 'get').mockResolvedValue(response({ exists: false, manual: {}, disabled_inferences: [] }))
  const send = vi.spyOn(client, 'request').mockResolvedValue(response({}))
  await discoveryApi(token).makeDefault(initialIdea({ preferred_language: 'zh-CN', media_types: ['book'] }).preferences)
  expect(send.mock.calls[0][0]).toMatchObject({ headers: { 'If-None-Match': '*' },
    data: { preferred_language: 'zh-CN', media_types: ['book'] } })
})

test('月报从读取起点切到单步排错再恢复，预览选择重置，建目标不夹带探索状态', () => {
  const item = initialIdea()
  item.source = 'excel-monthly'
  item.title = '  月报  '
  item.criteria = ' '
  item.preferences.selected_resources = { '1': 'chapter' }
  scopeFor(item, 'read')
  expect(item.preferences.known_topic_ids).toEqual(['py.files','py.read','py.dict'])
  expect(item.preferences.selected_resources).toEqual({})
  scopeFor(item, 'fix')
  expect(canPlan(item)).toBe(true)
  expect(goalBody(item)).toMatchObject({ title: '月报', criteria: undefined, template_id: null,
    focus_only: true, target_topic_ids: ['py.rename'], known_topic_ids: [] })
  expect(goalBody(item)).not.toHaveProperty('source')
  scopeFor(item, 'new')
  expect(item.template_id).toBe('excel-monthly')
  expect(item.preferences.target_topic_ids).toEqual([])
  expect(item.preferences).not.toHaveProperty('focus_only')
})

test('仅无既有范围的待规划目标可带模板，材料和缺口分别估时', () => {
  const goal: Goal = {
    id: 'g', version: 2, state: 'pending', title: '月报', domain_id: 'python', kind: 'project',
    priority: 3, experience: '', criteria: '', template_id: null, deadline: null, options: initialIdea().preferences,
  }
  const item = savedIdea(goal)
  item.template_id = 'excel-monthly'
  expect(planBody(item, goal)).toMatchObject({ goal_version: 2, template_id: 'excel-monthly' })
  goal.options.target_topic_ids.push('py.rename')
  expect(planBody(item, goal)).not.toHaveProperty('template_id')
  expect(item.preferences.target_topic_ids).toEqual([])
  expect(minutes([{ material: {}, minutes: 8 }, { material: null, minutes: 5 }, { material: {}, minutes: 2 }]))
    .toEqual({ chapters: 10, missing: 5 })
})
