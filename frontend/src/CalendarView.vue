<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { AlertCircle, CalendarDays, Check, ChevronLeft, ChevronRight, History, MoveRight, RefreshCw } from '@lucide/vue'
import { explain, status } from './api'
import { useAccount } from './store'
import { useStudy } from './study'
import { calendarApi, clock, days, entryKey, modeName, offsetDay, position, shortDate, timeSelection, weekday,
  type Calendar, type CalendarDraft, type Decision, type EditRef, type Entry, type Plan, type TimeChange,
  type TimeProposal } from './calendar'
import { useWorkingDraft } from './journalDraft'
import CalendarEditor from './CalendarEditor.vue'
import CalendarProgress from './CalendarProgress.vue'
import { goalLabels, selectedGoal, type ProgressByEntry } from './calendarProgress'
import CalendarImpact from './CalendarImpact.vue'
import WeekMeter from './WeekMeter.vue'
import WeekSchedule from './WeekSchedule.vue'
import './calendar.css'

const account = useAccount()
const flow = useStudy()
const token = account.session!.csrf_token
const api = calendarApi(token)
const route = useRoute()
const router = useRouter()
const cal = ref<Calendar>()
const previewFirst = computed(() => !!account.session?.learning_mode?.features?.includes('s6_extension'))
const impact = ref<TimeProposal>()
const working = useWorkingDraft<CalendarDraft>('calendar', () => cal.value?.week_start ?? '')
const { draft, error: draftError, busy: draftBusy, conflict: draftConflict } = working
const initial = ref<CalendarDraft>()
const usingDraft = ref(false)
const locks = ref(new Set<string>())
const reviews = ref<string[]>([])
const reorder = ref(false)
const modified = computed(() => !!locks.value.size || reviews.value.length > 0 || reorder.value)
const currentDraft = computed(() => draft.value && draft.value.base_version === cal.value?.input_revision)
const candidate = ref<Plan>()
const history = ref<Plan[]>()
const editing = ref(false)
const cancelDay = ref<number>()
const dirty = ref(false)
const busy = ref(false)
const invalid = ref(false)
const loadedRevision = ref(flow.recordRevision)
const recordsChanged = computed(() => loadedRevision.value !== flow.recordRevision)
const stale = computed(() => invalid.value || recordsChanged.value)
const pendingPlan = computed(() => recordsChanged.value && (modified.value || !!candidate.value))
const canSaveDraft = computed(() => !invalid.value && !draftConflict.value && (!draft.value || usingDraft.value))
const issue = ref('')
const notice = ref('')
const listView = ref(false)
const showOriginal = ref(false)
const goal = ref('')
const comparing = computed(() => !!candidate.value && showOriginal.value)
const displayed = computed(() => comparing.value ? cal.value?.current : candidate.value ?? cal.value?.current)
const weekly = computed(() => (displayed.value?.mode ?? cal.value?.mode) === 'weekly')
// A preview or historical version contains labels, not per-goal marks.
const progress = computed<ProgressByEntry>(() => displayed.value?.status === 'current' ? cal.value?.task_progress ?? {} : {})
const labels = computed(() => goalLabels(progress.value))
const showProgress = computed(() => !!account.session?.learning_mode?.member)
const visible = computed(() => displayed.value?.items.filter(t =>
  !goal.value || selectedGoal(progress.value[entryKey(t)], goal.value)) ?? [])
watch(labels, map => { if (goal.value && !map.has(goal.value)) goal.value = '' })
const backlog = computed(() => visible.value.filter(t => t.change === 'unplaced'))
watch(() => displayed.value?.id, () => { goal.value = '' })
const readOnly = computed(() => !cal.value || offsetDay(cal.value.week_start, 6) < cal.value.today)
const moved = computed(() => candidate.value?.items.filter(t => t.change === 'moved') ?? [])
const added = computed(() => candidate.value?.items.filter(t => t.change === 'added') ?? [])
const removed = computed(() => {
  if (!candidate.value || !cal.value?.current) return []
  const included = new Set(candidate.value.items.map(entryKey))
  return cal.value.current.items.filter(item => item.change !== 'unplaced' && !included.has(entryKey(item)))
})
const problems = computed(() => comparing.value ? cal.value?.conflicts ?? [] : candidate.value?.conflicts ?? cal.value?.conflicts ?? [])
const currentMonday = computed(() => cal.value && offsetDay(cal.value.today, -weekday(cal.value.today)))
const sameSession = () => account.session?.csrf_token === token
const canLeave = () => !sameSession() || (!busy.value && !(editing.value && draftBusy.value) &&
  (!dirty.value || window.confirm('还没有保存时间，确定放弃这次编辑吗？')) &&
  (!pendingPlan.value || window.confirm('刷新或离开会放弃尚未确认的计划调整，继续吗？')))
