<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { client, explain, status, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

type Feedback = {
  available: boolean
  helpful: boolean | null
  version: number
  resource_version: number
  allowed: boolean
}
const props = defineProps<{ resourceId: string; resourceVersion: number; resourceTitle: string }>()
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const path = '/materials/' + encodeURIComponent(props.resourceId) + '/feedback'
const enabled = computed(() => account.session?.learning_mode?.features.includes('material_feedback'))
const current = ref<Feedback>()
const busy = ref(false)
const message = ref('')
const issue = ref('')
let alive = true
const valid = () => alive && account.session?.csrf_token === token && account.session.learning_mode?.member

function display(data: Feedback) {
  if (!valid()) return
  current.value = data.available && data.resource_version === props.resourceVersion ? data : undefined
}

async function refresh() {
  if (!valid() || busy.value) return
  busy.value = true
  try {
    const response = await client.get<Result<Feedback>>(path, { baseURL: '/api/v2' })
    display(response.data.data)
    message.value = issue.value = ''
  } catch {
    // Never offer a vote unless this edition is confirmed to be public.
    current.value = undefined
  } finally { busy.value = false }
}

onMounted(() => {
  void refresh()
  // Settings open separately to preserve unsaved notes on the selected step.
  window.addEventListener('focus', refresh)
})
onUnmounted(() => {
  alive = false
  window.removeEventListener('focus', refresh)
})

async function save(helpful: boolean | null) {
  const previous = current.value
  if (!valid() || busy.value || !previous || previous.helpful === helpful || (helpful !== null && !enabled.value)) return
  busy.value = true
  issue.value = message.value = ''
  try {
    const response = await write<Feedback>('put', path, {
      helpful, version: previous.version, resource_version: previous.resource_version,
    })
    display(response.data.data)
    message.value = helpful === null ? '已撤回评价。' : '已保存评价。'
  } catch (err) {
    if (!valid()) return
    if (status(err) === 409) {
      busy.value = false
      await refresh()
    } else if (status(err) === 403 || status(err) === 404) {
      current.value = undefined
    }
    issue.value = explain(err)
  } finally { busy.value = false }
}
</script>

<template>
  <details v-if="current && (enabled || current.helpful !== null)" class="material-feedback"
    aria-label="材料评价" :aria-busy="busy">
    <summary>{{ current.helpful === null ? '评价这份材料（可选）' : '查看我的材料评价' }}</summary>
    <p><strong>这份材料对这一步有帮助吗？</strong></p>
    <p>{{ resourceTitle }} · 同一份材料只保留你最近一次的评价。</p>
    <div class="choices">
      <template v-if="enabled">
        <button type="button" :class="current.helpful === true ? 'primary' : 'secondary'"
          :aria-pressed="current.helpful === true" :disabled="busy" @click="save(true)">有帮助</button>
        <button type="button" :class="current.helpful === false ? 'primary' : 'secondary'"
          :aria-pressed="current.helpful === false" :disabled="busy" @click="save(false)">没帮上</button>
      </template>
      <span v-else>我的评价 · {{ current.helpful ? '有帮助' : '没帮上' }}</span>
      <button v-if="current.helpful !== null" class="quiet" type="button" :disabled="busy" @click="save(null)">撤回评价</button>
    </div>
    <p>仅在单独授权且达到人数门槛后，评价才会参与匿名汇总。个人学习感受不参与。
      <RouterLink class="study-link" to="/settings" target="_blank" rel="noopener">
        匿名群体统计{{ current.allowed ? '已授权' : '未授权' }}，前往设置（新窗口）
      </RouterLink>
    </p>
    <p v-if="issue" role="alert">{{ issue }}</p>
  </details>
  <p v-if="message" role="status">{{ message }}</p>
</template>

<style scoped>
.material-feedback { padding-top: 10px; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.material-feedback summary { color: var(--green); cursor: pointer; }
.material-feedback > :not(summary) { margin-top: 8px; }
.material-feedback strong { color: var(--ink); }
.choices { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
</style>
