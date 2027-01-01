<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { RefreshCw } from '@lucide/vue'
import { explain } from './api'
import {
  cost, purposes, serviceGet, serviceStatus, serviceTime, serviceWrite,
  type Audit, type Pending, type Purpose, type ServiceSettings, type Template, type UsageReport,
} from './service'
import { tabs, useAccount } from './store'
import './services.css'

const account = useAccount()
const config = ref<ServiceSettings>()
const baseline = ref('')
const prompts = ref<Template[]>([])
const events = ref<Audit[]>([])
const report = ref<UsageReport>()
const purpose = ref<Purpose>('journal_extract')
const reason = ref<'comparison' | 'improvement' | 'rollback'>('comparison')
const month = ref('')
const error = ref('')
const note = ref('')
const busy = ref(false)
const active = computed(() => prompts.value.find(p => p.purpose === purpose.value && p.active))
const dirty = computed(() => !!config.value && baseline.value !== JSON.stringify(config.value))
const credentials = ref('')
const password = ref<HTMLInputElement>()
const pending = ref<Pending>()
const sent = ref<number>()
const received = ref<number>()
const confirmed = ref(false)
const tag = ref('')
const action = ref<{ title: string; path: string; body: object; method: 'put' | 'post'; etag?: string }>()
const labels: Record<string, string> = {
  settings: '修改服务配置', rotation_start: '暂停服务并发起密钥交接', rotation_finish: '完成密钥交接',
  activation: '切换模板', settlement: '核对实际用量', mapping_review: '审核目录建议',
  comparison: '样例比较', rollback: '版本回退', improvement: '改进建议质量',
}
function price(raw: string | number | null) {
  return raw === null || raw === '' ? null : String(raw)
}
function cancel() {
  credentials.value = ''
  action.value = undefined
  pending.value = undefined
  sent.value = received.value = undefined
  confirmed.value = false
}
async function load(onlyUsage = false) {
  const token = account.session?.csrf_token
  if (!token) return
  busy.value = true
  error.value = ''
  cancel()
  try {
    const usage = await serviceGet<UsageReport>(token, '/admin/usage', { month: month.value || undefined })
    if (account.session?.csrf_token !== token) return
    report.value = usage.data
    month.value = usage.data.usage.month
    if (onlyUsage) return
    const [settings, versions, audit] = await Promise.all([
      serviceGet<ServiceSettings>(token, '/admin/ai-settings'),
      serviceGet<Template[]>(token, '/admin/prompt-versions'),
      serviceGet<Audit[]>(token, '/admin/ai-audit'),
    ])
    if (account.session?.csrf_token !== token) return
    if (settings.etag !== versions.etag) {
      error.value = '配置刚刚发生变化，请刷新后再操作。'
      return
    }
    config.value = settings.data
    tag.value = settings.etag
    baseline.value = JSON.stringify(settings.data)
    prompts.value = versions.data
    events.value = audit.data
  } catch (err) {
    error.value = explain(err)
    if (!onlyUsage) config.value = undefined
  } finally {
    busy.value = false
  }
}
function ask(title: string, path: string, body: object, method: 'put' | 'post' = 'post', etag = tag.value) {
  error.value = note.value = credentials.value = ''
  action.value = { title, path, body, method, etag }
  void nextTick(() => password.value?.focus())
}
function settings() {
  const c = config.value!
  ask('保存开关、月度预算和计价', '/admin/ai-settings', {
    enabled: c.enabled, switches: { ...c.switches }, monthly_tokens: c.monthly_tokens,
    input_price: price(c.input_price), output_price: price(c.output_price),
  }, 'put')
}
function rotate() {
  const finish = config.value?.rotation_pending
  ask(finish ? '确认已在本机替换密钥，继续保持关闭' : '暂停全部调用，开始本地密钥交接',
    '/admin/ai-settings/rotation', { step: finish ? 'finish' : 'start' })
}
function activate(template: Template) {
  if (!active.value) return
  ask('将' + purposes[template.purpose] + '切换到 ' + template.id,
    '/admin/prompt-versions/' + encodeURIComponent(template.id) + '/activations',
    { expected_active_id: active.value.id, reason: reason.value })
}
function settle(item: Pending) {
  pending.value = item
  ask('核对' + purposes[item.purpose] + '的实际用量', '/admin/ai-calls/' + item.id + '/settlements', {}, 'post', '')
}
async function execute() {
  const token = account.session?.csrf_token
  const command = action.value
  if (!token || !command || !credentials.value || busy.value) return
  const details = pending.value ? {
    input_tokens: sent.value, output_tokens: received.value, confirmed_ended: confirmed.value,
  } : command.body
  busy.value = true
  error.value = note.value = ''
  try {
    const saving = serviceWrite(token, command.method, command.path, {
      ...details, current_password: credentials.value,
    }, command.etag)
    credentials.value = ''
    await saving
    if (account.session?.csrf_token !== token) return
    note.value = '操作已记录。'
    tabs?.postMessage('consents')
    await load()
  } catch (err) {
    error.value = explain(err) + ' 请刷新核对当前状态。'
  } finally {
    credentials.value = ''
    busy.value = false
  }
}
onMounted(() => load())
</script>

