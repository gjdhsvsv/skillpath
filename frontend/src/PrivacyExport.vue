<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download } from '@lucide/vue'
import { categories, downloadArchive, usePrivacyRequest, type Category } from './privacy'

const { busy, error, message, run, valid } = usePrivacyRequest()
const all = Object.keys(categories) as Category[]
const selected = ref<Category[]>([...all])
const start = ref('')
const end = ref('')
const conversations = ref(false)
const password = ref<HTMLInputElement>()
const invalid = computed(() => !!(start.value && end.value && start.value >= end.value))

function download() {
  if (!password.value?.value || invalid.value || !selected.value.length) return
  const secret = password.value.value
  password.value.value = ''
  void run(async (token, signal) => {
    const file = await downloadArchive(token, signal, selected.value, secret, start.value, end.value, conversations.value)
    if (!valid(token)) return
    const link = document.createElement('a')
    const href = URL.createObjectURL(file)
    link.href = href
    link.download = 'skillpath-data.zip'
    document.body.append(link)
    try {
      link.click()
      message.value = '下载已发起，请在浏览器的下载列表中核对压缩包并妥善保管。'
    } finally {
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 1000)
    }
  })
}
</script>

<template>
  <form class="pr-panel" :aria-busy="busy" @submit.prevent="download">
    <h2>下载个人数据包</h2>
    <p>压缩包内附说明和版本清单。资料仅含引用与链接，不含原件、登录凭据及后台作业。</p>
    <fieldset :disabled="busy" class="pr-section">
      <legend>日期范围</legend>
      <div class="pr-grid">
        <label>开始日（含当天）<input v-model="start" type="date" /></label>
        <label>结束日（不含当天）<input v-model="end" type="date" :aria-invalid="invalid" /></label>
      </div>
      <p v-if="invalid" class="pr-error" role="alert">结束日要晚于开始日。若只导出一天，请把结束日设为次日。</p>
      <p v-else>日期留空表示不限。档案按当前内容导出。</p>
    </fieldset>
    <fieldset :disabled="busy" class="pr-section">
      <legend>数据类别</legend>
      <div class="pr-row pr-between">
        <p>已选 {{ selected.length }} / {{ all.length }} 类</p>
        <button type="button" class="quiet" @click="selected = selected.length === all.length ? [] : [...all]">
          {{ selected.length === all.length ? '清空选择' : '全部选择' }}
        </button>
      </div>
      <div class="pr-options">
        <label v-for="key in all" :key="key" class="pr-check">
          <input v-model="selected" type="checkbox" :value="key" />{{ categories[key] }}
        </label>
      </div>
      <label class="pr-check"><input v-model="conversations" type="checkbox" />包含本人已保存的对话</label>
      <p>当前版本没有单独保存的对话。勾选后，清单中会注明 0 条。</p>
    </fieldset>
    <div class="pr-section pr-grid pr-submit">
      <label>当前密码<input ref="password" type="password" autocomplete="current-password" required
        :disabled="busy" maxlength="256" placeholder="再次验证本人身份" /></label>
      <button type="submit" class="primary" :disabled="busy || !selected.length || invalid">
        <Download :size="18" aria-hidden="true" />{{ busy ? '正在生成…' : '验证并下载 ZIP' }}
      </button>
    </div>
    <p v-if="!selected.length">请至少选择一类数据。</p>
    <p v-if="error" role="alert" class="pr-feedback pr-error">{{ error }}</p>
    <p v-if="message" role="status" class="pr-feedback">{{ message }}</p>
  </form>
</template>
