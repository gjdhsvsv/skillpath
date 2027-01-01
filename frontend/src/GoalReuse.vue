<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { client, explain, type Result } from './api'
import type { Artifact } from './journal'
import { requestWriter } from './learning'
import { useAccount } from './store'

type Use = {
  id: string; version: number; local_day: string; created_at: string
  text: string | null; url: string | null; checklist: string | null; script_location: string | null
  outcome: Artifact | null; new_outcome_id: string | null; new_outcome_title: string | null; new_outcome_day: string | null
}
type Page = { items: Use[]; next_cursor: string | null; today: string; timezone:string; goal_state: string; goal_version: number }
const props = defineProps<{ goalId: string; useId?: string; outcomeId?: string }>()
const emit = defineEmits<{changed:[]}>()
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const url = computed(() => '/goals/' + encodeURIComponent(props.goalId) + '/uses')
const writable = computed(() => account.session?.learning_mode?.features.includes('s5_history'))
const info = ref<Page>()
const entries = ref<Use[]>([])
const selected = ref<string>()
const panel = ref<HTMLElement>()
const editor = ref<HTMLElement>()
const message = ref('')
const issue = ref('')
const pending = ref(false)
const visible = ref(false)
const choices = ref<Artifact[]>([])
const more = ref(false)
let page = 0
let revision = 0
function empty() {
  return { day: info.value?.today || '', text: '', url: '', checklist: '', script: '', outcome: '',
    save: false, title: '', key: crypto.randomUUID() }
}
const form = ref(empty())
const dirty = computed(() => visible.value && !!(form.value.text || form.value.url ||
  form.value.checklist || form.value.script || form.value.title))
