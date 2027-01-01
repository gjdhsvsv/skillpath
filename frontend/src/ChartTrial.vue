<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { isAxiosError } from 'axios'
import { explain } from './api'
import { requestWriter, type Goal, type Options } from './learning'
import { useAccount } from './store'
import SalesPractice from './SalesPractice.vue'

type Preview = {
  title: string; stages: string[]; steps: number; chapters: number
  preview_id: string; revision: string; issued_at: number
}
const props = defineProps<{ goalId?: string; outcomeId?: string; outcomeVersion?: number; standalone?: boolean; preferences?: Options }>()
const account = useAccount()
const write = requestWriter(account.session!.csrf_token, '/api/v2')
const opened = ref(false)
const monthly = ref(!props.standalone)
const preview = ref<Preview>()
const created = ref<Goal>()
const busy = ref(false)
const uncertain = ref(false)
const error = ref('')
const trigger = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
const back = computed(() => props.outcomeId ? '返回原成果' : props.standalone ? '返回案例' : '返回月报')
const inputs = computed(() => ({
  sample: monthly.value ? 'monthly' : 'standalone',
  goal_id: props.goalId, outcome_id: props.outcomeId, outcome_version: props.outcomeVersion,
  filters: !props.goalId && props.preferences ? {
    language: props.preferences.language, preferred_language: props.preferences.preferred_language,
    media_types: props.preferences.media_types, excluded_media_types: props.preferences.excluded_media_types,
    session_min: props.preferences.session_min, free_only: props.preferences.free_only,
  } : undefined,
}))
function reset(value: boolean) {
  monthly.value = value
  preview.value = undefined
  error.value = ''
  uncertain.value = false
}
async function toggle(value: boolean) {
  opened.value = value
  if (!value && !uncertain.value) reset(!props.standalone)
  await nextTick()
  if (value) panel.value?.focus()
  else trigger.value?.focus()
}
async function show() {
  if (busy.value || created.value) return
  busy.value = true
  error.value = ''
  try {
    preview.value = (await write<Preview>('post','/chart-previews',inputs.value)).data.data
  } catch (err) { error.value = explain(err) }
  finally { busy.value = false }
}
async function confirm() {
  if (busy.value || !preview.value || created.value) return
  busy.value = true
  const { preview_id, revision, issued_at } = preview.value
  error.value = ''
  try {
    const saved = await write<Goal>('post','/chart-goals',{
      ...inputs.value, preview_id, revision, issued_at, confirm:true,
    }, undefined, preview_id)
    created.value = saved.data.data
    uncertain.value = false
    preview.value = undefined
  } catch (err) {
    const status = isAxiosError(err) && err.response?.status
    uncertain.value = !status || status >= 500
    if (!uncertain.value) preview.value = undefined
    error.value = uncertain.value ? '没有收到确认结果。请重试同一次确认，或先在目标列表核对。' : explain(err)
  } finally { busy.value = false }
}
</script>

<template>
  <div class="chart-trial">
    <button v-show="!opened" type="button" ref="trigger" class="secondary" @click="toggle(true)">
      {{ standalone ? '用三行样表试画并下载' : '从五笔月报明细试画柱状图' }}
    </button>
    <div v-if="opened" ref="panel" class="trial-panel" tabindex="-1">
      <div class="row">
        <strong>门店销售额 · 绘图体验</strong>
        <button type="button" class="quiet" :disabled="busy" @click="toggle(false)">{{ back }}</button>
      </div>
      <p>只用站内样表，不读取你的文件或链接。试画、下载和预览均不会创建目标。</p>
      <SalesPractice chart topic-id="py.bar" :initial-monthly="monthly" :locked="busy || uncertain" @sample="reset" />
      <p v-if="error" role="alert">{{ error }}</p>
      <div v-if="preview" class="summary">
        <strong>{{ preview.title }}</strong>
        <p>{{ monthly ? '练习 03 ＋ 04 汇总' : '独立三行样表' }} · {{ preview.stages.join(' → ') }}</p>
        <p>预计 {{ preview.steps }} 步，当前有 {{ preview.chapters }} 步匹配章节。确认只会保存待规划目标，路线和日历由你稍后决定。</p>
        <div class="row">
          <button type="button" class="primary" :disabled="busy" @click="confirm">{{ uncertain ? '重试同一次确认' : '确认新建绘图目标' }}</button>
          <button v-if="!uncertain" type="button" class="quiet" :disabled="busy" @click="reset(monthly)">取消预览</button>
          <RouterLink v-else class="quiet" to="/goals">查看目标列表</RouterLink>
        </div>
      </div>
      <button v-else-if="!created" type="button" class="secondary" :disabled="busy" @click="show">预览绘图目标</button>
      <p v-if="created" role="status">已存入「我的目标」，等待规划。
        <RouterLink :to="'/goals/' + created.id">继续规划绘图目标</RouterLink>
      </p>
    </div>
  </div>
</template>

<style scoped>
.chart-trial { min-width:0; margin-top:14px; overflow-wrap:anywhere; }
.trial-panel,.summary { display:grid; gap:14px; min-width:0; border:1px solid var(--line); padding:16px; border-radius:12px; background:var(--surface,white); }
.trial-panel > * { min-width:0; }
.summary { background:var(--soft); }
.row { display:flex; gap:8px; justify-content:space-between; flex-wrap:wrap; align-items:center; }
p { font-size:var(--text-aux); color:var(--muted); }
a { color:var(--green); text-decoration:underline; }
button { justify-self:start; white-space:normal; }
</style>
