import { effectScope } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { client } from './api'
import { legacyDraftList, type DraftPage } from './legacyDraftList'
import { useAccount } from './store'

function page(from:number, to:number, cursor:string|null):DraftPage {
  return {
    data:Array.from({ length:Math.max(to-from+1,0) }, (_,i) => ({
      key:'key'+(from+i), saved_at:'2026-12-31T15:59:00Z',
      label:{ code:'N'+(from+i), alias:null, etag:'"v1"' },
    })),
    meta:{next_cursor:cursor}, trace_id:'example',
  }
}
function mount() {
  const scope = effectScope()
  onTestFinished(() => scope.stop())
  return scope.run(() => legacyDraftList(page(1,20,'next-1')))!
}
beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
  useAccount().session = {account:{id:'one',username:'a',role:'learner'},csrf_token:'one'}
})

test('首页只显示三行，翻页失败保留原列表，重试同一游标，原会话恢复到同页同一行', async () => {
  const get = vi.spyOn(client,'get').mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValue({data:page(21,40,'next-2')})
  const home = mount()
  expect(home.rows.value).toHaveLength(3)
  await home.turn('toggle')
  expect(home.rows.value).toHaveLength(20)
  expect(await home.turn('next')).toBe(false)
  expect(home.rows.value[0].key).toBe('key1')
  expect(home.issue.value).toMatch(/暂时无法读取/)
  expect(await home.turn('retry')).toBe(true)
  expect(home.rows.value[0].key).toBe('key21')
  home.remember('key24',3,190)
  const back = mount()
  expect(await back.restore()).toEqual({index:3,top:190})
  expect(back.page.value.cursors).toEqual(['next-1'])
  expect(get).toHaveBeenCalledTimes(3)
  for (const call of get.mock.calls)
    expect(call[1]?.params).toEqual({kind:'goal',cursor:'next-1',with_labels:true})
  expect(await mount().restore()).toBeUndefined()
})

test('所在页已被清空时回退到上一可用页，收起回到最近三份', async () => {
  const get = vi.spyOn(client,'get').mockResolvedValueOnce({data:page(21,40,'next-2')})
    .mockResolvedValueOnce({data:page(41,41,null)})
  const home = mount()
  await home.turn('toggle')
  await home.turn('next')
  await home.turn('next')
  home.remember('key41',0,190)
  get.mockResolvedValueOnce({data:page(0,-1,null)}).mockResolvedValueOnce({data:page(21,40,null)})
    .mockResolvedValueOnce({data:page(1,20,'new-1')})
  const back = mount()
  expect(await back.restore()).toEqual({index:0,top:190})
  expect(back.page.value.cursors).toEqual(['next-1'])
  expect(back.message.value).toMatch(/已有变化/)
  await back.turn('toggle')
  expect(back.rows.value.map(r=>r.key)).toEqual(['key1','key2','key3'])
})

test('换号不取用上一位的草稿页位，延迟响应不能带入另一会话', async () => {
  let finish!: (value:unknown)=>void
  vi.spyOn(client,'get').mockImplementation(() => new Promise(resolve => {finish = resolve}))
  const home = mount()
  await home.turn('toggle')
  home.remember('key1',0,190)
  const pending = home.turn('next')
  useAccount().session = {account:{id:'two',username:'b',role:'learner'},csrf_token:'two'}
  finish({data:page(21,21,null)})
  expect(await pending).toBe(false)
  expect(home.rows.value.some(r=>r.key==='key21')).toBe(false)
  expect(await mount().restore()).toBeUndefined()
})

test('改名只发别名和版本，旧窗口不能覆写新版，冲突可重新读取', async () => {
  const patch = vi.spyOn(client,'request').mockRejectedValue({isAxiosError:true,response:{status:412}})
  const home = mount()
  home.start(home.rows.value[0])
  home.edit.value!.alias = '新名称'
  expect(await home.rename()).toBe(false)
  expect(home.edit.value?.alias).toBe('新名称')
  expect(home.retry.value).toBeTruthy()
  expect(patch.mock.calls[0][0]).toMatchObject({
    url:'/drafts/goal/key1/alias',method:'patch',data:{alias:'新名称'},headers:{'If-Match':'"v1"'},
  })
  const latest = page(1,20,null)
  latest.data[0].label!.alias = '另一个窗口'
  vi.spyOn(client,'get').mockResolvedValue({data:latest})
  await home.turn('retry')
  expect(home.rows.value[0].label?.alias).toBe('另一个窗口')
  expect(home.dirty.value).toBe(false)
})
