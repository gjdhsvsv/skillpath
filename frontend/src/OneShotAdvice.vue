<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { client, explain, status, type Result } from './api'
import { learning, type Consents } from './learning'
import { tabs, useAccount } from './store'

type Purpose = 'goal_parse' | 'difficulty_review'
type Reply = {analysis_id: string} & (
  {purpose: 'goal_parse', candidate: {title: string, criteria: string | null, missing: string[]}} |
  {purpose: 'difficulty_review', candidate: {possible_cause: string, next_action: string, check: string}}
)
const props = defineProps<{ purpose: Purpose; phrase?: string; monthly?: boolean }>()
const emit = defineEmits<{ adopt: [title:string] }>()
const account = useAccount()
const token = account.session!.csrf_token
const api = learning(token)
const goal = computed(() => props.purpose === 'goal_parse')
const topic = computed(() => props.monthly ? 'Python 合并 Excel 月报' : '自主学习练习')
const question = ref('')
const input = computed(() => (goal.value ? props.phrase ?? '' : question.value).trim())
const panel = ref<HTMLDetailsElement>()
const permission = ref<{value:Consents; tag:string}>()
const consent = computed(() => permission.value?.value)
const enabled = computed(() => goal.value ? consent.value?.available : consent.value?.review_available)
const allowed = computed(() => consent.value?.ai_enabled && consent.value.items.some(i => i.purpose === props.purpose && i.allowed))
const loading = ref(false)
const sending = ref(false)
const applying = ref(false)
const confirmed = ref(false)
const result = ref<Reply>()
const notice = ref('')
const action = ref<string>()
const previousIdea = ref<{input:string; title:string}>()
let permissionRead = 0
let revision = 0
let alive = true
const current = () => alive && token === account.session?.csrf_token
function reset(message = '') {
  revision++
  result.value = undefined
  confirmed.value = false
  notice.value = message
}
watch([input, topic], () => reset(), {flush:'sync'})

async function sync(choice?:boolean) {
  if (!current() || loading.value) return
  const n = ++permissionRead
  const previous = permission.value
  if (choice !== undefined && !previous) return
  if (choice !== undefined) reset()
  loading.value = true
  try {
    const next = choice === undefined || !previous
      ? await api.consents()
      : await api.permit(choice || previous.value.ai_enabled, choice, previous.tag, props.purpose)
    if (choice !== undefined) tabs?.postMessage('consents')
    if (!current() || n !== permissionRead) return
    permission.value = next
    if (choice === false) reset('已撤回本用途授权。已发出的内容无法收回。')
    else if (choice === true) reset('已允许本用途。核对并确认后才会发送。')
    else if (previous && (previous.tag !== next.tag || !enabled.value || !allowed.value)) reset('授权或服务已变更，请重新核对。')
  } catch (err) {
    if (current() && n === permissionRead) {
      permission.value = undefined
      reset(explain(err))
    }
  } finally {
    if (n === permissionRead) loading.value = false
  }
}

function toggle() {
  if (panel.value?.open) void sync()
  else reset()
}
function local() {
  reset()
  if (panel.value) panel.value.open = false
}
function changed({data}:MessageEvent) {
  if (data !== 'consents') return
  ++permissionRead
  loading.value = false
  reset('另一窗口更新了授权。请重新核对。')
  permission.value = undefined
  if (panel.value?.open) void sync()
}
function refresh() {
  if (panel.value?.open && !loading.value) void sync()
}
onMounted(() => {
  tabs?.addEventListener('message', changed)
  window.addEventListener('focus', refresh)
})
onBeforeUnmount(() => {
  alive = false
  tabs?.removeEventListener('message', changed)
  window.removeEventListener('focus', refresh)
})

function options(tag:string) {
  return {baseURL:'/api/v2',timeout:20000,headers:{'If-Match':tag,'Idempotency-Key':crypto.randomUUID(),'X-CSRF-Token':token}}
}
function failure(err:unknown) {
  if ([403,409,412].includes(status(err) ?? 0)) permission.value = undefined
  reset(status(err) ? explain(err) : '暂时无法确认结果，未自动重试。请在「AI 授权与活动」中核对。')
}
async function send() {
  const authorization = permission.value
  if (!current() || !enabled.value || !allowed.value || !authorization || !confirmed.value ||
      !input.value || input.value.length > 600 || loading.value || sending.value || applying.value) return
  const n = ++revision
  notice.value = ''
  result.value = undefined
  sending.value = true
  confirmed.value = false
  try {
    const body = {purpose:props.purpose,text:input.value,confirmed:true,...(goal.value ? {} : {topic:topic.value})}
    const {data} = await client.post<Result<Reply>>('/advice',body,options(authorization.tag))
    if (current() && n === revision && data.data.purpose === props.purpose) result.value = data.data
  } catch (err) {
    if (current() && n === revision) failure(err)
  } finally {
    sending.value = false
  }
}
async function applyChoice() {
  const suggestion = result.value
  const tag = permission.value?.tag
  if (!current() || !result.value || !suggestion || !allowed.value || !tag || loading.value || applying.value) return
  const n = revision
  applying.value = true
  try {
    const {data} = await client.post<Result<{purpose:Purpose}>>('/advice/' + suggestion.analysis_id + '/check', null,options(tag))
    if (!current() || n !== revision || data.data.purpose !== suggestion.purpose) return
    if (suggestion.purpose === 'goal_parse') {
      previousIdea.value = {input:props.phrase ?? '',title:suggestion.candidate.title}
      emit('adopt',suggestion.candidate.title)
      await nextTick()
      if (!current() || input.value !== suggestion.candidate.title) return
      reset('已填入“想学什么”。可继续编辑，再点「看看方向」。')
    } else {
      action.value = [action.value,suggestion.candidate.next_action].filter(Boolean).join('\n')
      reset('已填入本页草稿，离开前可自行复制。')
    }
  } catch (err) {
    if (current() && n === revision) failure(err)
  } finally {
    applying.value = false
  }
}
</script>

