<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { RefreshCw, ShieldCheck } from '@lucide/vue'
import { explain, status } from './api'
import { tabs, useAccount } from './store'
import {
  cost, decideService, purposes, readService, scopes, serviceGet, serviceStatus, serviceTime, serviceWrite,
  submitProfileReview, submitService, type Activity, type Consent, type DurationSummary, type History, type Permission, type ServiceJob,
  type ServiceMaterial, type ServicePurpose, type Usage,
} from './service'
import './services.css'

const account = useAccount()
function dataScope(purpose: keyof typeof scopes, activity = false) {
  if (account.session?.learning_mode?.member) {
    if (purpose === 'difficulty_review') return activity ? '困难描述和通用主题'
      : '保存困难不会自动发送。学习中主动求助并确认后，只提交所填问题和通用主题。'
    if (purpose === 'goal_parse') return activity ? '你提交的目标描述，旧版可能含方向'
      : '探索方向时，仅提交你主动确认的想法。旧版编辑器还可附带 Python 方向。'
  }
  return scopes[purpose]
}
const route = useRoute()
const choices: ServicePurpose[] = ['journal_extract', 'resource_mapping', 'resource_recommendation', 'profile_review']
const consent = ref<Consent>()
const enabled = ref(false)
const items = ref<Permission[]>([])
const activities = ref<Activity[]>([])
const cursor = ref<string | null>(null)
const usage = ref<Usage>()
const consentError = ref('')
const historyError = ref('')
const issue = ref('')
const notice = ref('')
const saving = ref(false)
const loading = ref(false)
const busy = ref(false)
const task = ref<ServicePurpose>(choices.find(p => p === route.query.purpose) ?? 'journal_extract')
const publicReview = ref(account.session?.account.role === 'admin' && route.query.review === 'public')
const text = ref('')
const confirmed = ref(false)
const materials = ref<ServiceMaterial[]>([])
const preview = ref<{ data: DurationSummary; etag: string }>()
const readingPreview = ref(false)
const basisLabels = { lower: '下四分位数', median: '中位数', upper: '上四分位数' }
const selection = ref<string[]>([])
const job = ref<ServiceJob>()
const resultArea = ref<HTMLElement>()
const tag = ref('')
const changed = computed(() => consent.value && (enabled.value !== consent.value.ai_enabled ||
  [...consent.value.items, ...consent.value.extensions].some((item, i) => item.allowed !== items.value[i]?.allowed)))
const canSubmit = computed(() => !saving.value && !!tag.value && !changed.value && consent.value?.ai_enabled &&
  consent.value.availability[task.value] && items.value.some(i => i.purpose === task.value && i.allowed))
const waiting = computed(() => job.value?.status === 'queued' || job.value?.status === 'running')
const complete = computed(() => task.value === 'profile_review'
  ? !!preview.value?.etag && !readingPreview.value
  : !!text.value.trim() && (task.value !== 'resource_recommendation' || selection.value.length >= 2))
const labels = {
  journal_extract: '已完成的学习活动、用时与困难',
  resource_mapping: '可用于分析的目录文字，每行一章',
  resource_recommendation: '想学什么，有多少时间，可用什么设备',
}
let generation = 0
let consentVersion = 0
let previewVersion = 0
let timer: ReturnType<typeof setTimeout> | undefined
function resetJob() {
  generation++
  clearTimeout(timer)
  job.value = undefined
  issue.value = ''
  confirmed.value = false
}
watch(task, () => {
  text.value = ''
  selection.value = []
  resetJob()
  if (task.value === 'resource_recommendation') void loadMaterials()
}, { flush: 'sync' })
watch([text, selection, publicReview], resetJob, { deep: true, flush: 'sync' })
watch([task, canSubmit], () => {
  previewVersion++
  readingPreview.value = false
  preview.value = undefined
  if (task.value === 'profile_review' && canSubmit.value) void loadPreview()
})
watch([enabled, items], () => {
  if (changed.value) {
    notice.value = ''
    resetJob()
  }
}, { deep: true, flush: 'sync' })

