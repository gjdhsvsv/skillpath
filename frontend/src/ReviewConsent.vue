<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { explain } from './api'
import { learning, type Consents } from './learning'
import { tabs, useAccount } from './store'
import { useStudy } from './study'

defineProps<{ settings?: boolean }>()
const emit = defineEmits<{ revision: [value: number, model: string | null] }>()
const account = useAccount()
const flow = useStudy()
const consent = ref<Consents>()
const enabled = ref(false)
const allowed = ref(false)
const saving = ref(false)
const error = ref('')
const note = ref('')
let tag = ''
let version = 0

const changed = computed(() => consent.value && (enabled.value !== consent.value.ai_enabled ||
  allowed.value !== consent.value.items[1].allowed))
const revision = computed(() => !saving.value && !changed.value && enabled.value && allowed.value &&
  consent.value?.review_available ? consent.value.auth_rev : 0)
// If settings are stale, still loading, or have unsaved edits, save this report locally.
watch(revision, value => emit('revision', value, consent.value?.model ?? null), { immediate: true, flush: 'sync' })
function invalidate({ data }: MessageEvent) {
  if (data !== 'consents') return
  version++
  consent.value = undefined
  error.value = '另一窗口更新了授权，请重新核对。'
}
onMounted(() => {
  tabs?.addEventListener('message', invalidate)
  sync()
})
onUnmounted(() => tabs?.removeEventListener('message', invalidate))

async function sync(save = false) {
  if (saving.value) return
  const token = account.session?.csrf_token
  if (!token) return
  const api = learning(token)
  const current = version
  error.value = note.value = ''
  saving.value = true
  try {
    const result = save
      ? await api.permit(enabled.value, enabled.value && allowed.value, tag, 'difficulty_review')
      : await api.consents()
    if (token !== account.session?.csrf_token || version !== current) return
    consent.value = result.value
    tag = result.tag
    enabled.value = result.value.ai_enabled
    allowed.value = result.value.items[1].allowed
    if (save) note.value = '授权设置已保存。'
  } catch (err) {
    consent.value = undefined
    error.value = explain(err)
  } finally {
    if (save && token === account.session?.csrf_token) {
      flow.reviewRevision++
      tabs?.postMessage('consents')
    }
    saving.value = false
  }
}
</script>

<template>
  <div v-if="error || consent && (consent.review_available || consent.items[1].allowed)" class="review-consent">
    <details v-if="consent">
      <summary>AI 困难建议与授权</summary>
      <p v-if="consent.review_available && account.session?.learning_mode?.member">记录困难不会自动发送。主动求助并确认后，只发送所填问题和通用主题，可能消耗额度。</p>
      <p v-else-if="consent.review_available">开启并保存后，新的知识困难会自动发送给 {{ consent.model }}，可能消耗额度。只发送困难描述和通用主题「自主学习练习」或「Python 合并 Excel 月报」。请勿填写个人信息或密钥。</p>
      <p v-else>本机已停用困难分析。仍可撤回之前的授权。</p>
      <p>可随时撤回。关闭总开关并保存会撤回全部 AI 用途的授权。已发出的请求无法撤回，变更授权后旧建议失效。</p>
      <label><input type="checkbox" v-model="enabled" :disabled="saving || !consent.review_available && !consent.ai_enabled"
        @change="!enabled && (allowed = false)" />启用 AI 辅助</label>
      <label><input type="checkbox" v-model="allowed" :disabled="saving || !enabled || !consent.review_available && !consent.items[1].allowed" />允许分析知识困难</label>
      <button class="secondary" type="button" :disabled="saving || !changed" @click="sync(true)">保存困难授权</button>
      <p v-if="note && !changed" role="status">{{ note }}</p>
    </details>
    <p v-if="changed">授权改动尚未保存。{{ settings ? '请保存后再离开。' : '本次只在本机保存困难。' }}</p>
    <p v-else-if="revision && !settings">已开启自动分析。保存时会将描述发送给 {{ consent?.model }}，请勿填写隐私信息。</p>
    <p v-if="error" role="alert">{{ error }} 本次仅在本机保存。
      <button type="button" class="quiet" @click="sync()">重读授权</button>
    </p>
  </div>
</template>

<style scoped>
.review-consent { margin-block: 8px; font-size: var(--text-aux); color: var(--muted); }
.review-consent summary { cursor: pointer; color: var(--green); font-weight: 600; }
.review-consent summary:hover { color: var(--pine-hover); }
.review-consent p { margin-block: 6px; }
.review-consent > p { color: var(--amber); }
.review-consent [role=alert] { color: var(--danger); }
.review-consent [role=status] { color: var(--green); }
.review-consent label { display: flex; align-items: center; gap: 8px; color: var(--ink); min-height: 36px; }
.review-consent input { width: 16px; height: 16px; accent-color: var(--green); }
.review-consent .secondary { margin-top: 5px; font-size: var(--text-aux); }
</style>
