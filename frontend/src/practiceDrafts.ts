import { computed, onScopeDispose, reactive, ref, watch } from 'vue'
import type { ExercisePosition } from './lesson'
import { memoCache } from './lessonMemoDraft'
import { groups, type PracticeGroup } from './practiceMonthly'

export type Code = PracticeGroup | 'step'
export type Kind = 'solution' | 'method' | 'correction'
export const names = { solution: '解法', method: '办法', correction: '订正', exercise: '收藏' }
type Content = { text: string; kind: Kind; record_id: string | null; record_unavailable: boolean }
type Draft = Content & { exercise_code: Code; version: number; saved_at: string }
export type Snapshot = {
  practice_position?: ExercisePosition
  drafts: Draft[]
  draft_versions: Partial<Record<Code, number>>
  draft_epoch: number
}
type Recovery = { order?: number; value: Content; version: number; epoch: number }
type Slot = {
  value: Content
  original?: Draft
  version: number
  epoch: number
  conflict: boolean
  message: string
  temporary: 'pending' | 'ready' | 'memory' | ''
}

function content(d?: Content): Content {
  return { text: d?.text ?? '', kind: d?.kind ?? 'solution', record_id: d?.record_id ?? null,
    record_unavailable: d?.record_unavailable ?? false }
}

export function changed(s: Slot) {
  if (!s.original) return !!s.value.text || !!s.value.record_id
  return s.original.kind !== s.value.kind || s.original.text !== s.value.text ||
    s.original.record_id !== s.value.record_id || s.original.record_unavailable !== s.value.record_unavailable
}

// The component is keyed by node. Never read a tab copy before the server has
// verified access and supplied the current revision (including erased slots).
export function practiceDrafts(owner:string, token:string, goal:string, node:string, monthly:boolean) {
  const codes: readonly Code[] = monthly ? groups : ['step']
  const slots = reactive(new Map<Code, Slot>())
  const cache = (c:Code) => memoCache<Recovery>(owner, goal, node + ':practice:' + c, token)
  const copies = new Map(codes.map(c => [c, cache(c)]))
  onScopeDispose(() => copies.forEach(copy => copy.cancelPending()))
  const at = (c:Code) => slots.get(c)!
  const dirty = computed(() => codes.filter(c => changed(at(c))))
  const notices = computed(() => codes.filter(c => changed(at(c)) || at(c).original).map(c => ({
    code: c, label: (c === 'step' ? '本步' : c) + (changed(at(c)) ? ' 有未存' + names[at(c).value.kind] :
      ' 已留' + names[at(c).value.kind] + '草稿'),
  })))
  // Keep the last edited group last when saving several drafts together.
  // Merely previewing a different group never participates in this order.
  let sequence = 0
  const restoring = new Map<Code,number>()
  const edited = new Map<Code, number>()
  const byEdit = (list:Code[]) => [...list].sort((a,b) => (edited.get(a) ?? 0) - (edited.get(b) ?? 0))
  const warning = ref('')
  for (const c of codes) {
    slots.set(c, { version:0, epoch:0, value:content(), conflict:false, message:'', temporary:'' })
    const local = copies.get(c)!
    watch(() => [at(c).value, at(c).conflict], () => {
      const s = at(c)
      if (!changed(s) || s.conflict) {
        local.clear()
        s.temporary = ''
        return
      }
      const order = restoring.get(c) ?? ++sequence
      restoring.delete(c)
      edited.set(c, order)
      s.message = ''
      s.temporary = 'pending'
      void local.save({ order, value:content(s.value), version:s.version, epoch:s.epoch }).then(ok => {
        if (ok !== undefined) s.temporary = ok ? 'ready' : 'memory'
      })
    }, { deep:true })
  }

  function reset(c:Code) {
    const s = at(c)
    s.value = content(s.original)
    s.conflict = false
    s.message = ''
    copies.get(c)!.clear()
  }
  function consumed(c:Code, version:number) {
    const s = at(c)
    s.version = version
    s.original = undefined
    reset(c)
  }
  // A routine refresh, e.g. after quick-record, must not erase a local edit
  // in any group. A newly read revision requires an explicit decision.
  async function merge(snapshot:Snapshot, first:boolean, valid:()=>boolean, accepted:Code[] = []) {
    const recovered = first ? await Promise.all(codes.map(c => copies.get(c)!.read())) : []
    if (!valid()) return
    codes.forEach((c,i) => {
      const s = at(c)
      const original = snapshot.drafts.find(d => d.exercise_code === c)
      const version = snapshot.draft_versions[c] ?? 0
      const epoch = snapshot.draft_epoch
      const editing = changed(s) && !accepted.includes(c)
      const stale = s.version !== version || s.epoch !== epoch ||
        s.original?.record_unavailable !== original?.record_unavailable
      Object.assign(s, { original, version, epoch })
      if (editing && changed(s)) {
        if (stale) s.conflict = true
        return
      }
      const backup = recovered[i]
      if (backup && backup.version === version && backup.epoch === epoch &&
          !(original?.record_unavailable && backup.value.record_id)) {
        if (backup.order && Number.isSafeInteger(backup.order)) {
          restoring.set(c, backup.order)
          sequence = Math.max(sequence,backup.order)
        }
        s.value = content(backup.value)
        s.message = '已找回此标签页的输入，尚未提交。'
      } else {
        if (backup) warning.value = '草稿版本、关联或保存权限已变化。为避免恢复已删除的内容，只显示账号当前版本。'
        reset(c)
      }
    })
  }
  function action(c:Code, discard = false) {
    const s = at(c)
    const slot = { exercise_code:c, version:s.version }
    return discard ? { ...slot, discard:true } :
      { ...slot, text:s.value.text, kind:s.value.kind, record_id:s.value.record_id }
  }
  return { codes, at, byEdit, dirty, notices, warning, merge, action, reset, consumed }
}
