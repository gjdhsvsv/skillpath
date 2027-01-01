<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

type RefTarget = { goal_id: string; node_id: string; route_version: number }
type Target = RefTarget & { goal_title: string; goal_state: string; step: string; needs_review: boolean }
type Candidates = { route_version: number; checked: boolean; peers: (Target & { checked: boolean })[] }
type Slot = { week: string; day: string | null; start_min: number | null; list_order: number | null; minutes: number; locked: boolean }
type Preview = {
  input_revision: number; impact: string
  targets: (Target & { schedule: Slot[]; before: boolean; after: boolean })[]
}
const props = defineProps<{ goalId: string; nodeId: string; version: number; checked: boolean; disabled?: boolean }>()
const emit = defineEmits<{ changed: [message: string] }>()
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const url = computed(() => '/goals/' + props.goalId + '/route/nodes/' + props.nodeId + '/mark')
const peers = ref<Candidates['peers']>([])
const picked = ref<string[]>([])
const preview = ref<Preview>()
const expanded = ref(false)
const pending = ref(false)
const issue = ref('')
const latest = ref(false)
const verb = computed(() => props.checked ? '撤销勾选' : '勾选')
const schedule = computed(() => preview.value?.targets[0].schedule.map(slot => {
  const start = slot.start_min
  const time = start == null ? '' : ' ' + String(Math.floor(start / 60)).padStart(2,'0') + ':' + String(start % 60).padStart(2,'0')
  const order = slot.list_order == null ? '' : ' · 清单第 ' + slot.list_order + ' 项'
  return (slot.day || slot.week + ' 当周') + time + order + ' · ' + slot.minutes + ' 分钟' + (slot.locked ? '（已锁定）' : '')
}))
let revision = 0
onUnmounted(() => { revision++ })
const active = (id: number) => revision === id && token === account.session?.csrf_token
function cancel() {
  picked.value = []
  preview.value = undefined
  expanded.value = false
}
async function load() {
  const id = ++revision
  cancel()
  peers.value = []
  issue.value = ''
  latest.value = false
  pending.value = true
  try {
    const {data} = await client.get<Result<Candidates>>(url.value + '-options',{baseURL:'/api/v2'})
    if (!active(id)) return
    if (data.data.route_version !== props.version || data.data.checked !== props.checked) {
      issue.value = '当前步骤已变化，请重新读取。'
      latest.value = true
      return
    }
    peers.value = data.data.peers
  } catch (err) {
    if (active(id) && status(err) !== 404) issue.value = explain(err)
  } finally { if (active(id)) pending.value = false }
}
watch(() => [props.goalId, props.nodeId, props.version, props.checked], load, { immediate: true })
function again() {
  if (latest.value) emit('changed','')
  void load()
}
async function apply(confirm: boolean) {
  if (pending.value || props.disabled || !picked.value.length || confirm !== !!preview.value) return
  const id = ++revision
  const also = peers.value.filter(peer => picked.value.includes(peer.goal_id))
    .map(({goal_id,node_id,route_version}) => ({goal_id,node_id,route_version}))
  const body = { checked: !props.checked, route_version: props.version, also }
  pending.value = true
  issue.value = ''
  try {
    if (!confirm) {
      const result = await write<Preview>('post', url.value + '-preview', body)
      if (active(id)) preview.value = result.data.data
    } else {
      await write('post', url.value, { ...body, input_revision: preview.value!.input_revision })
      if (active(id)) {
        cancel()
        emit('changed','已为所选的 ' + (also.length + 1) + ' 个目标' + verb.value + '。原有安排和学习时长不变。')
      }
    }
  } catch (err) {
    if (!active(id)) return
    if ([404,409,422].includes(status(err) ?? 0)) {
      latest.value = true
      cancel()
      issue.value = '目标、章节或安排已变化。请重新核对影响后再确认。'
    } else issue.value = explain(err)
  } finally { if (active(id)) pending.value = false }
}
</script>

<template>
  <section v-if="peers.length || issue" class="shared-mark" :aria-busy="pending" aria-label="共同练习">
    <p v-if="issue" role="alert">{{ issue }} <button class="quiet" type="button" :disabled="pending || disabled" @click="again">重新读取</button></p>
    <template v-if="peers.length && !latest">
      <p>另有 {{ peers.length }} 个目标也用这项练习。共同计时只计一次。</p>
      <button v-if="!expanded" type="button" class="quiet" :disabled="disabled || pending"
        @click="expanded = true">一起{{ verb }}…</button>
      <fieldset v-else :disabled="pending || disabled">
        <template v-if="!preview">
          <legend>除本目标外，哪些目标也要{{ verb }}？</legend>
          <label v-for="peer in peers" :key="peer.goal_id">
            <input type="checkbox" v-model="picked" :value="peer.goal_id" />
            <span>{{ peer.goal_title }}{{ peer.goal_state === 'paused' ? '（已暂停）' : '' }}
              <small>{{ peer.step }} · {{ peer.needs_review ? '原依据待复核' : peer.checked ? '已勾选' : '未勾选' }}</small>
            </span>
          </label>
        </template>
        <template v-else>
          <legend>核对本次{{ verb }}的影响</legend>
          <div v-for="target in preview.targets" :key="target.goal_id" class="scope">
            <strong>{{ target.goal_title }}{{ target.goal_state === 'paused' ? '（已暂停）' : '' }}</strong>
            <small>{{ target.step }} · {{ target.needs_review ? '原依据待复核' : target.before ? '已勾选' : '未勾选' }}
              → {{ target.after ? '本人勾选' : '本人明确取消' }}</small>
          </div>
          <p>共同安排 · {{ schedule?.join('、') || '暂未排入日历' }}</p>
          <p>{{ preview.impact }}</p>
        </template>
        <div class="buttons">
          <button v-if="preview" type="button" class="primary" @click="apply(true)">确认一起{{ verb }}</button>
          <button v-else type="button" class="secondary" :disabled="!picked.length" @click="apply(false)">预览影响</button>
          <button class="quiet" type="button" @click="cancel">取消</button>
        </div>
      </fieldset>
    </template>
  </section>
</template>

<style scoped>
.shared-mark { display:grid; gap:8px; justify-items:start; min-width:0; overflow-wrap:anywhere; font-size:var(--text-aux); color:var(--muted); }
.shared-mark p { margin:0; line-height:1.65 }
fieldset { display:grid; min-width:0; border:1px solid var(--line); border-radius:12px; padding:12px; gap:12px; width:100%; margin:0; }
legend,.scope strong,label { color:var(--ink); }
label,.buttons { display:flex; align-items:center; gap:8px; }
.buttons { flex-wrap:wrap; }
label { cursor:pointer; }
label input { flex-shrink:0; width:18px; min-height:18px; accent-color:var(--green); }
small { display:block; font-size:inherit; color:var(--muted); margin-top:3px; }
</style>
