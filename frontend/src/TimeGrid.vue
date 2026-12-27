<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Check, Minus, X } from '@lucide/vue'
import WeekMeter from './WeekMeter.vue'
import { cells, cellsPerDay, clock, days, effective, offsetDay, ranges, shortDate, weekday,
  type Calendar, type Scope, type Slot } from './calendar'

const props = defineProps<{
  cal: Calendar; cancelDay?: number; busy: boolean; stale: boolean
  initial?: { scope: Scope; slots: Slot[] }
}>()
const emit = defineEmits<{
  save: [scope: Scope, slots: Slot[]]
  change: [scope: Scope, slots: Slot[]]
  dirty: [pending: boolean]
  discard: []
}>()
const scope = ref<Scope>(props.initial?.scope ?? (props.cancelDay === undefined ? 'future' : 'once'))
// Dated exceptions must never become part of the next recurring template.
const template = props.cal.rule_items.find(r => r.scope === 'future' && r.operation === 'replace' && !r.start_date)
const fixed = cells(template?.slots ?? [])
const allowed = cells(props.cal.rules)
const removed = cells(props.cal.rule_items.find(r => r.scope === 'once' && !r.start_date)?.slots ?? [])
const exceptions = cells(props.cal.cancelled)
for (const id of removed) exceptions.delete(id)
const once = computed(() => scope.value === 'once')
const initial = computed(() => once.value ? removed : fixed)
const selected = ref(props.initial ? cells(props.initial.slots) : new Set(initial.value))
const changed = computed(() => selected.value.size !== initial.value.size ||
  [...selected.value].some(id => !initial.value.has(id)))
const active = computed(() => once.value ? effective(effective(allowed, exceptions), selected.value)
  : effective(selected.value, removed))
const affected = computed(() => props.cal.current?.items.filter(e => {
  if (!e.day || e.completed || e.start_min === null) return false
  const first = weekday(e.day) * cellsPerDay + Math.floor(e.start_min / 30)
  const count = Math.ceil((e.start_min % 30 + e.minutes) / 30)
  return Array.from({ length: count }, (_, i) => first + i).some(id => !active.value.has(id))
}) ?? [])
const daily = computed(() => ranges(active.value))
const scroller = ref<HTMLDivElement>()
const start = ref(38)
const end = ref(40)
const onDay = ref(props.cancelDay ?? 0)
const rows = Array.from({ length: cellsPerDay }, (_, i) => i)
const dates = days.map((_, d) => offsetDay(props.cal.week_start, d))
const message = ref('')
const cellId = (day: number, row: number) => day * cellsPerDay + row
const enabled = (id: number) => !props.stale && (!once.value || (allowed.has(id) && !exceptions.has(id)) || removed.has(id))
const firstSlot = props.cal.rules[0]
const cursor = ref(cellId((firstSlot?.weekday ?? 1) - 1, Math.floor((firstSlot?.start_min ?? 1140) / 30)))
const entry = computed(() => enabled(cursor.value) ? cursor.value : [...allowed, ...removed].find(enabled))
let drag: { origin: number; add: boolean; base: Set<number> } | undefined

function move(event: KeyboardEvent, day: number, row: number) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return
  const dx = Number(event.key === 'ArrowRight') - Number(event.key === 'ArrowLeft')
  const dy = Number(event.key === 'ArrowDown') - Number(event.key === 'ArrowUp')
  if (!dx && !dy) return
  event.preventDefault()
  // Cancellation may have no overlapping hours on adjacent days. Keep those days reachable.
  for (day += dx, row += dy; day >= 0 && day < days.length && row >= 0 && row < cellsPerDay; day += dx, row += dy) {
    const target = enabled(cellId(day, row)) ? row : dx ? rows.find(r => enabled(cellId(day, r))) : undefined
    if (target === undefined) continue
    scroller.value?.querySelector<HTMLButtonElement>(`[data-cell="${cellId(day, target)}"]`)?.focus()
    return
  }
}