async function sync(save = false) {
  const token = account.session?.csrf_token
  if (!token || saving.value) return
  const version = ++consentVersion
  saving.value = true
  consentError.value = notice.value = ''
  resetJob()
  try {
    const r = save
      ? await serviceWrite<Consent>(token, 'put', '/me/consents', {
        ai_enabled: enabled.value, items: items.value.map(i => ({ ...i, allowed: enabled.value && i.allowed })),
      }, tag.value)
      : await serviceGet<Consent>(token, '/me/consents')
    if (token !== account.session?.csrf_token || version !== consentVersion) return
    tag.value = r.etag
    consent.value = r.data
    enabled.value = r.data.ai_enabled
    items.value = [...r.data.items, ...r.data.extensions].map(i => ({ ...i }))
    if (save) {
      notice.value = '已保存授权设置。'
      void history()
    }
  } catch (error) {
    consent.value = undefined
    consentError.value = explain(error)
  } finally {
    if (save && token === account.session?.csrf_token) tabs?.postMessage('consents')
    saving.value = false
  }
}

async function history(more = false) {
  const token = account.session?.csrf_token
  if (!token || loading.value) return
  loading.value = true
  historyError.value = ''
  try {
    const { data } = await serviceGet<History>(token, '/me/ai-activity', {
      cursor: more && cursor.value ? cursor.value : undefined,
    })
    if (account.session?.csrf_token !== token) return
    activities.value = more ? [...activities.value, ...data.items] : data.items
    cursor.value = data.next_cursor
    usage.value = data.usage
  } catch (error) {
    historyError.value = explain(error)
  } finally {
    loading.value = false
  }
}

async function loadMaterials() {
  const token = account.session?.csrf_token
  if (!token) return
  try {
    const { data } = await serviceGet<ServiceMaterial[]>(token, '/service-materials')
    if (account.session?.csrf_token === token) materials.value = data
  } catch (error) {
    issue.value = explain(error)
  }
}

async function loadPreview() {
  const token = account.session?.csrf_token
  if (!token || !canSubmit.value || task.value !== 'profile_review') return
  const version = ++previewVersion
  confirmed.value = false
  readingPreview.value = true
  preview.value = undefined
  issue.value = ''
  try {
    const response = await serviceGet<DurationSummary>(token, '/service-profile-preview', undefined, tag.value)
    if (version === previewVersion && account.session?.csrf_token === token) preview.value = response
  } catch (error) {
    if (version === previewVersion && !staleConsent(error)) issue.value = explain(error)
  } finally {
    if (version === previewVersion) readingPreview.value = false
  }
}

function send(token: string) {
  if (task.value === 'profile_review') return submitProfileReview(token, preview.value!.etag)
  return submitService(token, {
    purpose: task.value, text: text.value.trim(), confirmed: confirmed.value,
    public_review: task.value === 'resource_mapping' && publicReview.value,
    item_codes: task.value === 'resource_recommendation' ? selection.value : [],
  }, tag.value)
}

async function work(action: 'send' | 'read' | 'accept' | 'reject', id?: string, tries = 0) {
  const token = account.session?.csrf_token
  if (!token || busy.value || (action === 'send' && (!canSubmit.value || !complete.value || !confirmed.value))) return
  clearTimeout(timer)
  const version = ++generation
  busy.value = true
  issue.value = ''
  const previous = job.value
  if (action === 'send' || action === 'read') job.value = undefined
  try {
    const updated = action === 'send' ? await send(token)
      : action === 'read' ? await readService(token, id!) : await decideService(token, previous!, action)
    if (version !== generation || token !== account.session?.csrf_token) return
    job.value = updated
    confirmed.value = false
    if (updated.purpose === 'profile_review' && updated.decision) preview.value = undefined
    if (waiting.value && tries < 30) {
      timer = setTimeout(() => work('read', updated.id, tries + 1), 2000)
    }
    if (!waiting.value || action === 'send') void history()
    if (action === 'read' && tries === 0) {
      await nextTick()
      resultArea.value?.focus()
    }
  } catch (error) {
    if (version !== generation) return
    if (action === 'send' && staleConsent(error)) return
    job.value = undefined
    issue.value = explain(error) + ' 请先刷新活动核对状态，手动流程仍可继续。'
    confirmed.value = false
    if (task.value === 'profile_review') preview.value = undefined
  } finally {
    busy.value = false
  }
}