function beforeClose(event: BeforeUnloadEvent) {
  if (sameSession() && (dirty.value || pendingPlan.value || (editing.value && draftBusy.value))) {
    event.preventDefault()
    event.returnValue = true
  }
}
window.addEventListener('beforeunload', beforeClose)
onUnmounted(() => window.removeEventListener('beforeunload', beforeClose))
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
const removeGuard = account.onBeforeLogout(async () => canLeave())
onUnmounted(removeGuard)

function clearState() {
  impact.value = undefined
  dirty.value = editing.value = false
  showOriginal.value = false
  goal.value = ''
  locks.value.clear()
  reviews.value = []
  reorder.value = usingDraft.value = false
  initial.value = undefined
  cancelDay.value = candidate.value = history.value = undefined
  notice.value = ''
  if (!stale.value) issue.value = ''
}

// If a receipt arrives mid-read, repeat only the GET, never the write that preceded it.
async function readWeek(week?: string) {
  const selectedWeek = route.query.week
  const current = () => sameSession() && route.path === '/calendar' && route.query.week === selectedWeek
  while (current()) {
    const revision = flow.recordRevision
    const data = await api.load(week)
    if (!current()) return
    if (revision !== flow.recordRevision) continue
    loadedRevision.value = revision
    return data
  }
}

let latestLoad = 0
async function load(week?: string, afterRecord = false) {
  const request = ++latestLoad
  busy.value = true
  issue.value = ''
  try {
    const data = await readWeek(week)
    if (!data || request !== latestLoad) return
    invalid.value = false
    const keepView = afterRecord && cal.value?.week_start === data.week_start
    if (!keepView) clearState()
    cal.value = data
    if (!keepView && !readOnly.value) void working.load()
  } catch (err) {
    if (request !== latestLoad || !sameSession()) return
    issue.value = explain(err)
    invalid.value = true
  } finally {
    if (request === latestLoad) busy.value = false
  }
}

watch(() => route.query.week, week => {
  if (route.path === '/calendar') void load(typeof week === 'string' ? week : undefined)
}, { immediate: true })

watch([recordsChanged, busy, draftBusy, editing], () => {
  if (!recordsChanged.value || invalid.value || busy.value || draftBusy.value || !sameSession()) return
  if (editing.value || dirty.value || pendingPlan.value || route.path !== '/calendar') return
  void load(typeof route.query.week === 'string' ? route.query.week : undefined, true)
}, { flush: 'post' })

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

function restoreDraft() {
  if (!draft.value || !currentDraft.value || !canLeave() || stale.value) return
  const value = draft.value.content
  if (!['grid', 'daily', 'weekly', 'exception', 'copy'].includes(value.panel) ||
    !Array.isArray(value.daily) || value.daily.length !== 7 || !Array.isArray(value.grid?.slots) ||
    value.grid.slots.length > 336 || value.grid.slots.some(s => !s || !Number.isInteger(s.weekday) ||
      !Number.isInteger(s.start_min) || !Number.isInteger(s.end_min) ||
      s.weekday < 1 || s.weekday > 7 || s.start_min < 0 || s.end_min > 1440 || s.start_min >= s.end_min) ||
    (value.edit && !cal.value?.rule_items.some(r => r.id === value.edit?.id))) {
    issue.value = '无法读取这份作息草稿，请核对正式作息。'
    return
  }
  clearState()
  initial.value = value
  usingDraft.value = editing.value = true
}

