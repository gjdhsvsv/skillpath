<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { Bookmark, BookmarkCheck, PenLine } from '@lucide/vue'
import { client, explain, status, type Result } from './api'
import type { ExercisePosition, Mainline } from './lesson'
import { requestWriter } from './learning'
import { exercises, type PracticeGroup } from './practiceMonthly'
import { changed, names, practiceDrafts, type Code, type Kind, type Snapshot } from './practiceDrafts'
import { watchPracticeTabs } from './practiceTabs'
import { useAccount } from './store'

type Work = {
  practice_position?: ExercisePosition
  id: string; draft_version?: number; kind: Kind | 'exercise'; text: string; exercise_code: Code
  edition: number | null; created_at: string; version: number; record_id?:string|null
}
const props = defineProps<{ goalId: string; nodeId: string; code: Code; writable: boolean; moving?: boolean
  resume?: Mainline; availableExercises?: string[] }>()

const emit = defineEmits<{ choose: [group:PracticeGroup] }>()
const title = (code:Code) => code === 'step' ? '本步练习' : code + ' · ' + exercises[code].name
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const path = '/goals/' + props.goalId + '/route/nodes/' + props.nodeId + '/practice'
const items = ref<Work[]>([])
type Activity = {id:string;title:string;day:string}
const activities = ref<Activity[]>([])
const entries = computed(() => items.value.filter(i => i.exercise_code === props.code))
const saved = computed(() => entries.value.find(i => i.kind === 'exercise'))
const history = computed(() => entries.value.filter(i => i.kind !== 'exercise'))
const other = computed(() => [...new Set(items.value.map(i => i.exercise_code))].filter(c => c !== props.code))
const { at, byEdit, dirty, notices, warning, merge, action, reset, consumed } = practiceDrafts(
  account.session!.account.id, token, props.goalId, props.nodeId, props.code !== 'step',
)
const point = ref<ExercisePosition>()
const resumeId = computed(() => props.code !== 'step' && props.resume?.node_id === props.nodeId ? props.resume.id : undefined)
const slot = computed(() => at(props.code))
const draft = computed(() => slot.value.value)
const busy = ref(false)
const writing = ref(false)
watchPracticeTabs(() => dirty.value.length > 0 || writing.value)
const loaded = ref(false)
const issue = ref('')
const field = ref<HTMLTextAreaElement>()
const open = ref<HTMLDetailsElement>()
const dialog = ref<HTMLDialogElement>()
let alive = true
const valid = () => alive && account.session?.csrf_token === token
const canEdit = computed(() => props.writable && (props.code === 'step' ||
  !props.availableExercises || props.availableExercises.includes(props.code)))
const disabled = computed(() => !loaded.value || busy.value || !!props.moving)
async function run(task: () => Promise<void>, mutation = true) {
  if (busy.value || !valid()) return false
  busy.value = true
  writing.value = mutation
  issue.value = ''
  try {
    await task()
    return valid()
  } catch (err) {
    if (valid()) issue.value = explain(err) + (status(err) === 409 ? ' 请重新读取后核对。' :
      mutation ? ' 未能确认保存结果，输入仍在，可以重试。' : '')
    return false
  } finally {
    busy.value = writing.value = false
  }
}
function reload() {
  return run(async () => {
    const { data } = await client.get<Result<Snapshot & { items:Work[]; activities?:Activity[] }>>(path, { baseURL:'/api/v2' })
    if (!valid()) return
    await merge(data.data, !loaded.value, valid)
    if (!valid()) return
    point.value = data.data.practice_position
    pointError.value = ''
    items.value = data.data.items
    activities.value = data.data.activities ?? []
    loaded.value = true
  }, false)
}
async function focus(code:Code) {
  if (code !== 'step') emit('choose',code)
  await nextTick()
  if (open.value) open.value.open = true
  await nextTick()
  field.value?.focus({ preventScroll:true })
  field.value?.scrollIntoView({ block:'center' })
}
function edit(kind:Kind) {
  if (!canEdit.value || disabled.value) return
  draft.value.kind = kind
  slot.value.message = ''
  void focus(props.code)
}

