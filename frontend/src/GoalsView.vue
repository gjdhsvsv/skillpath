<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ArrowDown, ArrowUp, ChevronDown, Pencil, Plus } from '@lucide/vue'
import { explain } from './api'
import { requestWriter, type Goal, type GoalState } from './learning'
import { canExitPending, canVisitRoute, confirmExit } from './goalActions'
import { kinds, levels, read, stateNames, type Graph, type Level, type TopicDetail } from './progress'
import { useAccount } from './store'
import { isPilotReadOnly } from './pilot'
import { useStudy } from './study'
import GoalCard from './GoalCard.vue'
import GoalReuse from './GoalReuse.vue'
import GoalTabs from './GoalTabs.vue'
import LessonEntry from './LessonEntry.vue'
import { contextualTitle } from './lessonContent'
import './goals.css'

type Task = { id: string; node_id?: string | null; title: string; topic_id: string | null; level: Level | null; state: string; ordinal: number; stage: number | null; skipped: boolean; needs_review: boolean; task_needs_review: boolean; uses: number }
type Progress = {
  goal: Goal; total: number; completed: number; tasks: Task[]; achieved_at: string | null
  outcomes: {id: string; title: string; origin: string}[]
  difficulties: {id: string; description: string; category: string}[]
}
const account = useAccount()
const readOnly = computed(() => isPilotReadOnly(account.session?.learning_mode))
const lessons = computed(() => readOnly.value || account.session?.learning_mode?.features?.includes('lesson_v2'))
const titleOf = (t: { topic_id?: string | null; title: string }) =>
  lessons.value ? contextualTitle(goal.value?.template_id, t.topic_id || '', t.title) : t.title
const facts = computed(() => !!account.session?.learning_mode?.member)
const independent = computed(() => account.session?.learning_mode?.features?.includes('s6_extension'))
const flow = useStudy()
const route = useRoute()
const router = useRouter()
const write = requestWriter(account.session!.csrf_token)
const goals = ref<Goal[]>([])
const param = (key:string) => typeof route.query[key] === 'string' ? route.query[key] as string : ''
const requested = computed(() => param('id') || param('goal_id'))
const history = computed(() => readOnly.value || account.session?.learning_mode?.features?.includes('s5_history'))
const labels = { active: '正在学习', pending: '规划中', paused: '已暂停', completed: '已完成', archived: '已归档' }
const groups = computed(() => (Object.keys(labels) as GoalState[]).map(state => ({
  state, label: labels[state], items: goals.value.filter(g => g.state === state),
})).filter(group => group.items.length))
const opened = ref(new Set<GoalState>(['active']))
function toggle(state: GoalState) {
  if (opened.value.has(state)) opened.value.delete(state)
  else opened.value.add(state)
}
const detail = ref<Progress>()
const upcoming = computed(() => detail.value?.tasks.find(t => !t.skipped && (t.state !== 'completed' || t.task_needs_review)))
const goal = computed(() => detail.value?.goal)
const editing = ref<Goal>()
const busy = ref(false)
const error = ref('')
const message = ref('')
const ready = ref(false)
const adding = ref(false)
const available = ref<Graph['nodes']>([])
const topic = ref('')
const item = ref('')
const chapters = ref<TopicDetail['materials']>([])
const count = computed(() => goals.value.filter(g => g.state === 'active').length)
const routeReady = computed(() => !!goal.value && (canVisitRoute(goal.value) ||
  (goal.value.state === 'pending' && (readOnly.value || account.session?.learning_mode?.features?.includes('discovery_v2')))))
const pendingExit = computed(() => canExitPending(goal.value?.state, account.session?.learning_mode))
const withoutRoute = computed(() => goal.value?.has_route === false && !detail.value?.tasks.length
  && ['completed', 'archived'].includes(goal.value.state))
let sequence = 0
function path(key: string) { return '/goals/' + key }

