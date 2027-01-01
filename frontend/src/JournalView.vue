<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft } from '@lucide/vue'
import { explain } from './api'
import { useAccount } from './store'
import { offsetDay } from './calendar'
import { validDate, intervalError } from './historySummary'
import { entryLabel, kinds, useJournalApi, type Journal, type JournalSummary, type Options,
  type RecordEntry, type WrittenKind } from './journal'
import type { WorkingBrief } from './journalDraft'
import JournalDraftList from './JournalDraftList.vue'
import JournalEditor from './JournalEditor.vue'
import JournalExtraction from './JournalExtraction.vue'
import './journal.css'

const api = useJournalApi()
const route = useRoute()
const account = useAccount()
const history = computed(() => account.session?.learning_mode?.features?.includes('s5_history'))
const goal = typeof route.query.goal_id === 'string' ? route.query.goal_id : undefined
const range = validDate(route.query.start) && validDate(route.query.end)
  && !intervalError(route.query.start, route.query.end) && route.query.end < '9999-12-31'
  ? { start: route.query.start, end: route.query.end } : undefined
const options = ref<Options>()
const records = ref<RecordEntry[]>([])
const entries = ref<JournalSummary[]>([])
const next = ref<string | null>(null)
const busy = ref(false)
const issue = ref('')
const notice = ref('')
const opened = ref<Journal>()
const editing = ref<{ kind: WrittenKind; original?: Journal; draftKey?: string; recordId?: string }>()
const linked = computed(() => records.value.filter(r => opened.value?.record_ids.includes(r.id)))
const filter = ref<WrittenKind | ''>('')
function found(items: RecordEntry[]) {
  records.value = [...new Map([...items, ...records.value].map(r => [r.id, r])).values()]
}

