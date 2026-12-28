<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft, ExternalLink } from '@lucide/vue'
import { explain } from './api'
import { useAccount } from './store'
import { artifactKinds, useJournalApi, type Artifact, type Options } from './journal'
import type { WorkingBrief } from './journalDraft'
import JournalDraftList from './JournalDraftList.vue'
import JournalOutcomeEditor from './JournalOutcomeEditor.vue'
import './journal.css'

const api = useJournalApi()
const route = useRoute()
const account = useAccount()
const initialGoal = typeof route.query.goal_id === 'string' ? route.query.goal_id : ''
const goal = ref(initialGoal)
const scope = ref('')
const kind = ref('')
const options = ref<Options>()
const entries = ref<Artifact[]>([])
const editing = ref<{ original?: Artifact; draftKey?: string }>()
const issue = ref('')
const notice = ref('')
const busy = ref(false)
const more = ref(false)
const page = ref(1)
async function run(operation: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  issue.value = ''
  try { await operation() }
  catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
async function list(n = 1) {
  const result = await api.read<{items: Artifact[]; has_more: boolean}>('/outcomes', {
    page: n, goal_id: goal.value || undefined, kind: kind.value || undefined,
    archived: scope.value ? scope.value === 'archived' : undefined,
  })
  page.value = n
  entries.value = n === 1 ? result.items : [...entries.value, ...result.items]
  more.value = result.has_more
}
function load() {
  return run(async () => {
    options.value = await api.read<Options>('/journal-options')
    await list()
  })
}
onMounted(load)
function resume(draft: WorkingBrief) {
  void run(async () => {
    const original = draft.base_version !== null ? await api.read<Artifact>('/outcomes/' + draft.key) : undefined
    editing.value = { original, draftKey: draft.key }
    notice.value = ''
  })
}
function saved(item: Artifact) {
  editing.value = undefined
  notice.value = '已保存“' + item.title + '”。是否达成目标由你确认。'
  if (goal.value !== item.goal_id) goal.value = initialGoal
  kind.value = scope.value = ''
  void run(async () => { await list(); await account.revalidate(true) })
}
function change(item: Artifact, remove = false) {
  if (remove && !window.confirm('将这份成果移入回收站？相关学习记录和知识状态会保留，请核对目标依据。')) return
  void run(async () => {
    if (remove) await api.write('delete', '/outcomes/' + item.id, undefined, item.etag)
    else await api.write('patch', '/outcomes/' + item.id, { archived: !item.archived }, item.etag)
    notice.value = remove ? '成果已移入回收站。' : item.archived ? '成果已取消归档。' : '成果已归档，仍可在档案中查阅。'
    await list()
    await account.revalidate(true)
  })
}
</script>
<template>
  <section class="study-history" aria-labelledby="outcomes-title">
    <RouterLink class="study-link" to="/records"><ArrowLeft :size="16" />返回学习记录</RouterLink>
    <div class="section-title">
      <h1 id="outcomes-title">成果档案</h1>
      <button v-if="options && !editing" class="primary" :disabled="busy" @click="editing = {}; notice = ''">登记成果</button>
    </div>
    <p class="study-note">保存考试、项目与阶段成果。归档只整理展示，保留已有学习记录和知识状态。</p>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }} <button class="quiet" :disabled="busy" @click="load">刷新核对</button></p>
    <p v-if="notice" class="study-banner" role="status">{{ notice }}</p>
    <template v-if="options">
      <JournalOutcomeEditor v-if="editing" v-bind="editing" :options="options" :goal-id="goal"
        @saved="saved" @close="editing = undefined" />
      <template v-else>
        <JournalDraftList kind="outcome" @resume="resume" />
        <fieldset class="journal-filter" :disabled="busy" @change="run(() => list())">
          <RouterLink v-if="initialGoal" class="study-link" to="/outcomes">查看全部目标的成果</RouterLink>
          <label v-else>目标<select v-model="goal">
            <option value="">全部目标和独立成果</option>
            <option v-for="g in options.goals" :key="g.id" :value="g.id">{{ g.title }}</option>
          </select></label>
          <label>类型<select v-model="kind">
            <option value="">全部类型</option>
            <option v-for="(label, key) in artifactKinds" :key="key" :value="key">{{ label }}</option>
          </select></label>
          <label>归档状态<select v-model="scope">
            <option value="">全部状态</option><option value="current">未归档</option><option value="archived">已归档</option>
          </select></label>
        </fieldset>
        <p v-if="!entries.length && !busy" class="study-panel">这个范围还没有成果。可以记录一次考试，或保存一个作品链接。</p>
        <article v-for="o in entries" :key="o.id" class="study-panel">
          <p class="caption">{{ o.local_day }} · {{ artifactKinds[o.kind] }} · {{ o.origin === 'self' ? '本人自述' : '可核对来源' }}{{ o.archived ? ' · 已归档' : '' }}</p>
          <h2>{{ o.title }}</h2>
          <p class="study-note">{{ o.goal_title || '独立成果' }}</p>
          <p v-if="o.description" class="journal-body">{{ o.description }}</p>
          <a v-if="o.url" class="study-link" :href="o.url" target="_blank" rel="noopener noreferrer nofollow">打开成果链接<ExternalLink :size="15" /></a>
          <div v-if="o.topic_ids.length" class="study-line">
            <RouterLink class="study-link" v-for="t in o.topic_ids" :key="t" :to="{ path:'/knowledge', query:{topic_id:t} }">{{ options.topics.find(a => a.id === t)?.title ?? t }}</RouterLink>
          </div>
          <div class="study-line">
            <button class="quiet" :disabled="busy" @click="editing = { original: o }; notice = ''">编辑成果</button>
            <button class="quiet" :disabled="busy" @click="change(o)">{{ o.archived ? '取消归档' : '归档成果' }}</button>
            <button class="quiet journal-danger" :disabled="busy" @click="change(o, true)">移入回收站</button>
          </div>
        </article>
        <button v-if="more" class="secondary" :disabled="busy" @click="run(() => list(page + 1))">查看更多成果</button>
      </template>
    </template>
    <p v-else-if="busy" role="status">正在读取本人档案…</p>
  </section>
</template>