function update(ids: number[], add: boolean, base = selected.value) {
  const copy = new Set(base)
  for (const id of ids.filter(enabled)) {
    if (add) copy.add(id)
    else copy.delete(id)
  }
  selected.value = copy
  message.value = ''
}

function wholeDay(day: number) {
  const ids = rows.map(row => cellId(day, row)).filter(enabled)
  update(ids, ids.some(id => !selected.value.has(id)))
}
if (props.cancelDay !== undefined) wholeDay(props.cancelDay)
watch([selected, scope], () => {
  emit('dirty', changed.value)
  emit('change', scope.value, ranges(selected.value))
}, { immediate: true })

function pick(next: Scope) {
  if (next === scope.value || (changed.value && !window.confirm('放弃这一页还没保存的时段？'))) return
  scope.value = next
  selected.value = new Set(initial.value)
  message.value = ''
}

function range(add: boolean) {
  if (start.value >= end.value) {
    message.value = '结束时间要晚于开始时间。'
    return
  }
  const ids = rows.slice(start.value, end.value).map(row => cellId(onDay.value, row))
  if (once.value && !ids.some(enabled)) {
    message.value = '这段时间没有固定作息。'
    return
  }
  update(ids, add)
}

function begin(e: PointerEvent, id: number) {
  if (e.pointerType !== 'mouse' || e.button !== 0) return
  drag = { origin: id, add: !selected.value.has(id), base: selected.value }
  update([id], drag.add)
}
function enter(e: PointerEvent, id: number) {
  if (!drag || !(e.buttons & 1)) return
  const left = Math.floor(drag.origin / cellsPerDay)
  const right = Math.floor(id / cellsPerDay)
  const first = drag.origin % cellsPerDay
  const last = id % cellsPerDay
  const indexes: number[] = []
  for (let d = Math.min(left, right); d <= Math.max(left, right); d++) {
    for (let r = Math.min(first, last); r <= Math.max(first, last); r++) indexes.push(cellId(d, r))
  }
  update(indexes, drag.add, drag.base)
}

function finish() { drag = undefined }
function clickCell(event: MouseEvent, id: number) {
  // Keyboard and touch use click. Mouse dragging has already applied the range.
  if (event.detail === 0 || ('pointerType' in event && event.pointerType !== 'mouse')) {
    update([id], !selected.value.has(id))
  }
}

onMounted(() => {
  window.addEventListener('pointerup', finish)
  window.addEventListener('pointercancel', finish)
  const focus = firstSlot?.start_min ?? 1140
  const box = scroller.value
  if (box) {
    const row = box.children[Math.max(1, Math.floor(focus / 30) - 2)]
    box.scrollTop = row.getBoundingClientRect().top - box.getBoundingClientRect().top
  }
})
onUnmounted(() => {
  window.removeEventListener('pointerup', finish)
  window.removeEventListener('pointercancel', finish)
})
</script>

