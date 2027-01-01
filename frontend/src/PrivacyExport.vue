<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download } from '@lucide/vue'
import { useAccount } from './store'
import { categories, downloadArchive, exportRangeError, usePrivacyRequest, type Category } from './privacy'

const { busy, error, message, run, valid } = usePrivacyRequest()
const member = useAccount().session?.learning_mode?.member
const all = (Object.keys(categories) as Category[]).filter(k =>
  member || (k !== 'learning_items' && k !== 'browsing' && k !== 'material_feedback' && k !== 'uses'))
const selected = ref<Category[]>([...all])
const start = ref('')
const end = ref('')
const conversations = ref(false)
const password = ref<HTMLInputElement>()
const errorDay = computed(() => exportRangeError(start.value, end.value))
const range = computed(() => {
  if (start.value && start.value === end.value) return '仅 ' + start.value + ' 当天'
  if (start.value && end.value) return start.value + ' 至 ' + end.value + '（含首尾两天）'
  if (start.value) return '从 ' + start.value + ' 起（含当天）'
  if (end.value) return '截至 ' + end.value + '（含当天）'
  return '不限日期'
})

function download() {
  if (!password.value?.value || errorDay.value || !selected.value.length) return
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
      message.value = '下载已发起。请打开压缩包，按清单和实际内容核对需要保留的条目，再决定是否删除原件。'
    } finally {
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 1000)
    }
  })
}
</script>

<template>
  <form class="pr-panel" :aria-busy="busy" @submit.prevent="download" @input="message = ''">
    <h2>下载个人数据包</h2>
    <p>按所选日期和类别导出。压缩包内附说明和清单。第三方资料只含引用与链接，登录凭据和后台作业不会导出。</p>
    <p class="pr-warning">
      <strong>回收站内容和草稿不会导出。</strong>
      如需保留已移除的条目，请先<RouterLink to="/privacy?tab=bin">前往回收站恢复</RouterLink>。
      <template v-if="member">旧目标草稿、探索草稿、未正式保存的练习解法与订正，以及其他编辑草稿都不在包内。</template>
      <template v-else>目标草稿和其他编辑草稿都不在包内。</template>
    </p>
    <fieldset :disabled="busy" class="pr-section">
      <legend>日期范围</legend>
      <div class="pr-grid">
        <label>开始日（含当天）<input v-model="start" type="date" max="9999-12-31" /></label>
        <label>结束日（含当天）<input v-model="end" type="date" max="9999-12-30"
          :aria-invalid="!!errorDay" aria-describedby="export-period" /></label>
      </div>
      <p v-if="errorDay" id="export-period" class="pr-error" role="alert">{{ errorDay }}</p>
      <p v-else id="export-period" aria-live="polite">{{ range }}。按账号时区计算，选择相同的起止日期可导出一天。</p>
      <details class="pr-review">
        <summary>各类内容按哪一天筛选？</summary>
        <p>学习记录、日志、笔记和总结按学习日。计时按结算日，补录按指定日。困难随关联记录，无记录时按提交日。未选中的关联内容可能只保留标识。</p>
        <p>目标与路线按目标创建日，任务按完成日或最早关联目标的创建日，会话按开始日，周计划按周一。档案始终导出当前内容。</p>
        <p>成果按登记日，资料按核实日，知识判断按更新日，知识依据按记录日。</p>
        <p v-if="member">步骤笔记和练习版本按首次保存日，主线位置按最后保存日，收藏和回看标记按添加日，使用经历按使用日，材料评价按提交日，仍可见的浏览记录按打开日。</p>
      </details>
    </fieldset>
    <fieldset :disabled="busy" class="pr-section">
      <legend>数据类别</legend>
      <div class="pr-row pr-between">
        <p>已选 {{ selected.length }} / {{ all.length }} 类</p>
        <button type="button" class="quiet" @click="message = ''; selected = selected.length === all.length ? [] : [...all]">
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
      <button type="submit" class="primary" :disabled="busy || !selected.length || !!errorDay">
        <Download :size="18" aria-hidden="true" />{{ busy ? '正在生成…' : '验证并下载 ZIP' }}
      </button>
    </div>
    <p v-if="!selected.length">请至少选择一类数据。</p>
    <p v-if="error" role="alert" class="pr-feedback pr-error">{{ error }}</p>
    <p v-if="message" role="status" class="pr-feedback">{{ message }}</p>
  </form>
</template>