<template>
  <details class="one-shot" ref="panel" :data-advice="purpose" @toggle="toggle">
    <summary>{{ goal ? '请 AI 帮我整理想法' : '有疑问？向 AI 求助' }} · 可选</summary>
    <div class="inner">
      <p v-if="loading" role="status">正在核对授权…</p>
      <p v-else-if="!consent">暂时无法核对授权。<button type="button" class="quiet" @click="sync()">重新读取</button></p>
      <template v-if="consent">
        <p v-if="!enabled" class="notice">此用途已关闭，可以继续用本地{{ goal ? '方向推荐或手动填写目标' : '示例和练习提示' }}。</p>
        <template v-else>
          <p>{{ consent.provider_name }} · {{ consent.model }}。调用可能消耗额度。只会发送下方内容，不会附带文件、笔记或学习记录。</p>
          <p>请用一句话概括，别粘贴月报原文、个人信息或密钥。已发出的内容无法收回。</p>
          <label v-if="!goal">你的问题
            <textarea aria-label="你的问题" v-model="question" rows="2" maxlength="600" placeholder="例如，为什么合并后的合计变小了？" />
          </label>
          <div class="preview">
            <strong>将发送的内容</strong>
            <p v-if="!goal">通用主题 · {{ topic }}</p>
            <p>{{ input || (goal ? '请先在上方输入想法。' : '请先输入问题。') }}</p>
            <span v-if="input.length > 600">请缩短到 600 字以内。</span>
          </div>
          <template v-if="!allowed">
            <p>{{ consent.ai_enabled ? '' : '会同时开启个人 AI 总开关。' }}仅新增{{ goal ? '整理目标' : '分析困难' }}授权，之后可单独撤回。</p>
            <button type="button" class="secondary" :disabled="loading" @click="sync(true)">允许此用途</button>
          </template>
          <template v-else-if="result">
            <div class="candidate">
              <strong>建议 · 还未采用</strong>
              <template v-if="result.purpose === 'goal_parse'">
                <p>{{ result.candidate.title }}</p>
                <p v-if="result.candidate.criteria">可以这样检查 · {{ result.candidate.criteria }}</p>
                <p v-for="(s,i) in result.candidate.missing" :key="i">{{ s }}</p>
              </template>
              <template v-else>
                <p>{{ result.candidate.possible_cause }}</p>
                <p>{{ result.candidate.next_action }}</p>
                <p>{{ result.candidate.check }}</p>
              </template>
              <p>{{ goal ? '只替换上方输入框中的文字' : '只追加到本页草稿' }}，不修改路线或日程。</p>
              <button type="button" class="primary" :disabled="applying || loading" @click="applyChoice">{{ goal ? '采用建议标题' : '采用这一步' }}</button>
              <button type="button" class="quiet" @click="reset('已放弃本次建议。')">暂不采用</button>
            </div>
          </template>
          <template v-else>
            <label><input type="checkbox" v-model="confirmed" :disabled="loading || sending || !input || input.length > 600" />我已核对，确认本次发送</label>
            <button type="button" class="primary" :disabled="loading || sending || !confirmed" @click="send">{{ sending ? '正在等待建议…' : '发送一次' }}</button>
          </template>
        </template>
        <button type="button" class="quiet" v-if="allowed" :disabled="loading" @click="sync(false)">撤回此用途授权</button>
      </template>
      <p v-if="notice" class="notice" role="status">{{ notice }}</p>
      <button type="button" class="quiet" v-if="previousIdea && phrase === previousIdea.title && phrase !== previousIdea.input"
        @click="emit('adopt',previousIdea.input)">恢复采纳前的原话</button>
      <label v-if="action !== undefined">本页办法草稿
        <textarea aria-label="本页办法草稿" v-model="action" rows="2" />
      </label>
      <div class="footer">
        <button type="button" class="quiet" @click="local">只用本地</button>
        <RouterLink to="/services">AI 授权与活动</RouterLink>
      </div>
    </div>
  </details>
</template>

<style scoped>
.one-shot { text-align:left; margin: 12px 0; border-block: 1px solid #d7e1dc; padding-block: 12px; color: #25493e; font-size: .93rem; }
summary { cursor:pointer; font-weight:600; }
.inner { padding-top: 12px; display:grid; gap:10px; justify-items:start; overflow-wrap:anywhere; }
.inner p { margin:0; line-height:1.6; }
.inner label, .inner textarea { width:100%; }
.inner textarea { margin-top:5px; display:block; }
.inner input[type="checkbox"] { width:auto; margin-right:8px; }
.preview, .candidate { border-radius:10px; background:#f0f6f3; padding:12px; width:100%; }
.candidate button { margin-top:8px; }
.footer { display:flex; align-items:center; flex-wrap:wrap; gap:14px; }
</style>
