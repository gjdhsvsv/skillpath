<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Clock3 } from '@lucide/vue'
import { calendarApi, clock, days, offsetDay, shortDate, weekday, type Calendar, type CalendarDraft,
  type EditRef, type Rule, type Scope, type TimeChange } from './calendar'
import { useAccount } from './store'
import { explain } from './api'
import TimeGrid from './TimeGrid.vue'
import WeekMeter from './WeekMeter.vue'

const props = defineProps<{
  cal: Calendar; cancelDay?: number; busy: boolean; stale: boolean; initial?: CalendarDraft
  savedVersion?: number; canSaveDraft: boolean; currentWeek: boolean; previewFirst?: boolean
}>()
const emit = defineEmits<{
  save: [change: TimeChange, edit?: EditRef]
  remove: [edit: EditRef]
  dirty: [pending: boolean]
  draft: [content: CalendarDraft]
  discard: []
  stale: []
  jump: [by: number]
}>()
const account = useAccount()
const token = account.session!.csrf_token
const api = calendarApi(token)
const week = props.cal.week_start
const sunday = offsetDay(week, 6)
const panels = { grid: '每周固定作息', daily: '日预算', weekly: '周预算', exception: '指定日期调整', copy: '复制一周' }
const budgets = ['daily', 'weekly'] as const
const cancellation = ref(props.cancelDay)
const canCancel = props.cal.rules.length > 0 || props.cal.rule_items.some(r => r.scope === 'once' && !r.start_date && r.slots.length)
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
if (cancellation.value !== undefined) {
  form.panel = 'grid'
  form.grid.scope = 'once'
}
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
const overlapping = computed(() => {
  if (form.panel !== 'exception' || form.operation !== 'cancel' || form.end <= form.start) return []
  return props.cal.current?.items.filter(t => !t.completed && t.day === form.first && t.start_min !== null &&
    t.start_min < form.end && t.start_min + t.minutes > form.start) ?? []
})

function reset(panel: CalendarDraft['panel']) {
  if (changed.value && !window.confirm('切换设置会放弃尚未保存的编辑，继续吗？')) return false
  const next = defaults()
  delete form.edit
  Object.assign(form, next, { panel })
  gridDirty.value = false
  grid.value = undefined
  cancellation.value = undefined
  baseline.value = snapshot.value
  message.value = ''
  return true
}

function selectGrid(scope: Scope) {
  if (form.panel === 'grid' && form.grid.scope === scope) return
  if (reset('grid')) form.grid.scope = scope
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
  if (remove && !props.previewFirst && !window.confirm('移除这条规则？已过去的周不变，当前计划仍需重新预览。')) return
  fetching.value = true
  try {
    const latest = await api.rule(rule.id)
    if (account.session?.csrf_token !== token || props.stale) return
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
    <div class="calendar-mode budget-mode" role="group" aria-label="只填学习时长">
      <Clock3 :size="18" /><span>只填学习时长</span>
      <button v-for="id in budgets" :key="id" :aria-pressed="form.panel === id"
        :disabled="stale" @click="form.panel !== id && reset(id)">{{ panels[id] }}</button>
    </div>
    <div class="calendar-tools">
      <div class="calendar-tabs" role="group" aria-label="作息设置">
        <button :aria-pressed="form.panel === 'grid' && form.grid.scope === 'future'"
          :disabled="stale" @click="selectGrid('future')">每周固定<span>作息</span></button>
        <button :aria-pressed="form.panel === 'exception'" :disabled="stale"
          @click="form.panel !== 'exception' && reset('exception')">指定日期调整</button>
        <button v-if="canCancel || form.grid.scope === 'once'" :aria-pressed="form.panel === 'grid' && form.grid.scope === 'once'"
          :disabled="stale" @click="selectGrid('once')">仅本周取消</button>
      </div>
      <div class="week-nav">
        <button class="quiet" aria-label="上一周" @click="emit('jump', -1)"><ChevronLeft :size="17" /></button>
        <span>{{ shortDate(week) }} – {{ shortDate(sunday) }}</span>
        <button class="quiet" aria-label="下一周" @click="emit('jump', 1)"><ChevronRight :size="17" /></button>
        <button v-if="!currentWeek" class="back-week" @click="emit('jump', 0)">回本周</button>
      </div>
      <button class="quiet draft-save" :disabled="!canSaveDraft || (!changed && !initial)"
        @click="saveDraft">保存作息草稿</button>
    </div>
    <p v-if="message" role="alert" class="week-warning">{{ message }}</p>
    <TimeGrid v-if="form.panel === 'grid'" :key="form.grid.scope" :cal="cal" :cancel-day="cancellation"
      :scope="form.grid.scope" :initial="grid" :preview-first="previewFirst" @copy="reset('copy')"
      :busy="busy" :stale="stale" @dirty="gridDirty = $event"
      @change="(scope, slots) => form.grid = { scope, slots }"
      @save="(scope, slots) => emit('save', { scope, slots })" @discard="emit('discard')" />
    <form v-else class="week-layout" @submit.prevent="submit">
      <div class="week-panel calendar-form">
        <div class="grid-heading">
          <h2>{{ form.edit ? '修改规则' : panels[form.panel] }}</h2>
          <button v-if="form.panel !== 'copy'" type="button" class="quiet" :disabled="stale"
            @click="reset('copy')">复制一周</button>
        </div>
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
      <aside class="week-panel week-sidebar">
        <WeekMeter v-if="budget" :available="available" :label="form.repeat ? '每周可用时间' : '本周可用时间'" />
        <template v-else-if="form.panel === 'exception'">
          <h2>{{ form.operation === 'cancel' ? '取消时段' : '增加时段' }}</h2>
          <p v-if="form.first">{{ form.first }}{{ form.scope === 'future' ? ' 起每周' : form.scope === 'range' ? ' 至 ' + form.last : ' · 仅本次' }}</p>
          <p v-if="form.first">{{ days[weekday(form.first)] }} {{ clock(form.start) }}–{{ clock(form.end) }}</p>
          <div v-if="overlapping.length" class="impact">
            <strong>本周与此时段重叠的任务</strong>
            <p v-for="task in overlapping" :key="task.recommendation_id ?? task.task_id">
              {{ task.title }}{{ task.locked ? ' · 已锁定' : '' }}
            </p>
          </div>
        </template>
        <h2 v-else>复制到 {{ shortDate(week) }} 这一周</h2>
        <p v-if="previewFirst" class="selection-tip">先核对时间变化和受影响的安排。保存作息后仍可保留原计划。</p>
        <p v-else class="selection-tip">保存后作息立即生效，周计划需单独确认。若锁定位置受影响，请先核对冲突。</p>
        <div class="selection">
          <button class="primary" type="submit" :disabled="stale">{{ previewFirst ? '预览作息影响' : cal.active_tasks || cal.current ? '保存时间并预览' : '保存时间' }}</button>
          <button class="quiet" type="button" @click="emit('discard')">放弃编辑</button>
        </div>
      </aside>
    </form>
    <details v-if="cal.rule_items.length" class="week-panel calendar-rules">
      <summary>本周作息规则（{{ cal.rule_items.length }}）</summary>
      <div v-for="r in cal.rule_items" :key="r.id" class="calendar-actions">
        <p>{{ describe(r) }}</p>
        <button v-if="editable(r)" :disabled="stale" class="quiet" @click="manage(r, false)">修改规则</button>
        <button class="quiet" :disabled="stale || changed" @click="manage(r, true)">{{ previewFirst ? '预览移除影响' : '删除规则' }}</button>
      </div>
    </details>
  </section>
</template>
