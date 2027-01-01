<script setup lang="ts">
import { ref } from 'vue'
import { explain } from './api'
import { activity, activityBody, useJournalApi, type Options, type RecordEntry } from './journal'
import { useActivityMode } from './study'
import JournalActivity from './JournalActivity.vue'

const props = defineProps<{ options: Options; goalId?: string }>()
const emit = defineEmits<{ saved: [record: RecordEntry]; cancel: [] }>()
const api = useJournalApi()
const { recordOnly, paused } = useActivityMode()
const form = ref(activity(props.options.today, recordOnly.value))
if (props.goalId && props.options.goals.some(g => g.id === props.goalId && g.state === 'active')) {
  form.value.goal_ids = [props.goalId]
}
const note = ref('')
const origin = crypto.randomUUID()
const issue = ref('')
const busy = ref(false)

async function save() {
  if (busy.value || paused.value) return
  issue.value = ''
  busy.value = true
  try {
    const body = { ...activityBody(form.value, recordOnly.value), origin_key: origin, note: note.value.trim() || null }
    const record = recordOnly.value
      ? await api.record<RecordEntry>('/activities', { ...body, source: 'manual' })
      : await api.write<RecordEntry>('post', '/records', body)
    emit('saved', record)
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
</script>
<template>
  <form class="study-panel journal-fields" @submit.prevent="save">
    <h2>补录线下学习</h2>
    <p class="study-note">只记录已经发生的学习。关联多个目标也只计算一次时间。</p>
    <fieldset :disabled="busy" class="journal-fields">
      <JournalActivity v-model="form" :options="options" />
      <label>备注（选填）<textarea v-model="note" maxlength="20000" rows="2"></textarea></label>
    </fieldset>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}</p>
    <p v-if="paused" role="status" class="study-note">暂时无法新增记录。已有记录仍可查看。</p>
    <div class="study-line">
      <button class="primary" :disabled="paused || busy || !form.title.trim() || (form.duration_sec ?? 0) > 86400">{{ recordOnly ? '只记录这次学习' : '保存补录' }}</button>
      <button class="quiet" type="button" :disabled="busy" @click="$emit('cancel')">取消补录</button>
    </div>
  </form>
</template>
