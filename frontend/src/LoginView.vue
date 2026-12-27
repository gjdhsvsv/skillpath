<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CircleHelp, Eye, EyeOff, LockKeyhole, UserRound, ChevronDown, CircleAlert } from '@lucide/vue'
import Brand from './Brand.vue'
import { useAccount } from './store'

const emit = defineEmits<{ signedIn: [] }>()
const account = useAccount()
const router = useRouter()
const username = ref('')
const password = ref('')
const visible = ref(false)
const hint = ref('')

async function submit() {
  if (account.busy) return
  if (!username.value.trim() || !password.value) {
    hint.value = '请输入用户名和密码。'
    return
  }
  hint.value = ''
  await account.enter({ username: username.value.trim(), password: password.value })
  if (account.session) {
    password.value = ''
    emit('signedIn')
    await router.replace('/workspace')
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
      <span class="local"><i></i>本机演示</span>
      <div class="form-content">
        <h2 id="welcome">欢迎回来</h2>
        <p class="subtitle">登录 SkillPath，进入你的学习工作台</p>
        <form @submit.prevent="submit" :aria-busy="account.busy" novalidate>
          <label for="username">用户名</label>
          <div class="input">
            <UserRound :size="19" aria-hidden="true" />
            <input id="username" v-model="username" autocomplete="username" type="text"
              required maxlength="64" placeholder="请输入用户名" autocapitalize="none" :spellcheck="false" />
          </div>
          <label for="password">密码</label>
          <div class="input">
            <LockKeyhole :size="19" aria-hidden="true" />
            <input id="password" v-model="password" autocomplete="current-password"
              :type="visible ? 'text' : 'password'" required maxlength="256" placeholder="请输入密码" />
            <button class="eye" type="button" @click="visible = !visible"
              :aria-label="visible ? '隐藏密码' : '显示密码'">
              <EyeOff v-if="visible" :size="19" /><Eye v-else :size="19" />
            </button>
          </div>
          <p v-if="hint || account.error" role="alert" class="error"><CircleAlert :size="16" />{{ hint || account.error }}</p>
          <button class="primary submit" type="submit" :disabled="account.busy">
            {{ account.busy ? '正在登录…' : '登录' }}<ArrowRight :size="19" aria-hidden="true" />
          </button>
        </form>
        <details class="help">
          <summary><CircleHelp :size="16" />如何获取演示账号？<ChevronDown :size="15" /></summary>
          <p>空白工作台用 <b>learner</b>，双目标示例用 <b>planner</b>。请向演示者获取密码。</p>
          <p>本机部署者可在用户目录的 <code>.skillpath/skillpath-demo-v01</code> 中打开与用户名同名的文件。</p>
        </details>
      </div>
    </section>
  </main>
</template>
