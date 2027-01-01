import { describe, expect, it, vi } from 'vitest'
import { client } from './api'
import { afterLogin, bookmark, cardPath, lessonChoices, lessonPath, loadLesson, rememberBookmark, reviewPath, type Lesson } from './lesson'

vi.mock('./api', () => ({ client: { get: vi.fn() } }))

describe('returning to a lesson', () => {
  it('retains the exercise number and step without adding solution text to a login return', () => {
    expect(bookmark('/goals/g/learn', { step:'s', exercise:'04', text:'我的思路' }, ''))
      .toEqual({path:'/goals/g/learn',query:{step:'s',exercise:'04'},hash:''})
  })
  it('uses the common scoped reader for cards without writing progress', async () => {
    const mock = vi.mocked(client.get)
    const data = { template_id: 'file-organize', nodes: [{ topic_id: 'py.files', title: '列出门店文件' }] }
    mock.mockResolvedValueOnce({ data: { data } })
    expect((await loadLesson('one', { step: 'files' }))?.nodes[0].title).toBe('列出练习副本')
    expect(mock).toHaveBeenCalledWith('/goals/one/lesson', { baseURL: '/api/v2', params: { step: 'files' } })
    mock.mockResolvedValueOnce({ data: { data: null } })
    expect(await loadLesson()).toBeNull()
    expect(mock).toHaveBeenLastCalledWith('/me/next-lesson', { baseURL: '/api/v2', params: undefined })
  })
  it('keeps the same goal when going from a finished card to review', () => {
    for (const state of ['active', 'completed', 'archived']) {
      const plan = { goal_id: 'monthly', goal_state: state } as Lesson
      expect(cardPath(plan)).toBe(state === 'active' ? lessonPath('monthly') : reviewPath('monthly'))
    }
  })
  it('restores a legitimate route once, without appending text or a redirect URL to the login URL', () => {
    rememberBookmark('/resources', { goal_id: 'one', topic_id: 'py.rename',
      resource_id: 'pandas-api', query: 'private', next: '//host' }, '#chapter-2')
    expect(afterLogin()).toEqual({ path: '/resources',
      query: { goal_id: 'one', topic_id: 'py.rename', resource_id: 'pandas-api' }, hash: '#chapter-2' })
    expect(afterLogin()).toBe('/workspace')
  })
  it('drops ambiguous parameters and unrecognized fragments', () => {
    expect(bookmark('/goals/new', { draft: ['a', 'b'], text: 'unsaved' }, '#?text=secret'))
      .toEqual({ path: '/goals/new', query: {}, hash: '' })
  })
})

describe('suggest a concrete destination without changing the selected node', () => {
  const route = (topics: string[], selected: number) => ({
    template_id: 'html-tables',
    selected: String(selected),
    nodes: topics.map((topic, index) => ({
      node_id: String(index), topic_id: 'py.' + topic, material: topic === 'dict' ? { title: '字典' } : null,
    })),
  }) as Lesson
  it('offers the next example and a separate chapter, without making empty steps destinations', () => {
    const plan = route(['run', 'values', 'text', 'html', 'dict', 'table'], 0)
    const choices = lessonChoices(plan, 0)
    expect(choices.next?.index).toBe(1)
    expect(choices.chapter?.index).toBe(4)
    expect(lessonChoices(plan, 1).next?.index).toBe(4)
    expect(lessonChoices(plan, 4).next).toBeUndefined()
    expect(lessonChoices(plan, 5).alternative?.index).toBe(4)
    expect(plan.selected).toBe('0')
  })
  it('can advance to a charting example without a chapter only when S4 is enabled', () => {
    const plan = { ...route(['read','bar','figure'], 0), template_id:'sales-chart' }
    expect(lessonChoices(plan, 0).next).toBeUndefined()
    expect(lessonChoices(plan, 0, true).next?.step.topic_id).toBe('py.bar')
    expect(lessonChoices(plan, 1, true).next?.step.topic_id).toBe('py.figure')
    expect(lessonChoices(plan, 1, true).chapter).toBeUndefined()
  })
  it('suggests no empty destination when none of the steps can be studied yet', () => {
    const plan = route(['text', 'html'], 0)
    expect(lessonChoices(plan, 0)).toEqual({ next: undefined, chapter: undefined, alternative: undefined })
  })
})
