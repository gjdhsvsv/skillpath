<script setup lang="ts">
import { ref } from 'vue'
import { CheckCircle2 } from '@lucide/vue'
import { explain } from './api'
import { tabs, useAccount } from './store'
import { useStudy } from './study'
import { labels, type ReportDetails } from './journal'
import './journal.css'
import ReviewSuggestion from './ReviewSuggestion.vue'

defineProps<{ items: ReportDetails[] }>()
const emit = defineEmits<{ changed: [] }>()
const flow = useStudy()
const account = useAccount()
const issue = ref('')
const saving = ref(false)
const resolved = ref('')
const review = (d: ReportDetails) => flow.study?.tasks.find(t => t.recommendation_id === d.id)
const editing = ref('')
const action = ref('')
const result = ref('')

function edit(id: string) {
  editing.value = id
  action.value = result.value = issue.value = ''
}

async function update(d: ReportDetails, mode: 'resolve' | 'follow' | 'reject') {
  if (saving.value) return
  saving.value = true
  issue.value = ''
  const changes = mode === 'reject' ? { decision: 'reject' } : {
    ...(mode === 'resolve' ? { state: 'resolved' } : {}),
    ...(editing.value === d.id ? { action: action.value.trim() || undefined,
      result: result.value.trim() || undefined } : {}),
  }
  try {
    await flow.api.write('patch', '/difficulties/' + d.id, changes, d.etag)
    if (mode !== 'reject' && editing.value === d.id) edit('')
    resolved.value = ({ resolve: '已标记解决', follow: '已记录处理过程', reject: '已收起本机建议，计划保持不变' })[mode] + ' · ' + d.title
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
        <h3>{{ (d.categories ?? [d.category]).map(c => labels[c]).join('、') }} · {{ d.title }}</h3>
        <span v-if="d.state === 'resolved'" class="study-note">已解决</span>
        <button v-else class="quiet" :disabled="saving" @click="update(d, 'resolve')">
          <CheckCircle2 :size="17" />标记解决
        </button>
      </div>
      <p v-if="d.description" class="obstacle-description">{{ d.description }}</p>
      <p v-if="d.topic_id || d.item_title" class="study-note">
        <RouterLink v-if="d.topic_id" class="study-link" :to="{path:'/knowledge', query:{topic_id:d.topic_id}}">查看相关知识点</RouterLink>
        {{ d.item_title ? ' · ' + d.item_title : '' }}
      </p>
      <p v-if="d.advice" class="study-note">{{ d.advice }}</p>
      <button v-if="d.advice" type="button" class="quiet journal-small" :disabled="saving"
        @click="update(d, 'reject')">不采用本机建议</button>
      <p v-if="d.advice_rejected && d.state === 'open'" class="study-note">已拒绝本机建议，原问题和计划保留。</p>
      <div v-for="(a, i) in d.actions" :key="i" class="saved-position">
        <p v-if="a.action">采取的措施 · {{ a.action }}</p>
        <p v-if="a.result">处理结果 · {{ a.result }}</p>
      </div>
      <p v-if="d.resolution && !d.actions?.length" class="saved-position">解决结果 · {{ d.resolution }}</p>
      <template v-if="d.state === 'open'">
        <button v-if="editing !== d.id" type="button" class="quiet journal-small" :disabled="saving || !!editing"
          @click="edit(d.id)">记录措施与结果</button>
        <form v-else class="study-fields" @submit.prevent="update(d, 'follow')">
          <label>试过什么<textarea v-model="action" maxlength="400" rows="2" placeholder="例如，换了一组数据独立做练习"></textarea></label>
          <label>结果如何<textarea v-model="result" maxlength="400" rows="2" placeholder="记录有效的做法，或还卡在哪里"></textarea></label>
          <div class="study-line">
            <button class="secondary" :disabled="saving || !(action.trim() || result.trim())">保存处理过程</button>
            <button type="button" class="quiet" :disabled="saving" @click="edit('')">取消填写</button>
          </div>
          <p class="study-note">问题已解决时，可直接用上方“标记解决”一并保存。</p>
        </form>
      </template>
      <ReviewSuggestion v-if="d.state === 'open' && d.job_id" :key="d.job_id" :job-id="d.job_id" />
      <template v-if="d.state === 'open' && d.category === 'knowledge' && !d.reviewed && review(d)">
        <div v-if="review(d)?.estimated_min === null" class="study-line">
          <span class="study-note">剩余时间待定 · {{ review(d)?.position || '上次复习尚未结束' }}</span>
          <button class="secondary" :disabled="flow.busy" @click="flow.open(review(d)!)">继续复习</button>
        </div>
        <p v-else class="study-note">在碎片学习中选「15 分钟」，查看对应的复习。</p>
      </template>
    </article>
  </div>
</template>
