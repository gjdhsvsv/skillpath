import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import { listDrafts, requestWriter, type DraftBrief, type DraftLabel } from './learning'
import { explain, status, type Session } from './api'
import { useAccount } from './store'

export type DraftPage = Awaited<ReturnType<typeof listDrafts>>
type Page = { cursors: string[]; expanded: boolean }
type ReturnPoint = Page & { key: string; index: number; top: number }
type Edit = { row: DraftBrief; alias: string }
const recent = 3

// Never put a private name, a cursor or a copy of the form into browser storage.
// The mounted login owns a one-use pointer, consumed when returning from the editor.
const returns = new WeakMap<Session, ReturnPoint>()

export function legacyDraftList(first: DraftPage) {
  const account = useAccount()
  const owner = account.session!
  const write = requestWriter(owner.csrf_token)
  const back = returns.get(owner)
  returns.delete(owner)
  const current = shallowRef(first)
  const page = shallowRef<Page>({ cursors: [], expanded: false })
  const showAll = computed(() => !!page.value.cursors.length || !!current.value.meta.next_cursor ||
    current.value.data.length > recent)
  const rows = computed(() => page.value.expanded ? current.value.data : current.value.data.slice(0, recent))
  const edit = ref<Edit>()
  const dirty = computed(() => !!edit.value && edit.value.alias !== (edit.value.row.label?.alias ?? ''))
  const busy = ref(false)
  const message = ref('')
  const issue = ref('')
  const retry = shallowRef<Page>()
  let live = true
  const valid = () => live && owner === account.session
  onScopeDispose(() => { live = false })

  function remember(key:string, index:number, top:number) {
    if (valid()) returns.set(owner, { ...page.value, key, index, top })
  }
  function clear() {
    issue.value = message.value = ''
    edit.value = retry.value = undefined
  }
  function start(row:DraftBrief) {
    if (!valid() || !row.label || busy.value) return
    clear()
    edit.value = { row, alias: row.label.alias ?? '' }
  }
  async function rename() {
    const form = edit.value
    const label = form?.row.label
    if (!form || !label || !valid() || busy.value || !dirty.value) return false
    busy.value = true
    issue.value = ''
    try {
      const { data } = await write<DraftLabel>('patch', '/drafts/goal/' + form.row.key + '/alias',
        { alias:form.alias.trim() }, label.etag)
      if (!valid()) return false
      current.value = { ...current.value, data: current.value.data.map(row =>
        row.key === form.row.key ? { ...row, label:data.data } : row) }
      message.value = data.data.alias ? '已更新草稿名。' : '已清除草稿名。'
      edit.value = undefined
      return true
    } catch (err) {
      if (valid()) {
        issue.value = explain(err)
        if ([404,409,412].includes(status(err) ?? 0)) retry.value = page.value
      }
      return false
    } finally { busy.value = false }
  }

  // Do not replace a working page until the next one succeeds. A cursor can
  // legitimately lead to an empty page after a concurrent edit or deletion.
  async function load(target:Page) {
    if (!valid() || busy.value) return false
    clear()
    busy.value = true
    try {
      let cursors = target.cursors
      while (valid()) {
        const result = await listDrafts(cursors.at(-1), true)
        if (!valid()) return false
        if (result.data.length || !cursors.length) {
          current.value = result
          page.value = { cursors, expanded:target.expanded }
          if (cursors.length < target.cursors.length) message.value = '列表已有变化，已回到最近的可用页。'
          return true
        }
        cursors = cursors.slice(0,-1)
      }
      return false
    } catch (err) {
      if (valid()) {
        issue.value = '暂时无法读取这页草稿。' + explain(err)
        retry.value = target
      }
      return false
    } finally { busy.value = false }
  }
  function turn(action:'next'|'previous'|'toggle'|'retry') {
    if (busy.value || !valid()) return false
    const { cursors, expanded } = page.value
    const next = current.value.meta.next_cursor
    if (action === 'retry') return retry.value && load(retry.value)
    if (action === 'previous') return cursors.length && load({ cursors:cursors.slice(0,-1), expanded:true })
    if (action === 'next') return next && load({ cursors:[...cursors,next], expanded:true })
    if (cursors.length) return load({ cursors:[], expanded:false })
    clear()
    page.value = { cursors:[], expanded:!expanded }
    return true
  }
  async function restore() {
    if (!back || !valid()) return
    if (back.cursors.length) {
      if (!await load(back)) return
    } else page.value = { cursors:[], expanded:back.expanded }
    if (!valid()) return
    const i = rows.value.findIndex(row => row.key === back.key)
    if (i === -1) message.value = '草稿列表已有变化。重新保存的草稿会排在前面。'
    return { index: i < 0 ? Math.min(back.index,rows.value.length-1) : i, top:back.top }
  }
  return { page, rows, showAll, more:computed(() => !!current.value.meta.next_cursor),
    edit, dirty, busy, issue, retry, message, start, clear, rename, turn, remember, restore }
}
