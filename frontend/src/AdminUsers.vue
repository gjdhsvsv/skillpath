<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useAccount } from './store'
import { useAccountRequests } from './accounts'
import './accounts.css'

const account = useAccount()
const { busy, error, message, request, run } = useAccountRequests()
const statusNames = { active: '正常', disabled: '已禁用', closing: '注销冷静期' }
const inviteStates = { active: '可使用', revoked: '已撤销', expired: '已过期', exhausted: '已用尽' }
type Learner = { id: string; username: string; status: keyof typeof statusNames; version: number }
type Invite = { id: string; max_uses: number; used_count: number; expires_at: string; state: keyof typeof inviteStates }
const invites = ref<Invite[]>([])
const learners = ref<Learner[]>([])
const pageSize = 10
const invitePage = ref(1)
const userPage = ref(1)
const filter = ref('')
const maxUses = ref(1)
const expires = ref('')
const issued = ref<{ id: string; invite_code?: string }>()
let pendingInvite: { max_uses: number; expires_at: string; key: string } | undefined
const name = ref('')
const initialPassword = ref('')
const selected = ref<Learner>()
const tag = ref('')
const reason = ref('')
const verified = ref(false)
const password = ref('')
const reset = ref('')

function cancel() {
  selected.value = undefined
  password.value = reset.value = reason.value = tag.value = ''
  verified.value = false
}

async function users(page: number) {
  cancel()
  const query = '?page_size=' + pageSize + '&page=' + page + (filter.value ? '&status=' + filter.value : '')
  learners.value = (await request<Learner[]>('/admin/accounts' + query)).value
  userPage.value = page
}

async function codes(page: number) {
  const query = '?page_size=' + pageSize + '&page=' + page
  invites.value = (await request<Invite[]>('/admin/invitations' + query)).value
  invitePage.value = page
}

async function load() {
  await Promise.all([codes(invitePage.value), users(userPage.value)])
}
onMounted(() => {
  if (account.session?.account.role === 'admin') void run(load)
})

async function issue() {
  const when = new Date(expires.value)
  if (!Number.isFinite(when.getTime()) || when.getTime() <= Date.now()) {
    error.value = '请选择将来的过期时间。'
    return
  }
  const body = { max_uses: maxUses.value, expires_at: when.toISOString() }
  if (pendingInvite?.max_uses !== body.max_uses || pendingInvite.expires_at !== body.expires_at) {
    pendingInvite = { ...body, key: crypto.randomUUID() }
  }
  const { value } = await request<{ id: string; invite_code?: string }>(
    '/admin/invitations', 'POST', body, undefined, pendingInvite.key)
  pendingInvite = undefined
  issued.value = value
  await codes(1)
}

async function revoke(invite: Invite) {
  if (!window.confirm('撤销邀请码 ' + invite.id.slice(0, 8) + '？已经注册的账号不受影响。')) return
  await request('/admin/invitations/' + invite.id + '/revocations', 'POST', { confirm: true })
  if (issued.value?.id === invite.id) issued.value = undefined
  message.value = '已撤销邀请码。'
  await codes(invitePage.value)
}

async function create() {
  try {
    await request('/admin/accounts', 'POST', { username: name.value.trim(), initial_password: initialPassword.value })
    message.value = '已创建学习者账号，请通过安全渠道交付初始密码。'
    name.value = filter.value = ''
    await users(1)
  } finally {
    initialPassword.value = ''
  }
}

async function select(id: string) {
  cancel()
  const detail = await request<Learner>('/admin/accounts/' + id)
  selected.value = detail.value
  tag.value = detail.tag
}

async function toggle() {
  const target = selected.value
  if (!target || target.status === 'closing' || !reason.value) return
  await request('/admin/accounts/' + target.id, 'PATCH', {
    status: target.status === 'active' ? 'disabled' : 'active', reason: reason.value,
  }, tag.value)
  message.value = target.status === 'active' ? '已禁用账号，旧登录已失效。' : '已启用账号，请让本人重新登录。'
  await users(userPage.value)
}

async function resetPassword() {
  const target = selected.value
  if (!target || target.status === 'closing' || !verified.value) return
  try {
    await request('/admin/accounts/' + target.id + '/password-resets', 'POST', {
      version: target.version, identity_verified: true, current_password: password.value, new_password: reset.value,
    })
    message.value = '已重置密码并撤销该账号的旧登录，请安全交付新密码。'
    await users(userPage.value)
  } finally {
    password.value = reset.value = ''
    verified.value = false
  }
}
</script>

