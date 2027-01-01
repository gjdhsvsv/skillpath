import { afterEach, expect, test, vi } from 'vitest'
import { api, client } from './api'
import { isPilotReadOnly } from './pilot'

afterEach(() => { vi.restoreAllMocks() })

test.each([
  { label: '普通账号', mode: undefined, expected: undefined },
  { label: '未入组但附带开关', mode: { member: false, features: ['lesson_v2'] }, expected: undefined },
  { label: '停写', mode: { member: true, features: [] }, expected: [] },
  { label: '缺失开关', mode: { member: true }, expected: [] },
  { label: '无效开关', mode: { member: true, features: 'lesson_v2' }, expected: [] },
  { label: '受控开写', mode: { member: true, features: ['lesson_v2'] }, expected: ['lesson_v2'] },
])('登录与会话复查使用同一试点范围 · $label', async ({ mode, expected }) => {
  const reply = { data: { data: { learning_mode: mode } } }
  vi.spyOn(client, 'get').mockResolvedValue(reply)
  vi.spyOn(client, 'post').mockResolvedValue(reply)
  for (const session of [await api.login('example', 'synthetic'), await api.session()]) {
    expect(session.learning_mode?.features).toEqual(expected)
    expect(isPilotReadOnly(session.learning_mode)).toBe(expected?.length === 0)
  }
})
