<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { explain, status } from './api'
import { tabs } from './store'
import type { Candidate, Consents, Draft, Form, learning } from './learning'

const props = defineProps<{
  api: ReturnType<typeof learning>
  currentDraft: () => Promise<Draft | undefined>
  form: Form
}>()
defineEmits<{ adopt: [candidate: Candidate] }>()

const consent = ref<Consents>()
const enabled = ref(false)
const allowed = ref(false)
const candidate = ref<Candidate>()
const error = ref('')
const saving = ref(false)
const parsing = ref(false)
const changed = computed(() => consent.value && (enabled.value !== consent.value.ai_enabled ||
  allowed.value !== consent.value.items[0].allowed))
let tag = ''
let revision = 0
let authorization = 0

function clear() {
  revision++
  candidate.value = undefined
  error.value = ''
}
watch(() => props.form, clear, { deep: true, flush: 'sync' })
function invalidate() {
  authorization++
  clear()
  consent.value = undefined
  error.value = '授权需要重新核对。'
}
function receive({ data }: MessageEvent) {
  if (data === 'consents') invalidate()
}
async function recheck() {
  if (!candidate.value || saving.value) return
  const current = revision
  try {
    const latest = await props.api.consents()
    if (current === revision && (latest.tag !== tag || !latest.value.available)) invalidate()
  } catch {
    if (current === revision) invalidate()
  }
}
onUnmounted(() => {
  clear()
  tabs?.removeEventListener('message', receive)
  window.removeEventListener('focus', recheck)
})

async function sync(save = false) {
  if (saving.value) return
  clear()
  saving.value = true
  const current = authorization
  try {
    const result = save
      ? await props.api.permit(enabled.value, allowed.value, tag)
      : await props.api.consents()
    if (current !== authorization) return
    consent.value = result.value
    tag = result.tag
    enabled.value = result.value.ai_enabled
    allowed.value = result.value.items[0].allowed
  } catch (err) {
    error.value = explain(err)
    // A missing PUT response leaves the choice unknown. Read it back before enabling a call.
    consent.value = undefined
  } finally {
    if (save) tabs?.postMessage('consents')
    saving.value = false
  }
}
onMounted(() => {
  tabs?.addEventListener('message', receive)
  window.addEventListener('focus', recheck)
  sync()
})

async function parse() {
  if (parsing.value || !props.form.description.trim()) return
  clear()
  const sent = revision
  parsing.value = true
  try {
    const draft = await props.currentDraft()
    if (!draft || sent !== revision || draft.content.description !== props.form.description) return
    const suggestion = await props.api.analyse(draft, tag, () => sent === revision)
    if (sent !== revision) return
    if (suggestion) candidate.value = suggestion
    else error.value = '尚未取得本次建议，草稿已保存。可先使用本机预览，稍后再核对。'
  } catch (err) {
    if (sent !== revision) return
    if ([403, 412, 428].includes(status(err) ?? 0)) invalidate()
    else error.value = explain(err)
  } finally {
    parsing.value = false
  }
}
</script>

<template>
  <div class="assist">
    <p v-if="consent && !consent.available" class="hint">本机未启用外部 AI，可直接使用下方预览。</p>
    <details v-if="consent && (consent.available || consent.ai_enabled || consent.items[0].allowed)">
      <summary>AI 整理目标与授权</summary>
      <p v-if="consent.available" class="hint">点击“请 AI 整理”后，才会把上面这句话和 Python 方向发送给 {{ consent.model }}。调用可能消耗额度。请勿填写个人信息或密钥。</p>
      <label class="check"><input v-model="enabled" type="checkbox" :disabled="saving" @change="clear" />启用外部 AI</label>
      <p v-if="consent.ai_enabled" class="hint">关闭总开关并保存，会同时撤回全部 AI 用途的授权。</p>
      <label class="check"><input v-model="allowed" type="checkbox" :disabled="saving" @change="clear" />允许解析当前目标描述</label>
      <button v-if="changed" class="secondary" type="button" :disabled="saving" @click="sync(true)">保存授权设置</button>
      <button v-else-if="consent.available && enabled && allowed" class="secondary" type="button"
        :disabled="saving || parsing || !form.description.trim()" @click="parse">
        {{ parsing ? '正在整理…' : '请 AI 整理' }}
      </button>
      <p v-if="parsing" class="hint" role="status">正在后台整理。可以先预览本机路线，修改描述后旧建议会失效。</p>
      <section v-if="candidate" aria-label="AI 建议">
        <strong>{{ candidate.title }}</strong>
        <p v-if="candidate.criteria">{{ candidate.criteria }}</p>
        <p v-else class="hint">还没有明确的完成条件，采用后请对照原话补充。</p>
        <p v-for="(question, i) in candidate.missing" :key="i">{{ question }}</p>
        <button type="button" class="inline-link" @click="$emit('adopt', candidate)">采用并编辑</button>
        <button type="button" class="quiet" @click="clear">不用这条建议</button>
      </section>
    </details>
    <p v-if="error" role="alert" class="issue">{{ error }}
      <button v-if="!consent" class="quiet" type="button" @click="sync()">重读授权</button>
    </p>
  </div>
</template>

<style scoped>
.assist { font-size: var(--text-body); }
summary { color: var(--green); font-weight: 600; padding-top: 14px; }
summary:hover { color: var(--pine-hover); }
section { padding: 12px; background: var(--subtle); border-radius: var(--radius); margin-top: 12px; box-shadow: inset 0 0 0 1px var(--line); }
section strong { color: var(--green); font-size: var(--text-card); }
.inline-link { display: inline-flex; }
</style>
