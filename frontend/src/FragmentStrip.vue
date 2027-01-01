<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, Clock3 } from '@lucide/vue'
import { explain } from './api'
import { useStudy, type Activity } from './study'

defineProps<{ taskLabel: (item: Activity) => string; buttonLabel: (item: Activity) => string }>()
const flow = useStudy()
const info = ref('')
const busy = ref(false)
const span = ref<number>()
const customMinutes = ref<number | string>(20)
const minutes = computed(() => span.value || Number(customMinutes.value))
const choices = ref<Activity[]>([])
const gaps = ref<string[]>([])

const reset = () => {
  info.value = ''
  choices.value = []
  gaps.value = []
}
watch(() => flow.study, () => { reset(); span.value = undefined })
watch(customMinutes, reset)

async function suggest(value?: number) {
  if (busy.value) return
  reset()
  if (value !== undefined) {
    span.value = value
    if (!value) return
  }
  if (!Number.isInteger(minutes.value) || minutes.value < 1 || minutes.value > 1440) {
    info.value = '请填写 1 至 1440 之间的整数分钟。'
    return
  }
  busy.value = true
  const snapshot = flow.study
  try {
    const response = await flow.api.write<{items: Activity[]; gaps: string[]}>('post', '/recommendations',
      { scene: 'fragment', available_min: minutes.value, device: 'computer' })
    if (snapshot !== flow.study) return
    choices.value = response.data.data.items
    gaps.value = response.data.data.gaps
  } catch (err) { info.value = explain(err) }
  finally { busy.value = false }
}

</script>

<template>
  <aside class="study-panel short-study" aria-label="碎片学习">
    <div class="fragment-row">
      <h2><Clock3 :size="23" /><span class="long-label">只有一点时间？</span><span class="short-label">碎片学习</span></h2>
      <p class="study-note">按你现在的时间推荐练习</p>
      <div class="minutes" role="group" aria-label="可用时长">
        <button v-for="n in [5, 15, 30, 0]" :key="n" class="secondary" :disabled="busy"
          :aria-pressed="span === n" @click="suggest(n)">
          {{ n ? n + ' 分钟' : '自定义' }}
        </button>
      </div>
    </div>
    <div v-if="span !== undefined" class="device-panel">
      <form v-if="span === 0" class="study-line" @submit.prevent="suggest()">
        <label>现在有
          <input v-model="customMinutes" type="number" min="1" max="1440" aria-label="自定义分钟" :disabled="busy" /> 分钟
        </label>
        <button class="secondary" :disabled="busy">查看推荐</button>
      </form>
      <p v-if="busy" role="status">正在匹配可完成的练习…</p>
      <p v-if="info" role="alert" class="study-alert">{{ info }}</p>
      <div v-if="choices.length || gaps.length" class="short-options" aria-live="polite">
          <p v-for="gap in gaps" :key="gap">{{ gap }}</p>
          <article v-for="choice in choices" :key="choice.recommendation_id || choice.task_id">
            <h3>{{ taskLabel(choice) }} · {{ choice.estimated_min }} 分钟</h3>
            <p>{{ choice.completion_rule }}</p>
            <p class="study-note">{{ choice.reason }}</p>
            <button class="secondary" :disabled="flow.busy" @click="flow.open(choice)">
              {{ buttonLabel(choice) }} <ArrowRight :size="15" />
            </button>
          </article>
        </div>
      <button class="quiet" :disabled="busy" @click="reset(); span = undefined">收起推荐</button>
    </div>
  </aside>
</template>

<style scoped>
.short-study { padding: 22px 29px; }
.fragment-row, .fragment-row h2, .device-panel label { display: flex; align-items: center; gap: 14px; }
.fragment-row h2 { font-size: var(--text-card); white-space: nowrap; }
.fragment-row h2 svg { color: var(--green); }
.fragment-row p { font-size: var(--text-aux); margin-left: 2%; }
.short-label { display: none; }
.minutes { margin-left: auto; flex: 0 1 49%; display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 12px; }
.minutes button { padding: 6px 4px; font-weight: 600; font-size: var(--text-body); border-radius: 4px; }
.device-panel { border-top: 1px solid var(--line); margin-top: 16px; }
.device-panel .study-line { margin-top: 16px; }
.device-panel .quiet { margin-top: 8px; }
.device-panel label { gap: 8px; }
.device-panel label input[type=number] { margin: 0; width: 90px; }
.device-panel .secondary { gap: 6px; padding: 8px 14px; font-size: var(--text-body); justify-self: start; }
.short-options { margin-top: 16px; }
@media (max-width: 1180px) {
  .fragment-row .study-note { display: none; }
  .short-study { padding: 18px 24px; }
  .minutes { flex-basis: 62%; gap: 8px; }
}
@media (max-width: 767px) {
  .short-study { background: transparent; border: none; padding: 0; }
  .short-label { display: inline; }
  .fragment-row svg, .long-label { display: none; }
  .fragment-row { display: grid; }
  .minutes { margin: 0; gap: 6px; }
  .minutes button { min-height: 46px; padding-inline: 2px; }
  .device-panel :is(label, .study-line > span) { flex-basis: 100%; }
  .device-panel .study-line .secondary { flex: 1 1 auto; padding-inline: 6px; }
}
</style>