function store(codes:Code[], discard = false) {
  if (busy.value || !codes.length || !valid()) return false
  for (const c of codes) {
    const s = at(c)
    if (s.conflict) issue.value = '请先核对有变动的练习组，输入仍在。'
    else if (!discard && c !== 'step' && props.availableExercises && !props.availableExercises.includes(c)) issue.value = '原练习暂不可用，请先复制保留自己的输入。'
    else if (!discard && !props.writable) issue.value = '当前仅供查阅，请先复制保留自己的输入。'
    else if (!discard && s.value.record_unavailable) issue.value = '请先更换或解除已不可用的关联。'
    else if (!discard && !s.value.text.trim()) issue.value = '请填写内容，或明确放弃空白改动。'
    else continue
    return false
  }
  return run(async () => {
    const body = { draft_epoch:at(codes[0]!).epoch, resume_id:resumeId.value, changes:byEdit(codes).map(c => action(c,discard)) }
    const { data } = await write<Snapshot>('put', path + '/drafts', body)
    await merge(data.data, false, valid, codes)
    if (valid()) point.value = data.data.practice_position
    if (valid()) for (const c of codes) at(c).message = discard ? '已删除这份草稿。' : '草稿已保留在此账号，尚未正式提交。'
  })
}
function removeDraft() {
  if (!window.confirm('删除本组草稿和当前输入？此操作无法恢复，已提交的历史版本不受影响。')) return
  void store([props.code], true)
}
function revert(c:Code) {
  if (window.confirm('放弃本组尚未保存的输入？已保留的草稿不受影响。')) reset(c)
}
function warn(event:BeforeUnloadEvent) {
  if (!valid() || (!dirty.value.length && !writing.value)) return
  event.preventDefault()
  event.returnValue = true
}
let answer: ((value:boolean) => void) | undefined
function settle(ok:boolean) {
  dialog.value?.close()
  answer?.(ok)
  answer = undefined
}
function resume() {
  if (writing.value) return
  settle(false)
  if (valid() && !account.locked) void focus(dirty.value.includes(props.code) ? props.code : dirty.value[0] ?? props.code)
}
async function leave(choice:'keep'|'discard') {
  if (busy.value) return
  const pending = [...dirty.value]
  if (choice === 'keep' && !(await store(pending))) return
  if (choice === 'discard') pending.forEach(reset)
  settle(true)
}
function guard() {
  if (!valid()) return true
  if (writing.value || answer) {
    issue.value = '请等当前操作结束后再离开。'
    return false
  }
  if (!dirty.value.length) return true
  if (account.locked || !dialog.value) return false
  dialog.value.showModal()
  return new Promise<boolean>(resolve => { answer = resolve })
}
onBeforeRouteLeave(guard)
onBeforeRouteUpdate(guard)
const unregister = account.onBeforeLogout(async () => guard())
watch(() => account.locked, locked => { if (locked && answer) settle(false) })
onMounted(() => {
  window.addEventListener('beforeunload', warn)
  void reload()
})
onUnmounted(() => {
  alive = false
  unregister()
  settle(false)
  window.removeEventListener('beforeunload', warn)
})
const pointError = ref('')
function keepGroup() {
  const c = props.code
  if (c === 'step' || disabled.value || !canEdit.value || !resumeId.value || !point.value) return
  const body = { exercise_code:c, resume_id:resumeId.value, position_version:props.resume!.position_version,
    draft_epoch:at(c).epoch, stamp:point.value.stamp }
  pointError.value = ''
  void run(async () => {
    const { data } = await write<ExercisePosition>('put', path + '/continue', body)
    if (valid()) point.value = data.data
  }).then(ok => { if (!ok && valid()) pointError.value = issue.value })
}
watch(() => props.code, () => { pointError.value = '' })
defineExpose({ reload, guard, notices, focus, point, keepGroup, pointError, disabled, method: () => edit('method') })
function toggleStar() {
  if (!canEdit.value || !loaded.value) return
  const row = saved.value
  const code = props.code
  const d = slot.value
  void run(async () => {
    if (row) {
      await write('post','/me/learning-items/' + row.id + '/decisions',
        { action:'trash', kind:'exercise', version:row.version })
      if (!valid()) return
      items.value = items.value.filter(i => i.id !== row.id)
      d.message = '已取消收藏，30 天内可从回收站恢复。'
    } else {
      const { data } = await write<Work>('post',path, { kind:'exercise', exercise_code:code })
      if (!valid()) return
      items.value.unshift(data.data)
      d.message = '已收藏这道题，可从个人数据回到这里。'
    }
  })
}
function save() {
  const c = props.code
  const s = slot.value
  if (!canEdit.value || disabled.value || !s.value.text.trim() || s.conflict || s.original?.record_unavailable) return
  const body = { kind:s.value.kind, exercise_code:c, text:s.value.text, previous_id:history.value[0]?.id ?? null,
    draft_version:s.version, draft_epoch:s.epoch, resume_id:resumeId.value, record_id:s.value.record_id }
  void run(async () => {
    s.message = ''
    const { data } = await write<Work>('post',path,body)
    if (!valid()) return
    if (!items.value.some(i => i.id === data.data.id)) items.value.unshift(data.data)
    if (data.data.practice_position) point.value = data.data.practice_position
    consumed(c, data.data.draft_version!)
    s.message = '已保存第 ' + data.data.edition + ' 版' + names[body.kind] + '。'
  })
}
</script>
<template>
  <section class="my-practice" aria-label="我的练习" :data-code="code">
    <header>
      <strong>{{ title(code) }}</strong>
      <button v-if="canEdit" type="button" class="quiet" :disabled="disabled" :aria-pressed="!!saved" @click="toggleStar">
        <component :is="saved ? BookmarkCheck : Bookmark" :size="16" />{{ saved ? '取消收藏这道题' : '收藏这道题' }}
      </button>
    </header>
    <p v-if="issue" role="alert">{{ issue }}
      <button class="quiet" :disabled="busy" @click="reload">重新读取，保留输入</button>
    </p>
    <p v-if="warning" role="status">{{ warning }}</p>
    <div v-if="notices.length" class="notices" role="status">
      <button v-for="n in notices" :key="n.code" class="quiet" @click="focus(n.code)">{{ n.label }}</button>
    </div>
    <details v-if="canEdit || slot.original || changed(slot)" ref="open">
      <summary><PenLine :size="15" /> 我的解法与订正 · 选填</summary>
      <p>只对你可见。文字或链接原样保存，不会访问链接或运行代码。</p>
      <p v-if="!canEdit">目前仅供查阅，仍能复制文字或删除已保留的草稿。</p>
      <p v-if="slot.original?.record_unavailable">原关联记录不可用。请解除或重新选择关联并保留草稿，再提交正式版本。</p>
      <button v-if="draft.record_unavailable && canEdit" class="quiet" :disabled="disabled"
        @click="draft.record_unavailable = false; draft.record_id = null">解除关联</button>
      <label v-if="!draft.record_unavailable && (activities.length || draft.record_id)">关联这一步的学习记录（选填，不重复计时）
        <select v-model="draft.record_id" :disabled="disabled || !canEdit">
          <option :value="null">单独保存</option>
          <option v-if="draft.record_id && !activities.some(a => a.id === draft.record_id)" :value="draft.record_id">保留原关联</option>
          <option v-for="a in activities" :key="a.id" :value="a.id">{{ a.day }} · {{ a.title }}</option>
        </select>
      </label>
      <label>我的{{ names[draft.kind] }}
        <textarea ref="field" v-model="draft.text" rows="3" maxlength="12000" :disabled="disabled" :readonly="!canEdit"
          placeholder="可以写下一种做法，或贴上自己的链接" @input="slot.message = ''" />
      </label>
      <div v-if="slot.conflict" role="alert">
        <p>此组的草稿或权限已变动。上方保留本页输入，请先复制需要的文字，再放弃本页输入以读取当前版本。</p>
        <p v-if="slot.original" class="comparison">账号当前{{ names[slot.original.kind] }}草稿<br>{{ slot.original.text }}</p>
        <p v-else>账号当前没有本组草稿。</p>
      </div>
      <div class="actions">
        <template v-if="canEdit && !slot.conflict">
          <button class="primary" :disabled="disabled || !draft.text.trim() || slot.original?.record_unavailable" @click="save">保存{{ names[draft.kind] }}</button>
          <button v-if="changed(slot)" class="secondary" :disabled="disabled || !draft.text.trim() || draft.record_unavailable"
            @click="store([code])">保留草稿</button>
          <button v-if="draft.kind !== 'solution'" class="quiet" :disabled="disabled" @click="edit('solution')">改记解法</button>
          <button v-if="draft.kind !== 'correction'" class="quiet" :disabled="disabled" @click="edit('correction')">写订正</button>
        </template>
        <button v-if="changed(slot)" class="quiet" :disabled="disabled" @click="revert(code)">放弃本组输入</button>
        <button v-else-if="slot.original" class="quiet" :disabled="disabled" @click="removeDraft">删除本组草稿</button>
      </div>
      <p v-if="changed(slot)" role="status">尚未保存。{{ slot.temporary === 'ready' ? '本次登录在此标签页可临时找回，最长 8 小时。' :
        '请保持此页打开。' }}选择保留草稿后，下次在本步骤的对应组继续编辑。</p>
    </details>
    <p v-if="slot.message" role="status">{{ slot.message }}</p>
    <Teleport to="body">
      <dialog ref="dialog" aria-labelledby="practice-leave" @cancel.prevent="resume">
        <h2 id="practice-leave">还有未保存的练习</h2>
        <p>{{ dirty.map(c => title(c) + '的' + names[at(c).value.kind]).join('、') }}</p>
        <p>保留后可回到这一步继续编辑，不会提交正式版本。放弃输入只撤销本页未保存的改动。</p>
        <p v-if="issue" role="alert">{{ issue }}</p>
        <div class="actions">
          <button class="primary" :disabled="busy" @click="leave('keep')">保留草稿后离开</button>
          <button class="secondary" :disabled="writing" autofocus @click="resume">继续编辑</button>
          <button class="quiet" :disabled="busy" @click="leave('discard')">放弃输入</button>
        </div>
      </dialog>
    </Teleport>
    <div v-if="history.length" class="versions">
      <header>
        <strong>我的记录 · {{ history.length }} 版</strong>
        <div v-if="canEdit" class="actions">
          <button class="quiet" @click="edit('solution')">再试一次</button>
          <button class="quiet" @click="edit('correction')">记一条订正</button>
        </div>
      </header>
      <article v-for="item in history" :key="item.id">
        <small>第 {{ item.edition }} 版 · {{ names[item.kind] }} · {{ new Date(item.created_at).toLocaleString() }}</small>
        <p>{{ item.text }}</p>
        <RouterLink v-if="item.record_id" :to="{path:'/search',query:{item:'record~'+item.record_id}}">查看关联活动</RouterLink>
      </article>
    </div>
    <div v-if="other.length" class="actions">这一步还保存了
      <button v-for="c in other" :key="c" class="quiet" type="button"
        :disabled="disabled" @click="focus(c)">查看 {{ title(c) }}</button>
    </div>
    <RouterLink v-if="items.length" to="/privacy?tab=manage">管理练习记录与收藏</RouterLink>
  </section>