function mayLeave() {
  return !account.session || !dirty.value || window.confirm('这条使用经历还没有保存。要放弃填写的内容吗？')
}
function unload(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => window.addEventListener('beforeunload', unload))
onUnmounted(() => { revision++; window.removeEventListener('beforeunload', unload) })
onBeforeRouteLeave(to => to.path === '/login' || mayLeave())
onBeforeRouteUpdate(() => mayLeave())
const valid = (id: number) => id === revision && token === account.session?.csrf_token
async function run(job: (id:number) => Promise<void>) {
  const id = ++revision
  pending.value = true
  issue.value = ''
  message.value = ''
  try { await job(id) }
  catch (error) { if (valid(id)) issue.value = explain(error) }
  finally { if (valid(id)) pending.value = false }
}
async function read(id: number, moreRows = false) {
  const cursor = moreRows ? info.value?.next_cursor : undefined
  const current = (await client.get<Result<Page>>(url.value, { baseURL:'/api/v2', params:{cursor} })).data.data
  if (!valid(id)) return
  info.value = current
  entries.value = moreRows ? [...entries.value, ...current.items.filter(row => !entries.value.some(old => old.id === row.id))] : current.items
}
async function fetchOutcomes(id: number, n: number) {
  const result = (await client.get<Result<{items:Artifact[]; has_more:boolean}>>('/outcomes',
    {params: {goal_id:props.goalId, page:n, limit:100}})).data.data
  if (!valid(id)) return
  page = n
  more.value = result.has_more
  choices.value = n === 1 ? result.items : [...choices.value,...result.items.filter(row => !choices.value.some(o => o.id === row.id))]
}
async function start(id:number, preferred?:string) {
  await fetchOutcomes(id,1)
  if (!valid(id)) return
  if (preferred && !choices.value.some(o => o.id === preferred)) {
    const item = (await client.get<Result<Artifact>>('/outcomes/'+encodeURIComponent(preferred))).data.data
    if (!valid(id)) return
    if (item.goal_id !== props.goalId) { issue.value = '没有找到本目标下的原成果。'; return }
    choices.value.unshift(item)
  }
  form.value = {...empty(),outcome:preferred||''}
  visible.value = true
  await nextTick()
  editor.value?.scrollIntoView({block:'center'})
}
function reset() {
  visible.value = false
  selected.value = undefined
  info.value = undefined
  entries.value = []
  choices.value = []
  form.value = empty()
  void run(async id => {
    await read(id)
    if (!valid(id)) return
    if (props.useId && props.useId !== 'new') {
      const item = (await client.get<Result<Use>>(url.value + '/' + encodeURIComponent(props.useId), {baseURL:'/api/v2'})).data.data
      if (!valid(id)) return
      selected.value = item.id
      entries.value = [item,...entries.value.filter(row => row.id !== item.id)]
      await nextTick()
      panel.value?.scrollIntoView({block:'start'})
    } else if ((props.outcomeId || props.useId === 'new') && writable.value) {
      await start(id,props.outcomeId)
    }
  })
}
watch(() => [props.goalId, props.useId, props.outcomeId] as const, reset, { immediate:true })
function cancel() {
  if (!mayLeave()) return
  form.value = empty()
  issue.value = ''
  visible.value = false
}
function save() {
  if (!info.value || !writable.value || pending.value) return
  const f = form.value
  if (![f.text,f.url,f.checklist,f.script].some(v => v.trim())) {
    issue.value = '说明、链接、清单或脚本位置，填一项就可以。'
    return
  }
  const old = choices.value.find(o => o.id === f.outcome)
  const body = {goal_version:info.value.goal_version,local_day:f.day,origin_key:f.key,
    text:f.text.trim()||null,url:f.url.trim()||null,checklist:f.checklist.trim()||null,
    script_location:f.script.trim()||null, outcome_id:old?.id, outcome_version:old?.version,
    new_outcome_title:f.save ? f.title.trim() : null}
  void run(async id => {
    const row = (await write<Use>('post',url.value,body)).data.data
    if (!valid(id)) return
    selected.value = row.id
    entries.value = [row,...entries.value.filter(e => e.id !== row.id)]
    visible.value = false
    form.value = empty()
    message.value = '这次使用已记在 '+row.local_day+'。'+(row.new_outcome_day ? '新成果另存于 '+row.new_outcome_day+'。' : '')
    emit('changed')
  })
}
function remove(row:Use) {
  if (pending.value || !window.confirm('将这条使用经历移入回收站？原成果和单独保存的新成果都会保留。')) return
  void run(async id => {
    await write('delete',url.value+'/'+row.id,undefined,'"use-'+row.id+'-'+row.version+'"')
    if (!valid(id)) return
    selected.value = undefined
    message.value = '已移入回收站，可在 30 天内恢复。'
    await read(id)
    emit('changed')
  })
}
</script>