async function load(id = requested.value) {
  if (id !== requested.value) return
  const seq = ++sequence
  const next = await read<Goal[]>('/goals')
  if (seq !== sequence) return
  const key = next.find(g => g.id === id)?.id
  const current = key ? await read<Progress>(path(key) + '/progress') : undefined
  if (seq !== sequence) return
  goals.value = next
  detail.value = current
  editing.value = undefined
  adding.value = false
  ready.value = true
  if (!id && route.hash) {
    const previous = next.find(g => route.hash === '#goal-' + g.id)
    if (!previous) return
    opened.value.add(previous.state)
    await nextTick()
    document.getElementById('goal-' + previous.id)?.focus()
  }
}

async function run(job: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try { await job() } catch (e) { error.value = explain(e) }
  finally { busy.value = false }
}
function mayLeave() {
  return !editing.value || JSON.stringify(editing.value) === JSON.stringify(goal.value)
    || window.confirm('目标修改还未保存。确认放弃修改并离开？')
}
onBeforeRouteUpdate(to => to.query.id === route.query.id || mayLeave())
onBeforeRouteLeave(to => !account.session || to.path === '/login' || mayLeave())
watch(requested, async id => {
  ready.value = false
  detail.value = editing.value = undefined
  adding.value = false
  topic.value = item.value = ''
  available.value = []
  chapters.value = []
  error.value = message.value = ''
  try { await load(id) } catch (e) { if (id === requested.value) error.value = explain(e) }
}, { immediate: true })

async function update(change?: object, action?: string) {
  const target = goal.value!
  const url = path(target.id)
  const tag = '"' + target.id + '.' + target.version + '"'
  const response = change
    ? await write<{ impact: string }>('patch', url, change, tag)
    : await write<{ impact: string }>('post', url + '/transitions', {
      version: target.version, action, outcome_ids: action === 'complete' && !lessons.value && target.state !== 'pending' ? detail.value?.outcomes.map(o => o.id) : [],
    })
  message.value = response.data.data.impact
  await load(target.id)
  await account.revalidate(true)
}

function save() {
  const { title, criteria, priority, deadline, experience } = editing.value!
  void run(() => update({ title, criteria, priority, deadline: deadline || null, experience }))
}
function pendingFeedback() {
  return detail.value?.tasks.some(t => t.id === flow.active?.task_id) && flow.focusFeedback()
}
function decide(action: string) {
  if (pendingFeedback() || !mayLeave()) return
  if (goal.value?.state === 'pending' && !pendingExit.value) return
  if (!confirmExit(action, pendingExit.value, message => window.confirm(message))) return
  void run(() => update(undefined, action))
}

function removeGoal() {
  if (pendingFeedback()) return
  const target = goal.value!
  void run(async () => {
    const info = await read<{ impact: string; retention_days: number; version: number; etag: string; counts: { shared_tasks: number } }>(
      '/deletion-impact', { kind:'goal', id: target.id })
    if (info.version !== target.version) { error.value = '目标已更新，请刷新核对。'; return }
    if (!window.confirm(info.impact + '\n共用任务 ' + info.counts.shared_tasks + ' 项。确认将「' + target.title + '」移入回收站 ' + info.retention_days + ' 天？')) return
    await write('delete', path(target.id), undefined, info.etag)
    editing.value = undefined
    if (route.query.id === target.id) await router.replace('/goals')
    message.value = '目标已移入回收站。'
    await account.revalidate(true)
  })
}

