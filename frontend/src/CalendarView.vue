<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { AlertCircle, Check, ChevronLeft, ChevronRight, History, RefreshCw, Settings2 } from '@lucide/vue'
import { explain, status } from './api'
import { useAccount } from './store'
import { calendarApi, clock, days, offsetDay, shortDate, weekday,
  type Calendar, type Decision, type Plan, type Scope, type Slot } from './calendar'
import TimeGrid from './TimeGrid.vue'
import WeekMeter from './WeekMeter.vue'
import WeekSchedule from './WeekSchedule.vue'
import './calendar.css'

const account = useAccount()
const token = account.session!.csrf_token
const api = calendarApi(token)
const route = useRoute()
const router = useRouter()
const cal = ref<Calendar>()
const candidate = ref<Plan>()
const history = ref<Plan[]>()
const editing = ref(false)
const cancelDay = ref<number>()
const dirty = ref(false)
const busy = ref(false)
const stale = ref(false)
const issue = ref('')
const notice = ref('')
const displayed = computed(() => candidate.value ?? cal.value?.current)
const readOnly = computed(() => !cal.value || offsetDay(cal.value.week_start, 6) < cal.value.today)
const needsChange = computed(() => candidate.value?.items.filter(t => t.change === 'moved').length ?? 0)
const waiting = computed(() => candidate.value?.items.filter(t => t.change === 'unplaced').length ?? 0)
const problems = computed(() => candidate.value?.conflicts ?? cal.value?.conflicts ?? [])
const currentMonday = computed(() => cal.value && offsetDay(cal.value.today, -weekday(cal.value.today)))
const sameSession = () => account.session?.csrf_token === token
const canLeave = () => !sameSession() || (!busy.value &&
  (!dirty.value || window.confirm('还没有保存时间，确定放弃这次编辑吗？')))
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
const removeGuard = account.onBeforeLogout(async () => canLeave())
onUnmounted(removeGuard)

function clearState() {
  dirty.value = editing.value = false
  cancelDay.value = candidate.value = history.value = undefined
  notice.value = ''
  if (!stale.value) issue.value = ''
}

async function load(week?: string) {
  busy.value = true
  issue.value = ''
  try {
    const data = await api.load(week)
    stale.value = false
    clearState()
    cal.value = data
  } catch (err) {
    issue.value = explain(err)
    stale.value = true
  } finally {
    busy.value = false
  }
}

watch(() => route.query.week, week => {
  if (route.path === '/calendar') void load(typeof week === 'string' ? week : undefined)
}, { immediate: true })

function jump(by: number) {
  if (!cal.value || busy.value) return
  const week = by === 0 ? undefined : offsetDay(cal.value.week_start, 7 * by)
  void router.push({ path: '/calendar', query: { week } })
}

function edit(day?: number) {
  if (readOnly.value || stale.value || busy.value || editing.value) return
  clearState()
  cancelDay.value = day
  editing.value = true
}

function fail(err: unknown) {
  if (status(err) === 409) stale.value = true
  issue.value = explain(err)
}

async function preview() {
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  issue.value = ''
  try {
    const result = await api.preview(cal.value)
    if (result.status !== 'candidate') {
      stale.value = true
      issue.value = '这份建议已经处理过，请重新核对本周计划。'
      return
    }
    candidate.value = result
    notice.value = notice.value.startsWith('时间已保存') ? '时间已保存，周计划待确认。' : ''
    window.scrollTo(0, 0)
  } catch (err) {
    fail(err)
  } finally {
    busy.value = false
  }
}

async function save(scope: Scope, slots: Slot[]) {
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  try {
    cal.value = await api.save(cal.value, scope, slots)
    clearState()
    notice.value = '时间已保存。'
  } catch (err) {
    fail(err)
    return
  } finally {
    busy.value = false
  }
  if (cal.value.active_tasks && sameSession()) await preview()
}

async function decide(decision: Decision) {
  if (!candidate.value || busy.value || stale.value) return
  const submitted = candidate.value
  busy.value = true
  issue.value = ''
  try {
    await api.decide(submitted, decision)
    if (!sameSession()) return
    const updated = await api.load(submitted.week_start)
    clearState()
    cal.value = updated
    notice.value = decision === 'confirm' ? '周计划已确认。' : '未采用建议，已保存的时间仍然有效。'
    window.scrollTo(0, 0)
  } catch (err) {
    fail(err)
    // Resolve an unknown outcome by reading the confirmed plan. Never submit another decision.
    if (!status(err) || status(err)! >= 500) {
      try {
        const updated = await api.load(submitted.week_start)
        const applied = updated.current?.id === submitted.id
        clearState()
        cal.value = updated
        notice.value = applied ? '已核对，周计划已确认。' : '未收到完整响应，已重新读取当前计划，请核对。'
      } catch {
        stale.value = true
        issue.value = '暂时无法确认保存结果，请刷新核对。'
      }
    }
  } finally {
    busy.value = false
  }
}

async function versions() {
  if (!cal.value || busy.value) return
  if (history.value) { history.value = undefined; return }
  busy.value = true
  try {
    history.value = await api.history(cal.value.week_start)
  } catch (err) {
    fail(err)
  } finally {
    busy.value = false
  }
}

function refresh() {
  if (canLeave()) void load(typeof route.query.week === 'string' ? route.query.week : undefined)
}
</script>

