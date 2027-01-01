import { createPinia, setActivePinia } from 'pinia'
import { effectScope } from 'vue'
import { afterEach, beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { client } from './api'
import { memoCache } from './lessonMemoDraft'
import { useAccount } from './store'
import { useLessonMemo, type LessonNote } from './useLessonMemo'

const note: LessonNote = {
  goal_id: 'monthly', node_id: 'rename', id: 's1-note', version: 1, text: '原笔记', writable: true,
  created_at: '2026-12-01', updated_at: '2026-12-01',
}
const response = (value: LessonNote) => ({ data: { data: value } })
const conflict = { isAxiosError: true, response: { status: 409, data: { error: { code: 'SOURCE_CHANGED' } } } }
const store = new Map<string, string>()
const memory = {
  setItem: (key: string, value: string) => store.set(key, value),
  getItem: (key: string) => store.get(key) ?? null,
  removeItem: (key: string) => store.delete(key),
}

beforeEach(() => {
  store.clear()
  vi.stubGlobal('sessionStorage', memory)
  setActivePinia(createPinia())
  useAccount().session = {
    account: { id: 'alice', username: 'alice', role: 'learner' }, csrf_token: 'test-only-secret',
    learning_mode: { member: true, features: ['lesson_v2', 'resume_v2'] },
  }
  vi.spyOn(client, 'get').mockResolvedValue(response(note))
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function edit() {
  const scope = effectScope()
  onTestFinished(() => scope.stop())
  const saved = vi.fn()
  const editor = scope.run(() => useLessonMemo('monthly', 'rename', saved))!
  await editor.open()
  return { ...editor, saved, close: () => scope.stop() }
}

test('断网后刷新只恢复本人原目标的草稿，确认重试沿用原请求，成功清空临时内容', async () => {
  const text = '乙店金额（元）先核对单位'
  const put = vi.spyOn(client, 'put').mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(response({ ...note, text, version: 2 }))
  const first = await edit()
  expect(first.text.value).toBe(note.text)
  first.text.value = text
  expect(await first.flush()).toBe(false)
  expect(first.issue.value).toMatch(/尚未保存/)
  await vi.waitFor(() => expect(first.cached.value).toBe(true))
  expect(JSON.stringify([...store])).not.toMatch(/乙店|test-only-secret/)
  first.close()
  const next = await edit()
  expect(next.recovered.value).toBe(true)
  expect(next.text.value).toBe(text)
  expect(await next.flush()).toBe(false)
  expect(put).toHaveBeenCalledTimes(1)
  expect(await next.flush(true)).toBe(true)
  expect(put.mock.calls[1]).toEqual(put.mock.calls[0])
  expect(next.saved).toHaveBeenCalledOnce()
  expect(next.dirty.value).toBe(false)
  expect(store.size).toBe(0)
})

test('旧窗口遇到已保存的新版本只显示对照，不擅自换版本重发', async () => {
  const editor = await edit()
  const latest = { ...note, version: 2, text: '新窗口' }
  vi.mocked(client.get).mockResolvedValue(response(latest))
  const put = vi.spyOn(client, 'put').mockRejectedValueOnce(conflict)
    .mockResolvedValueOnce(response({ ...latest, text: '共同核对', version: 3 }))
  editor.text.value = '旧窗口'
  expect(await editor.flush()).toBe(false)
  expect(editor.conflict.value).toBe(true)
  expect(editor.current.value?.text).toBe(latest.text)
  expect(editor.text.value).toBe('旧窗口')
  expect(await editor.flush(true)).toBe(false)
  editor.reconcile()
  editor.text.value = '共同核对'
  expect(await editor.flush()).toBe(false)
  expect(put).toHaveBeenCalledTimes(1)
  expect(await editor.flush(true)).toBe(true)
  expect(put.mock.calls[1][1]).toEqual({ note_id: note.id, version: 2, text: '共同核对' })
})

test('保存期间继续输入，第二版在同一笔记上串行保存，重复点击只提交一次', async () => {
  const editor = await edit()
  let release!: () => void
  const wait = new Promise<void>(resolve => { release = resolve })
  const put = vi.spyOn(client, 'put')
    .mockImplementationOnce(async () => {
      await wait
      return response({ ...note, text: '第一次输入', version: 2 })
    })
    .mockResolvedValueOnce(response({ ...note, text: '第二次输入', version: 3 }))
  editor.text.value = '第一次输入'
  const request = editor.flush()
  expect(editor.flush()).toBe(request)
  editor.text.value = '第二次输入'
  release()
  expect(await request).toBe(true)
  expect(put).toHaveBeenCalledTimes(2)
  expect(put.mock.calls[1][1]).toEqual({ note_id: note.id, version: 2, text: '第二次输入' })
  expect(editor.dirty.value).toBe(false)
  expect(editor.current.value?.version).toBe(3)
})

test('回收站移除原笔记后，旧窗口不能把旧稿自动转成新笔记', async () => {
  const editor = await edit()
  const empty = { ...note, text: '', version: 0, id: null }
  vi.mocked(client.get).mockResolvedValue(response(empty))
  const put = vi.spyOn(client, 'put').mockRejectedValue(conflict)
  editor.text.value = '原稿修订'
  expect(await editor.flush()).toBe(false)
  editor.reconcile()
  expect(await editor.flush(true)).toBe(false)
  await vi.waitFor(() => expect(editor.cached.value).toBe(true))
  editor.close()
  const next = await edit()
  expect(next.text.value).toBe('')
  expect(next.dirty.value).toBe(false)
  expect(put).toHaveBeenCalledTimes(1)
  expect(store.size).toBe(0)
})

test('服务器已收但回包丢失，刷新读取一致正文后不再追加', async () => {
  const editor = await edit()
  const put = vi.spyOn(client, 'put').mockRejectedValue(new Error('reply lost'))
  editor.text.value = '核对列名'
  expect(await editor.flush()).toBe(false)
  await vi.waitFor(() => expect(editor.cached.value).toBe(true))
  editor.close()
  vi.mocked(client.get).mockResolvedValue(response({ ...note, version: 2, text: '核对列名' }))
  const next = await edit()
  expect(next.text.value).toBe('核对列名')
  expect(next.dirty.value).toBe(false)
  expect(store.size).toBe(0)
  expect(put).toHaveBeenCalledTimes(1)
})

test('同目标不同账号、不同目标和不同节点均无法取得草稿，换登录或到期后密文失效', async () => {
  const draft = { note_id: note.id, version: 1, request: 'r1', text: '临时核对' }
  const home = memoCache('a', 'g', 'n', 'token')
  await home.save(draft)
  for (const other of [
    memoCache('b', 'g', 'n', 'token'), memoCache('a', 'g2', 'n', 'token'), memoCache('a', 'g', 'n2', 'token'),
  ]) expect(await other.read()).toBeUndefined()
  expect(await home.read()).toEqual(draft)
  expect(await memoCache('a', 'g', 'n', 'other-token').read()).toBeUndefined()
  expect(store.size).toBe(0)
  const now = Date.now()
  const clock = vi.spyOn(Date, 'now').mockReturnValue(now)
  await home.save(draft)
  clock.mockReturnValue(now + 8 * 3600000)
  expect(await home.read()).toBeUndefined()
  expect(store.size).toBe(0)
})

test('禁用本地存储时明确保留在内存，退出登录清除输入并禁止后续提交', async () => {
  vi.stubGlobal('sessionStorage', undefined)
  const editor = await edit()
  const put = vi.spyOn(client, 'put').mockRejectedValue(new Error('offline'))
  editor.text.value = '仅在内存'
  expect(await editor.flush()).toBe(false)
  await vi.waitFor(() => expect(editor.memoryOnly.value).toBe(true))
  expect(editor.text.value).toBe('仅在内存')
  useAccount().session = null
  expect(editor.text.value).toBe('')
  expect(editor.dirty.value).toBe(false)
  expect(put).toHaveBeenCalledTimes(1)
})
