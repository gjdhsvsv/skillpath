<script setup lang="ts">
import { ref } from 'vue'
import { MessageCircleQuestion, Check } from '@lucide/vue'
import { useAccount } from './store'
import { useStudy, type Difficulty } from './study'
import { explain } from './api'

const props = defineProps<{ sessionId?: string; recordId?: string }>()
const emit = defineEmits<{ saved: [value: Difficulty] }>()
const account = useAccount()
const flow = useStudy()
const id = props.sessionId ?? props.recordId!
const previous = flow.unsent[id]?.body
const open = ref(!!previous)
const category = ref<Difficulty['category']>(previous?.category ?? 'knowledge')
const description = ref(previous?.description ?? '')
const error = ref('')
const saving = ref(false)

async function submit() {
  saving.value = true
  error.value = ''
  try {
    const result = await flow.report({
      category: category.value, description: description.value.trim(),
      session_id: props.sessionId, record_id: props.recordId,
    })
    emit('saved', result)
    open.value = false
    description.value = ''
    await account.revalidate(true)
  } catch (err) {
    error.value = explain(err)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="study-report">
    <button type="button" class="quiet" :aria-expanded="open" @click="open = !open">
      <MessageCircleQuestion :size="17" />遇到困难
    </button>
    <form v-if="open" class="study-fields" @submit.prevent="submit">
      <p>是什么让你停了下来？</p>
      <div class="study-line">
        <label><input type="radio" value="knowledge" v-model="category" /> 知识没弄懂</label>
        <label><input type="radio" value="environment" v-model="category" /> 设备不方便</label>
      </div>
      <label>困难描述
        <textarea v-model="description" rows="2" maxlength="600" :placeholder="category === 'knowledge'
          ? '选填，例如两份月报的列名不同，不知道如何对应' : '选填，例如今天只有手机'"></textarea>
      </label>
      <p class="study-note">{{ category === 'knowledge' ? '保留原问题，可以先复习再回到原任务。' : '保留进度，等设备合适再继续。' }}</p>
      <p v-if="error" class="study-alert" role="alert">{{ error }}</p>
      <div class="study-line">
        <button type="submit" class="secondary" :disabled="saving"><Check :size="16" />保存困难</button>
        <button type="button" class="quiet" :disabled="saving" @click="open = false; delete flow.unsent[id]">取消</button>
      </div>
    </form>
  </div>
</template>
