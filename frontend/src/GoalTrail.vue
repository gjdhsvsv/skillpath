<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Bookmark, MapPin } from '@lucide/vue'
import { useRoute } from 'vue-router'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'
import BrowsingControls from './BrowsingControls.vue'
import SharedMark from './SharedMark.vue'
import MaterialFeedback from './MaterialFeedback.vue'

type Step = { node_id: string; title: string; stage: number; checked: boolean; skipped: boolean
  needs_review: boolean; task_id?: string | null; topic_id: string; gap: string | null
  material?: { resource_id: string; resource_title: string; material_version?: number } | null }
type Plan = { nodes: Step[]; route_version: number; goal_state: string }
type Resume = { position_version: number; position?: string; node_id?: string; unavailable?: boolean; in_trash?: boolean }
type Item = { id: string; kind: string; node_id: string; text: string }
const props = defineProps<{ goalId: string; goalVersion: number }>()
const route = useRoute()
const emit = defineEmits<{ changed: [] }>()
const account = useAccount()
const token = account.session!.csrf_token
const has = (feature: string) => account.session?.learning_mode?.features.includes(feature)
const write = requestWriter(token, '/api/v2')
const path = '/goals/' + props.goalId
const resume = ref<Resume>()
const plan = ref<Plan>()
const steps = computed(() => plan.value?.nodes.filter(n => !n.skipped) ?? [])
const main = computed(() => steps.value.find(n => n.node_id === resume.value?.node_id))
const active = ref('')
const step = computed(() => steps.value.find(n => n.node_id === active.value))
const canMark = computed(() => has('task_marks') && ['active', 'paused'].includes(plan.value?.goal_state ?? ''))
const position = ref('')
const draft = ref<Record<string, string>>({})
const entries = ref<Item[]>([])
const saved = computed(() => entries.value.filter(n => n.node_id === active.value && n.kind === 'note'))
const bookmarked = computed(() => entries.value.some(n => n.node_id === active.value && n.kind === 'bookmark'))
const busy = ref(false)
const issue = ref('')
const message = ref('')
let alive = true
onUnmounted(() => { alive = false })
const valid = () => alive && token === account.session?.csrf_token
async function read<T>(url: string) {
  return (await client.get<Result<T>>(url, { baseURL: '/api/v2' })).data.data
}
async function load() {
  busy.value = true
  issue.value = ''
  try {
    const [route, current, list] = await Promise.all([
      read<Plan>(path + '/route'), read<Resume>(path + '/resume'),
      read<{ items: Item[] }>('/me/learning-items?goal_id=' + props.goalId),
    ])
    if (!valid()) return
    plan.value = route
    resume.value = current
    entries.value = list.items
    const review = steps.value.find(n => n.needs_review && n.node_id === routeQuery())
    active.value = review?.node_id ?? main.value?.node_id ?? steps.value[0]?.node_id ?? ''
    position.value = current.position ?? ''
  } catch (err) {
    if (valid() && status(err) !== 404) issue.value = explain(err)
  } finally { busy.value = false }
}
onMounted(load)
const routeQuery = () => route.query.review_node
watch(routeQuery, id => {
  if (typeof id === 'string' && steps.value.some(n => n.node_id === id && n.needs_review)) active.value = id
})
watch(() => props.goalVersion, async version => {
  try {
    const updated = await read<Plan>(path + '/route')
    if (!valid() || props.goalVersion !== version) return
    plan.value = updated
    if (!step.value) active.value = main.value?.node_id ?? steps.value[0]?.node_id ?? ''
  } catch (err) { if (valid()) issue.value = explain(err) }
})
watch(active, id => {
  position.value = id === resume.value?.node_id ? resume.value.position ?? '' : ''
  message.value = ''
})
async function refreshMarks(text: string) {
  busy.value = true
  issue.value = ''
  try {
    const updated = await read<Plan>(path + '/route')
    if (valid()) {
      plan.value = updated
      message.value = text
      emit('changed')
    }
  } catch (err) { if (valid()) issue.value = explain(err) }
  finally { busy.value = false }
}
async function save(kind: 'notes' | 'bookmarks' | 'position' | 'mark', decision?: boolean) {
  if (busy.value || !step.value || !resume.value || !plan.value || !valid()) return
  const node = active.value
  const endpoint = path + '/route/nodes/' + node + '/'
  const route_version = plan.value.route_version
  busy.value = true
  issue.value = message.value = ''
  try {
    if (kind === 'position') {
      const response = await write<Resume>('put', path + '/resume', { node_id: node, position: position.value,
        position_version: resume.value.position_version, route_version })
      resume.value = response.data.data
      message.value = '已保存，下次可从这里继续。'
    } else if (kind === 'mark') {
      const checked = decision ?? !step.value.checked
      await write('post', endpoint + kind, { checked, route_version,
        expected_review: has('s6_extension') ? step.value.needs_review : undefined })
      if (valid()) {
        plan.value = await read<Plan>(path + '/route')
        message.value = checked ? '已在此目标勾选。' : '此目标中已设为未勾选。'
        emit('changed')
      }
    } else {
      const response = await write<Item>('post', endpoint + kind, kind === 'notes' ? { text: draft.value[node] } : {})
      entries.value.unshift(response.data.data)
      if (kind === 'notes') draft.value[node] = ''
      message.value = kind === 'notes' ? '笔记已保存。' : '已收藏这个步骤。'
    }
  } catch (err) {
    if (valid()) issue.value = explain(err)
  } finally { busy.value = false }
}
</script>

