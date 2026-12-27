<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { AlertCircle, Check, ChevronLeft, ChevronRight, History, RefreshCw, Settings2 } from '@lucide/vue'
import { explain, status } from './api'
import { useAccount } from './store'
import { calendarApi, clock, days, entryKey, modeName, offsetDay, position, shortDate, weekday,
  type Calendar, type CalendarDraft, type Decision, type EditRef, type Entry, type Plan, type TimeChange } from './calendar'
import { useWorkingDraft } from './journalDraft'
import CalendarEditor from './CalendarEditor.vue'
import WeekMeter from './WeekMeter.vue'
import WeekSchedule from './WeekSchedule.vue'
import './calendar.css'

const account = useAccount()
const token = account.session!.csrf_token
const api = calendarApi(token)
const route = useRoute()
const router = useRouter()
const cal = ref<Calendar>()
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
const stale = ref(false)
const issue = ref('')
const notice = ref('')
const displayed = computed(() => candidate.value ?? cal.value?.current)
const readOnly = computed(() => !cal.value || offsetDay(cal.value.week_start, 6) < cal.value.today)
const needsChange = computed(() => candidate.value?.items.filter(t => t.change === 'moved').length ?? 0)
const waiting = computed(() => candidate.value?.items.filter(t => t.change === 'unplaced').length ?? 0)
const removed = computed(() => {
  if (!candidate.value || !cal.value?.current) return []
  const included = new Set(candidate.value.items.map(entryKey))
  return cal.value.current.items.filter(item => item.change !== 'unplaced' && !included.has(entryKey(item)))
})
const problems = computed(() => candidate.value?.conflicts ?? cal.value?.conflicts ?? [])
const currentMonday = computed(() => cal.value && offsetDay(cal.value.today, -weekday(cal.value.today)))
const sameSession = () => account.session?.csrf_token === token
const canLeave = () => !sameSession() || (!busy.value && !(editing.value && draftBusy.value) &&
  (!dirty.value || window.confirm('还没有保存时间，确定放弃这次编辑吗？')))