function clearConsent(message: string) {
  consentVersion++
  resetJob()
  tag.value = ''
  consent.value = undefined
  consentError.value = message
}
function staleConsent(error: unknown) {
  if (![403, 412, 428].includes(status(error) ?? 0)) return false
  clearConsent('授权或预览已变化，请重新读取后再确认。')
  return true
}
function invalidate({ data }: MessageEvent) {
  if (data === 'consents') clearConsent('另一个窗口更新了授权或服务配置，请重新读取。')
}
function recheck() {
  if (job.value?.result && !busy.value) void work('read', job.value.id, 1)
}
onMounted(() => {
  tabs?.addEventListener('message', invalidate)
  window.addEventListener('focus', recheck)
  void sync()
  void history()
  if (task.value === 'resource_recommendation') void loadMaterials()
})
onUnmounted(() => {
  previewVersion++
  consentVersion++
  resetJob()
  tabs?.removeEventListener('message', invalidate)
  window.removeEventListener('focus', recheck)
})
</script>

<template>
  <section class="sp-services" aria-labelledby="ai-title">
    <div class="section-title">
      <div><p class="caption">个人设置</p><h1 id="ai-title">AI 授权与活动</h1></div>
      <RouterLink to="/workspace" class="quiet">返回工作台</RouterLink>
    </div>
    <section class="sp-panel" aria-labelledby="permission-title">
      <div class="sp-between">
        <h2 id="permission-title"><ShieldCheck :size="21" /> 允许 AI 做什么</h2>
        <span v-if="consent" class="badge">{{ consent.ai_enabled ? '已开启个人授权' : '个人 AI 已关闭' }}</span>
      </div>
      <p v-if="consentError" role="alert">{{ consentError }}
        <button class="quiet" :disabled="saving" @click="sync()">重新读取</button>
      </p>
      <p v-else-if="!consent" role="status">正在读取授权…</p>
      <template v-else>
        <p>{{ consent.model ?? '模型配置不可用' }}。调用可能消耗额度。撤回授权会阻止尚未发送的请求，已发送的内容无法收回，旧候选将失效。</p>
        <p v-if="!Object.values(consent.availability).some(Boolean)" class="sp-warn">当前没有已启用的外部服务。仍可手填、查看库内推荐、排程和统计。</p>
        <label class="sp-check sp-master"><input v-model="enabled" type="checkbox" :disabled="saving || !consent.model && !enabled"
          @change="!enabled && items.forEach(i => i.allowed = false)" />启用外部 AI</label>
        <div v-for="item in items" :key="item.purpose" class="sp-line">
          <label class="sp-check">
            <input type="checkbox" v-model="item.allowed"
              :disabled="saving || !enabled || !consent.availability[item.purpose] && !item.allowed" />
            <span>{{ purposes[item.purpose] }}<small>{{ dataScope(item.purpose) }}</small></span>
          </label>
          <small>{{ !consent.availability[item.purpose] ? '服务未启用' : item.allowed && enabled ? '允许' : '不允许' }}</small>
        </div>
        <div class="sp-actions">
          <button class="primary" :disabled="saving || !changed" @click="sync(true)">保存授权设置</button>
          <button v-if="changed" class="quiet" :disabled="saving" @click="sync()">放弃修改</button>
          <p role="status">{{ changed ? '修改尚未保存。关闭总开关并保存将一并撤回各项授权。' : notice }}</p>
        </div>
      </template>
    </section>

    <section class="sp-panel" aria-labelledby="draft-title">
      <h2 id="draft-title">获取一份候选建议</h2>
      <p>只发送这次确认的内容。请删去私人信息、网址和凭据。任务结束后清除暂存原文，候选自提交起 24 小时内可查看，不会自动写入学习记录或公共库。</p>
      <label class="sp-field">用途
        <select v-model="task" :disabled="busy">
          <option v-for="p in choices" :key="p" :value="p">{{ purposes[p] }}</option>
        </select>
      </label>
      <p v-if="!canSubmit" class="sp-warn">请先核对上方的服务状态、总开关和本项授权。</p>
      <template v-else>
        <label v-if="task === 'resource_mapping' && account.session?.account.role === 'admin'" class="sp-check">
          <input v-model="publicReview" type="checkbox" />这是我有权审核的公共目录
        </label>
        <div v-if="task === 'profile_review'" class="sp-row">
          <p v-if="account.session?.learning_mode?.member">
            至少需要 3 次有效的学习会话。只参考计时或修正用时，无需填写学习结果。估算、补录、未计时、零用时和超过一天的记录不计入样本。统计未变不会再次调用。
          </p>
          <p v-else>只统计本人已完成且有实际用时的会话，排除估算、零用时和超过一天的记录。至少需要 3 次，统计未变不会再次调用。</p>
          <p v-if="preview" aria-live="polite">
            本次只发送以下四个数值。有效会话 {{ preview.data.sample_count }} 次，用时中位数 {{ preview.data.median_sec }} 秒，
            下四分位数 {{ preview.data.lower_min }} 分钟，上四分位数 {{ preview.data.upper_min }} 分钟。
          </p>
          <button class="quiet" :disabled="readingPreview || busy" @click="loadPreview">
            {{ readingPreview ? '正在核对…' : '重新读取本人统计' }}
          </button>
          <RouterLink class="quiet" to="/account">查看档案与推断开关</RouterLink>
        </div>
        <label v-else class="sp-field">{{ labels[task] }}
          <textarea v-model="text" maxlength="3000" rows="4" :disabled="busy"></textarea>
        </label>
        <fieldset v-if="task === 'resource_recommendation'">
          <legend>选 2 至 5 个已审核章节</legend>
          <label v-for="m in materials" :key="m.item_code" class="sp-check">
            <input v-model="selection" type="checkbox" :value="m.item_code"
              :disabled="busy || selection.length >= 5 && !selection.includes(m.item_code)" />
            {{ m.resource_title }} · {{ m.title }}（{{ m.minutes }} 分钟）
          </label>
          <p v-if="materials.length < 2">可比较的材料不足。<button class="quiet" @click="loadMaterials">重新读取</button></p>
        </fieldset>
        <label class="sp-check"><input type="checkbox" v-model="confirmed" :disabled="busy || task === 'profile_review' && !complete" />我已核对内容，同意本次发送给 {{ consent?.model }}</label>
        <button class="secondary" :disabled="!confirmed || !complete || busy || waiting" @click="work('send')">提交分析</button>
      </template>
      <p v-if="issue" role="alert">{{ issue }}</p>
      <article v-if="job" ref="resultArea" class="sp-result" tabindex="-1" aria-live="polite">
        <div class="sp-between">
          <h3>{{ job.public_review ? '公共目录审核' : purposes[job.purpose] }} · {{ serviceStatus(job.status) }}</h3>
          <button class="quiet" :disabled="busy" @click="work('read', job.id)"><RefreshCw :size="15" />刷新状态</button>
        </div>
        <p v-if="waiting">可以先离开本页，稍后在活动记录中查看。排队不占用额度。</p>
        <p v-if="job.error_code">{{ serviceStatus(job.error_code) }}。仍可继续手动处理。</p>
        <p v-if="job.decision && job.purpose === 'profile_review'">
          {{ job.decision === 'accept' ? '这份建议已确认，手填值优先。' : '已放弃建议，偏好保持不变。' }}
          <RouterLink class="quiet" to="/account">查看当前偏好</RouterLink>
        </p>
        <p v-else-if="job.decision">{{ serviceStatus(job.decision) }}。正式内容仍需在对应页面保存。</p>
        <template v-if="job.result">
          <p v-if="job.result.activities?.length === 0">没有识别出明确的学习活动。</p>
          <div v-for="a in job.result.activities" :key="a.evidence" class="sp-row">
            <strong>{{ a.label }} · {{ a.duration_min === null ? '用时待补充' : a.duration_min + ' 分钟' }}</strong>
            <p v-if="a.topic_names.length">{{ a.topic_names.join('、') }}</p>
            <p v-if="a.difficulty">困难 · {{ a.difficulty }}</p>
            <small>原文依据 · {{ a.evidence }}</small>
          </div>
          <p v-for="q in job.result.questions" :key="q">待澄清 · {{ q }}</p>
          <div v-for="c in job.result.chapters" :key="c.title" class="sp-row">
            <strong>{{ c.title }}</strong>
            <p>对应知识 · {{ c.topic_names.join('、') || '暂无匹配' }}</p>
            <p class="sp-warn" v-if="c.unknown_topics.length">未匹配，需人工核实 · {{ c.unknown_topics.join('、') }}</p>
          </div>
          <p v-if="job.result.chapters?.length === 0">未识别出可核对的章节。</p>
          <p v-for="gap in job.result.gaps" :key="gap">覆盖缺口 · {{ gap }}</p>
          <div v-for="c in job.result.choices" :key="c.item_code" class="sp-row">
            <strong>{{ c.title }}</strong><p>{{ c.reason }}</p>
          </div>
          <p v-for="gap in job.result.missing_topics" :key="gap">还需补充 · {{ gap }}</p>
          <div v-if="job.purpose === 'profile_review' && job.result.statistics && job.result.basis" class="sp-row">
            <strong>建议每次学习 {{ job.result.session_min }} 分钟</strong>
            <p>依据 {{ job.result.statistics.sample_count }} 次有效会话，用时中位数 {{ job.result.statistics.median_sec }} 秒。
              中间一半用时约为 {{ job.result.statistics.lower_min }} 至 {{ job.result.statistics.upper_min }} 分钟。
              本次采用{{ basisLabels[job.result.basis] }}，按分钟取整。</p>
            <p>确认后用于选择学习材料。手填值优先，可在个人档案中更正、停用或删除。</p>
          </div>
          <p v-else-if="job.public_review">确认后可到“公共资料审核”读取目录，补齐字段后另行提交审核。未匹配的知识不会自动加入公共库。</p>
          <p v-else-if="job.purpose === 'journal_extract'">采纳后可打开正文相同的日志，选择“载入已采纳的 AI 候选”，逐条核对后再入账。</p>
          <p v-else>确认后仅保留这份建议，不会更改实际学习进度或选材。</p>
          <div class="sp-actions" v-if="!job.decision">
            <button class="primary" :disabled="busy" @click="work('accept')">{{ job.purpose === 'profile_review' ? '确认为时长偏好' : job.public_review ? '确认目录候选' : '采纳候选' }}</button>
            <button class="quiet" :disabled="busy" @click="work('reject')">放弃建议</button>
          </div>
        </template>
      </article>
    </section>

    <section class="sp-panel" aria-labelledby="activity-title">
      <div class="sp-between">
        <h2 id="activity-title">我的 AI 活动</h2>
        <button class="quiet" :disabled="loading" @click="history()"><RefreshCw :size="15" />刷新活动</button>
      </div>
      <p v-if="usage">本月输入 {{ usage.input_tokens }}、输出 {{ usage.output_tokens }}、预留 {{ usage.reserved_tokens }} Token。
        {{ cost(usage.estimated_cny) }}{{ usage.unpriced ? '，另有 ' + usage.unpriced + ' 次缺少报价或用量。' : '' }}</p>
      <p v-if="usage?.fallback_calls">本月有 {{ usage.fallback_calls }} 次模型结果无效或未明，你可以继续使用本机功能。</p>
      <p v-if="historyError" role="alert">{{ historyError }}</p>
      <p v-else-if="!activities.length">{{ loading ? '正在读取活动…' : '还没有 AI 活动。保存授权不会发起调用。' }}</p>
      <div v-for="item in activities" :key="item.id" class="sp-row">
        <div class="sp-between">
          <strong>{{ item.public_review ? '公共目录审核' : purposes[item.purpose] }} · {{ serviceStatus(item.status) }}</strong>
          <time :datetime="item.created_at">{{ serviceTime(item.created_at) }}</time>
        </div>
        <p>{{ dataScope(item.purpose, true) }} · {{ serviceStatus(item.validation) }}
          <span v-if="item.decision"> · {{ serviceStatus(item.decision) }}</span>
          <span v-if="item.error_code"> · {{ serviceStatus(item.error_code) }}</span>
          <span v-if="item.reconciled"> · 用量已核对</span>
        </p>
        <small>授权版本 {{ item.auth_rev }} · {{ item.template_version ?? '尚未调用' }} · {{ item.model ?? '—' }}
          · 输入 {{ item.input_tokens ?? '—' }} / 输出 {{ item.output_tokens ?? '—' }} Token · {{ cost(item.estimated_cny) }}</small>
        <button v-if="item.job_id && choices.includes(item.purpose as ServicePurpose) &&
          ['queued','running','succeeded'].includes(item.status) && item.decision !== 'reject'"
          class="quiet" :disabled="busy || !!changed" @click="work('read', item.job_id)">查看任务</button>
      </div>
      <button v-if="cursor" class="quiet" :disabled="loading" @click="history(true)">更早的活动</button>
    </section>
  </section>
</template>
