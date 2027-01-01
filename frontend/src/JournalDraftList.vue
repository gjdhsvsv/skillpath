<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { explain } from './api'
import { listWorkingDrafts, type DraftKind, type WorkingBrief } from './journalDraft'
import { moment } from './journal'

const props = defineProps<{ kind: DraftKind }>()
defineEmits<{ resume: [draft: WorkingBrief] }>()
const drafts = ref<WorkingBrief[]>([])
const next = ref<string | null>(null)
const issue = ref('')
const busy = ref(false)
let serial = 0
async function load(cursor?: string) {
  const request = ++serial
  busy.value = true
  issue.value = ''
  try {
    const result = await listWorkingDrafts(props.kind, cursor)
    if (request !== serial) return
    drafts.value = [...(cursor ? drafts.value : []), ...result.data]
    next.value = result.meta.next_cursor
  } catch (err) {
    if (request === serial) issue.value = explain(err)
  } finally { if (request === serial) busy.value = false }
}
onMounted(() => load())
watch(() => props.kind, () => { drafts.value = []; next.value = null; void load() })
</script>
<template>
  <p v-if="issue" class="study-alert" role="alert">{{ issue }} <button class="quiet" @click="load()">重新读取草稿</button></p>
  <details v-if="drafts.length" class="journal-draft">
    <summary>未提交的{{ kind === 'note' ? '笔记' : kind === 'journal' ? '日志' : '成果' }}草稿（{{ drafts.length }}{{ next ? '+' : '' }}）</summary>
    <div v-for="d in drafts" :key="d.key" class="study-heading">
      <span class="study-note">{{ d.key.startsWith('session-') ? '会话笔记' : d.base_version ? '编辑草稿' : '新增草稿' }} · {{ moment(d.saved_at) }}</span>
      <button type="button" class="quiet" :disabled="busy" @click="$emit('resume', d)">找回草稿</button>
    </div>
    <button v-if="next" class="quiet" :disabled="busy" @click="load(next)">更多草稿</button>
  </details>
</template>