<template>
  <section v-if="step || issue" class="goal-sheet trail" aria-label="我的学习位置">
    <template v-if="step && resume && plan">
      <div class="goal-line">
        <h2><MapPin :size="19" aria-hidden="true" />{{ main ? '继续学习 · ' + main.title : '从哪一步开始？' }}</h2>
        <RouterLink class="study-link" to="/privacy?tab=manage">管理笔记与收藏</RouterLink>
      </div>
      <p v-if="resume.in_trash">原位置已移入<RouterLink to="/privacy?tab=bin">回收站</RouterLink>。可先恢复或永久删除，再设置新位置。</p>
      <p v-else-if="main && resume.position && (active !== main.node_id || !has('resume_v2') || plan.goal_state !== 'active')" class="position">{{ resume.position }}</p>
      <p v-else-if="resume.unavailable">原步骤已移除，可以重新选择位置。</p>
      <p v-else-if="!main">选一步看看，保存后才会改变本目标的主线位置。</p>
      <div class="actions">
        <select v-model="active" :disabled="busy" aria-label="选择学习步骤">
          <option v-for="n in steps" :key="n.node_id" :value="n.node_id">
            第 {{ n.stage }} 阶段 · {{ n.title }}{{ n.checked ? '（已勾选）' : n.gap ? '（待补材料）' : '' }}
          </option>
        </select>
        <template v-if="has('resume_v2') && plan.goal_state === 'active' && !resume.in_trash">
          <input v-model="position" maxlength="2000" aria-label="位置说明" placeholder="可选，记下看到哪里了" />
          <button class="primary" :disabled="busy" @click="save('position')">保存主线位置</button>
        </template>
      </div>
      <div class="actions">
        <button v-if="has('resume_v2') || bookmarked" class="secondary" :disabled="busy || bookmarked" @click="save('bookmarks')">
          <Bookmark :size="16" aria-hidden="true" />{{ bookmarked ? '已收藏' : '收藏步骤' }}
        </button>
        <template v-if="canMark && step.needs_review">
          <button class="quiet" :disabled="busy" @click="save('mark', true)">保留勾选</button>
          <button class="quiet" :disabled="busy" @click="save('mark', false)">设为未勾选</button>
        </template>
        <button v-else-if="canMark" class="quiet" :disabled="busy" @click="save('mark')">
          {{ step.checked ? '撤销本目标勾选' : '仅在本目标勾选' }}
        </button>
        <span v-if="step.needs_review">旧完成记录有变化，可以自行保留或撤销勾选。</span>
        <span v-else-if="!has('resume_v2')">当前仅供回看</span>
      </div>
      <SharedMark v-if="canMark && has('s6_extension') && step.task_id" :goal-id="goalId" :node-id="step.node_id"
        :version="plan.route_version" :checked="step.checked" :disabled="busy" @changed="refreshMarks" />
      <p v-for="item in saved.slice(0, 3)" :key="item.id" class="memo">{{ item.text }}</p>
      <div v-if="has('resume_v2')" class="actions">
        <input v-model="draft[active]" maxlength="12000" placeholder="给这一步留句话" aria-label="步骤笔记" />
        <button class="secondary" :disabled="busy || !draft[active]?.trim()" @click="save('notes')">保存笔记</button>
      </div>
      <p v-if="message" role="status">{{ message }}</p>
      <MaterialFeedback v-if="!step.gap && step.material?.resource_id && step.material.material_version"
        :key="JSON.stringify([step.node_id, step.material.resource_id, step.material.material_version])"
        :resource-id="step.material.resource_id" :resource-version="step.material.material_version"
        :resource-title="step.material.resource_title" />
      <BrowsingControls :goal-id="goalId" :dictionary="plan.nodes.some(n => n.topic_id === 'py.dict')" />
    </template>
    <div v-if="issue" role="alert" class="issue">{{ issue }} <button class="quiet" :disabled="busy" @click="load">重新读取</button></div>
  </section>
</template>

<style scoped>
.trail { display: grid; gap: 12px; margin-block: 18px; color: var(--muted); font-size: var(--text-aux); }
.trail h2, .actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.trail h2 { font-size: var(--text-card); color: var(--green); }
.actions input { flex: 1 1 220px; min-width: 0; }
.actions select { max-width: 100%; }
.actions :is(input, select) { border-radius: 8px; border: 1px solid var(--line); padding: 9px 10px; color: var(--ink); background: var(--surface); }
.memo, .position { overflow-wrap: anywhere; white-space: pre-wrap; }
.memo { border-left: 3px solid var(--line); padding-left: 12px; color: var(--ink); }
</style>
