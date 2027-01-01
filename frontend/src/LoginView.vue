<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CircleHelp, Eye, EyeOff, LockKeyhole, UserRound, ChevronDown, CircleAlert } from '@lucide/vue'
import Brand from './Brand.vue'
import { useAccount } from './store'
import { client, explain, status } from './api'
import { loginNotice } from './accounts'
import { localDemo } from './demo'
import { afterLogin } from './lesson'

const emit = defineEmits<{ signedIn: [] }>()
const account = useAccount()
const router = useRouter()
const username = ref('')
const password = ref('')
const visible = ref(false)
const hint = ref('')
type Mode = 'login' | 'register' | 'reverse'
const mode = ref<Mode>('login')
const invitation = ref('')
const confirmed = ref(false)
const sending = ref(false)
const notice = ref(loginNotice.value)
loginNotice.value = ''
let key = ''
watch([username, password, invitation], () => { key = '' })

function changeMode(next: Mode) {
  if (sending.value || account.busy) return
  mode.value = next
  hint.value = account.error = password.value = invitation.value = notice.value = ''
  confirmed.value = visible.value = false
}

async function apply() {
  const register = mode.value === 'register'
  if (register && (!invitation.value.trim() || password.value.length < 8 || !password.value.trim())) {
    hint.value = '请输入邀请码和至少 8 位的非空白密码。'
    return
  }
  if (!register && !confirmed.value) {
    hint.value = '请先确认撤销注销申请。'
    return
  }
  sending.value = true
  try {
    const credentials = { username: username.value.trim(), password: password.value }
    const headers = { 'X-SkillPath-Client': 'web' }
    if (register) {
      key ||= crypto.randomUUID()
      await client.post('/auth/registrations', { ...credentials, invite_code: invitation.value.trim() },
        { headers: { ...headers, 'Idempotency-Key': key } })
    } else {
      await client.post('/auth/closure-reversals', { ...credentials, confirm: true }, { headers })
    }
  } catch (err) {
    hint.value = status(err) ? explain(err) : '未能确认操作结果，请先尝试登录核对。'
    return
  } finally {
    sending.value = false
  }
  changeMode('login')
  notice.value = register ? '注册成功，请用新账号登录。' : '已撤销注销，请重新登录。已撤回的授权仍保持关闭。'
}

async function submit() {
  if (account.busy || sending.value) return
  notice.value = ''
  if (!username.value.trim() || !password.value) {
    hint.value = '请输入用户名和密码。'
    return
  }
  hint.value = ''
  if (mode.value !== 'login') return apply()
  await account.enter({ username: username.value.trim(), password: password.value })
  if (account.session) {
    password.value = ''
    emit('signedIn')
    await router.replace(afterLogin())
  }
}
</script>

<template>
  <main class="login">
    <section class="landscape" aria-label="SkillPath 学习助手">
      <Brand />
      <div class="tagline">
        <h1>让每次学习，<br />都有清晰的下一步<span>。</span></h1>
        <p>找到合适的材料，记住进度，随时接着学。</p>
      </div>
      <img class="hills" src="/path.svg" alt="" />
    </section>
    <section class="login-panel" aria-labelledby="welcome">
      <span class="local"><i></i>{{ localDemo ? '本机演示' : '受邀使用' }}</span>
      <div class="form-content">
        <h2 id="welcome">{{ mode === 'login' ? '欢迎回来' : mode === 'register' ? '受邀注册' : '撤销注销申请' }}</h2>
        <p class="subtitle">{{ mode === 'login' ? '登录 SkillPath，进入你的学习工作台'
          : mode === 'register' ? '使用管理员发放的邀请码创建学习者账号，密码至少 8 位。'
            : '申请后 7 天内，可用原账号和密码撤销。到期后无法恢复。' }}</p>
        <p v-if="notice" class="login-notice" role="status">{{ notice }}</p>
        <form @submit.prevent="submit" :aria-busy="account.busy || sending" :inert="sending" novalidate>
          <label for="username">用户名</label>
          <div class="input">
            <UserRound :size="19" aria-hidden="true" />
            <input id="username" v-model="username" autocomplete="username" type="text"
              required maxlength="64" placeholder="请输入用户名" autocapitalize="none" :spellcheck="false" />
          </div>
          <label for="password">密码</label>
          <div class="input">
            <LockKeyhole :size="19" aria-hidden="true" />
            <input id="password" v-model="password" :autocomplete="mode === 'register' ? 'new-password' : 'current-password'"
              :type="visible ? 'text' : 'password'" required maxlength="256" placeholder="请输入密码" />
            <button class="eye" type="button" @click="visible = !visible"
              :aria-label="visible ? '隐藏密码' : '显示密码'">
              <EyeOff v-if="visible" :size="19" /><Eye v-else :size="19" />
            </button>
          </div>
          <template v-if="mode === 'register'">
            <label for="invitation">邀请码</label>
            <div class="input">
              <input id="invitation" v-model="invitation" type="password" maxlength="128" autocomplete="off"
                placeholder="粘贴邀请码" required />
            </div>
          </template>
          <label v-if="mode === 'reverse'" class="login-confirm">
            <input v-model="confirmed" type="checkbox" />我确认撤销注销，恢复账号访问
          </label>
          <p v-if="hint || account.error" role="alert" class="error"><CircleAlert :size="16" />{{ hint || account.error }}</p>
          <p v-if="mode === 'login' && account.error" class="login-recovery">
            忘记密码可请管理员核验身份后重置。请勿提供原密码。
          </p>
          <button class="primary submit" type="submit" :disabled="account.busy || sending">
            {{ account.busy ? '正在登录…' : sending ? '正在提交…' : mode === 'login' ? '登录'
              : mode === 'register' ? '创建学习者账号' : '确认撤销注销' }}<ArrowRight :size="19" aria-hidden="true" />
          </button>
        </form>
        <div class="login-actions">
          <template v-if="mode === 'login'">
            <button type="button" :disabled="account.busy" @click="changeMode('register')">受邀注册</button>
            <button type="button" :disabled="account.busy" @click="changeMode('reverse')">撤销注销申请</button>
          </template>
          <button v-else type="button" :disabled="sending" @click="changeMode('login')">返回登录</button>
        </div>
        <details v-if="localDemo" class="help">
          <summary><CircleHelp :size="16" />如何获取演示账号？<ChevronDown :size="15" /></summary>
          <p>空白工作台用 <b>learner</b>，双目标示例用 <b>planner</b>。请向演示者获取密码。</p>
          <p>本机部署者可在用户目录的 <code>.skillpath/skillpath-demo-v01</code> 中打开与用户名同名的文件。</p>
        </details>
        <details v-else class="help">
          <summary><CircleHelp :size="16" />如何获得账号？<ChevronDown :size="15" /></summary>
          <p>请向管理员索取邀请码，选择「受邀注册」创建自己的账号。如果已注册但忘记密码，请联系管理员核实身份后重置。</p>
        </details>
      </div>
    </section>
  </main>
</template>

<style scoped>
.login-actions { display: flex; justify-content: space-between; margin-top: 12px; color: var(--green); font-size: var(--text-aux); }
.login-actions button { min-height: 44px; padding: 8px 0; }
.login-actions button:hover { text-decoration: underline; }
.login-confirm { display: flex; gap: 8px; align-items: center; font-weight: 400; accent-color: var(--green); }
.login-notice { border-left: 2px solid var(--green); padding: 10px 14px; background: var(--soft); color: var(--green); }
.login-recovery { color: var(--muted); margin-top: 6px; font-size: var(--text-aux); }
</style>
