import { createPinia, setActivePinia } from 'pinia'
import { expect, test, vi } from 'vitest'
import { api, type Session, type Workspace } from './api'
import { firstTopic, topicCaption, type Topic } from './progress'
import { useAccount } from './store'

const first: Topic = {
  id: 'py.files', name: '列出文件', domain_id: 'python', description: '', difficulty: 2, minutes: 10,
}
const second: Topic = {
  ...first, id: 'py.read', name: '读取表格', needs_review: true, level: 'struggling', review_requested: true,
}

test('试点图谱的默认位置和标记独立于旧自评与复核状态', () => {
  expect(firstTopic([first, second], undefined, false)).toBe(second.id)
  expect(firstTopic([first, second], undefined, true)).toBe(first.id)
  expect(firstTopic([first, second], first.id, true)).toBe(first.id)
  expect(topicCaption(second, false)).toBe('存在困难 · 待复核 · 待复习')
  expect(topicCaption(second, true)).toBe('')
  expect(topicCaption({ ...second, marked: true }, true)).toBe('想再看')
})

test('同一会话回退后保留试点读取，不再提供个人标记写入', async () => {
  setActivePinia(createPinia())
  const account = useAccount()
  const prior: Session = {
    account: { id: 'test', role: 'learner', username: 'test' }, csrf_token: 'test',
    learning_mode: { member: true, features: ['resume_v2'] },
  }
  const current: Session = { ...prior, learning_mode: { member: true, features: [] } }
  account.session = prior
  const space: Workspace = {
    account_id: prior.account.id, recent: null, goals: [],
    study: { week_start: '2026-12-21', duration_sec: 0, record_count: 0, tasks: [], sessions: [], difficulties: [] },
  }
  account.workspace = space
  const session = vi.spyOn(api, 'session').mockResolvedValue(current)
  const workspace = vi.spyOn(api, 'workspace').mockResolvedValue(space)
  try {
    await account.revalidate()
    expect(account.session?.learning_mode).toEqual({ member: true, features: [] })
    expect(workspace).toHaveBeenCalledTimes(1)
    expect(account.locked).toBe(false)
  } finally {
    session.mockRestore()
    workspace.mockRestore()
  }
})
