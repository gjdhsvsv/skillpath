<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { dark, theme } from './theme'
import { useRoute, useRouter } from 'vue-router'
import { status } from './api'
import { tabs, useAccount } from './store'
import {
  displayPreference, loginNotice, media, preferences, useAccountRequests,
  type Choices, type Manual, type Preference, type Profile, type Suggestion,
} from './accounts'
import './accounts.css'

const account = useAccount()
const router = useRouter()
const path = useRoute().path
const settings = path === '/settings'
const archive = path === '/profile'
const { request, run, busy, error, message, stale } = useAccountRequests()
const profile = ref<Profile>()
const comparison = ref<Profile>()
const manual = ref<Manual>({ media_types: [] })
const disabled = ref<Preference[]>([])
const changed = ref(false)
const suggestions = ref<Suggestion[]>([])
const editing = ref('')
const correction = ref<Choices[Preference]>()
const group = ref<boolean>()
const currentPassword = ref('')
const newPassword = ref('')
const repeat = ref('')
const closurePassword = ref('')
const confirmed = ref(false)
let profileTag = ''
let groupTag = ''
const sources = { manual: '本人填写', statistics: '已确认的本机统计建议', model: '已确认的模型推断', edited: '本人更正' }
const states = { pending: '待确认', accepted: '已接受', edited: '已更正', rejected: '已拒绝', superseded: '已失效' }
const fields = { background: '学习背景', major: '专业', foundation: '目前基础', long_term_goal: '长期目标' }

function showProfile(value: Profile, tag: string) {
  profile.value = value
  comparison.value = undefined
  profileTag = tag
  manual.value = { ...value.manual, media_types: [...(value.manual.media_types || [])] }
  disabled.value = [...value.disabled_inferences]
  changed.value = false
  editing.value = ''
}

async function refreshProfile() {
  const [view, items] = await Promise.all([
    request<Profile>('/me/profile'), request<Suggestion[]>('/me/profile-suggestions'),
  ])
  showProfile(view.value, view.tag)
  suggestions.value = items.value
}

async function load() {
  if (changed.value && !window.confirm('刷新会放弃未保存的档案修改，继续吗？')) return
  if (!settings) await refreshProfile()
  if (archive) return
  const consent = await request<{ allowed: boolean }>('/me/group-consent')
  group.value = consent.value.allowed
  groupTag = consent.tag
}

onMounted(() => run(load))

async function save() {
  const data = Object.fromEntries(Object.entries(manual.value).filter(([, v]) =>
    v != null && (typeof v !== 'string' || v.trim()) && (!Array.isArray(v) || v.length)))
  try {
    const view = await request<Profile>('/me/profile', 'PUT', {
      ...data, disabled_inferences: disabled.value,
    }, profile.value?.exists ? profileTag : '*')
    showProfile(view.value, view.tag)
  } catch (err) {
    if (status(err) === 412) comparison.value = (await request<Profile>('/me/profile')).value
    throw err
  }
  message.value = '档案已保存。'
  suggestions.value = (await request<Suggestion[]>('/me/profile-suggestions')).value
}

async function suggest() {
  await request('/me/profile-suggestions', 'POST')
  await refreshProfile()
  message.value = '已生成本机时长建议，确认后才会生效。'
}

function edit(item: Suggestion) {
  editing.value = item.id
  correction.value = Array.isArray(item.proposed_value) ? [...item.proposed_value] : item.proposed_value
}

async function decide(item: Suggestion, decision: 'accept' | 'reject' | 'edit' | 'delete') {
  if (decision === 'delete' && !window.confirm('删除这条建议和依据？由它产生的偏好会一并移除，本人填写的内容保留。')) return
  await request('/me/profile-suggestions/' + item.id + '/decisions', 'POST', {
    version: item.version, decision, ...(decision === 'edit' ? { value: correction.value } : {}),
  })
  await refreshProfile()
  message.value = '已处理建议，请查看当前生效的偏好。'
}

async function setConsent() {
  const next = await request<{ allowed: boolean }>('/me/group-consent', 'PUT', { allowed: !group.value }, groupTag)
  group.value = next.value.allowed
  groupTag = next.tag
  message.value = group.value ? '已同意参与匿名群体统计。' : '已撤回同意，新统计将排除你的数据。'
}

async function finish(text: string) {
  loginNotice.value = text
  tabs?.postMessage('changed')
  await account.enter()
  if (!account.session) await router.replace('/login')
}