function editTask(action: string, row?: Task, ordinal?: number) {
  if (row && row.id === flow.active?.task_id && ['skip', 'remove'].includes(action) && flow.focusFeedback()) return
  if (!mayLeave()) return
  const target = goal.value!
  if (action === 'remove' && !window.confirm('只从这条路线移除「' + row!.title + '」？学习记录和其他目标中的引用会保留。')) return
  void run(async () => {
    await write('post', path(target.id) + '/tasks', { version: target.version, action, task_id: row?.id, ordinal,
      ...(action === 'add' ? { topic_id: topic.value, item_id: item.value } : {}) })
    message.value = '路线已更新。请重新预览周计划，原安排保留到你确认。'
    await load(target.id)
    await account.revalidate(true)
  })
}
async function toggleAdd() {
  adding.value = !adding.value
  if (!adding.value) return
  topic.value = item.value = ''
  chapters.value = []
  const seq = sequence
  await run(async () => {
    const graph = await read<Graph>('/knowledge/graph', { domain_id: goal.value?.domain_id })
    if (seq !== sequence) return
    available.value = graph.nodes.filter(n => !detail.value?.tasks.some(t => t.topic_id === n.id))
  })
}
function chooseTopic() {
  item.value = ''
  chapters.value = []
  const seq = sequence
  if (topic.value) void run(async () => {
    const node = await read<TopicDetail>('/knowledge/topics/' + topic.value, { for_goal_id: goal.value?.id })
    if (seq !== sequence) return
    chapters.value = node.materials
    item.value = chapters.value[0]?.item_id ?? ''
  })
}
</script>

