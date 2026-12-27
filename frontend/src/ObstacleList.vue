<script setup lang="ts">
import { ref } from 'vue'
import { CheckCircle2 } from '@lucide/vue'
import { explain } from './api'
import { tabs, useAccount } from './store'
import { useStudy, type Difficulty } from './study'
import ReviewSuggestion from './ReviewSuggestion.vue'

defineProps<{ items: Difficulty[] }>()
const emit = defineEmits<{ changed: [] }>()
const flow = useStudy()
const account = useAccount()
const issue = ref('')
const saving = ref(false)
const resolved = ref('')
const review = (d: Difficulty) => flow.study?.tasks.find(t => t.recommendation_id === d.id)

async function resolve(d: Difficulty) {
  saving.value = true
  issue.value = ''
  try {
    await flow.api.write('patch', '/difficulties/' + d.id, { state: 'resolved' }, d.etag)
    resolved.value = '已标记解决 · ' + d.title
    emit('changed')
  } catch (err) { issue.value = explain(err) }
  finally {
    tabs?.postMessage('review')
    if (issue.value) flow.reviewRevision++
    saving.value = false
    await account.revalidate(true)
  }
}
</script>

<template>
  <div v-if="items.length || resolved || issue" class="obstacles">
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}</p>
    <p v-if="resolved" role="status" class="study-note">{{ resolved }}</p>
    <article v-for="d in items" :key="d.id" class="study-panel obstacle" :aria-label="d.title + '的困难'">
      <div class="study-heading">
        <h3>{{ d.category === 'knowledge' ? '知识没弄懂' : '设备不方便' }} · {{ d.title }}</h3>
        <span v-if="d.state === 'resolved'" class="study-note">已解决</span>
        <button v-else class="quiet" :disabled="saving" @click="resolve(d)">
          <CheckCircle2 :size="17" />标记解决
        </button>
      </div>
      <p v-if="d.description" class="obstacle-description">{{ d.description }}</p>
      <p v-if="d.advice" class="study-note">{{ d.advice }}</p>
      <ReviewSuggestion v-if="d.state === 'open' && d.job_id" :key="d.job_id" :job-id="d.job_id" />
      <template v-if="d.state === 'open' && d.category === 'knowledge' && !d.reviewed && review(d)">
        <div v-if="review(d)?.estimated_min === null" class="study-line">
          <span class="study-note">剩余时间待定 · {{ review(d)?.position || '上次复习尚未结束' }}</span>
          <button class="secondary" :disabled="flow.busy" @click="flow.open(review(d)!)">继续复习</button>
        </div>
        <p v-else class="study-note">可用「手机 15 分钟」查看对应的复习。</p>
      </template>
    </article>
  </div>
</template>