<template>
  <section class="sp-services sp-admin" aria-labelledby="service-admin-title">
    <div class="sp-between">
      <h2 id="service-admin-title">AI 服务管理</h2>
      <button class="quiet" type="button" :disabled="busy" @click="load()">
        <RefreshCw :size="16" />{{ dirty ? '放弃修改并刷新' : '刷新服务状态' }}
      </button>
    </div>
    <p v-if="error && !action" role="alert">{{ error }}</p>
    <p v-if="note" role="status">{{ note }}</p>
    <p v-if="!config && busy" role="status">正在核对服务配置…</p>
    <div v-if="config" :inert="busy || !!action">
      <section class="sp-panel" aria-labelledby="switches-title">
        <div class="sp-between">
          <h3 id="switches-title">部署与调用限制</h3>
          <span class="badge">配置版本 {{ config.version }}</span>
        </div>
        <p>{{ config.model || '配置无效' }} ·
          {{ config.credential_present ? '已检测到本机凭据文件' : '未检测到可用凭据文件' }}</p>
        <p>模型和地址由受保护的本机部署指定。各用途还须在部署端启用并取得本人授权。暂停外部服务不影响手动记录和规则推荐。</p>
        <form @submit.prevent="settings">
          <label class="sp-check sp-master">
            <input v-model="config.enabled" type="checkbox" :disabled="config.rotation_pending" />允许外部 AI 调用
          </label>
          <div v-for="(label, key) in purposes" :key="key" class="sp-line">
            <label class="sp-check"><input v-model="config.switches[key]" type="checkbox" />{{ label }}</label>
            <small>{{ !config.deployed[key] ? '部署未就绪' : !config.switches[key] || !config.enabled ? '已暂停' : '需本人授权' }}</small>
          </div>
          <div class="sp-columns">
            <label class="sp-field">每月 Token 上限
              <input type="number" min="0" max="20000000" step="1" required v-model.number="config.monthly_tokens" />
            </label>
            <label class="sp-field">输入单价（元 / 百万 Token）
              <input type="number" min="0" max="999999.999999" step="0.000001" placeholder="未配置" v-model="config.input_price" />
            </label>
            <label class="sp-field">输出单价（元 / 百万 Token）
              <input type="number" min="0" max="999999.999999" step="0.000001" placeholder="未配置" v-model="config.output_price" />
            </label>
          </div>
          <p>当前生效额度 {{ config.effective_limit.toLocaleString() }} Token，取部署上限和管理预算中较低者。单价请按实际报价同时填写或全部留空，不追溯修改历史估价。</p>
          <button class="primary" :disabled="!dirty">保存服务配置</button>
          <small v-if="dirty">修改尚未保存，其他管理操作暂不可用。</small>
        </form>
        <details>
          <summary>本机密钥轮换</summary>
          <p>发起交接会暂停所有新调用。待在途请求结束后，由部署人员在受保护目录中原子替换模型密钥文件并重启 Web 和后台进程。请勿在网页输入模型密钥。</p>
          <p>刷新后确认交接，再单独开启服务。系统只能核对文件是否变化，无法验证新密钥的有效性。</p>
          <p class="sp-warn" v-if="config.rotation_pending">{{ config.rotation_changed ? '检测到文件变化，请由部署人员核实。' : '正在等待本机更换凭据文件。' }}</p>
          <button type="button" class="secondary" :disabled="dirty || !config.credential_present ||
            config.rotation_pending && !config.rotation_changed" @click="rotate">
            {{ config.rotation_pending ? '完成本地交接' : '暂停并开始轮换' }}
          </button>
        </details>
      </section>

      <section v-if="report" class="sp-panel" aria-labelledby="usage-title">
        <div class="sp-between">
          <h3 id="usage-title">用量与异常</h3>
          <label>预留月份 <input type="month" v-model="month" @change="load(true)" /></label>
        </div>
        <div class="sp-metrics">
          <div><small>计入预算（Token）</small><strong>{{ report.usage.accounted_tokens.toLocaleString() }}</strong></div>
          <div><small>含未结预留</small><strong>{{ report.usage.reserved_tokens.toLocaleString() }}</strong></div>
          <div><small>全局占用名额</small><strong>{{ report.global_active }} / 5</strong></div>
          <div><small>有报价部分的估价</small><strong>{{ cost(report.usage.estimated_cny) }}</strong></div>
        </div>
        <p>{{ report.usage.month }} 共 {{ report.usage.calls }} 次调用，输入 {{ report.usage.input_tokens }}、输出 {{ report.usage.output_tokens }} Token。
          {{ report.usage.unpriced }} 次缺报价或实际用量。按上海时间归入原预留月份。</p>
        <p class="sp-warn" v-if="report.usage.over_reserve">{{ report.usage.over_reserve }} 次实际消耗超过预留，请复核估算方式。</p>
        <p>模型降级 {{ report.usage.fallback_calls }} 次，统计已发出但结果无效或未明的请求。核对用量后仍归入原月份。</p>
        <p class="sp-warn" v-for="(count, code) in report.usage.errors" :key="code">{{ serviceStatus(String(code)) }} · {{ count }} 次</p>
        <details v-if="report.pending.length">
          <summary>跨月待核对的调用（{{ report.pending.length }}）</summary>
          <p>仅在平台确认调用结束并提供准确用量后登记。超时不能按零用量处理。</p>
          <div class="sp-line" v-for="item in report.pending" :key="item.id">
            <div>{{ serviceTime(item.created_at) }} · {{ purposes[item.purpose] }} · {{ serviceStatus(item.state) }}
              <small>{{ item.id }} · 预留 {{ item.reserved_tokens }} Token</small></div>
            <button type="button" class="secondary" :disabled="dirty" @click="settle(item)">核对用量</button>
          </div>
        </details>
      </section>

      <section class="sp-panel" aria-labelledby="template-title">
        <div class="sp-between">
          <h3 id="template-title">模板比较与回退</h3>
          <label>用途 <select v-model="purpose"><option v-for="(label, key) in purposes" :value="key" :key="key">{{ label }}</option></select></label>
        </div>
        <p>切换仅影响之后领取或新发起的调用。已预留的请求继续使用原版本。</p>
        <label>调整原因
          <select v-model="reason">
            <option value="comparison">样例比较</option><option value="improvement">改进建议质量</option><option value="rollback">版本回退</option>
          </select>
        </label>
        <div class="sp-versions">
          <article v-for="v in prompts.filter(t => t.purpose === purpose)" :key="v.id">
            <strong>{{ v.id }}</strong>
            <span class="badge" v-if="v.active">当前版本</span>
            <p>{{ v.body }}</p>
            <button v-if="!v.active" class="secondary" type="button" :disabled="dirty" @click="activate(v)">
              {{ reason === 'rollback' ? '回退到此版本' : '启用此版本' }}
            </button>
          </article>
        </div>
        <RouterLink class="quiet" :to="{ path: '/services', query: { purpose: 'resource_mapping', review: 'public' } }">
          解析并核对公共目录 →
        </RouterLink>
      </section>

      <details class="sp-panel">
        <summary>服务审计 · 最近 50 条</summary>
        <p v-if="!events.length">还没有配置或审核记录。</p>
        <div v-for="entry in events" :key="entry.id" class="sp-row">
          <div class="sp-between">
            <strong>{{ labels[entry.action] }} {{ entry.detail.version ? '· 版本 ' + entry.detail.version : '' }}</strong>
            <time :datetime="entry.created_at">{{ serviceTime(entry.created_at) }}</time>
          </div>
          <p v-if="entry.detail.purpose">{{ purposes[entry.detail.purpose] }} · {{ entry.detail.from }} → {{ entry.detail.to }} · {{ labels[entry.detail.reason!] }}</p>
          <p v-if="entry.detail.monthly_tokens !== undefined">{{ entry.detail.enabled ? '允许调用' : '暂停调用' }} · 月预算 {{ entry.detail.monthly_tokens }} Token · 输入 / 输出单价 {{ entry.detail.input_price ?? '—' }} / {{ entry.detail.output_price ?? '—' }}</p>
          <p v-if="entry.detail.switches">已选用途 · {{ (Object.keys(purposes) as Purpose[]).filter(p => entry.detail.switches?.[p]).map(p => purposes[p]).join('、') || '无' }}</p>
          <p v-if="entry.detail.call_id">输入 {{ entry.detail.input_tokens }} / 输出 {{ entry.detail.output_tokens }} Token · {{ entry.detail.call_id }}</p>
          <p v-if="entry.detail.decision">{{ serviceStatus(entry.detail.decision) }}</p>
          <small>操作人 {{ entry.actor ?? '已注销' }} · 请求 {{ entry.detail.trace_id }}</small>
        </div>
      </details>
    </div>

    <form v-if="action" class="sp-panel sp-confirm" @submit.prevent="execute">
      <h3>{{ action.title }}</h3>
      <template v-if="pending">
        <small>{{ pending.id }}</small>
        <div class="sp-columns">
          <label class="sp-field">输入 Token<input v-model.number="sent" type="number" required min="0" step="1" /></label>
          <label class="sp-field">输出 Token<input v-model.number="received" type="number" required min="0" step="1" /></label>
        </div>
        <label class="sp-check"><input v-model="confirmed" type="checkbox" required />已向平台核实调用结束和以上用量</label>
      </template>
      <label class="sp-field">管理员当前登录密码
        <input v-model="credentials" type="password" ref="password" required autocomplete="current-password" maxlength="256" />
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="sp-actions">
        <button class="primary" :disabled="busy">确认操作</button>
        <button class="quiet" type="button" :disabled="busy" @click="cancel">取消</button>
      </div>
    </form>
  </section>
</template>