<template>
  <div class="week-layout" :inert="busy">
    <div class="week-panel time-edit">
      <div class="switcher scope" aria-label="调整范围">
        <button :aria-pressed="!once" @click="pick('future')">每周固定</button>
        <button :aria-pressed="once" :disabled="!allowed.size && !removed.size" @click="pick('once')">仅本周取消</button>
      </div>
      <p class="calendar-hint" id="grid-help">{{ once
        ? '点选要取消的绿色时段，或点击星期取消整天。再次点击可恢复。'
        : '点选或拖过空闲时段，每格 30 分钟。从所选周起每周重复。' }}方向键移动，空格选择。</p>
      <p v-if="cal.rule_items.some(r => r.start_date)" class="calendar-hint">有单独生效的日期规则。时间格只编辑固定作息和本周取消，其他例外请在下方规则中调整。</p>
      <div class="cell-legend">
        <span><i class="free-cell"></i>{{ once ? '可用' : '勾选为每周固定' }}</span>
        <span><i class="cut-cell"></i>本周取消</span>
        <span><i></i>未选择</span>
      </div>
      <div ref="scroller" class="time-grid" aria-label="可用时间表" aria-describedby="grid-help" role="group">
        <div class="grid-row grid-days">
          <span>时间</span>
          <template v-for="(day, i) in days" :key="day">
            <button v-if="once" :disabled="!rows.some(r => enabled(cellId(i, r)))"
              :aria-label="(daily.some(s => s.weekday === i + 1) ? '取消本' : '恢复本') + day" @click="wholeDay(i)">
              {{ day }}<small>{{ dates[i].slice(-2) }} 日</small>
            </button>
            <span v-else>{{ day }}<small>{{ dates[i].slice(-2) }} 日</small></span>
          </template>
        </div>
        <div class="grid-row" v-for="row in rows" :key="row">
          <span>{{ clock(row * 30) }}</span>
          <template v-for="(day, i) in days" :key="day">
            <button :aria-label="day + ' ' + clock(row * 30) + '–' + clock((row + 1) * 30)"
              :data-cell="cellId(i, row)" :tabindex="entry === cellId(i, row) ? 0 : -1"
              @focus="cursor = cellId(i, row)" @keydown="move($event, i, row)"
              :aria-pressed="selected.has(cellId(i, row))" :disabled="!enabled(cellId(i, row))"
              :class="{ 'free-cell': active.has(cellId(i, row)), 'cut-cell': (once ? selected : removed).has(cellId(i, row)) }"
              @pointerdown="begin($event, cellId(i, row))" @pointerenter="enter($event, cellId(i, row))"
              @click="clickCell($event, cellId(i, row))">
              <Check v-if="(once ? active : selected).has(cellId(i, row))" :size="15" />
              <X v-else-if="(once ? selected : removed).has(cellId(i, row))" :size="15" />
            </button>
          </template>
        </div>
      </div>
      <details class="time-range">
        <summary>按起止时间选择</summary>
        <div>
          <select aria-label="星期" v-model="onDay"><option v-for="(day,i) in days" :key="day" :value="i">{{ day }}</option></select>
          <select aria-label="开始时间" v-model="start"><option v-for="r in rows" :key="r" :value="r">{{ clock(r*30) }}</option></select>
          <span>至</span>
          <select aria-label="结束时间" v-model="end"><option v-for="r in rows" :key="r" :value="r+1">{{ clock((r+1)*30) }}</option></select>
          <button class="secondary" @click="range(true)">{{ once ? '取消这段时间' : '添加时段' }}</button>
          <button class="quiet" @click="range(false)"><Minus :size="15" />{{ once ? '恢复时段' : '移除时段' }}</button>
        </div>
        <p v-if="message" role="alert">{{ message }}</p>
      </details>
    </div>
    <aside class="week-sidebar">
      <WeekMeter :available="active.size * 30" />
      <div class="week-panel selection">
        <strong>{{ once ? '本周取消' : '每周可用' }}</strong>
        <div class="selections" aria-live="polite">
          <p v-if="!selected.size">{{ once ? '没有取消的时段' : '还没有选择时段' }}</p>
          <div v-for="s in ranges(selected)" :key="s.weekday + '-' + s.start_min">
            <span>{{ once ? shortDate(dates[s.weekday - 1]) : days[s.weekday - 1] }}</span>
            <span>{{ clock(s.start_min) }} – {{ clock(s.end_min) }}</span>
          </div>
        </div>
        <p v-if="!once && removed.size" class="calendar-hint">本周单独取消的时段仍会保留。</p>
        <p v-if="affected.length" class="impact">本周受影响的任务有{{ affected.map(e => '「' + e.title + '」').join('、') }}。</p>
        <p class="calendar-hint">保存后时间立即生效，计划需单独确认。</p>
        <button class="primary" :disabled="!changed || stale" @click="emit('save', scope, ranges(selected))">
          {{ cal.active_tasks ? '保存时间并预览' : '保存时间' }}
        </button>
        <button class="quiet" @click="emit('discard')">放弃编辑</button>
      </div>
    </aside>
  </div>
</template>
