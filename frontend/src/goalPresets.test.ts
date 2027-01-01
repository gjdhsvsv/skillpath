import { afterEach, expect, onTestFinished, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { effectScope, reactive, ref } from 'vue'
import { client } from './api'
import { completedPractice, learning, optionsOf, type Domain, type Form, type Preset } from './learning'
import { useGoalDraft, useGoalPresets } from './useGoalDraft'

vi.mock('vue-router', () => ({
  useRoute: () => ({ query: { draft: 'key' } }),
  useRouter: () => ({ replace: vi.fn() }),
  onBeforeRouteLeave: vi.fn(),
}))

const monthly = { id: 'excel-monthly', title: '合并月报', criteria: '核对总额' }
const codes = ['python-basics', 'python-fast', 'file-organize', 'sales-analysis', 'sales-chart', 'html-tables', 'public-api']
const extensions = codes.map(id => ({ id, title: id, criteria: '完成 ' + id, topic_ids: ['py.dict', id] }))
const points = ['py.files', 'py.read', 'py.dict'].map(id => ({ id, name: id, description: '' }))

function setup(presets: Preset[] = [...extensions, { ...monthly, topic_ids: points.map(p => p.id) }]) {
  const domain = ref<Domain>({ id: 'python', title: 'Python', presets, starting_points: points, topics: points })
  const form = reactive<Form>({
    kind: 'project', domain_id: 'python', priority: 3, experience: '', target_topic_ids: [],
    media_types: [], excluded_media_types: [], required_level: 'applied', reuse_confirmed: true,
    mode: 'preset', analysis_id: null, title: '', criteria: '', description: '', deadline: null,
    known_topic_ids: [], language: 'any', free_only: true, preferred_language: null,
    session_min: null, selected_resources: {},
  })
  return { form, ...useGoalPresets(form, domain) }
}

afterEach(() => vi.restoreAllMocks())

test('新建目标优先 Python 基础语法、其次月报，其余已安装预设保持原序', () => {
  const editor = setup([monthly, ...extensions.slice(1), extensions[0]])
  expect(editor.presets.value.map(item => item.id)).toEqual(['python-basics', 'excel-monthly', ...codes.slice(1)])
  editor.changeMode('preset')
  expect(editor.form.template_id).toBe('python-basics')
  const withoutBasics = setup([...extensions.slice(1), monthly])
  withoutBasics.changeMode('preset')
  expect(withoutBasics.form.template_id).toBe('excel-monthly')
})

test('旧版单月报仍默认月报并显示原有基础项', () => {
  const legacy = setup([monthly])
  expect(legacy.presets.value).toEqual([monthly])
  legacy.changeMode('preset')
  expect(legacy.form.template_id).toBe('excel-monthly')
  legacy.form.title = '我修改过的标题'
  legacy.form.known_topic_ids = ['py.read']
  legacy.restore()
  expect(legacy.form).toMatchObject({
    template_id: 'excel-monthly', title: '我修改过的标题', known_topic_ids: ['py.read'],
  })
  expect(legacy.startingPoints.value).toEqual(points)
})

test('安装 Python 基础语法后，未记录预设编号的旧草稿仍按月报恢复，不回写', async () => {
  setActivePinia(createPinia())
  const scope = effectScope()
  onTestFinished(() => scope.stop())
  const api = learning('test')
  const { form, changeMode, restore } = setup()
  const content = {
    ...form, title: '门店月报', criteria: '核对各店总额', known_topic_ids: ['py.read'], selected_resources: { 1: 'original' },
  }
  delete content.template_id
  const draft = {
    key: 'key', source_ref: { kind: 'goal_draft' as const, id: 'draft' }, source_version: 2, saved_at: '', content,
  }
  vi.spyOn(api, 'draft').mockResolvedValue({ draft, tag: '"v2"' })
  const save = vi.spyOn(api, 'save').mockResolvedValue({ draft, tag: '"v3"' })
  const editor = scope.run(() => useGoalDraft(api, form))!
  changeMode('preset')
  expect(form.template_id).toBe('python-basics')
  await editor.open(restore)
  expect(form).toMatchObject({ ...content, template_id: 'excel-monthly' })
  await editor.flush()
  expect(save).not.toHaveBeenCalled()
})

test('换预设只保留亲自勾选且仍可跳过的基础，不把目标或前置自动记为已会', () => {
  const { form, changeMode, startingPoints } = setup()
  changeMode('preset', monthly.id)
  form.known_topic_ids = ['py.read']
  form.selected_resources = { 1: 'old' }
  changeMode('preset', 'public-api')
  expect(startingPoints.value.map(t => t.id)).toEqual(['py.dict'])
  expect(form).toMatchObject({
    title: 'public-api', criteria: '完成 public-api', known_topic_ids: [], target_topic_ids: [], selected_resources: {},
  })
  form.known_topic_ids = ['py.dict']
  changeMode('preset', 'html-tables')
  expect(form.known_topic_ids).toEqual(['py.dict'])
  changeMode('manual')
  expect(startingPoints.value).toEqual([])
  expect(form).toMatchObject({ template_id: null, known_topic_ids: [] })
  form.target_topic_ids = ['py.files']
  changeMode('preset')
  expect(form).toMatchObject({ template_id: 'python-basics', target_topic_ids: [], known_topic_ids: [] })
})

test('恢复草稿保留自定义文字，清掉旧的隐藏勾选', () => {
  const { form, restore, preset } = setup()
  Object.assign(form, {
    template_id: 'sales-analysis', title: '分析本季度销售', criteria: '核对销售额',
    known_topic_ids: ['py.read', 'py.dict'], selected_resources: { 1: 'stale' },
  })
  restore()
  expect(preset.value?.id).toBe('sales-analysis')
  expect(form).toMatchObject({
    title: '分析本季度销售', criteria: '核对销售额', known_topic_ids: ['py.dict'], selected_resources: {},
  })
})

test('原预设已卸载时转手填，打开不改草稿，预览前用原版本同步一次', async () => {
  setActivePinia(createPinia())
  const scope = effectScope()
  onTestFinished(() => scope.stop())
  const api = learning('test')
  const { form, restore } = setup([monthly])
  const draft = {
    key: 'key', source_ref: { kind: 'goal_draft' as const, id: 'draft' }, source_version: 2, saved_at: '',
    content: { ...form, template_id: 'sales-analysis', title: '季度销售', criteria: '核对销售额', known_topic_ids: ['py.dict'] },
  }
  vi.spyOn(api, 'draft').mockResolvedValue({ draft, tag: '"v2"' })
  const save = vi.spyOn(api, 'save').mockImplementation(async (_, content) => ({
    draft: { ...draft, content, source_version: 3 }, tag: '"v3"',
  }))
  const editor = scope.run(() => useGoalDraft(api, form))!
  await editor.open(restore)
  expect(form).toMatchObject({
    mode: 'manual', template_id: null, title: '季度销售', criteria: '核对销售额', known_topic_ids: [],
  })
  expect(editor.message.value).toContain('原预设未安装')
  expect(save).not.toHaveBeenCalled()
  await editor.flush(true)
  await editor.flush(true)
  expect(save).toHaveBeenCalledExactlyOnceWith('key', expect.objectContaining({ mode: 'manual' }), '"v2"')
})

test('草稿和预览发送同一预设编号，手填和一句话预览不指定预设', async () => {
  const api = learning('test')
  const write = vi.spyOn(client, 'request').mockResolvedValue({ data: { data: {} }, headers: {} })
  const preview = vi.spyOn(client, 'post').mockResolvedValue({ data: { data: {} } })
  const { form, changeMode } = setup()
  changeMode('preset', 'sales-chart')
  await api.save('key', form, '*')
  expect(write).toHaveBeenCalledWith(expect.objectContaining({
    url: '/drafts/goal/key', data: { content: expect.objectContaining({ template_id: 'sales-chart' }), base_version: null },
  }))
  await api.preview(form)
  expect(preview.mock.calls[0][1]).toMatchObject({ template_id: 'sales-chart', known_topic_ids: [], target_topic_ids: [] })
  for (const mode of ['manual', 'sentence'] as const) {
    changeMode(mode)
    if (mode === 'manual') form.title = '自选练习'
    else form.description = '我想画图表'
    await api.save('key', form, '"v1"')
    const saved = JSON.parse(JSON.stringify(write.mock.lastCall![0].data))
    expect(saved.content).not.toHaveProperty('template_id')
    await api.preview(form)
    expect(JSON.parse(JSON.stringify(preview.mock.lastCall![1]))).not.toHaveProperty('template_id')
  }
})

test('一句话命中扩展目标后，创建请求沿用预览返回的编号和原草稿版本', async () => {
  const api = learning('test')
  const { form, changeMode } = setup()
  changeMode('sentence')
  form.description = '从公开 API 整理数据'
  const goal = {
    title: '调用公开 API', criteria: '整理请求结果', template_id: 'public-api',
    kind: form.kind, domain_id: 'python', priority: 3, experience: '', deadline: null, options: optionsOf(form),
  }
  vi.spyOn(client, 'post').mockResolvedValue({ data: { data: { goal } } })
  const write = vi.spyOn(client, 'request').mockResolvedValue({ data: { data: {} } })
  const preview = await api.preview(form)
  const source = { source_ref: { kind: 'goal_draft' as const, id: 'draft' }, source_version: 8 }
  await api.create(preview.goal, { ...source, key: 'key', content: form, saved_at: '' })
  expect(write).toHaveBeenCalledWith(expect.objectContaining({
    url: '/goals', data: expect.objectContaining({ ...source, template_id: 'public-api', known_topic_ids: [] }),
  }))
})

test('本机建议改名和恢复草稿后仍用原预设，主动解除时保留文字并阻止按标题重新匹配', async () => {
  const api = learning('test')
  const write = vi.spyOn(client, 'request').mockResolvedValue({ data: { data: {} }, headers: {} })
  const preview = vi.spyOn(client, 'post').mockResolvedValue({ data: { data: {} } })
  const editor = setup()
  editor.changeMode('sentence')
  editor.form.description = '调用公开 API 整理数据'
  const goal = { title: '公开 API 练习', criteria: '核对导出结果', template_id: 'public-api' }
  editor.editSuggestion({ source: 'local', goal })
  editor.form.title = '整理 JSON 中的客户编号'
  await api.save('key', editor.form, '"v1"')
  const saved = JSON.parse(JSON.stringify(write.mock.lastCall![0].data)).content
  expect(saved).toMatchObject({ mode: 'preset', template_id: 'public-api', analysis_id: null })

  const restored = setup()
  Object.assign(restored.form, saved)
  restored.restore()
  await api.preview(restored.form)
  expect(preview.mock.lastCall![1]).toMatchObject({ template_id: 'public-api', title: '整理 JSON 中的客户编号' })
  restored.form.known_topic_ids = ['py.dict']
  restored.changeMode('manual')
  expect(restored.form).toMatchObject({
    title: '整理 JSON 中的客户编号', criteria: goal.criteria, description: '调用公开 API 整理数据',
    template_id: null, known_topic_ids: [],
  })
  restored.form.title = restored.form.description
  await api.preview(restored.form)
  expect(preview.mock.lastCall![1]).toMatchObject({ template_id: null, title: '调用公开 API 整理数据' })
})

test('外部建议即使携带同名预设也只保留分析来源，未安装的本机建议不回退到月报', async () => {
  const preview = vi.spyOn(client, 'post').mockResolvedValue({ data: { data: {} } })
  const { form, editSuggestion, changeMode } = setup([monthly])
  changeMode('sentence')
  const goal = { title: '合并 Excel 月报', criteria: '核对金额', template_id: monthly.id, analysis_id: 'call', missing: [] }
  editSuggestion({ source: 'ai', goal })
  expect(form).toMatchObject({ mode: 'manual', template_id: null, analysis_id: 'call', title: goal.title })
  await learning('test').preview(form)
  expect(preview.mock.lastCall![1]).toMatchObject({ template_id: null })
  editSuggestion({ source: 'local', goal: { ...goal, template_id: 'public-api' } })
  expect(form).toMatchObject({ mode: 'manual', template_id: null, analysis_id: null })
})

test('完成时按当前目标展示条件，只有明确的月报路线才引导月报练习', () => {
  const goal = {
    id: 'a', state: 'active' as const, is_sample: false, version: 1, task_count: 1, completed_count: 1,
    title: '合并 Excel 月报', criteria: '独立核对导出的编号',
  }
  const api = { ...goal, template_id: 'public-api' }
  const report = { ...goal, id: 'b', template_id: monthly.id, criteria: '核对门店金额' }
  expect(completedPractice([goal])).toMatchObject({ monthly: false, lookupGoalId: goal.id })
  expect(completedPractice([{ ...goal, is_sample: true }])?.lookupGoalId).toBeUndefined()
  expect(completedPractice([{ ...goal, template_id: null }])?.lookupGoalId).toBeUndefined()
  expect(completedPractice([api])).toEqual({ goals: [api], monthly: false })
  expect(completedPractice([report])?.monthly).toBe(true)
  expect(completedPractice([api, report])).toEqual({ goals: [api, report], monthly: false })
  expect(completedPractice([{ ...api, completed_count: 0 }])).toBeUndefined()
})
