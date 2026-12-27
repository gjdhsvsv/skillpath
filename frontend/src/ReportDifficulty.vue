<script setup lang="ts">
import { ref } from 'vue'
import { MessageCircleQuestion, Check } from '@lucide/vue'
import { useAccount } from './store'
import { useStudy, type Difficulty } from './study'
import { explain } from './api'
import ReviewConsent from './ReviewConsent.vue'

const props = defineProps<{ sessionId?: string; recordId?: string; recordRevision?: number }>()
const emit = defineEmits<{ saved: [value: Difficulty] }>()
const account = useAccount()
const flow = useStudy()
const id = props.sessionId ?? props.recordId!
const previous = flow.unsent[id]?.body
// Keep the same editor (including unsaved permission changes) until cancel or success.
const editor = ref<'closed' | 'open' | 'collapsed'>(previous ? 'open' : 'closed')
const category = ref<Difficulty['category']>(previous?.category ?? 'knowledge')
const description = ref(previous?.description ?? '')
const error = ref('')
const saving = ref(false)
const revision = ref(0)

function close() {
  editor.value = 'closed'
  category.value = 'knowledge'
  description.value = error.value = ''
  revision.value = 0
  delete flow.unsent[id]
}

async function submit() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await flow.report({
      category: category.value, description: description.value.trim(),
      review_auth_rev: category.value === 'knowledge' ? (props.recordRevision ?? revision.value) : 0,
      session_id: props.sessionId, record_id: props.recordId,
    })
    emit('saved', result)
    close()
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
    <button type="button" class="quiet" :aria-expanded="editor === 'open'" :disabled="saving"
      @click="editor = editor === 'open' ? 'collapsed' : 'open'">
      <MessageCircleQuestion :size="17" />遇到困难
    </button>
    <form v-if="editor !== 'closed'" v-show="editor === 'open'" class="study-fields" @submit.prevent="submit">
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
      <ReviewConsent v-if="!recordId" v-show="category === 'knowledge'" @revision="revision = $event" />
      <template v-else-if="category === 'knowledge'">
        <p v-if="recordRevision" class="study-note">本页顶部可撤回授权。保存新困难会将描述发送至同济平台，请勿填写隐私信息。</p>
        <p v-else class="study-note">本次仅在本机保存。</p>
      </template>
      <p v-if="error" class="study-alert" role="alert">{{ error }}</p>
      <div class="study-line">
        <button type="submit" class="secondary" :disabled="saving"><Check :size="16" />保存困难</button>
        <button type="button" class="quiet" :disabled="saving" @click="close()">取消</button>
      </div>
    </form>
  </div>
</template>