</template>

<style scoped>
.my-practice { display:grid; gap:12px; padding:16px 0; border-block:1px solid var(--line); min-width:0; overflow-wrap:anywhere; }
header,.actions { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:6px 12px; }
.actions { justify-content:flex-start; }
summary, a { cursor:pointer; color:var(--green); font-weight:500; }
summary svg { vertical-align:middle; }
details > * + * { margin-top:10px; }
textarea, label { display:block; width:100%; min-width:0; }
select { display:block; max-width:100%; margin-top:6px; }
textarea { margin-top:6px; resize:vertical; }
small,section > p,details p { font-size:var(--text-aux); color:var(--muted); }
.versions { display:grid; gap:10px; }
article { background:var(--subtle); border-radius:10px; padding:12px; }
article p { white-space:pre-wrap; margin:4px 0 0; }

.notices { display:flex; flex-wrap:wrap; gap:8px; }
.notices button { color:var(--green); background:var(--soft); border-radius:8px; padding:6px 10px; }
.comparison { white-space:pre-wrap; background:var(--subtle); padding:8px; }
dialog { width:min(29rem,92vw); max-height:90vh; overflow:auto; margin:auto; padding:24px; color:var(--ink);
  background:var(--surface); border:1px solid var(--line); border-radius:var(--radius); }
dialog::backdrop { background:#112a2d70; }
dialog h2 { font-size:1.15rem; }
dialog p,dialog .actions { margin-top:14px; }
</style>