<template>
  <section v-if="writable || entries.length || issue" ref="panel" class="goal-sheet goal-reuse" aria-label="再次使用" :aria-busy="pending">
    <div class="goal-line">
      <h3>使用经历</h3>
      <button v-if="writable && info && !visible" class="secondary" :disabled="pending" @click="run(id => start(id))">再次使用</button>
    </div>
    <p v-if="!entries.length && !visible && info" class="guide-note">下次用到时，可以回来记一笔。原目标日期、学习时长和日程都不会改变。</p>
    <form v-if="visible && info" ref="editor" class="guide-form" @submit.prevent="save">
      <fieldset :disabled="pending">
        <label>实际使用日期<input v-model="form.day" type="date" required :max="info.today" /></label>
        <label v-if="choices.length">关联原成果（可选）
          <select v-model="form.outcome">
            <option value="">只记录这次使用</option>
            <option v-for="o in choices" :key="o.id" :value="o.id">{{ o.title }} · {{ o.local_day }} · v{{ o.version }}</option>
          </select>
        </label>
        <button v-if="more" class="quiet" type="button" @click="run(id => fetchOutcomes(id,page+1))">更多原成果</button>
        <label>这次怎么用的？<textarea v-model="form.text" maxlength="20000" rows="3" placeholder="例如，用上月的脚本汇总了三家店的报表。"></textarea></label>
        <label>新版链接<input v-model="form.url" type="url" maxlength="2048" placeholder="https://" /></label>
        <label>操作清单<textarea v-model="form.checklist" rows="2" maxlength="20000" placeholder="可以每行写一步"></textarea></label>
        <label>脚本位置<input v-model="form.script" maxlength="2000" placeholder="例如，文档 / 门店月报 / 汇总.py" /></label>
        <p class="guide-note">上面四项任选一项。链接和脚本只记位置，系统不会访问或运行。请勿填写密码或访问凭据。</p>
        <label class="reuse-save"><input type="checkbox" v-model="form.save" />另存一份新成果（{{ info.today }}）</label>
        <label v-if="form.save">新成果名称<input v-model="form.title" maxlength="200" required /></label>
        <p class="guide-note">保留原成果与原达成日期，不增加课时，也不重开日程。</p>
        <div class="guide-line">
          <button class="primary" :disabled="form.save && !form.title.trim()">保存使用经历</button>
          <button class="quiet" type="button" @click="cancel">取消</button>
        </div>
      </fieldset>
    </form>
    <p v-if="message" role="status">{{ message }}</p>
    <p v-if="issue" role="alert">{{ issue }} <button v-if="!visible" :disabled="pending" class="quiet" @click="reset">刷新核对</button></p>
    <article v-for="row in entries" :key="row.id" :data-use-id="row.id">
      <strong>{{ row.local_day }} 使用</strong>
      <small>登记于 {{ new Date(row.created_at).toLocaleString('zh-CN', {timeZone:info?.timezone}) }}</small>
      <p v-if="row.text">{{ row.text }}</p>
      <p v-if="row.checklist">操作清单 · {{ row.checklist }}</p>
      <p v-if="row.script_location">脚本位置 · {{ row.script_location }}</p>
      <a v-if="row.url" :href="row.url" target="_blank" rel="noopener noreferrer nofollow">打开这次的链接 ↗</a>
      <details v-if="row.outcome" :open="row.id===selected">
        <summary>原成果 · {{ row.outcome.title }}（v{{ row.outcome.version }}）</summary>
        <p>{{ row.outcome.local_day }} · {{ row.outcome.description }}</p>
        <p v-if="row.outcome.checklist">{{ row.outcome.checklist }}</p>
        <p v-if="row.outcome.script_location">脚本位置 · {{ row.outcome.script_location }}</p>
        <a v-if="row.outcome.url" :href="row.outcome.url" target="_blank" rel="noopener noreferrer nofollow">打开原链接 ↗</a>
      </details>
      <RouterLink v-if="row.new_outcome_id" class="goal-text" :to="{path:'/outcomes',query:{goal_id:goalId,id:row.new_outcome_id}}">
        新成果 · {{ row.new_outcome_title }}（{{ row.new_outcome_day }}）
      </RouterLink>
      <button class="quiet" :disabled="pending||visible" @click="remove(row)">移入回收站</button>
    </article>
    <button v-if="info?.next_cursor" class="secondary" :disabled="pending||visible" @click="run(id => read(id,true))">更早的使用经历</button>
  </section>
</template>

<style scoped>
.goal-reuse { min-width:0; overflow-wrap:anywhere; scroll-margin-top:90px }
.goal-reuse fieldset,.goal-reuse article { display:grid; gap:12px; min-width:0; padding:0; border:0; margin:0 }
.goal-reuse article { gap:7px; border-top:1px solid var(--line); padding-top:14px; margin-top:14px }
.goal-reuse article p { white-space:pre-wrap; margin:0; line-height:1.7 }
.goal-reuse small { color:var(--muted) }
.goal-reuse article a,.goal-reuse summary { color:var(--green); cursor:pointer }
.goal-reuse article button { justify-self:start }
.goal-reuse .reuse-save { display:flex; align-items:center; gap:8px }
.reuse-save input { width:auto; min-height:auto }
</style>