<template>
  <section class="goals-page">
    <div v-if="error" class="study-alert" role="alert">{{ error }}
      <button class="quiet" @click="run(() => load())">刷新核对</button>
    </div>
    <p v-if="message" role="status" class="study-banner">{{ message }}
      <RouterLink v-if="!withoutRoute" to="/calendar" class="study-link">核对周计划</RouterLink>
    </p>
    <p v-if="!ready && !error" role="status">正在读取学习目标…</p>
    <template v-if="ready && !requested">
      <div class="goal-line goals-heading">
        <div><h1>全部目标</h1><p>学习中 {{ count }} · 共 {{ goals.length }} 个目标</p></div>
        <RouterLink v-if="!readOnly" class="primary create" to="/goals/new"><Plus :size="17" />新建学习目标</RouterLink>
      </div>
      <p v-if="!goals.length" class="goal-sheet">还没有目标。可以直接选择月报预设，或手填想学的内容。</p>
      <section v-for="group in groups" :key="group.state" class="goal-group">
        <h2>
          <button :aria-expanded="opened.has(group.state)" :aria-controls="'group-' + group.state" @click="toggle(group.state)">
            <ChevronDown :size="20" />{{ group.label }} <small>{{ group.items.length }}</small>
          </button>
        </h2>
        <div :id="'group-' + group.state" v-show="opened.has(group.state)" class="goal-cards">
          <template v-if="opened.has(group.state)">
            <GoalCard v-for="g in group.items" :key="g.id" :goal="g" />
          </template>
        </div>
      </section>
      <RouterLink to="/privacy?tab=bin" class="goal-text goal-bin">查看回收站</RouterLink>
    </template>
    <template v-else-if="ready && goal && detail">
      <div :inert="busy" class="goal-overview">
        <GoalTabs :goal-id="goal.id" :goal="goal" :goals="goals" active="overview" />
        <LessonEntry v-if="routeReady && goal.state !== 'pending' && lessons"
          :key="goal.id + ':' + goal.version" :goal-id="goal.id" :read-only="readOnly" />
        <div class="overview-grid">
          <div class="overview-column">
            <section class="goal-sheet overview-intro">
              <div class="goal-line">
                <span class="goal-kind">{{ stateNames[goal.state] }}</span>
                <small>学习中 {{ count }} · 共 {{ goals.length }} 个目标</small>
              </div>
              <div class="guide-line">
                <strong>{{ kinds[goal.kind] }}型 · 优先级 {{ goal.priority }}</strong>
                <span v-if="goal.deadline && !withoutRoute">计划于 {{ goal.deadline }} 前完成</span>
              </div>
              <p v-if="goal.experience" class="guide-note">本人填写的基础 · {{ goal.experience }}</p>
              <p v-if="detail.achieved_at">本人确认达成于 {{ new Date(detail.achieved_at).toLocaleDateString() }}</p>
              <p v-else-if="withoutRoute">已归档，未标记达成。</p>
              <p v-else-if="upcoming && goal.state === 'active' && !lessons">
                {{ upcoming.stage ? '第 ' + upcoming.stage + ' 阶段 · ' : '' }}{{ upcoming.task_needs_review ? '待复核' : '下一步' }}　{{ upcoming.title }}
              </p>
              <div class="guide-line">
                <template v-if="history">
                  <RouterLink class="goal-text" :to="{path:'/search',query:{goal_id:goal.id}}">检索这个目标</RouterLink>
                  <RouterLink class="goal-text" :to="{path:'/history',query:{goal_id:goal.id}}">查看学习经历</RouterLink>
                </template>
                <RouterLink v-if="routeReady" class="secondary" :to="path(goal.id)">{{ goal.state === 'pending' ? readOnly ? '查看待规划目标' : '继续选材' : '查看路线' }}</RouterLink>
                <button v-if="!readOnly && !editing && !['completed','archived'].includes(goal.state)" class="goal-text" @click="editing={...goal}"><Pencil :size="16" />编辑目标</button>
              </div>
              <form v-if="editing" class="guide-form" @submit.prevent="save">
                <label>学习目标<input v-model.trim="editing.title" maxlength="200" required /></label>
                <label>完成条件<textarea v-model.trim="editing.criteria" maxlength="1000" rows="2" required></textarea></label>
                <label>已有基础<textarea v-model="editing.experience" rows="2" maxlength="400"></textarea></label>
                <div class="guide-line">
                  <label>优先级<select v-model="editing.priority"><option v-for="v in [5,4,3,2,1]" :key="v" :value="v">{{ v }}</option></select></label>
                  <label>目标日期<input v-model="editing.deadline" type="date" /></label>
                </div>
                <div class="guide-line"><button class="primary" :disabled="readOnly">保存修改</button><button type="button" class="quiet" @click="editing=undefined">取消</button></div>
              </form>
            </section>
            <GoalReuse v-if="facts && ['completed','archived'].includes(goal.state)" :key="goal.id + '.' + goal.version"
              :goal-id="goal.id" :use-id="param('reuse')" :outcome-id="param('outcome')" @changed="run(() => load())" />
            <section v-if="!withoutRoute && !(pendingExit && !detail.tasks.length)" class="goal-sheet overview-tasks">
              <h3>练习与知识依据 · 已完成 {{ detail.completed }} / {{ detail.total }}</h3>
              <p class="guide-note">{{ facts ? '各目标独立记录完成状态，学习用时只统计一次。' : '练习完成和知识掌握分开记录。' }}只在本目标内调整，若影响前置关系，系统会提示。</p>
              <ol class="guide-rows">
                <li v-for="(t,i) in detail.tasks" :key="t.id">
                  <div>
                    <RouterLink v-if="t.topic_id" class="study-link" :to="{ path: '/knowledge', query: { topic_id: t.topic_id, goal_id: goal.id } }">{{ titleOf(t) }}</RouterLink>
                    <strong v-else>{{ titleOf(t) }}</strong>
                    <small>{{ t.skipped ? '已跳过' : t.task_needs_review ? '完成依据待复核' : t.state === 'completed' ? '已完成' : '待练习' }}<template v-if="!facts"> · {{ t.level ? levels[t.level] : '暂无自评' }}{{ t.needs_review ? ' · 知识判断待复核' : '' }}</template>{{ t.uses > 1 ? ' · 共用' : '' }}</small>
                    <RouterLink v-if="t.task_needs_review && facts && t.node_id && !t.skipped" class="study-link"
                      :to="{ path: path(goal.id), query: { review_node: t.node_id } }">复核完成依据</RouterLink>
                    <RouterLink v-else-if="t.task_needs_review && !t.node_id" class="study-link" to="/privacy?tab=bin">复核完成依据</RouterLink>
                  </div>
                  <div v-if="!readOnly && t.state !== 'completed' && goal.state === 'active'" class="guide-line">
                    <button v-if="i && detail.tasks[i-1].stage === t.stage" class="quiet" :aria-label="'上移' + titleOf(t)" @click="editTask('move',t,detail.tasks[i-1].ordinal)"><ArrowUp :size="16" /></button>
                    <button v-if="detail.tasks[i+1]?.stage === t.stage" class="quiet" :aria-label="'下移' + titleOf(t)" @click="editTask('move',t,detail.tasks[i+1].ordinal)"><ArrowDown :size="16" /></button>
                    <button class="study-link" @click="editTask(t.skipped ? 'restore' : 'skip',t)">{{ t.skipped ? '恢复练习' : '跳过' }}</button>
                    <button class="quiet" @click="editTask('remove',t)">移除</button>
                  </div>
                    <button v-else-if="goal.state === 'active' && independent && t.node_id && !t.skipped"
                      class="study-link" @click="editTask('skip', t)">跳过</button>
                    <button v-else-if="!readOnly && goal.state === 'active' && t.skipped && !t.task_needs_review"
                    class="study-link" @click="editTask('restore', t)">恢复已完成的练习</button>
                </li>
              </ol>
              <button v-if="!readOnly && routeReady && goal.state==='active'" class="secondary" @click="toggleAdd">{{ adding ? '收起' : '补充练习' }}</button>
              <form v-if="adding && !readOnly" class="guide-form" @submit.prevent="editTask('add')">
                <label>知识点<select v-model="topic" required @change="chooseTopic"><option value="">请选择</option><option v-for="n in available" :key="n.id" :value="n.id">{{ n.name }}</option></select></label>
                <label v-if="chapters.length">章节<select v-model="item" required><option v-for="ch in chapters" :key="ch.item_id" :value="ch.item_id">{{ ch.resource_title }} · {{ ch.title }}</option></select></label>
                <p v-else-if="topic" class="guide-note">缺少合格的章节，可以先从资源库导入。</p>
                <button class="primary" :disabled="!item">加入路线</button>
              </form>
            </section>
          </div>
          <div class="overview-column">
            <section class="goal-sheet overview-evidence">
              <h3>学习成果 · {{ detail.outcomes.length }}</h3>
              <p v-for="o in detail.outcomes" :key="o.id">{{ o.title }} · {{ o.origin === 'self' ? '本人自述' : '可核对来源' }}</p>
              <RouterLink class="study-link" :to="{path:'/outcomes',query:{goal_id:goal.id}}">查看或记录成果</RouterLink>
              <h3>未解决的困难 · {{ detail.difficulties.length }}</h3>
              <p v-for="d in detail.difficulties" :key="d.id">{{ d.description }}</p>
            </section>
            <section class="goal-sheet overview-management">
              <h3>管理目标</h3>
              <p v-if="readOnly" class="guide-note">已暂停目标编辑，已有内容仍可查看。</p>
              <p v-else-if="pendingExit" class="guide-note">你可以直接标记达成，或把目标归档。两种操作都不会创建路线或日程。</p>
              <p v-else-if="withoutRoute" class="guide-note">这个目标没有创建学习路线，已有的内容仍可查看。</p>
              <p v-else class="guide-note">暂停后停止为这个目标新增安排，共用练习仍可继续。恢复时请核对可用时间。归档不会自动记为达成。</p>
              <div class="guide-line">
                <template v-if="!readOnly">
                  <button v-if="goal.state==='active'" class="secondary" @click="decide('pause')">暂停目标</button>
                  <button v-if="goal.state==='paused'" class="primary" @click="decide('resume')">恢复学习</button>
                  <button v-if="pendingExit || ['active','paused'].includes(goal.state)" class="secondary" @click="decide('complete')">确认达成</button>
                  <button v-if="pendingExit || !['pending','archived'].includes(goal.state)" class="quiet" @click="decide('archive')">归档</button>
                </template>
                <button class="quiet guide-danger" @click="removeGoal">移入回收站</button>
              </div>
              <RouterLink to="/privacy?tab=bin" class="goal-text">查看回收站</RouterLink>
            </section>
          </div>
        </div>
      </div>
    </template>
    <div v-else-if="ready" class="goal-sheet">
      <p role="alert">找不到这个目标，可能已移入回收站。</p>
      <RouterLink to="/goals" class="goal-text">返回全部目标</RouterLink>
    </div>
  </section>
</template>
