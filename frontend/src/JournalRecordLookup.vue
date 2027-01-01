<script setup lang="ts">
import { ref } from 'vue'
import { explain } from './api'
import { offsetDay } from './calendar'
import { validDate } from './historySummary'
import { useJournalApi, type RecordEntry } from './journal'

const props = defineProps<{ day: string }>()
const emit = defineEmits<{ found: [items: RecordEntry[]] }>()
const api = useJournalApi()
const date = ref(props.day)
const offset = ref(0)
const busy = ref(false)
const more = ref(false)
const notice = ref('')
function reset() {
  offset.value = 0
  more.value = false
  notice.value = ''
}
async function find(next = false) {
  if (busy.value) return
  if (!next) reset()
  if (!validDate(date.value) || date.value >= '9999-12-31') {
    notice.value = '请选择有效的日期。'
    return
  }
  busy.value = true
  try {
    const result = await api.read<{items: RecordEntry[]}>('/records', {start_day: date.value,
      end_day: offsetDay(date.value, 1), limit: 100, offset: offset.value})
    more.value = result.items.length === 100
    offset.value += result.items.length
    emit('found', result.items)
    notice.value = result.items.length ? '找到 ' + result.items.length + ' 条，已排在可选记录前面。'
      : next ? '这天的记录已全部显示。' : '当天没有活动记录。'
  } catch (err) { notice.value = explain(err) }
  finally { busy.value = false }
}
</script>
<template>
  <div class="study-line">
    <label>按学习日查找<input type="date" v-model="date" :disabled="busy" @change="reset" /></label>
    <button type="button" class="quiet" :disabled="busy" @click="find()">查找当天记录</button>
    <button type="button" v-if="more" class="quiet" :disabled="busy" @click="find(true)">再找 100 条</button>
    <span role="status" class="study-note">{{ notice }}</span>
  </div>
</template>
