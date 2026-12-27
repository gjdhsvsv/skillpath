<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { calendarApi, clock, days, offsetDay, weekday, type Calendar, type CalendarDraft,
  type EditRef, type Rule, type TimeChange } from './calendar'
import { useAccount } from './store'
import { explain } from './api'
import TimeGrid from './TimeGrid.vue'
import WeekMeter from './WeekMeter.vue'

const props = defineProps<{
  cal: Calendar; cancelDay?: number; busy: boolean; stale: boolean; initial?: CalendarDraft
  savedVersion?: number; canSaveDraft: boolean
}>()
const emit = defineEmits<{
  save: [change: TimeChange, edit?: EditRef]
  remove: [edit: EditRef]
  dirty: [pending: boolean]
  draft: [content: CalendarDraft]
  discard: []
  stale: []
}>()
const account = useAccount()
const token = account.session!.csrf_token
const api = calendarApi(token)
const week = props.cal.week_start
const sunday = offsetDay(week, 6)
const panels = [
  ['grid', '每周时段'], ['daily', '日预算'], ['weekly', '周预算'],
  ['exception', '日期例外'], ['copy', '复制一周'],
] as const
const rows = Array.from({ length: 48 }, (_, i) => 30 * i)
const defaults = (): CalendarDraft => ({
  panel: props.cal.mode === 'slots' ? 'grid' : props.cal.mode,
  grid: { scope: 'future', slots: [] },
  daily: props.cal.daily_min?.slice() ?? days.map(() => 0),
  weekly: props.cal.weekly_min ?? 0, repeat: false, scope: 'once',
  first: week < props.cal.today ? props.cal.today : week, last: sunday,
  start: 1140, end: 1200, operation: 'cancel', from: offsetDay(week, -7),
})
const form = reactive<CalendarDraft>(props.initial ? JSON.parse(JSON.stringify(props.initial)) : defaults())
const grid = ref(props.initial?.panel === 'grid' ? form.grid : undefined)
const gridDirty = ref(false)
const message = ref('')
const fetching = ref(false)
const baseline = ref(JSON.stringify(form))
const snapshot = computed(() => JSON.stringify(form))
const saved = ref(props.initial ? snapshot.value : '')
const changed = computed(() => saved.value ? snapshot.value !== saved.value
  : form.panel === 'grid' ? gridDirty.value : snapshot.value !== baseline.value)
watch(changed, value => emit('dirty', value), { immediate: true })
const available = computed(() => form.panel === 'weekly' ? Number(form.weekly)
  : form.daily.reduce((sum, min) => sum + Number(min), 0))
const budget = computed(() => form.panel === 'daily' || form.panel === 'weekly')

function reset(panel: CalendarDraft['panel']) {
  if (changed.value && !window.confirm('切换设置会放弃尚未保存的编辑，继续吗？')) return false
  const next = defaults()
  delete form.edit
  Object.assign(form, next, { panel })
  gridDirty.value = false
  grid.value = undefined
  baseline.value = snapshot.value
  message.value = ''
  return true
}

function saveDraft() {
  emit('draft', JSON.parse(snapshot.value))
}
watch(() => props.savedVersion, version => { if (version) saved.value = snapshot.value })

function submit() {
  message.value = ''
  if (budget.value) {
    emit('save', {
      scope: form.repeat ? 'future' : 'once',
      ...(form.panel === 'weekly' ? { weekly_min: form.weekly } : { daily_min: form.daily }),
    }, form.edit)
  } else if (form.panel === 'copy') {
    if (weekday(form.from) !== 0 || form.from === week) {
      message.value = '请选择另一周的周一。'
      return
    }
    emit('save', { scope: 'once', copy_from_week: form.from })
  } else if (form.panel === 'exception') {
    if (form.end <= form.start) {
      message.value = '结束时间要晚于开始时间。'
      return
    }
    emit('save', {
      scope: form.scope, operation: form.operation, start_date: form.first,
      end_date: form.scope === 'range' ? form.last : undefined,
      slots: [{ weekday: weekday(form.first) + 1, start_min: form.start, end_min: form.end }],
    }, form.edit)
  }
}

function describe(r: Rule) {
  const period = r.scope === 'future' ? (r.start_date ?? r.week_start) + ' 起每周'
    : r.scope === 'range' ? r.start_date + ' 至 ' + r.end_date : r.start_date ?? '仅本周'
  if (r.weekly_min != null) return period + ' · 周预算 ' + r.weekly_min + ' 分钟'
  if (r.daily_min) return period + ' · 日预算 ' + r.daily_min.join(' / ') + ' 分钟'
  const label = { add: '增加', cancel: '取消', replace: '可用' }[r.operation ?? 'replace']
  const spans = r.slots.map(s => days[s.weekday - 1] + ' ' + clock(s.start_min) + '–' + clock(s.end_min))
  return period + ' · ' + label + ' ' + (spans.join('、') || '无时段')
}

function editable(r: Rule) {
  if (r.week_start !== week) return false
  if (r.weekly_min != null || r.daily_min) {
    return !r.start_date || (r.start_date === week && r.end_date === sunday)
  }
  return r.start_date && r.operation !== 'replace' && r.slots.length === 1 &&
    weekday(r.start_date) + 1 === r.slots[0].weekday
}

