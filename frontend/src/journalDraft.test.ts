import { AxiosHeaders } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { effectScope, ref } from 'vue'
import { beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { client } from './api'
import { useWorkingDraft } from './journalDraft'
import { useAccount } from './store'
import { duration, reportRequest, type Feedback } from './study'

beforeEach(() => {
  vi.restoreAllMocks()
  setActivePinia(createPinia())
  useAccount().session = { account: { id: 'sample', username: 'sample', role: 'learner' }, csrf_token: 'unit' }
})

function fixture() {
  const scope = effectScope()
  onTestFinished(() => { scope.stop(); vi.restoreAllMocks() })
  const week = ref('2026-12-21')
  const work = scope.run(() => useWorkingDraft<{ minutes: number }>('calendar', week))!
  return { work, week }
}
function reply(version: number) {
  const headers = new AxiosHeaders()
  return {
    config: { headers }, headers, status: 200, statusText: 'OK',
    data: { data: { key: '2026-12-21', kind: 'calendar', version, base_version: 5,
      id: 'draft', etag: '"draft-' + version + '"', saved_at: '2026-12-21T00:00:00Z',
      content: { minutes: 30 * version } } },
  }
}
test('日历新建、覆盖和删除只带对应版本条件，失联重试沿用请求键', async () => {
  const { work } = fixture()
  const send = vi.spyOn(client, 'request')
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(reply(1)).mockResolvedValueOnce(reply(2)).mockResolvedValueOnce(reply(2))
  expect(await work.save({ minutes: 30 }, 5)).toBeNull()
  expect(await work.save({ minutes: 30 }, 5)).toEqual(reply(1).data.data)
  expect(work.source.value).toEqual({ key: '2026-12-21', etag: '"draft-1"' })
  await work.save({ minutes: 60 }, 5)
  expect(await work.discard()).toBe(true)
  expect(work.source.value).toBeUndefined()
  const calls = send.mock.calls.map(([request]) => request)
  expect(calls[0]).toMatchObject({ method: 'put', url: '/working-drafts/calendar/2026-12-21',
    data: { base_version: 5, content: { minutes: 30 } }, headers: { 'If-None-Match': '*' } })
  expect(calls[1]).toEqual(calls[0])
  expect(calls[2]).toMatchObject({ headers: { 'If-Match': '"draft-1"' } })
  expect(calls[3]).toMatchObject({ method: 'delete', headers: { 'If-Match': '"draft-2"' } })
})
test('冲突时单独提供服务端版本，保留原草稿和编辑内容', async () => {
  const { work } = fixture()
  vi.spyOn(client, 'get').mockResolvedValueOnce(reply(1)).mockResolvedValueOnce(reply(3))
  vi.spyOn(client, 'request').mockRejectedValue({ isAxiosError: true, response: { status: 412 } })
  await work.load()
  const editor = { minutes: 60 }
  expect(await work.save(editor, 5)).toBeNull()
  expect(work.draft.value?.version).toBe(1)
  expect(work.conflict.value?.version).toBe(3)
  expect(editor.minutes).toBe(60)
})
test.each(['account', 'week'])('切换 %s 后丢弃旧请求的迟到响应', async change => {
  const { work, week } = fixture()
  let finish!: (value: ReturnType<typeof reply>) => void
  const pending = new Promise<ReturnType<typeof reply>>(resolve => { finish = resolve })
  vi.spyOn(client, 'get').mockImplementationOnce(() => pending)
  const load = work.load()
  expect(work.busy.value).toBe(true)
  if (change === 'account') useAccount().session = null
  else week.value = '2026-12-28'
  finish(reply(1))
  expect(await load).toBeNull()
  expect(work.draft.value).toBeNull()
  expect(work.busy.value).toBe(false)
})
test('未知时长不显示为零秒，多类困难编辑后重新分配请求键', () => {
  expect(duration(null)).toBe('时长未知')
  expect(duration(0)).toBe('0 秒')
  const body: Feedback = { category: 'time', categories: ['time', 'condition'],
    record_id: 'r', review_auth_rev: 0, description: '练习' }
  const first = reportRequest(body)
  expect(reportRequest({ ...body, categories: [...body.categories!] }, first).key).toBe(first.key)
  expect(reportRequest({ ...body, categories: ['time', 'practice'] }, first).key).not.toBe(first.key)
})
