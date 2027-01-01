<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { client, explain, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'
import type { Chapter } from './lesson'

type Policy = { preference_version: number; history_epoch: number; enabled: boolean
  retention_days: 14 | 30; retained_count: number; generation: number; can_capture: boolean }
type Detail = { material: { title: string; url?: string }; material_version: number; guidance: string
  opening?: { preference_version: number; history_epoch: number; context_id: string } }
type Event = { id: string; item_id: string; title: string; opened_at: string; expires_at: string }
const props = defineProps<{ dictionary?: boolean; chapter?: Chapter | null; lesson?: boolean; peekHost?: HTMLElement; goalId?:string }>()
const emit = defineEmits<{ missing: [] }>()
const account = useAccount()
const token = account.session!.csrf_token
const canWrite = computed(() => account.session?.learning_mode?.features.includes('browse_events'))
function openParams(origin:'peek'|'external', p?:Policy) {
  if (!p?.enabled || !canWrite.value || !account.session?.learning_mode?.features.includes('s5_history'))
    return { mode:'peek' }
  return { mode:'peek', goal_id:props.goalId, origin }
}
const write = requestWriter(token, '/api/v2')
const policy = ref<Policy>()
const activity = ref<Event[]>([])
const detail = ref<Detail>()
const issue = ref('')
const busy = ref(false)
const settings = ref(false)
const preview = ref<{ delete_count: number; retained_count: number; preview_id: string }>()
const showing = ref<HTMLElement>()
// Cross-origin navigation is opaque. Never inspect the other tab or infer
// success from a WindowProxy, close, focus change, or elapsed time.
const external = ref<{ permission: NonNullable<Detail['opening']>; policy: Policy
  revision: number; openedAt: string }>()
let confirmationTimeout: ReturnType<typeof setTimeout> | undefined
function forgetExternal() {
  clearTimeout(confirmationTimeout)
  external.value = undefined
}
const headers = { 'X-Browsing-Client': '2', 'X-Browsing-Window': crypto.randomUUID(),
  'X-Browsing-Notice': 'shown', 'X-CSRF-Token': token }
const baseURL = '/api/v2'
const path = '/me/browsing-preferences'
const recent = '/browsing-events'
let alive = true
const valid = () => alive && token === account.session?.csrf_token
const channel = typeof BroadcastChannel === 'undefined' ? undefined : new BroadcastChannel('skillpath-browsing')
let expiry: ReturnType<typeof setTimeout> | undefined
let revision = 0
let fetchId = 0
function invalidate() {
  forgetExternal()
  revision++
  policy.value = preview.value = undefined
  activity.value = []
}
if (channel) channel.onmessage = () => {
  invalidate()
  if (valid()) void load().catch(() => { /* Without fresh settings, browsing stays local. */ })
}
function expire() {
  clearTimeout(expiry)
  const now = Date.now()
  activity.value = activity.value.filter(e => Date.parse(e.expires_at) > now)
  if (activity.value.length) {
    const nearest = Math.min(...activity.value.map(e => Date.parse(e.expires_at)))
    expiry = setTimeout(expire, Math.min(86_400_000, nearest - now + 1))
  }
}
function refresh() { if (!busy.value && valid()) void load().catch(() => invalidate()) }
onMounted(() => window.addEventListener('focus', refresh))
onUnmounted(() => {
  alive = false
  forgetExternal()
  channel?.close()
  clearTimeout(expiry)
  window.removeEventListener('focus', refresh)
})
async function load() {
  const id = ++fetchId
  const p = (await client.get<Result<Policy>>(path, { baseURL })).data.data
  if (!valid() || id !== fetchId) return
  const prior = external.value?.policy
  if (prior && (!p.enabled || p.generation !== prior.generation || p.history_epoch !== prior.history_epoch ||
    p.preference_version !== prior.preference_version)) forgetExternal()
  policy.value = p
  activity.value = []
  if ((settings.value || props.lesson) && p.enabled) {
    const rows = await client.get<Result<{ items: Event[] }>>(recent, { baseURL })
    if (valid() && id === fetchId) {
      activity.value = rows.data.data.items
      expire()
    }
  }
}
async function run(fn: () => Promise<void>) {
  if (busy.value || !valid()) return
  busy.value = true
  issue.value = ''
  try { await fn() } catch (err) {
    preview.value = undefined
    issue.value = explain(err)
    if (valid()) await load().catch(() => { policy.value = undefined })
  } finally { busy.value = false }
}
onMounted(() => run(load))
function versions() {
  const { preference_version, history_epoch } = policy.value!
  return { preference_version, history_epoch }
}
function toggle() {
  settings.value = !settings.value
  preview.value = undefined
  void run(load)
}
function set(patch: object) {
  void run(async () => {
    await write('post', path, { ...versions(), ...patch })
    invalidate()
    if (valid()) channel?.postMessage('refresh')
    await load()
  })
}
function shorten() {
  void run(async () => {
    preview.value = (await write<NonNullable<typeof preview.value>>('post', path + '/previews',
      { ...versions(), retention_days: 14 })).data.data
  })
}
function clear(id?: string) {
  if (!window.confirm(id ? '永久删除这条浏览记录？' : '清空全部浏览记录？此操作无法撤销，不会清除笔记、收藏和主线位置。')) return
  void run(async () => {
    await write('post', recent + '/clear', { ...versions(), scope: id ? 'one' : 'all', event_id: id })
    invalidate()
    if (valid()) channel?.postMessage('refresh')
    await load()
  })
}
function openChapter() {
  const chapter = props.chapter
  if (!valid() || !chapter?.url || busy.value) return
  forgetExternal()
  // Reserve the tab synchronously. A blocked popup is never an opening.
  const popup = window.open('', '_blank')
  if (!popup || popup.closed) {
    issue.value = '新窗口被拦截，未记录这次打开。允许弹窗后可重试。'
    return
  }
  popup.opener = null
  const meta = popup.document.createElement('meta')
  meta.name = 'referrer'
  meta.content = 'no-referrer'
  popup.document.head.appendChild(meta)
  popup.document.body.textContent = '正在核对原章节…'
  void run(async () => {
    const p = policy.value
    const before = revision
    let opened = false
    try {
      const { data: { data: result } } = await client.get<Result<Detail>>('/materials/' + encodeURIComponent(chapter.item_id), {
        baseURL, params: openParams('external',p), headers: p?.enabled && canWrite.value ? headers : {},
      })
      if (!valid() || popup.closed) return
      if (!result.material.url || result.material.url !== chapter.url || result.material_version !== chapter.material_version) {
        issue.value = '章节已变化，请刷新后选择。'
        emit('missing')
        return
      }
      popup.location.replace(result.material.url)
      opened = true
      if (result.opening && p?.enabled && before === revision && canWrite.value) {
        const expires = Number(result.opening.context_id.split('.')[0]) + 120000
        if (expires > Date.now()) {
          external.value = { permission: result.opening, policy: p, revision: before, openedAt: new Date().toISOString() }
          confirmationTimeout = setTimeout(forgetExternal, expires - Date.now())
        }
      }
    } catch (err) {
      if (!opened && valid()) emit('missing')
      throw err
    } finally { if (!opened && !popup.closed) popup.close() }
  })
}
function confirmExternal() {
  const pending = external.value
  if (!pending || !canWrite.value) return
  void run(async () => {
    await capture(pending.permission, pending.policy, pending.revision, pending.openedAt)
    forgetExternal()
  })
}
function peek() {
  if (detail.value) { detail.value = undefined; return }
  void run(async () => {
    const p = policy.value
    const before = revision
    const response = await client.get<Result<Detail>>('/materials/dict', {
      baseURL, params: openParams('peek',p), headers: p && p.enabled && canWrite.value ? headers : {},
    })
    if (!valid()) return
    detail.value = response.data.data
    const permission = detail.value.opening
    await nextTick()
    await capture(permission, p, before)
  })
}
async function capture(permission: Detail['opening'], p: Policy | undefined, before: number, externalOpenedAt?: string) {
    const visible = () => !document.hidden && (externalOpenedAt ? external.value?.openedAt === externalOpenedAt : !!showing.value)
    if (!valid() || !visible() || !permission || !p || before !== revision) return
    const opened_at = externalOpenedAt ?? new Date().toISOString()
    // A response can arrive after a change in a different browser. A fresh
    // eligibility read carries no material, opening ID, or event timestamp.
    const latest = (await client.get<Result<Policy>>(path, { baseURL, headers })).data.data
    if (!valid() || before !== revision || !visible()) return
    if (!latest.can_capture || latest.generation !== p.generation ||
      permission.preference_version !== p.preference_version || permission.history_epoch !== p.history_epoch ||
      latest.preference_version !== p.preference_version || latest.history_epoch !== p.history_epoch ||
      Date.now() - Number(permission.context_id.split('.')[0]) > 120000) {
      await load()
      return
    }
    // No passive retry on navigation, logout or a settings change in another tab.
    await client.post(recent, { ...permission, opened_at },
      { baseURL, headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() } })
    if (valid()) await load()
}
defineExpose({ peek, busy, detail })
</script>