<template>
  <section v-if="account.session?.account.role === 'admin'" class="account-page" :aria-busy="busy">
    <header class="ac-head">
      <div><h2>用户管理</h2><p>管理邀请码和学习者账号。请勿收集或录入私人核验资料。</p></div>
      <button class="secondary" :disabled="busy" @click="run(load)">刷新列表</button>
    </header>
    <div v-if="error || message" class="ac-feedback" :class="{ 'ac-error': error }" :role="error ? 'alert' : 'status'">
      {{ error || message }} <button class="quiet" @click="error = message = ''">知道了</button>
    </div>
    <div class="ac-stack" :inert="busy">
      <section class="ac-box">
        <h3>发放邀请码</h3>
        <form class="ac-inline" @submit.prevent="run(issue)">
          <label>可注册人数<input v-model.number="maxUses" type="number" min="1" max="2147483647" required /></label>
          <label>过期时间（本地）<input v-model="expires" type="datetime-local" required /></label>
          <button class="primary" :disabled="!!issued">生成邀请码</button>
        </form>
        <div v-if="issued" class="ac-issued" role="status">
          <strong>编号 {{ issued.id.slice(0, 8) }}</strong>
          <template v-if="issued.invite_code">
            <p>邀请码只在这里显示一次，请立即妥善保存。</p>
            <code>{{ issued.invite_code }}</code>
          </template>
          <p v-else>邀请码已签发，无法再次显示。遗失时请撤销并重新生成。</p>
          <button class="secondary" @click="issued = undefined">关闭并隐藏</button>
        </div>
        <ul class="ac-list">
          <li v-for="invite in invites" :key="invite.id">
            <div><strong>{{ invite.id.slice(0, 8) }} · {{ inviteStates[invite.state] }}</strong>
              <p>已用 {{ invite.used_count }} / {{ invite.max_uses }} · 可用 {{ invite.state === 'active' ? invite.max_uses - invite.used_count : 0 }} 次
                · {{ new Date(invite.expires_at).toLocaleString('zh-CN') }} 到期</p>
            </div>
            <button v-if="invite.state === 'active'" class="quiet ac-danger" @click="run(() => revoke(invite))">撤销</button>
          </li>
        </ul>
        <p v-if="!invites.length && !busy">本页暂无邀请码。</p>
        <div class="ac-actions" v-if="invitePage > 1 || invites.length === pageSize">
          <button class="secondary" :disabled="invitePage === 1" @click="run(() => codes(invitePage - 1))">上一页</button>
          第 {{ invitePage }} 页
          <button class="secondary" :disabled="invites.length < pageSize" @click="run(() => codes(invitePage + 1))">下一页</button>
        </div>
      </section>
      <section class="ac-box">
        <h3>创建学习者账号</h3>
        <form class="ac-inline" @submit.prevent="run(create)">
          <label>用户名<input v-model.trim="name" type="text" maxlength="64" autocomplete="off" required /></label>
          <label>初始密码（8～256 位）<input v-model="initialPassword" type="password" minlength="8" maxlength="256" autocomplete="new-password" required /></label>
          <button class="primary">创建账号</button>
        </form>
      </section>
      <section class="ac-box">
        <div class="ac-head">
          <h3>学习者账号</h3>
          <select v-model="filter" aria-label="筛选账号状态" @change="run(() => users(1))">
            <option value="">全部状态</option>
            <option v-for="(title, key) in statusNames" :key="key" :value="key">{{ title }}</option>
          </select>
        </div>
        <ul class="ac-list">
          <li v-for="user in learners" :key="user.id">
            <div><strong>{{ user.username }}</strong> · {{ statusNames[user.status] }}</div>
            <button v-if="user.status !== 'closing'" class="secondary" @click="run(() => select(user.id))">管理</button>
            <span v-else>只能由本人撤销</span>
            <div v-if="selected?.id === user.id" class="ac-manage">
              <div class="ac-head">
                <strong>{{ selected.username }} · {{ statusNames[selected.status] }}</strong>
                <button class="quiet" @click="cancel">收起</button>
              </div>
              <template v-if="selected.status !== 'closing'">
                <form class="ac-inline" @submit.prevent="run(toggle)">
                  <label>操作原因
                    <select v-model="reason" required>
                      <option disabled value="">请选择</option><option value="requested">本人申请</option>
                      <option value="security">账号安全</option><option value="access">访问资格变化</option>
                    </select>
                  </label>
                  <button class="secondary">{{ selected.status === 'active' ? '禁用并撤销旧登录' : '启用账号' }}</button>
                </form>
                <details class="ac-row">
                  <summary>协助重置密码</summary>
                  <p>先在线下核验申请人身份。重置后旧密码和旧登录立即失效，操作会留下审计记录。</p>
                  <form @submit.prevent="run(resetPassword)">
                    <div class="ac-grid">
                      <label>管理员本人的当前密码<input v-model="password" type="password" maxlength="256" autocomplete="current-password" required /></label>
                      <label>学习者的新密码（8～256 位）<input v-model="reset" type="password" minlength="8" maxlength="256" autocomplete="new-password" required /></label>
                    </div>
                    <div class="ac-choices">
                      <label><input v-model="verified" type="checkbox" required />已核验申请人是该账号本人</label>
                    </div>
                    <div class="ac-actions"><button class="primary" :disabled="!verified">确认重置密码</button></div>
                  </form>
                </details>
              </template>
            </div>
          </li>
        </ul>
        <p v-if="!learners.length && !busy">本页暂无符合条件的账号。</p>
        <div class="ac-actions" v-if="userPage > 1 || learners.length === pageSize">
          <button class="secondary" :disabled="userPage === 1" @click="run(() => users(userPage - 1))">上一页</button>
          第 {{ userPage }} 页
          <button class="secondary" :disabled="learners.length < pageSize" @click="run(() => users(userPage + 1))">下一页</button>
        </div>
      </section>
    </div>
  </section>
</template>