function describeDraft(value: CalendarDraft) {
  if (value.panel === 'daily' && Array.isArray(value.daily)) {
    return '周一至周日预算（分钟） ' + value.daily.join(' / ')
  }
  if (value.panel === 'weekly') return '周预算 ' + value.weekly + ' 分钟'
  if (value.panel === 'copy') return '复制 ' + value.from + ' 起的一周'
  if (value.panel === 'exception') {
    const period = value.scope === 'future' ? ' 起每周' : value.scope === 'range' ? ' 至 ' + value.last : ''
    return value.first + period + (value.operation === 'cancel' ? ' 取消 ' : ' 增加 ') +
      clock(value.start) + '–' + clock(value.end)
  }
  if (Array.isArray(value.grid?.slots)) {
    return (value.grid.scope === 'once' ? '本周取消 ' : '每周固定 ') +
      (value.grid.slots.filter(Boolean).map(s =>
        days[s.weekday - 1] + ' ' + clock(s.start_min) + '–' + clock(s.end_min)).join('、') || '无时段')
  }
  return '草稿缺少可读取的作息设置。'
}

async function saveDraft(content: CalendarDraft) {
  if (!cal.value || !canSaveDraft.value) return
  if (await working.save(content, cal.value.input_revision)) {
    usingDraft.value = true
    dirty.value = false
    notice.value = '作息草稿已保存，正式作息未变。'
  }
}

async function discardDraft() {
  if (!window.confirm('删除已保存的作息草稿？正式作息不会改变。')) return
  if (await working.discard()) {
    clearState()
    notice.value = '已删除作息草稿。'
  }
}

function toggle(task: Entry) {
  const key = entryKey(task)
  if (locks.value.has(key)) locks.value.delete(key)
  else locks.value.add(key)
}

function fail(err: unknown) {
  if ([409, 412].includes(status(err) ?? 0)) invalid.value = true
  issue.value = explain(err)
}

async function preview(restore?: Plan) {
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  issue.value = ''
  try {
    const selected = cal.value.current?.items.filter(t => locks.value.has(entryKey(t))) ?? []
    const result = await api.preview(cal.value, {
      restore_from_id: restore?.id, reorder: reorder.value,
      lock_changes: selected.map(t => ({
        task_id: t.task_id, recommendation_id: t.recommendation_id, locked: !t.locked,
      })),
      adjustments: reviews.value.map(recommendation_id => ({ recommendation_id })),
    })
    if (!sameSession()) return
    if (result.status !== 'candidate') {
      invalid.value = true
      issue.value = '这份建议已经处理过，请重新核对本周计划。'
      return
    }
    showOriginal.value = false
    candidate.value = result
    notice.value = notice.value.startsWith('时间已保存') ? '时间已保存，周计划待确认。' : ''
    window.scrollTo(0, 0)
  } catch (err) {
    fail(err)
  } finally {
    busy.value = false
  }
}

async function inspectTime(change?: TimeChange, edit?: EditRef) {
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  issue.value = notice.value = ''
  try {
    const next = await api.previewTime(timeSelection(cal.value, change, edit,
      change && usingDraft.value ? working.source.value : undefined), edit?.etag)
    if (!sameSession()) return
    impact.value = next
    window.scrollTo(0, 0)
  } catch (err) { fail(err) }
  finally { busy.value = false }
}

async function confirmTime(showPlan: boolean) {
  if (!impact.value || busy.value || stale.value) return
  const submitted = impact.value
  busy.value = true
  issue.value = ''
  try {
    const updated = await api.confirmTime(submitted)
    if (!sameSession()) return
    if (submitted.selection.change?.source) working.reset()
    cal.value = updated
    clearState()
    notice.value = '时间已保存，现有计划与锁定安排保持不变。'
  } catch (err) {
    fail(err)
    if (!status(err) || status(err)! >= 500) issue.value = '保存结果暂时无法确认。请重试原操作或刷新核对。'
    return
  } finally { busy.value = false }
  if (showPlan && sameSession()) await preview()
}