async function changePassword() {
  if (newPassword.value !== repeat.value) {
    error.value = '两次输入的新密码不一致。'
    return
  }
  try {
    await request('/me/password', 'PUT', { current_password: currentPassword.value, new_password: newPassword.value })
    await finish('密码已修改，所有旧登录已失效。请用新密码登录。')
  } finally {
    currentPassword.value = newPassword.value = repeat.value = ''
  }
}

async function close() {
  if (!confirmed.value || !window.confirm('确定申请注销吗？账号会立即退出，7 天后到期清理。')) return
  try {
    const { value } = await request<{ due_at: string }>('/me/closure-requests', 'POST', {
      current_password: closurePassword.value, confirm: true,
    })
    const due = new Date(value.due_at).toLocaleString('zh-CN', { hour12: false })
    await finish('已申请注销。可在 ' + due + '（本地时间）前由本人撤销。')
  } finally {
    closurePassword.value = ''
    confirmed.value = false
  }
}
</script>

<template>
  <div class="account-page" :aria-busy="busy">
    <header class="ac-head">
      <div>
        <h1>{{ settings ? '个人设置' : archive ? '学习档案' : '我的账号' }}</h1>
        <p>{{ account.session?.account.username }} · {{ account.session?.account.role === 'admin' ? '管理员' : '学习者' }}</p>
      </div>
      <button class="secondary" :disabled="busy" @click="run(load)">刷新核对</button>
    </header>
    <div v-if="error || message" class="ac-feedback" :class="{ 'ac-error': error }" :role="error ? 'alert' : 'status'">
      {{ error || message }}
      <button v-if="stale" class="quiet" :disabled="busy" @click="run(load)">重新读取</button>
      <button v-else class="quiet" @click="error = message = ''">知道了</button>
    </div>
    <nav v-if="archive" aria-label="学习档案入口" class="ac-nav">
      <RouterLink v-if="account.session?.learning_mode?.features?.includes('s5_history')" to="/history">学习回顾</RouterLink>
      <RouterLink to="/profile">基础与偏好</RouterLink>
      <RouterLink to="/records">学习记录</RouterLink>
      <RouterLink to="/journals">日志与补录</RouterLink>
      <RouterLink to="/outcomes">学习成果</RouterLink>
      <RouterLink to="/exercises">练习素材</RouterLink>
    </nav>
    <nav v-else-if="settings" aria-label="设置入口" class="ac-nav">
      <RouterLink to="/settings">通用与账号</RouterLink>
      <RouterLink to="/services">AI 授权与活动</RouterLink>
      <RouterLink to="/privacy">数据与回收站</RouterLink>
      <RouterLink v-if="account.session?.account.role === 'admin'" to="/admin">管理中心</RouterLink>
    </nav>
    <p v-if="!profile && !settings && busy" role="status">正在读取本人档案…</p>
    <div :inert="busy" class="ac-stack">
      <section v-if="settings" class="ac-box ac-theme">
        <div><h2>界面主题</h2><p>当前为{{ dark ? '深色' : '浅色' }}，仅保存在此浏览器。</p></div>
        <button class="secondary" @click="theme">{{ dark ? '切换浅色' : '切换深色' }}</button>
      </section>
      <form v-if="profile" class="ac-box" @submit.prevent="run(save)" @input="changed = true">
        <h2>{{ archive ? '个人基础与偏好' : '学习档案' }}</h2>
        <p>以下内容都可跳过。基础只表达你的自述，不会自动标记掌握程度。</p>
        <div class="ac-grid">
          <label v-for="(title, key) in fields" :key="key">{{ title }}
            <input v-model.trim="manual[key]" maxlength="300" placeholder="选填" />
          </label>
          <label>偏好语言
            <select v-model="manual.preferred_language">
              <option :value="undefined">未指定</option><option value="zh-CN">中文</option><option value="en">英语</option>
            </select>
          </label>
          <label>费用偏好
            <select v-model="manual.free_only">
              <option :value="undefined">未指定</option><option :value="true">仅限免费</option><option :value="false">也可付费</option>
            </select>
          </label>
          <label>单次可用时间（分钟）
            <input v-model.number="manual.session_min" type="number" min="1" max="1440" placeholder="未指定" />
          </label>
          <fieldset>
            <legend>偏好形式（可多选）</legend>
            <div class="ac-choices">
              <label v-for="(title, key) in media" :key="key">
                <input v-model="manual.media_types" type="checkbox" :value="key" />{{ title }}
              </label>
            </div>
          </fieldset>
        </div>
        <fieldset>
          <legend>关闭以下类别的推断</legend>
          <div class="ac-choices">
            <label v-for="(title, key) in preferences" :key="key">
              <input v-model="disabled" type="checkbox" :value="key" />{{ title }}
            </label>
          </div>
          <p>保存后，相应建议立即失效。重新开启也不会自动采用旧建议。</p>
        </fieldset>
        <div class="ac-actions">
          <button class="primary">保存档案</button>
          <span v-if="changed">有未保存的修改</span>
          <span v-else-if="!profile.exists">尚未填写，不影响开始学习</span>
        </div>
        <details v-if="comparison" class="ac-row" open>
          <summary>查看另一窗口保存的档案</summary>
          <p>你的输入仍在上方。请先比对，再刷新读取最新版本。</p>
          <p v-for="(title, key) in fields" :key="key">{{ title }} · {{ comparison.manual[key] || '未填写' }}</p>
          <p v-for="(title, key) in preferences" :key="key">
            {{ title }} · {{ displayPreference(key, comparison.manual[key]) }}
            <span v-if="comparison.disabled_inferences.includes(key)"> · 已关闭推断</span>
          </p>
        </details>
      </form>

      <section v-if="profile" class="ac-box">
        <h2>当前偏好与依据</h2>
        <p>优先使用本人填写的值。清空手填项后，可采用已确认且仍有效的建议。</p>
        <dl class="ac-facts">
          <div v-for="(title, key) in preferences" :key="key">
            <dt>{{ title }}</dt><dd>{{ displayPreference(key, profile.effective[key]) }}</dd>
            <dd v-if="profile.sources[key]">{{ sources[profile.sources[key]!] }}</dd>
          </div>
        </dl>
        <h3>本人行为统计</h3>
        <p>共 {{ profile.statistics.record_count }} 条学习记录，已知用时 {{ Math.floor(profile.statistics.total_sec / 60) }} 分钟，
          {{ profile.statistics.unknown_count }} 条未记时。其中 {{ profile.statistics.sample_count }} 次可用于估计单次时长。</p>
        <p v-if="account.session?.learning_mode?.member">
          建议只参考学习会话的计时或修正用时。只记录、不填学习结果也可以。估算、补录、未计时、零用时和超过一天的记录不计入样本。
        </p>
        <div class="ac-actions">
          <button v-if="!profile.disabled_inferences.includes('session_min')" class="secondary"
            :disabled="changed || !profile.statistics.sample_count" @click="run(suggest)">按本机记录估计时长</button>
          <span v-else>时长推断已关闭</span>
          <span v-if="changed">请先保存档案再处理建议</span>
        </div>
        <p v-if="!profile.disabled_inferences.includes('session_min')">
          <template v-if="profile.statistics.sample_count < 3">满 3 次有效会话后，可自愿使用 AI 分析单次学习时长。</template>
          <template v-else-if="!changed">
            <RouterLink class="quiet" :to="{ path: '/services', query: { purpose: 'profile_review' } }">用 AI 分析单次学习时长</RouterLink>
            · 先核对汇总统计，确认后才会发送。手填值优先。
          </template>
        </p>
        <p v-if="!suggestions.length">暂无建议。未确认的推断不会生效。</p>
        <article v-for="item in suggestions" :key="item.id" class="ac-row">
          <h3>{{ preferences[item.preference_key] }} · {{ displayPreference(item.preference_key, item.proposed_value) }}</h3>
          <p>{{ item.source === 'model' ? '模型推断' : '本机统计建议' }} · {{ states[item.state] }} · {{ item.scope }}</p>
          <p>{{ item.basis.description }}</p>
          <p v-if="item.basis.count">
            <template v-if="item.basis.first_day">{{ item.basis.first_day }} 至 {{ item.basis.last_day }} · </template>
            {{ item.basis.count }} 条依据<template v-if="item.basis.median_sec"> · 中位数 {{ item.basis.median_sec }} 秒</template>
          </p>
          <p v-if="profile.sources[item.preference_key] === 'manual'">该项已有手填值，确认建议不会覆盖它。</p>
          <form v-if="editing === item.id" @submit.prevent="run(() => decide(item, 'edit'))">
            <label v-if="item.preference_key === 'session_min'">更正单次时长（分钟）
              <input v-model.number="correction" type="number" min="1" max="1440" required />
            </label>
            <fieldset v-else-if="item.preference_key === 'media_types'">
              <legend>更正形式</legend>
              <div class="ac-choices">
                <label v-for="(title, key) in media" :key="key">
                  <input v-model="correction" type="checkbox" :value="key" />{{ title }}
                </label>
              </div>
            </fieldset>
            <label v-else-if="item.preference_key === 'free_only'">更正费用偏好
              <select v-model="correction"><option :value="true">仅限免费</option><option :value="false">也可付费</option></select>
            </label>
            <label v-else>更正语言
              <select v-model="correction"><option value="zh-CN">中文</option><option value="en">英语</option></select>
            </label>
            <div class="ac-actions">
              <button class="primary" :disabled="changed || (Array.isArray(correction) && !correction.length)">确认更正</button>
              <button class="quiet" type="button" @click="editing = ''">取消</button>
            </div>
          </form>
          <div v-else class="ac-actions">
            <template v-if="item.state === 'pending'">
              <button class="secondary" :disabled="changed" @click="run(() => decide(item, 'accept'))">接受</button>
              <button class="quiet" :disabled="changed" @click="run(() => decide(item, 'reject'))">拒绝</button>
            </template>
            <button v-if="['pending', 'accepted', 'edited'].includes(item.state)" class="quiet"
              :disabled="changed" @click="edit(item)">更正</button>
            <button v-if="item.source === 'model' && ['accepted', 'edited'].includes(item.state)"
              class="quiet" :disabled="changed" @click="run(() => decide(item, 'reject'))">不再采用</button>
            <button class="quiet ac-danger" :disabled="changed" @click="run(() => decide(item, 'delete'))">删除</button>
          </div>
        </article>
      </section>

      <section v-if="group !== undefined" class="ac-box">
        <h2>匿名群体统计</h2>
        <p v-if="account.session?.learning_mode?.member">只有单独同意后，你对公开材料的评价才可参与匿名汇总。达到设定的人数门槛后，汇总结果才会用于辅助材料排序。个人学习感受、任务勾选不会参与。撤回同意后，已有评价会保留，但不再参与新统计。你也可以单独撤回评价。</p>
        <p v-else>单独同意后，符合匿名汇总条件的数据才可用于辅助资源排序。未设置样本门槛时不启用汇总。撤回后不再加入新统计，不影响个人推荐或 AI 授权。</p>
        <div class="ac-actions">
          <span class="badge">{{ group ? '已同意' : '未同意' }}</span>
          <button class="secondary" @click="run(setConsent)">{{ group ? '撤回同意' : '同意参与匿名统计' }}</button>
        </div>
      </section>

      <details v-if="!archive" class="ac-box">
        <summary>修改密码</summary>
        <p>修改后，所有设备都需要重新登录。</p>
        <form @submit.prevent="run(changePassword)">
          <label>当前密码<input v-model="currentPassword" type="password" autocomplete="current-password" maxlength="256" required /></label>
          <div class="ac-grid">
            <label>新密码（8～256 位）<input v-model="newPassword" type="password" autocomplete="new-password" minlength="8" maxlength="256" required /></label>
            <label>再次输入新密码<input v-model="repeat" type="password" autocomplete="new-password" minlength="8" maxlength="256" required /></label>
          </div>
          <div class="ac-actions"><button class="primary">修改密码并退出</button></div>
        </form>
      </details>
      <details v-if="!archive" class="ac-box">
        <summary class="ac-danger">申请注销账号</summary>
        <p>回收站内容和草稿不会导出。如需副本，请先恢复相关条目，另行保留草稿，再导出并核对压缩包。</p>
        <p>确认后立即退出所有设备，停止分析和排程，撤销相关授权。7 天内可在登录页用原账号和密码撤销申请，届时需重新授权。到期后将清理个人数据，无法恢复。</p>
        <p v-if="account.session?.account.role === 'admin'" class="ac-danger">你签发的可用邀请码也将立即撤销，撤回注销不会恢复邀请码。</p>
        <form @submit.prevent="run(close)">
          <label>输入当前密码核验身份<input v-model="closurePassword" type="password" autocomplete="current-password" maxlength="256" required /></label>
          <div class="ac-choices"><label><input v-model="confirmed" type="checkbox" required />我已了解影响，确认申请注销本人账号</label></div>
          <div class="ac-actions"><button class="secondary ac-danger" :disabled="!confirmed">申请注销并退出</button></div>
        </form>
      </details>
    </div>
  </div>
</template>

<style scoped>
.ac-nav, .ac-theme { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 28px; }
.ac-nav { margin-top: 14px; border-bottom: 1px solid var(--line); }
.ac-nav a { padding: 10px 0; min-height: 46px; color: var(--muted); border-bottom: 3px solid transparent; }
.ac-nav a:hover, .ac-nav [aria-current=page] { color: var(--green); border-color: var(--green); font-weight: 600; }
.ac-theme { justify-content: space-between; }
</style>
