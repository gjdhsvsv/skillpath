<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

import { contextualTitle } from './lessonContent'
type Node = {
  topic_id: string;
  node_id: string; stage: number; title: string; reason: string | null
  gap: string | null; task_id: string | null; skipped: boolean
}
type Choices = {
  route_version: number; input_revision: number
  items: { item_id: string; title: string; resource_title: string; language: string }[]
}

const props = defineProps<{ goalId: string; editable: boolean; templateId?: string | null }>()
const emit = defineEmits<{ bound: [] }>()
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const route = `/goals/${props.goalId}/route`
const gaps = ref<Node[]>([])
const active = ref('')
const busy = ref(false)
const issue = ref('')
const choices = ref<Choices>()
let present = true
onUnmounted(() => { present = false })
const current = () => present && account.session?.csrf_token === token
const material = (id: string) => `${route}/nodes/${id}/material`

async function load() {
  issue.value = ''
  try {
    const response = await client.get<Result<{ nodes: Node[] }>>(route, { baseURL: '/api/v2' })
    if (current()) gaps.value = response.data.data.nodes.filter(n => n.gap && !n.skipped)
  } catch (err) {
    // Pre-route examples have no stable nodes. Their v1 task list is still usable.
    if (current() && status(err) !== 404) issue.value = explain(err)
  }
}
onMounted(load)

async function open(id: string) {
  if (busy.value || !current()) return
  issue.value = ''
  choices.value = undefined
  active.value = active.value === id ? '' : id
  if (!active.value) return
  busy.value = true
  try {
    const result = await client.get<Result<Choices>>(material(id) + 's', { baseURL: '/api/v2' })
    if (current()) choices.value = result.data.data
  } catch (err) {
    if (current()) issue.value = explain(err)
  } finally {
    busy.value = false
  }
}

async function bind(item: string) {
  if (!choices.value || busy.value || !props.editable || !current()) return
  const { route_version, input_revision } = choices.value
  busy.value = true
  issue.value = ''
  try {
    await write('post', material(active.value), { route_version, input_revision, item_id: item })
    if (!current()) return
    gaps.value = gaps.value.filter(n => n.node_id !== active.value)
    active.value = ''
    choices.value = undefined
    emit('bound')
  } catch (err) {
    if (!current()) return
    if (status(err) === 409 || status(err) === 422 || status(err) === 404) {
      active.value = ''
      choices.value = undefined
      await load()
    }
    issue.value = explain(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section v-if="gaps.length || issue" class="goal-sheet gaps" aria-label="待补选资料">
    <div v-if="issue" class="issue" role="alert">
      {{ issue }} <button class="quiet" :disabled="busy" @click="load">刷新步骤</button>
    </div>
    <template v-if="gaps.length">
      <h2>有 {{ gaps.length }} 步暂缺资料</h2>
      <p>这些步骤还在路线里。可以先看其他内容，已留的笔记也会保留。</p>
      <div v-for="node in gaps" :key="node.node_id" class="gap">
        <div class="goal-line">
          <strong>第 {{ node.stage }} 阶段 · {{ contextualTitle(templateId, node.topic_id, node.title) }}</strong>
          <button v-if="editable && !node.task_id" class="secondary" :disabled="busy"
            :aria-expanded="active === node.node_id" @click="open(node.node_id)">
            {{ active === node.node_id ? '收起' : '查看可选资料' }}
          </button>
          <RouterLink v-else-if="editable" class="study-link" :to="{ path: '/resources', query: { goal_id: goalId } }">重新选材</RouterLink>
        </div>
        <template v-if="active === node.node_id">
          <p v-if="busy" role="status">正在核对资料…</p>
          <p v-else-if="choices && !choices.items.length" role="status">{{ node.reason }}</p>
          <div v-for="item in choices?.items" :key="item.item_id" class="goal-line choice">
            <span>{{ item.resource_title }} · {{ item.title }} · {{ item.language }}</span>
            <button class="primary" :disabled="busy" @click="bind(item.item_id)">选用这个章节</button>
          </div>
        </template>
      </div>
    </template>
  </section>
</template>

<style scoped>
.gaps { margin-block: 18px; }
.gaps h2 { font-size: var(--text-card); }
.gap { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line); }
.gap strong, .choice span { overflow-wrap: anywhere; }
.choice, .gaps p { margin-top: 8px; color: var(--muted); font-size: var(--text-aux); }
</style>
