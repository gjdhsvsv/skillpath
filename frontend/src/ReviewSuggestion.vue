<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { client, explain, type Result } from './api'
import { useStudy } from './study'
import { tabs } from './store'

interface Job {
  status: 'queued' | 'running' | 'failed' | 'needs_review' | 'stale' | 'cancelled' | 'succeeded'
  version: number
  result: { possible_cause: string; next_action: string; check: string } | null
  decision: 'accept' | 'reject' | null
  chosen_action: string | null
}

const props = defineProps<{ jobId: string }>()
const path = '/jobs/' + props.jobId
const flow = useStudy()
const job = ref<Job>()
const action = ref('')
const error = ref('')
const busy = ref(false)
const opened = ref(false)
const hidden = ref(document.hidden)
const pending = computed(() => job.value?.status === 'queued' || job.value?.status === 'running')
let request = 0
let timer: number | undefined

function clear() {
  request++
  window.clearTimeout(timer)
  job.value = undefined
  action.value = error.value = ''
  opened.value = busy.value = false
}

async function refresh(remaining = 0) {
  window.clearTimeout(timer)
  const seq = ++request
  error.value = ''
  try {
    const next = (await client.get<Result<Job>>(path)).data.data
    if (seq !== request) return
    if (job.value?.version !== next.version || !next.result) action.value = next.result?.next_action ?? ''
    job.value = next
    if (pending.value && remaining > 0) {
      timer = window.setTimeout(() => refresh(remaining - 1), 2000)
    }
  } catch (err) {
    if (seq !== request) return
    clear()
    error.value = explain(err)
  }
}

function reset() {
  clear()
  if (!document.hidden) refresh()
}
function recheck() {
  if (!document.hidden && !hidden.value && !busy.value && (opened.value || job.value?.chosen_action)) refresh()
}
async function visibility() {
  if (document.hidden) {
    hidden.value = true
    window.clearTimeout(timer)
  } else {
    if (!busy.value) await refresh()
    hidden.value = document.hidden
  }
}
watch(() => flow.reviewRevision, reset, { flush: 'sync' })
onMounted(() => {
  document.addEventListener('visibilitychange', visibility)
  window.addEventListener('focus', recheck)
  reset()
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', visibility)
  window.removeEventListener('focus', recheck)
  clear()
})

async function decide(decision: 'accept' | 'reject') {
  if (busy.value || !job.value?.result) return
  busy.value = true
  error.value = ''
  const seq = ++request
  try {
    const response = await flow.api.write<Job>('post', path + '/decisions', {
      version: job.value.version, decision, next_action: decision === 'accept' ? action.value.trim() : undefined,
    })
    if (seq !== request) return
    job.value = response.data.data
    action.value = ''
  } catch (err) {
    if (seq !== request) return
    clear()
    error.value = explain(err)
  } finally {
    tabs?.postMessage('review')
    if (seq === request) busy.value = false
  }
}
</script>

<template>
  <div v-if="!hidden && (error || job)" class="review-result">
    <p v-if="error" class="study-alert" role="alert">{{ error }}
      <button type="button" class="quiet" @click="reset()">刷新核对</button>
    </p>
    <template v-else-if="job">
      <p v-if="pending" class="study-note" role="status">正在等待后台建议，可以继续学习。</p>
      <p v-else-if="job.status === 'needs_review'" class="study-note">未能确认分析结果，已停止重试。可继续使用本机建议。</p>
      <p v-else-if="job.status === 'failed'" class="study-note">未能生成可用建议，原问题和复习安排已保留。</p>
      <p v-else-if="job.status !== 'succeeded'" class="study-note">这次分析已失效，原问题已保留。</p>
      <p v-else-if="job.decision === 'reject'" class="study-note">已拒绝建议，复习安排保持不变。</p>
      <p v-else-if="job.chosen_action" class="saved-position">已采用的下一步 · {{ job.chosen_action }}</p>
      <button v-if="pending || job.result && !opened" class="quiet" type="button" @click="opened = true; refresh(15)">查看 AI 建议</button>
      <div v-if="opened && job.result" class="advice">
        <h3>AI 建议</h3>
        <p>可能的原因 · {{ job.result.possible_cause }}</p>
        <label>建议的下一步<textarea rows="2" maxlength="180" v-model="action" :disabled="busy"></textarea></label>
        <p>如何核对 · {{ job.result.check }}</p>
        <p class="study-note">请先核实。采用后只保留上方的下一步，进度和计划保持不变。</p>
        <div class="study-line">
          <button type="button" class="secondary" :disabled="busy || !action.trim()" @click="decide('accept')">采用建议</button>
          <button type="button" class="quiet" :disabled="busy" @click="decide('reject')">拒绝建议</button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.review-result { margin-block: 6px; }
.advice { margin-block: 10px; padding: 14px 16px; display: grid; gap: 10px; border-radius: var(--radius); background: var(--soft); }
.advice h3 { font-family: var(--font-ui); color: var(--green); }
.advice .study-line { margin-top: 0; }
</style>
