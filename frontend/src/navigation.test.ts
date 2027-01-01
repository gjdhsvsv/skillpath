import { describe, expect, it } from 'vitest'
import { currentGoal, destination, sectionLinks, sectionOf } from './navigation'

const id = 'e989df7e-9362-4092-840d-190456657b35'
const other = '100a3605-1201-4092-840d-190456657b35'

describe('pilot navigation', () => {
  it('groups old bookmarks, scoped routes and search under the same six destinations', () => {
    const groups = {
      '/workspace': ['/workspace'],
      '/explore': ['/explore', '/goals/new'],
      '/goals': ['/goals', '/goals/'+id, '/goals/'+id+'/learn', '/goals/'+id+'/review', '/calendar', '/profile'],
      '/resources': ['/resources','/knowledge','/exercises'],
      '/history': ['/history','/records','/outcomes','/journals','/analysis','/search'],
      '/settings': ['/settings','/services','/account','/privacy'],
    }
    for (const [parent, pages] of Object.entries(groups)) {
      for (const page of pages) expect(sectionOf(page)).toBe(parent)
    }
    expect(sectionLinks('/goals/'+id+'/learn')).toEqual([])
    expect(sectionLinks('/calendar').map(([path]) => path)).toEqual(['/goals','/calendar','/profile'])
    expect(sectionLinks('/admin')).toEqual([])
  })

  it('keeps the current goal on supported pages and never mistakes a journal, draft or resource for a goal', () => {
    for (const path of ['/goals/'+id, '/goals/'+id+'/learn', '/goals/'+id+'/review']) {
      const route = {path,query:{goal_id:other}}
      expect(destination(route, '/resources').query).toEqual({goal_id:id})
      expect(destination(route, '/goals').query).toEqual({id})
    }
    expect(destination({path:'/goals',query:{id}}, '/history').query).toEqual({goal_id:id})
    for (const path of ['/goals/new','/journals','/resources','/workspace','/privacy']) {
      expect(currentGoal({path,query:{id,draft:id}})).toBeUndefined()
    }
    for (const goal_id of [[id,id], 'invalid', '',null]) {
      expect(currentGoal({path:'/search',query:{goal_id}})).toBeUndefined()
    }
  })

  it('forwards only compatible filters, without carrying a topic into another goal', () => {
    const range = {start:'2026-12-31',end:'2027-01-01'}
    const source = {path:'/search',query:{goal_id:id,topic_id:'py.read',...range,
      id:other,q:'sensitive',kind:'record',item:'note~detail',manual:'1',page:'3'}}
    expect(destination(source,'/knowledge').query).toEqual({goal_id:id,topic_id:'py.read',...range})
    expect(destination(source,'/knowledge',other).query).toEqual({goal_id:other,...range})
    expect(destination(source,'/resources').query).toEqual({goal_id:id,topic_id:'py.read'})
    expect(destination(source,'/records').query).toEqual({goal_id:id,...range})
    expect(destination(source,'/analysis').query).toEqual({goal_id:id})
    for (const path of ['/explore','/settings','/workspace','/privacy','/profile','/calendar','/exercises']) {
      expect(destination(source,path).query).toEqual({})
    }
  })

  it('uses an inclusive day, Monday–Sunday or a complete calendar month on compatible pages', () => {
    const day = '2024-02-29'
    const range = {start:'2024-02-26',end:'2024-03-03'}
    expect(destination({path:'/records',query:{day}},'/history').query).toEqual({start:day,end:day})
    expect(destination({path:'/history',query:{period:'month',day}},'/journals').query)
      .toEqual({start:'2024-02-01',end:day})
    expect(destination({path:'/history',query:{period:'week',day}},'/records').query).toEqual(range)
    expect(destination({path:'/records',query:range},'/analysis').query).toEqual({week:range.start})
    expect(destination({path:'/analysis',query:{week:range.start}},'/search').query).toEqual(range)
    expect(destination({path:'/records',query:{start:'2024-02-30',end:day}},'/history').query).toEqual({})
  })
})