<template>
  <div class="browsing">
    <div class="row">
      <button v-if="chapter?.url" class="secondary" :disabled="busy" @click="openChapter">打开章节原文 ↗</button>
      <button v-if="props.dictionary" class="secondary" :disabled="busy" :aria-expanded="!!detail" @click="peek">
        {{ detail ? '收起字典' : '临时查字典' }}
      </button>
      <span v-if="policy">{{ !policy.enabled ? '浏览记录已关闭' : canWrite ?
        '浏览记录已开启，保留 ' + policy.retention_days + ' 天' : '当前暂停记录浏览' }}</span>
      <button class="quiet" :disabled="busy" :aria-expanded="settings" @click="toggle">
        {{ settings ? '收起浏览设置' : '浏览设置' }}
      </button>
    </div>
    <div v-if="external && policy?.enabled && canWrite" class="row">
      <span>站外章节打开了吗？确认后才会按打开时点记入最近浏览。</span>
      <button class="secondary" :disabled="busy" @click="confirmExternal">已成功打开</button>
      <button class="quiet" :disabled="busy" @click="forgetExternal">不记录</button>
    </div>
    <Teleport v-if="detail" :to="peekHost ?? 'body'" :disabled="!peekHost">
      <div ref="showing" class="peek">
        <strong>{{ detail.material.title }}</strong>
        <p>{{ detail.guidance }}</p>
        <a v-if="detail.material.url" :href="detail.material.url" target="_blank" rel="noopener noreferrer">字典章节原文 ↗</a>
        <p>临时查看不改变主线，也不会启动计时。</p>
      </div>
    </Teleport>
    <p v-if="lesson && !settings && activity.length" class="recent">最近浏览 · {{ activity[0].item_id === 'dict' ? '字典映射' : activity[0].title }}</p>
    <div v-if="settings && policy" class="settings">
      <p>从打开时起保留 {{ policy.retention_days }} 天。关闭后停止记录并隐藏已有浏览，原记录仍按期到期。</p>
      <div v-if="!preview" class="row">
        <button class="secondary" :disabled="busy || (!canWrite && !policy.enabled)" @click="set({ enabled: !policy.enabled })">
          {{ policy.enabled ? '关闭浏览记录' : '重新开启' }}
        </button>
        <button v-if="canWrite && policy.retention_days === 14" class="secondary" :disabled="busy"
          @click="set({ retention_days: 30 })">改为保留 30 天</button>
        <button v-else-if="canWrite" class="secondary" :disabled="busy" @click="shorten">改为保留 14 天</button>
        <button class="quiet" :disabled="busy" @click="clear()">清空浏览记录（{{ policy.retained_count }}）</button>
      </div>
      <div v-else class="row">
        <p>改为 14 天后将永久删除 {{ preview.delete_count }} 条，保留 {{ preview.retained_count }} 条。延长期限也无法恢复。</p>
        <button class="secondary" :disabled="busy" @click="preview = undefined">取消</button>
        <button class="primary" :disabled="busy" @click="set({ retention_days: 14, confirm: true, preview_id: preview.preview_id })">确认改为 14 天</button>
      </div>
      <div v-for="event in activity" :key="event.id" class="row">
        <span>{{ event.item_id === 'dict' ? '字典映射' : event.title }} · {{ new Date(event.opened_at).toLocaleString() }}</span>
        <button v-if="!preview" class="quiet" :disabled="busy" @click="clear(event.id)">删除这条</button>
      </div>
    </div>
    <p v-if="issue" role="alert">{{ issue }}</p>
  </div>
</template>

<style scoped>
.browsing { font-size: var(--text-aux); color: var(--muted); }
.recent { margin-top: 6px; }
.row { display: flex; gap: 6px 12px; align-items: center; flex-wrap: wrap; }
.peek, .settings { display: grid; gap: 8px; padding: 14px 0 4px; }
.peek strong, .peek a { color: var(--green); }
</style>