async function save(change: TimeChange, edit?: EditRef) {
  if (previewFirst.value) return inspectTime(change, edit)
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  try {
    const updated = await api.save(cal.value, change, edit, usingDraft.value ? working.source.value : undefined)
    if (!sameSession()) return
    if (usingDraft.value) working.reset()
    cal.value = updated
    clearState()
    notice.value = '时间已保存。'
  } catch (err) {
    fail(err)
    return
  } finally {
    busy.value = false
  }
  if ((cal.value.active_tasks || cal.value.current) && sameSession()) await preview()
}

async function remove(edit: EditRef) {
  if (previewFirst.value) return inspectTime(undefined, edit)
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  try {
    await api.remove(edit)
    const updated = await readWeek(cal.value.week_start)
    if (!updated) return
    cal.value = updated
    clearState()
    notice.value = '时间已保存。'
  } catch (err) {
    fail(err)
    if (!status(err) || status(err) === 404) invalid.value = true
    return
  } finally {
    busy.value = false
  }
  if ((cal.value.active_tasks || cal.value.current) && sameSession()) await preview()
}

async function decide(decision: Decision) {
  if (!candidate.value || busy.value || stale.value) return
  const submitted = candidate.value
  busy.value = true
  issue.value = ''
  try {
    await api.decide(submitted, decision)
    if (!sameSession()) return
    const updated = await readWeek(submitted.week_start)
    if (!updated) return
    clearState()
    cal.value = updated
    notice.value = decision === 'confirm' ? '周计划已确认。' : '未采用建议，已保存的时间仍然有效。'
    window.scrollTo(0, 0)
  } catch (err) {
    fail(err)
    // Resolve an unknown outcome by reading the confirmed plan. Never submit another decision.
    if (!status(err) || status(err)! >= 500) {
      try {
        const updated = await readWeek(submitted.week_start)
        if (!updated) return
        const applied = updated.current?.id === submitted.id
        clearState()
        cal.value = updated
        notice.value = applied ? '已核对，周计划已确认。' : '未收到完整响应，已重新读取当前计划，请核对。'
      } catch {
        invalid.value = true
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
    <div class="calendar-heading">
      <h1 id="calendar-title">学习日历</h1>
      <div v-if="cal && !impact" class="calendar-switch" role="group" aria-label="日历模式">
        <button :aria-pressed="!editing" :disabled="busy" @click="editing && canLeave() && clearState()">学习计划</button>
        <button :aria-pressed="editing" :disabled="readOnly || busy || stale" @click="edit()">时间设置</button>
      </div>
    </div>
    <p v-if="cal && previewFirst && !editing && !candidate" class="calendar-hint">
      日历按需使用。可以先去<RouterLink class="study-link" to="/workspace">学习首页</RouterLink>，有空再安排。
      {{ cal.current ? '锁定的任务会保留原位置。' : '默认用 80% 的空闲时间安排任务，留出缓冲。' }}
    </p>
    <div v-if="cal && !editing" class="calendar-switch calendar-mode" role="group" aria-label="计划视图">
      <button :aria-pressed="!listView && !weekly" :disabled="weekly || busy" @click="listView = false">
        <CalendarDays :size="18" />周视图
      </button>
      <button :aria-pressed="listView || weekly" :disabled="busy" @click="listView = true">任务清单</button>
    </div>
    <div v-if="issue || (recordsChanged && (editing || pendingPlan) && !busy && !draftBusy)" class="week-warning" role="alert">
      {{ issue }}
      <span v-if="recordsChanged">学习记录已更新。{{ dirty && canSaveDraft ? '已保留编辑，可先保存作息草稿，再刷新核对。' : '请刷新核对后再继续。' }}</span>
      <button class="quiet" :disabled="busy || draftBusy" @click="refresh"><RefreshCw :size="15" />刷新核对</button>
    </div>
    <p v-if="notice && !candidate && !dirty" role="status" class="calendar-note"><Check :size="16" />{{ notice }}</p>
    <p v-if="!cal && busy" role="status">正在读取本周计划…</p>
    <template v-if="cal">
      <div v-if="draftError" role="alert" class="week-warning">
        {{ draftError }} <button class="quiet" :disabled="busy || draftBusy" @click="refresh">刷新核对草稿</button>
      </div>
      <div v-if="draft && !candidate && !impact" class="calendar-actions draft-note" :inert="draftBusy || busy">
        <details v-if="!currentDraft">
          <summary>正式内容已变化，展开对照旧作息草稿</summary>
          <p>{{ describeDraft(draft.content) }}</p>
          <p>请核对后按当前作息重新编辑。旧草稿不能直接提交。</p>
        </details>
        <span v-else>{{ usingDraft ? '正在编辑作息草稿' : '本周有作息草稿' }} · {{ new Date(draft.saved_at).toLocaleString('zh-CN') }}</span>
        <button v-if="currentDraft && !usingDraft" :disabled="stale" class="quiet" @click="restoreDraft">恢复作息草稿</button>
        <button class="quiet" :disabled="dirty || stale" @click="discardDraft">删除作息草稿</button>
      </div>
      <CalendarImpact v-if="impact" :proposal="impact" :busy="busy" :stale="stale"
        :can-plan="!!(cal.current || cal.active_tasks)" @back="impact = undefined"
        @cancel="clearState(); notice = '已取消，作息和周计划均未改变。'" @save="confirmTime" />
      <CalendarEditor v-if="editing" v-show="!impact" :preview-first="previewFirst" :key="initial ? 'draft' : 'new'" :cal="cal" :cancel-day="cancelDay"
        :busy="busy || draftBusy" :stale="stale" :initial="initial" :saved-version="draft?.version"
        :current-week="currentMonday === cal.week_start" @jump="jump"
        :can-save-draft="canSaveDraft" @draft="saveDraft" @remove="remove"
        @dirty="dirty = $event" @save="save" @discard="clearState"
        @stale="invalid = true; issue = '这条规则已变化，请刷新核对。'" />
      <p v-if="editing && dirty && !impact" role="status" class="calendar-note">
        作息修改尚未确认保存。关闭页面后只能找回已上传的草稿。
      </p>
      <template v-if="!editing">
        <div v-if="candidate" class="week-warning preview-banner" role="status">
          <AlertCircle :size="24" />
          <strong v-if="comparing">正在查看原计划，尚未采用调整建议。</strong>
          <strong v-else>{{ notice }}下方是{{ cal.current ? '重排' : '周计划' }}预览{{ cal.conflicts.length ? '，原计划仍有冲突。' : '。' }}</strong>
          <button v-if="cal.current" :disabled="busy" @click="showOriginal = !showOriginal">
            {{ comparing ? '返回重排预览' : '查看原计划' }}
          </button>
        </div>
        <div v-if="problems.length" class="week-warning" role="status">
          <strong><AlertCircle :size="17" />{{ candidate && !comparing ? '需要先处理冲突' : '原计划有冲突' }}</strong>
          <p v-for="msg in problems" :key="msg">{{ msg }}</p>
        </div>
        <div class="week-panel week-overview" :inert="busy">
          <div class="week-overview-head">
            <div class="week-nav">
              <h2>{{ cal.week_start.slice(0,4) }}年{{ shortDate(cal.week_start) }} – {{ shortDate(offsetDay(cal.week_start, 6)) }}</h2>
              <button class="quiet" aria-label="上一周" @click="jump(-1)"><ChevronLeft :size="18" /></button>
              <button class="quiet" aria-label="下一周" @click="jump(1)"><ChevronRight :size="18" /></button>
              <button v-if="currentMonday !== cal.week_start" class="back-week" @click="jump(0)">回本周</button>
            </div>
            <WeekMeter compact :preview="!!candidate && !comparing" :available="cal.available_min"
              :limit="cal.cap_min" :scheduled="displayed?.scheduled_min" />
          </div>
          <div v-if="!candidate && labels.size > 1" class="week-context">
            <span v-if="goal">只筛选任务，本周预算和重排仍包含全部目标。</span>
            <span v-else-if="showProgress">每个目标单独勾选。共享任务只排一次。</span>
            <label class="calendar-filter">
              <select v-model="goal" aria-label="按目标筛选任务">
                <option value="">全部目标</option>
                <option v-for="[id,title] in labels" :key="id" :value="id">{{ title }}</option>
              </select>
            </label>
          </div>
          <WeekSchedule :key="displayed?.id ?? cal.week_start" :cal="cal" :plan="displayed" :entries="visible"
            :progress="progress" :labels="labels" :goal="goal" :show-progress="showProgress"
            :list="listView || weekly" :locks="locks" :readonly="readOnly || stale || comparing"
            @cancel="edit" @edit="edit()" @toggle="toggle" />
          <div class="week-context">
            <span v-if="readOnly" class="badge">已过去 · 只读</span>
            <span v-else-if="(!candidate || comparing) && cal.current">当前计划 · 第 {{ cal.current.version_no }} 版</span>
            <span v-if="cal.sample_clock">
              双目标示例 · 固定在 {{ shortDate(cal.today) }}
              <!-- Other weeks clamp now_min to the week boundary, losing the time of day. -->
              <template v-if="currentMonday === cal.week_start">{{ ' ' + clock(cal.now_min % 1440) }}</template>
            </span>
            <span v-if="!weekly && !listView">点选日期查看当天安排，卡片标注预计用时。</span>
            <span v-if="showProgress && readOnly && displayed">过去的安排只显示原计划，未留存每个目标当时的勾选状态。</span>
          </div>
        </div>
        <div v-if="(!comparing && (candidate || !readOnly)) || backlog.length" class="week-columns" :inert="busy">
          <section v-if="candidate && !comparing" class="week-panel week-changes">
            <div class="change-summary">
              <h2>调整建议</h2>
              <p v-if="!candidate.items.length">这周没有可安排的任务。</p>
              <p v-else>
                <template v-if="moved.length">移动 {{ moved.length }} 项，</template>
                已安排 {{ candidate.items.length - backlog.length }} 项，待安排 {{ backlog.length }} 项。
              </p>
            </div>
            <div v-for="item in moved" :key="entryKey(item)" class="change-row">
              <b>{{ item.title }}</b>
              <span>{{ position(item, true) }}</span><MoveRight :size="20" /><strong>{{ position(item) }}</strong>
            </div>
            <div v-for="item in added" :key="entryKey(item)" class="change-row">
              <b>{{ item.title }}</b>
              <span>新增</span><MoveRight :size="20" /><strong>{{ position(item) }}</strong>
            </div>
            <p v-for="item in removed" :key="entryKey(item)" class="cut-label">
              {{ item.title }}（原{{ position(item) }}）已停止或不再适用，确认后移出计划。
            </p>
            <details v-if="candidate.items.some(t => t.change !== 'unplaced')" class="change-reasons">
              <summary>{{ candidate.source }} · {{ modeName[candidate.mode] }} · 查看安排依据</summary>
              <template v-for="t in candidate.items" :key="entryKey(t)">
                <p v-if="t.change !== 'unplaced'">{{ t.title }} · {{ t.reason }} {{ t.deadline_impact }}</p>
              </template>
            </details>
          </section>
          <section v-else-if="!readOnly && !comparing" class="week-panel decisions">
            <h2>{{ cal.current ? '调整本周计划' : '安排这一周' }}</h2>
            <p class="calendar-hint">{{ cal.current ? cal.current.source + ' · ' + modeName[cal.current.mode] : '设置时间后先预览，确认后才会生效。' }}</p>
            <label v-if="cal.current" class="calendar-check">
              <input v-model="reorder" type="checkbox" :disabled="stale" />按当前优先级重排可移动项
            </label>
            <p v-if="locks.size" role="status">待调整 {{ locks.size }} 项锁定，预览并确认后生效。</p>
            <template v-if="cal.reviews.length">
              <h3>可选补学</h3>
              <label v-for="item in cal.reviews" :key="item.recommendation_id" class="calendar-check">
                <input v-model="reviews" type="checkbox" :value="item.recommendation_id" :disabled="stale" />
                {{ item.title }} · {{ item.estimated_min }} 分钟
              </label>
            </template>
            <div class="calendar-actions">
              <button v-if="cal.current || ((cal.active_tasks || cal.reviews.length) && cal.rule_items.length)"
                class="primary" :disabled="stale" @click="preview()">
                {{ cal.current ? '重新预览' : '预览周计划' }}
              </button>
              <button class="secondary" :disabled="stale" @click="edit()">
                {{ cal.rule_items.length ? '调整可用时间' : '设置每周时间' }}
              </button>
            </div>
          </section>
          <section v-if="backlog.length" class="week-panel backlog" aria-label="待安排任务">
            <h2>待安排 {{ backlog.length }} 项</h2>
            <article v-for="task in backlog" :key="entryKey(task)">
              <h3>{{ task.title }} · {{ task.minutes ? task.minutes + ' 分钟' : '待补估时' }}</h3>
              <p>{{ task.reason }}</p>
              <p v-if="task.deadline_impact">{{ task.deadline_impact }}</p>
              <CalendarProgress v-if="showProgress && progress[entryKey(task)]" :task="progress[entryKey(task)]"
                :goal="goal" :labels="labels" :review="!!task.recommendation_id" />
              <p v-else>{{ task.goal_titles.join(' · ') }}
                <span v-if="candidate && !comparing && (task.old_day || task.old_list_order)">（原{{ position(task, true) }}）</span>
              </p>
            </article>
            <details v-if="cal.slots.length">
              <summary>查看本周可用时段</summary>
              <p>包含已排任务占用的时间。</p>
              <p v-for="s in cal.slots" :key="s.weekday + '-' + s.start_min">
                {{ days[s.weekday - 1] }} {{ clock(s.start_min) }}–{{ clock(s.end_min) }}
              </p>
            </details>
            <p v-else>可以调整可用时间，或在下周重新安排。</p>
          </section>
        </div>
        <div v-if="candidate && !comparing" class="week-decision" :inert="busy">
          <p v-if="candidate.conflicts.length">请先调整可用时间或解除相应锁定，再重新预览。</p>
          <p v-else-if="cal.current && cal.conflicts.length">保留原计划时，原有冲突仍会显示。</p>
          <p v-else>确认后才会{{ cal.current ? '替换原计划。' : '生效。' }}</p>
          <button class="secondary" :disabled="stale" @click="decide('reject')">
            {{ cal.current ? '保留原计划' : '暂不采用' }}
          </button>
          <button class="primary" :disabled="stale || !!candidate.conflicts.length || (!candidate.items.length && !cal.current)"
            @click="decide('confirm')">确认周计划</button>
        </div>
        <div v-if="cal.current && !candidate" class="week-history" :inert="busy">
          <button :disabled="stale" :aria-expanded="!!history" class="quiet" @click="versions">
            <History :size="16" />{{ history ? '收起历史' : '查看历史版本' }}
          </button>
          <div v-if="history" class="week-panel">
            <p v-if="!history.length">本周还没有历史版本。</p>
            <details v-for="p in history" :key="p.id">
              <summary>第 {{ p.version_no }} 版 · {{ p.scheduled_min }} 分钟</summary>
              <p>{{ p.source }} · {{ modeName[p.mode] }}</p>
              <p v-if="showProgress">以下是当时的计划。没有留存各目标当时的勾选状态。</p>
              <p v-for="e in p.items" :key="entryKey(e)">
                {{ e.title }} · {{ position(e) }}{{ e.locked ? ' · 已锁定' : '' }}
                <template v-if="showProgress">
                  <span v-if="e.minutes"> · 计划 {{ e.minutes }} 分钟</span>
                  <span v-if="e.goal_titles.length"> · {{ e.goal_titles.join(' · ') }}</span>
                </template>
                <br /><span v-if="e.change === 'moved' || (e.change === 'unplaced' && (e.old_day || e.old_list_order))">原{{ position(e, true) }} · </span>
                {{ e.reason }} {{ e.deadline_impact }}
              </p>
              <button v-if="!readOnly" class="secondary" :disabled="stale || modified"
                @click="preview(p)">预览恢复第 {{ p.version_no }} 版</button>
              <p v-if="!readOnly">依据最新完成记录、锁定与作息重新核对，确认后生成新版本。</p>
            </details>
          </div>
        </div>
      </template>
    </template>
  </section>
</template>