async function list(cursor?: string) {
  const result = await api.read<{items: JournalSummary[]; next_cursor: string | null}>('/journals',
    { cursor, kind: filter.value || undefined, goal_id: goal, start_day: range?.start,
      end_day: range && offsetDay(range.end, 1) })
  entries.value = [...(cursor ? entries.value : []), ...result.items]
  next.value = result.next_cursor
}
async function loadRecords() {
  records.value = (await api.read<{items: RecordEntry[]}>('/records', { limit: 100 })).items
}
async function run(operation: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  issue.value = ''
  try { await operation() }
  catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
async function read(id: string) {
  const item = await api.read<Journal>('/journals/' + id)
  if (item.record_ids.some(rid => !records.value.some(r => r.id === rid))) {
    const batch = await api.read<{items: RecordEntry[]}>('/records', { journal_id: item.id, limit: 100 })
    records.value = Array.from(new Map([...records.value, ...batch.items].map(r => [r.id, r])).values())
  }
  return item
}
function load() {
  return run(async () => {
    const [choices] = await Promise.all([api.read<Options>('/journal-options'), loadRecords(), list()])
    options.value = choices
    const rid = route.query.record_id
    const id = route.query.id
    if (typeof rid === 'string' && /^[\da-f-]{36}$/i.test(rid) && !opened.value && !editing.value) {
      if (!records.value.some(r => r.id === rid)) records.value.unshift(await api.read<RecordEntry>('/records/' + encodeURIComponent(rid)))
      editing.value = { kind: 'note', recordId: rid }
    } else if (typeof id === 'string' && /^[\da-f-]{36}$/i.test(id) && !editing.value) {
      opened.value = await read(id)
    }
  })
}
onMounted(load)
function start(kind: WrittenKind, original?: Journal) {
  notice.value = issue.value = ''
  editing.value = { kind, original }
}
function resume(draft: WorkingBrief) {
  if (draft.kind !== 'journal' && draft.kind !== 'note') return
  const kind = draft.kind
  void run(async () => {
    const original = draft.base_version !== null ? await read(draft.key) : undefined
    editing.value = { kind, original, draftKey: draft.key }
  })
}
function saved(item: Journal) {
  editing.value = undefined
  notice.value = kinds[item.kind] + '已保存。已确认的活动和用时会独立保留。'
  opened.value = item
  filter.value = ''
  void run(() => list())
}
function back() {
  editing.value = undefined
  opened.value = undefined
  notice.value = ''
  void run(() => list())
}
function refresh(recordsChanged: boolean) {
  const id = opened.value?.id
  if (!id) return
  void run(async () => {
    if (recordsChanged) {
      await loadRecords()
      await account.revalidate(true)
    }
    if (opened.value?.id === id) opened.value = await read(id)
  })
}
function remove(item: Journal) {
  if (!window.confirm('将这篇内容移入回收站？已确认的活动和关联的学习记录仍会保留。')) return
  void run(async () => {
    await api.write('delete', '/journals/' + item.id, undefined, item.etag)
    opened.value = undefined
    notice.value = '已移入回收站。'
    await list()
  })
}
</script>
<template>
  <section class="study-history" aria-labelledby="journals-title">
    <RouterLink v-if="history" class="study-link" :to="{path:'/history', query:{...range, goal_id:goal}}">
      <ArrowLeft :size="16" />查看学习回顾
    </RouterLink>
    <RouterLink v-else class="study-link" to="/records"><ArrowLeft :size="16" />返回学习记录</RouterLink>
    <div class="section-title"><h1 id="journals-title">日志与笔记</h1></div>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}
      <button type="button" class="quiet" :disabled="busy" @click="opened ? refresh(true) : load()">刷新核对</button>
    </p>
    <p v-if="notice" role="status" class="study-banner">{{ notice }}</p>
    <template v-if="options">
      <JournalEditor v-if="editing" v-bind="editing" :today="options.today" :records="records" :history="history"
        @found="found" @saved="saved" @close="back" />
      <article v-else-if="opened" class="study-panel">
        <div class="study-heading">
          <p class="caption">{{ opened.local_day }} · {{ kinds[opened.kind] }} · 第 {{ opened.version }} 版</p>
          <button class="quiet" :disabled="busy" @click="back">返回列表</button>
        </div>
        <h2>{{ opened.title || '未命名' + kinds[opened.kind] }}</h2>
        <p class="journal-body">{{ opened.body }}</p>
        <details v-if="linked.length" class="journal-extra">
          <summary>已关联 {{ linked.length }} 条学习记录</summary>
          <p v-for="record in linked" :key="record.id">{{ entryLabel(record) }}</p>
        </details>
        <div class="study-line">
          <button v-if="opened.kind !== 'summary' && opened.source === 'manual'" class="secondary"
            :disabled="busy" @click="start(opened.kind, opened)">编辑原文</button>
          <button class="quiet journal-danger" :disabled="busy" @click="remove(opened)">移入回收站</button>
        </div>
        <JournalExtraction v-if="opened.kind === 'journal' && opened.source === 'manual'"
          :key="opened.id + '-' + opened.version" :journal="opened" :records="records" :options="options"
          :lookup="history" @found="found" @refresh="refresh" />
      </article>
      <template v-else>
        <div class="study-line journal-nav">
          <button class="primary" :disabled="busy" @click="start('journal')">写日志</button>
          <button class="secondary" :disabled="busy" @click="start('note')">写笔记</button>
        </div>
        <p class="study-note">日志可逐项整理成学习记录。笔记适合保存知识要点，二者都能关联已有记录。</p>
        <p v-if="range || goal" class="study-note">
          {{ range ? range.start + ' 至 ' + range.end : '全部日期' }} · {{ goal ? options.goals.find(g => g.id === goal)?.title : '全部目标' }}
          {{ goal ? ' · 按已关联活动筛选，未关联内容可在全部日志中找到。' : '' }}
          <RouterLink class="study-link" to="/journals">查看全部日志与笔记</RouterLink>
        </p>
        <JournalDraftList kind="journal" @resume="resume" />
        <JournalDraftList kind="note" @resume="resume" />
        <div class="journal-filter">
          <label>已保存内容<select v-model="filter" :disabled="busy" @change="run(() => list())">
            <option value="">全部</option><option value="journal">日志</option><option value="note">笔记</option>
          </select></label>
        </div>
        <p v-if="!entries.length && !busy" class="study-panel">这里还没有对应内容。可以先记下今天做过的一件事。</p>
        <article v-for="item in entries" :key="item.id" class="study-panel">
          <p class="caption">{{ item.local_day }} · {{ kinds[item.kind] }} · 关联 {{ item.record_count }} 条记录</p>
          <div class="study-heading">
            <h2>{{ item.title || '未命名' + kinds[item.kind] }}</h2>
            <button class="quiet" :disabled="busy" @click="run(async () => { notice = ''; opened = await read(item.id) })">查看全文</button>
          </div>
        </article>
        <button v-if="next" class="quiet" :disabled="busy" @click="run(() => list(next!))">更早的内容</button>
      </template>
    </template>
    <p v-else-if="busy" role="status">正在读取本人日志…</p>
  </section>
</template>