function beforeClose(event: BeforeUnloadEvent) {
  if (sameSession() && (dirty.value || (editing.value && draftBusy.value))) {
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
  dirty.value = editing.value = false
  locks.value.clear()
  reviews.value = []
  reorder.value = usingDraft.value = false
  initial.value = undefined
  cancelDay.value = candidate.value = history.value = undefined
  notice.value = ''
  if (!stale.value) issue.value = ''
}

async function load(week?: string) {
  busy.value = true
  issue.value = ''
  try {
    const data = await api.load(week)
    if (!sameSession()) return
    stale.value = false
    clearState()
    cal.value = data
    if (!readOnly.value) void working.load()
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
  if (!cal.value || stale.value || draftConflict.value || (draft.value && !usingDraft.value)) return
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
  if ([409, 412].includes(status(err) ?? 0)) stale.value = true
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

async function save(change: TimeChange, edit?: EditRef) {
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
  if (!cal.value || busy.value || stale.value) return
  busy.value = true
  try {
    await api.remove(edit)
    const updated = await api.load(cal.value.week_start)
    if (!sameSession()) return
    cal.value = updated
    clearState()
    notice.value = '时间已保存。'
  } catch (err) {
    fail(err)
    if (!status(err) || status(err) === 404) stale.value = true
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
    <p v-if="editing && dirty" role="status" class="calendar-note">
      作息修改尚未确认保存。关闭页面后只能找回已上传的草稿。
    </p>
    <p v-else-if="notice" role="status" class="calendar-note"><Check :size="16" />{{ notice }}</p>
    <p v-if="!cal && busy" role="status">正在读取本周计划…</p>
    <template v-if="cal">
      <div v-if="draftError" role="alert" class="week-warning">
        {{ draftError }} <button class="quiet" :disabled="busy || draftBusy" @click="refresh">刷新核对草稿</button>
      </div>
      <div v-if="draft && !candidate" class="calendar-actions draft-note" :inert="draftBusy || busy">
        <details v-if="!currentDraft">
          <summary>正式内容已变化，展开对照旧作息草稿</summary>
          <p>{{ describeDraft(draft.content) }}</p>
          <p>请核对后按当前作息重新编辑。旧草稿不能直接提交。</p>
        </details>
        <span v-else>{{ usingDraft ? '正在编辑作息草稿' : '本周有作息草稿' }} · {{ new Date(draft.saved_at).toLocaleString('zh-CN') }}</span>
        <button v-if="currentDraft && !usingDraft" :disabled="stale" class="quiet" @click="restoreDraft">恢复作息草稿</button>
        <button class="quiet" :disabled="dirty || stale" @click="discardDraft">删除作息草稿</button>
      </div>
      <CalendarEditor v-if="editing" :key="initial ? 'draft' : 'new'" :cal="cal" :cancel-day="cancelDay"
        :busy="busy || draftBusy" :stale="stale" :initial="initial" :saved-version="draft?.version"
        :can-save-draft="!draftConflict && (!draft || usingDraft)" @draft="saveDraft" @remove="remove"
        @dirty="dirty = $event" @save="save" @discard="clearState"
        @stale="stale = true; issue = '这条规则已变化，请刷新核对。'" />
      <template v-else>
        <div v-if="problems.length" class="week-warning" role="status">
          <strong><AlertCircle :size="17" />{{ candidate ? '需要先处理冲突' : '原计划有冲突' }}</strong>
          <p v-for="msg in problems" :key="msg">{{ msg }}</p>
        </div>
        <div class="week-layout" :inert="busy">
          <WeekSchedule :key="displayed?.id ?? cal.week_start" :cal="cal" :plan="displayed" :locks="locks"
            :readonly="readOnly || stale" @cancel="edit" @edit="edit()" @toggle="toggle" />
          <aside class="week-sidebar">
            <WeekMeter :available="cal.available_min" :scheduled="displayed?.scheduled_min" />
            <section v-if="candidate" class="week-panel decisions">
              <p class="caption">待确认 · 预览</p>
              <h2>调整建议</h2>
              <p>{{ candidate.source }} · {{ modeName[candidate.mode] }}</p>
              <p v-if="!candidate.items.length">这周没有可安排的任务。</p>
              <p v-else>
                <template v-if="needsChange">移动 {{ needsChange }} 项，</template>
                已安排 {{ candidate.items.length - waiting }} 项，待安排 {{ waiting }} 项。
              </p>
              <p v-if="candidate.conflicts.length">可保留原计划，再调整可用时间或解除相应锁定。</p>
              <p v-else-if="candidate.items.length">确认后才会{{ cal.current ? '替换原计划。' : '生效。' }}</p>
              <p v-for="item in removed" :key="entryKey(item)" class="cut-label">
                {{ item.title }}（原{{ position(item) }}）已停止或不再适用，确认后移出计划。
              </p>
              <button class="primary" :disabled="stale || !!candidate.conflicts.length || (!candidate.items.length && !cal.current)" @click="decide('confirm')">
                <Check :size="18" />确认周计划
              </button>
              <button class="quiet" :disabled="stale" @click="decide('reject')">
                {{ cal.current ? '保留原计划' : '暂不采用' }}
              </button>
            </section>
            <section v-else-if="!readOnly" class="week-panel decisions">
              <h2>{{ cal.current ? '安排有变化？' : '安排这一周' }}</h2>
              <p>调整时间后，先看看哪些任务会移动。你可以保留原计划。</p>
              <p v-if="cal.current" class="calendar-hint">{{ cal.current.source }} · {{ modeName[cal.current.mode] }}</p>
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
              <button v-if="cal.current || ((cal.active_tasks || cal.reviews.length) && cal.rule_items.length)"
                class="primary" :disabled="stale" @click="preview()">
                {{ cal.current ? '重新预览' : '预览周计划' }}
              </button>
              <button class="secondary" :disabled="stale" @click="edit()">
                <Settings2 :size="16" />{{ cal.rule_items.length ? '调整可用时间' : '设置每周时间' }}
              </button>
            </section>
            <button v-if="cal.current && !candidate" :disabled="stale" :aria-expanded="!!history" class="quiet" @click="versions">
              <History :size="16" />{{ history ? '收起历史' : '查看历史版本' }}
            </button>
            <div v-if="history && !candidate" class="week-panel week-history">
              <p v-if="!history.length">本周还没有历史版本。</p>
              <details v-for="p in history" :key="p.id">
                <summary>第 {{ p.version_no }} 版 · {{ p.scheduled_min }} 分钟</summary>
                <p>{{ p.source }} · {{ modeName[p.mode] }}</p>
                <p v-for="e in p.items" :key="entryKey(e)">
                  {{ e.title }} · {{ position(e) }}{{ e.locked ? ' · 已锁定' : '' }}
                  <br /><span v-if="e.change === 'moved' || (e.change === 'unplaced' && (e.old_day || e.old_list_order))">原{{ position(e, true) }} · </span>
                  {{ e.reason }} {{ e.deadline_impact }}
                </p>
                <button v-if="!readOnly" class="secondary" :disabled="stale || modified"
                  @click="preview(p)">预览恢复第 {{ p.version_no }} 版</button>
                <p v-if="!readOnly">依据最新完成记录、锁定与作息重新核对，确认后生成新版本。</p>
              </details>
            </div>
          </aside>
        </div>
      </template>
    </template>
  </section>
</template>