async function manage(rule: Rule, remove: boolean) {
  if (fetching.value || props.busy || props.stale) return
  if (remove && !window.confirm('移除这条规则？已过去的周不变，当前计划仍需重新预览。')) return
  fetching.value = true
  try {
    const latest = await api.rule(rule.id)
    if (account.session?.csrf_token !== token) return
    if (latest.rule.version !== rule.version) { emit('stale'); return }
    const edit = { id: rule.id, etag: latest.etag }
    if (remove) { emit('remove', edit); return }
    const panel = rule.daily_min ? 'daily' : rule.weekly_min != null ? 'weekly' : 'exception'
    if (!reset(panel)) return
    form.edit = edit
    form.repeat = rule.scope === 'future'
    if (rule.daily_min) form.daily = rule.daily_min.slice()
    if (rule.weekly_min != null) form.weekly = rule.weekly_min
    if (panel === 'exception') {
      form.first = rule.start_date!
      form.last = rule.end_date ?? sunday
      form.scope = rule.scope
      form.operation = rule.operation === 'add' ? 'add' : 'cancel'
      form.start = rule.slots[0].start_min
      form.end = rule.slots[0].end_min
    }
    baseline.value = snapshot.value
    window.scrollTo(0, 0)
  } catch (err) {
    message.value = explain(err)
  } finally {
    fetching.value = false
  }
}
</script>

<template>
  <section class="calendar-editor" aria-label="编辑作息" :inert="busy || fetching">
    <div class="calendar-actions calendar-tools">
      <button v-for="[id, name] in panels" :key="id" class="quiet" :aria-pressed="form.panel === id"
        :disabled="stale" @click="form.panel !== id && reset(id)">{{ name }}</button>
      <button class="secondary draft-save" :disabled="stale || !canSaveDraft || (!changed && !initial)"
        @click="saveDraft">保存作息草稿</button>
    </div>
    <p v-if="message" role="alert" class="week-warning">{{ message }}</p>
    <TimeGrid v-if="form.panel === 'grid'" :cal="cal" :cancel-day="cancelDay" :initial="grid"
      :busy="busy" :stale="stale" @dirty="gridDirty = $event"
      @change="(scope, slots) => form.grid = { scope, slots }"
      @save="(scope, slots) => emit('save', { scope, slots })" @discard="emit('discard')" />
    <form v-else class="week-layout" @submit.prevent="submit">
      <div class="week-panel calendar-form">
        <h2>{{ form.edit ? '修改规则' : panels.find(([id]) => id === form.panel)?.[1] }}</h2>
        <template v-if="budget">
          <p class="calendar-hint">按分钟填写。0 表示不安排，预留约 20% 缓冲。清单不指定学习时刻。</p>
          <div v-if="form.panel === 'daily'" class="calendar-fields">
            <label v-for="(day, i) in days" :key="day">{{ day }}预算（分钟）
              <input v-model.number="form.daily[i]" type="number" min="0" max="1440" required inputmode="numeric" />
            </label>
          </div>
          <label v-else>每周可用分钟
            <input v-model.number="form.weekly" type="number" min="0" max="10080" required inputmode="numeric" />
          </label>
          <label class="calendar-check"><input v-model="form.repeat" type="checkbox" />从这一周起每周重复</label>
          <p class="calendar-hint">不勾选时只替换所选周。切换到预算后，这一周按清单安排。</p>
        </template>
        <template v-else-if="form.panel === 'exception'">
          <p class="calendar-hint">选择这周的开始日期。范围包含结束日，每周只调整同一星期的这段时间。</p>
          <div class="calendar-fields">
            <label>操作<select v-model="form.operation"><option value="cancel">取消时段</option><option value="add">增加时段</option></select></label>
            <label>生效范围<select v-model="form.scope">
              <option value="once">仅本次</option><option value="range">指定日期范围</option><option value="future">从指定日期起重复</option>
            </select></label>
            <label>开始日期<input v-model="form.first" type="date" :min="week" :max="sunday" required /></label>
            <label v-if="form.scope === 'range'">结束日期<input v-model="form.last" type="date" :min="form.first" required /></label>
            <label>开始时间<select v-model="form.start"><option v-for="r in rows" :key="r" :value="r">{{ clock(r) }}</option></select></label>
            <label>结束时间<select v-model="form.end"><option v-for="r in rows" :key="r" :value="r+30">{{ clock(r+30) }}</option></select></label>
          </div>
          <p v-if="form.first" class="calendar-hint">调整{{ days[weekday(form.first)] }} {{ clock(form.start) }}–{{ clock(form.end) }}，重叠时段只算一次，取消优先。</p>
        </template>
        <template v-else>
          <label>来源周的周一<input type="date" v-model="form.from" required /></label>
          <p class="calendar-hint">将来源周实际可用的时段或预算复制到 {{ week }} 至 {{ sunday }}。只替换这一周的作息，不复制学习任务。</p>
        </template>
      </div>
      <aside class="week-sidebar">
        <WeekMeter v-if="budget" :available="available" />
        <section class="week-panel selection">
          <p class="calendar-hint">保存后作息立即生效，周计划需单独确认。若锁定位置受影响，请先核对冲突。</p>
          <button class="primary" type="submit" :disabled="stale">{{ cal.active_tasks ? '保存时间并预览' : '保存时间' }}</button>
          <button class="quiet" type="button" @click="emit('discard')">放弃编辑</button>
        </section>
      </aside>
    </form>
    <details v-if="cal.rule_items.length" class="week-panel calendar-rules">
      <summary>本周作息规则（{{ cal.rule_items.length }}）</summary>
      <div v-for="r in cal.rule_items" :key="r.id" class="calendar-actions">
        <p>{{ describe(r) }}</p>
        <button v-if="editable(r)" :disabled="stale" class="quiet" @click="manage(r, false)">修改规则</button>
        <button class="quiet" :disabled="stale || changed" @click="manage(r, true)">删除规则</button>
      </div>
    </details>
  </section>
</template>
