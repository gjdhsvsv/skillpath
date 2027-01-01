<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Check } from '@lucide/vue'
import { explain } from './api'
import { useAccount } from './store'
import { duration, outcomeLabel, useStudy, type Difficulty, type Entry, type Feedback } from './study'

const account = useAccount()
const route = useRoute()
const flow = useStudy()
const result = ref<Entry>()
const conflict = ref(false)
const retryError = ref('')
// A failed record report already has an editor on /records. Only show detached retries on the home page.
const pending = computed(() => route.path === '/workspace'
  ? Object.entries(flow.unsent).filter(([id]) => !flow.reporting[id] && id !== flow.active?.id).map(([, draft]) => draft)
  : [])
const pendingLink = ref(false)
const busy = ref(false)
watch([() => route.path, () => flow.opened], () => {
  if (!pendingLink.value) result.value = undefined
  retryError.value = ''
})
async function retry(body: Feedback) {
  busy.value = true
  retryError.value = ''
  try {
    // A detached draft no longer has the editor's current consent state.
    const d = await flow.report({ ...body, review_auth_rev: 0 })
    if (d.record_id && route.path === '/records') flow.recordRevision++
    if (!d.record_id && result.value?.session_id === d.session_id) await flow.api.link(d, result.value)
    await account.revalidate(true)
  } catch (err) { retryError.value = explain(err) }
  finally { busy.value = false }
}

async function saved(entry: Entry, competing = false) {
  conflict.value = competing
  result.value = entry
  busy.value = true
  const token = account.session?.csrf_token
  pendingLink.value = false
  try {
    if (!entry.recommendation_id) {
      const reports = await flow.api.list<Difficulty>('/difficulties', { session_id: entry.session_id })
      for (const d of reports) if (token === account.session?.csrf_token && !d.record_id) await flow.api.link(d, entry)
    }
  } catch {
    pendingLink.value = true
  } finally {
    if (token && token === account.session?.csrf_token) {
      await account.revalidate(true)
      if (token === account.session?.csrf_token) flow.recordRevision++
      window.scrollTo(0, 0)
    }
    busy.value = false
  }
}

defineExpose({ saved })
</script>

<template>
  <div v-if="result || pending.length" class="receipt">
    <div v-if="result && conflict" class="study-alert" role="alert">
      另一窗口已保存「{{ result.title }}」为{{ outcomeLabel(result.result) }}，用时 {{ duration(result.duration_sec) }}。本窗口的填写未覆盖原记录。
      <RouterLink to="/records" class="study-link">核对学习记录</RouterLink>
    </div>
    <div v-else-if="result" class="study-banner" role="status">
      <Check :size="17" />
      <span>已保存「{{ result.title }}」 · {{ duration(result.duration_sec) }}。
        {{ result.result === null ? '本次只记录学习，勾选保持不变。' : result.recommendation_id ? '复习与原练习分开记录。' : result.scope_kind === 'step' ? '原任务仍可继续。' : '' }}</span>
      <RouterLink to="/records" class="study-link">查看记录</RouterLink>
    </div>
    <p v-if="pendingLink && result" class="study-alert" role="alert">学习记录已保存，困难关联还需核对。
      <button class="quiet" :disabled="busy" @click="saved(result, conflict)">仅重试关联</button>
    </p>
    <div v-for="draft in pending" :key="draft.key" class="study-alert">
      <p>困难尚未确认保存，关闭页面会丢失未发送的文字。</p>
      <p>{{ draft.body.description }}</p>
      <button class="secondary" :disabled="busy" @click="retry(draft.body)">重试保存困难</button>
      <button class="quiet" :disabled="busy" @click="delete flow.unsent[draft.body.session_id ?? draft.body.record_id!]">放弃反馈</button>
    </div>
    <p v-if="retryError && pending.length" role="alert" class="study-alert">{{ retryError }}</p>
  </div>
</template>

<style scoped>
.receipt { margin-bottom: 18px; }
</style>