<template>
  <section class="calendar-view" aria-labelledby="calendar-title" :aria-busy="busy">
    <div class="section-title">
      <div>
        <p v-if="cal?.sample_clock" class="caption">双目标示例 · 固定在 {{ shortDate(cal.today) }} 18:00</p>
        <p v-else class="caption">每周安排</p>
        <h1 id="calendar-title">学习日历</h1>
      </div>
      <div v-if="cal" class="switcher">
        <button :aria-pressed="!editing" :disabled="busy" @click="editing && canLeave() && clearState()">学习计划</button>
        <button :aria-pressed="editing" :disabled="readOnly || busy || stale" @click="edit()">
          <Settings2 :size="16" />时间设置
        </button>
      </div>
    </div>
    <div v-if="cal" class="week-nav">
      <button class="quiet" aria-label="上一周" :disabled="busy" @click="jump(-1)"><ChevronLeft :size="18" /></button>
      <h2>{{ cal.week_start.slice(0,4) }}年{{ shortDate(cal.week_start) }} – {{ shortDate(offsetDay(cal.week_start, 6)) }}</h2>
      <button class="quiet" aria-label="下一周" :disabled="busy" @click="jump(1)"><ChevronRight :size="18" /></button>
      <button v-if="currentMonday !== cal.week_start" class="back-week" :disabled="busy" @click="jump(0)">回本周</button>
      <span v-if="readOnly" class="badge">已过去 · 只读</span>
      <span v-else-if="!editing && !candidate && cal.current" class="badge">当前计划 · 第 {{ cal.current.version_no }} 版</span>
    </div>
    <div v-if="issue" class="week-warning" role="alert">
      {{ issue }}
      <button class="quiet" :disabled="busy" @click="refresh"><RefreshCw :size="15" />刷新核对</button>
    </div>
    <p v-if="notice" role="status" class="calendar-note"><Check :size="16" />{{ notice }}</p>
    <p v-if="!cal && busy" role="status">正在读取本周计划…</p>
    <template v-if="cal">
      <TimeGrid v-if="editing" :cal="cal" :cancel-day="cancelDay" :busy="busy" :stale="stale"
        @dirty="dirty = $event" @save="save" @discard="clearState" />
      <template v-else>
        <div v-if="problems.length" class="week-warning" role="status">
          <strong><AlertCircle :size="17" />{{ candidate ? '需要先处理冲突' : '原计划有冲突' }}</strong>
          <p v-for="msg in problems" :key="msg">{{ msg }}</p>
        </div>
        <div class="week-layout" :inert="busy">
          <WeekSchedule :key="displayed?.id ?? cal.week_start" :cal="cal" :plan="displayed"
            :readonly="readOnly || stale" @cancel="edit" @edit="edit()" />
          <aside class="week-sidebar">
            <WeekMeter :available="cal.available_min" :scheduled="displayed?.scheduled_min" />
            <section v-if="candidate" class="week-panel decisions">
              <p class="caption">待确认 · 预览</p>
              <h2>调整建议</h2>
              <p v-if="!candidate.items.length">其他周已安排这些任务，这周没有待排任务。</p>
              <p v-else>
                <template v-if="needsChange">移动 {{ needsChange }} 项，</template>
                已安排 {{ candidate.items.length - waiting }} 项，待安排 {{ waiting }} 项。
              </p>
              <p v-if="candidate.conflicts.length">请先修改可用时间，保留锁定和已完成的任务。</p>
              <p v-else-if="candidate.items.length">确认后才会{{ cal.current ? '替换原计划。' : '生效。' }}</p>
              <button class="primary" :disabled="stale || !!candidate.conflicts.length || !candidate.items.length" @click="decide('confirm')">
                <Check :size="18" />确认周计划
              </button>
              <button class="quiet" :disabled="stale" @click="decide('reject')">
                {{ cal.current ? '保留原计划' : '暂不采用' }}
              </button>
            </section>
            <section v-else-if="!readOnly" class="week-panel decisions">
              <h2>{{ cal.current ? '安排有变化？' : '安排这一周' }}</h2>
              <p>调整时间后，先看看哪些任务会移动。你可以保留原计划。</p>
              <button v-if="cal.active_tasks && (cal.rules.length || cal.current)" class="primary" :disabled="stale" @click="preview">
                {{ cal.current ? '重新预览' : '预览周计划' }}
              </button>
              <button class="secondary" :disabled="stale" @click="edit()">
                <Settings2 :size="16" />{{ cal.rules.length ? '调整可用时间' : '设置每周时间' }}
              </button>
            </section>
            <button v-if="cal.current && !candidate" :disabled="stale" :aria-expanded="!!history" class="quiet" @click="versions">
              <History :size="16" />{{ history ? '收起历史' : '查看历史版本' }}
            </button>
            <div v-if="history && !candidate" class="week-panel week-history">
              <p v-if="!history.length">本周还没有历史版本。</p>
              <details v-for="p in history" :key="p.id">
                <summary>第 {{ p.version_no }} 版 · {{ p.scheduled_min }} 分钟</summary>
                <p v-for="e in p.items" :key="e.task_id">
                  {{ e.day ? days[weekday(e.day)] + ' ' + clock(e.start_min!) : '待安排' }} · {{ e.title }}
                </p>
              </details>
            </div>
          </aside>
        </div>
      </template>
    </template>
  </section>
</template>
