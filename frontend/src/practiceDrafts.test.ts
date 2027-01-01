import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { effectScope, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { api } from './api'
import { exerciseTitle } from './practiceMonthly'
import { useAccount } from './store'
import { practiceDrafts, type Snapshot } from './practiceDrafts'

const scopes: ReturnType<typeof effectScope>[] = []
const storage = new Map<string,string>()
const empty: Snapshot = { draft_epoch:1, draft_versions:{}, drafts:[] }
const content = '  先核对单位\n  再改列名。'
const sample: Snapshot = { draft_epoch:1, draft_versions:{ '03':1 }, drafts:[
  { exercise_code:'03', kind:'correction', version:1, text:content, saved_at:'2026-12-31',
    record_id:'old', record_unavailable:false },
] }
beforeEach(() => {
  storage.clear()
  setActivePinia(createPinia())
  vi.stubGlobal('sessionStorage', {
    getItem:(key:string) => storage.get(key) ?? null,
    setItem:(key:string, text:string) => storage.set(key,text),
    removeItem:(key:string) => storage.delete(key),
  })
})
afterEach(() => {
  scopes.splice(0).forEach(scope => scope.stop())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function start(state = empty, goal = 'goal', node = 'rename', owner = 'self', token = 'token_test') {
  const scope = effectScope()
  scopes.push(scope)
  const view = scope.run(() => practiceDrafts(owner, token, goal, node, true))!
  await view.merge(state, true, () => true)
  return view
}
test('批量保留按最后编辑排序，预览不改顺序，临时恢复后仍可继续编辑', async () => {
  const v = await start()
  v.at('04').value.text = '先写第四组'
  await nextTick()
  v.at('02').value.text = '再写第二组'
  await vi.waitFor(() => expect(storage.size).toBe(2))
  expect(v.byEdit(v.dirty.value)).toEqual(['04','02'])
  const restored = await start()
  expect(restored.at('01').value.text).toBe('')
  expect(restored.byEdit(restored.dirty.value)).toEqual(['04','02'])
  restored.at('04').value.text += '。'
  await nextTick()
  expect(restored.byEdit(restored.dirty.value)).toEqual(['02','04'])
})
test('续学组显示准确名称，原组失效时不换成另一组', () => {
  expect(exerciseTitle('04',['01','04'])).toBe('04 追加丙店')
  expect(exerciseTitle('04',['01'])).toContain('原练习组暂不可用')
  expect(exerciseTitle('05')).toContain('旧记录')
})
test('同一次登录恢复两组临时原文、类型与关联，另一步、目标、账号、会话不可见', async () => {
  const v = await start()
  Object.assign(v.at('03').value,{ kind:'correction', text:content, record_id:'one' })
  Object.assign(v.at('02').value,{ kind:'method', text:'第二种' })
  await vi.waitFor(() => expect(storage.size).toBe(2))
  expect(JSON.stringify([...storage])).not.toMatch(/核对单位|第二种|token_test/)
  expect((await start(empty,'another')).dirty.value).toEqual([])
  expect((await start(empty,'goal','read')).dirty.value).toEqual([])
  expect((await start(empty,'goal','rename','other')).dirty.value).toEqual([])
  const next = await start()
  expect(next.dirty.value).toEqual(['02','03'])
  expect(next.action('03')).toMatchObject({kind:'correction', text:content, version:0, record_id:'one'})
  expect(next.action('02')).toMatchObject({kind:'method',text:'第二种'})
  expect((await start(empty,'goal','rename','self','new')).dirty.value).toEqual([])
})
test('保存一组及快捷记次后重读不改变另一组，正式提交清空对应输入', async () => {
  const v = await start()
  Object.assign(v.at('03').value,{kind:'correction', text:content,record_id:'old'})
  v.at('02').value.text = '还在写'
  await v.merge(sample,false,()=>true,['03'])
  await v.merge(sample,false,()=>true)
  expect(v.dirty.value).toEqual(['02'])
  expect(v.notices.value.map(n=>n.label)).toEqual(['02 有未存解法','03 已留订正草稿'])
  v.consumed('03',2)
  await nextTick()
  expect(v.at('02').value.text).toBe('还在写')
  expect(v.at('03').value.text).toBe('')
  expect(v.at('03').version).toBe(2)
  expect(v.notices.value).toHaveLength(1)
})
test('旧窗口编辑不能覆盖另一窗口的清空决定，刷新不复活旧正文', async () => {
  const v = await start(sample)
  v.at('03').value.text += '旧窗口本地输入'
  await vi.waitFor(() => expect(storage.size).toBe(1))
  const deleted = { ...empty, draft_versions:{ '03':2 } }
  const next = await start(deleted)
  expect(next.warning.value).toMatch(/版本/)
  expect(next.at('03').value.text).toBe('')
  await v.merge(deleted,false,()=>true)
  expect(v.at('03').conflict).toBe(true)
  expect(v.at('03').value.text).toContain('本地输入')
  v.reset('03')
  expect(v.dirty.value).toEqual([])
  expect(v.at('03').value.text).toBe('')
})
test('停写重开、关联失效及失效登录均不能静默采用旧输入', async () => {
  const v = await start(sample)
  v.at('03').value.text = '本页输入'
  await vi.waitFor(() => expect(storage.size).toBe(1))
  await v.merge(empty,false,()=>false)
  expect(v.at('03').original?.record_id).toBe('old')
  const next = await start({...sample,draft_epoch:3})
  expect(next.at('03').value.text).toBe(content)
  await v.merge({...sample,drafts:[{...sample.drafts[0]!,record_id:null,record_unavailable:true}]},false,()=>true)
  expect(v.at('03').conflict).toBe(true)
  v.reset('03')
  expect(v.at('03').value.record_unavailable).toBe(true)
  expect(v.at('03').value.record_id).toBeNull()
})
test('临时存储不可用不写明文，仍显示待存状态和原文', async () => {
  vi.stubGlobal('sessionStorage',undefined)
  const v = await start()
  v.at('01').value.text = content
  await vi.waitFor(() => expect(v.at('01').temporary).toBe('memory'))
  expect(v.dirty.value).toEqual(['01'])
  expect(v.action('01')).toMatchObject({text:content})
})
test('组件销毁后，未完成的加密写入不得覆盖后来窗口的同组副本', async () => {
  const v = await start()
  v.at('02').value.text = '旧输入'
  await nextTick()
  expect(v.at('02').temporary).toBe('pending')
  scopes[0]!.stop()
  const next = await start()
  expect(next.dirty.value).toEqual([])
  next.at('02').value.text = '新输入'
  await vi.waitFor(() => expect(next.at('02').temporary).toBe('ready'))
  expect((await start()).at('02').value.text).toBe('新输入')
})
test('退出需同时通过备忘和练习保护，取消后账号和两处守卫都保留', async () => {
  const store = useAccount()
  store.session = { account:{id:'me',username:'me',role:'learner'},csrf_token:'test' }
  const stop = vi.spyOn(api,'logout').mockResolvedValue()
  const first = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true)
  const second = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true)
  store.onBeforeLogout(first)
  store.onBeforeLogout(second)
  expect(await store.logout()).toBe(false)
  expect(second).not.toHaveBeenCalled()
  expect(await store.logout()).toBe(false)
  expect(stop).not.toHaveBeenCalled()
  expect(await store.logout()).toBe(true)
  expect(first).toHaveBeenCalledTimes(3)
  expect(second).toHaveBeenCalledTimes(2)
  expect(stop).toHaveBeenCalledOnce()
})
