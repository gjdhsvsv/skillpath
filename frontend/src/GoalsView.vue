<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, ArrowUp, ChevronRight, Plus } from '@lucide/vue'
import { explain } from './api'
import { requestWriter, type Goal } from './learning'
import { kinds, levels, read, stateNames, type Graph, type Level, type TopicDetail } from './progress'
import { useAccount } from './store'

type Task = { id: string; title: string; topic_id: string | null; level: Level | null; state: string; ordinal: number; stage: number | null; skipped: boolean; needs_review: boolean; task_needs_review: boolean; uses: number }
type Progress = {
  goal: Goal; total: number; completed: number; tasks: Task[]; achieved_at: string | null
  outcomes: {id: string; title: string; origin: string}[]
  difficulties: {id: string; description: string; category: string}[]
}
const account = useAccount()
const route = useRoute()
const router = useRouter()
const write = requestWriter(account.session!.csrf_token)
const goals = ref<Goal[]>([])
const detail = ref<Progress>()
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
const routeReady = computed(() => !!goal.value && (goal.value.template_id || goal.value.options.target_topic_ids.length))
let sequence = 0
function path(key: string) { return '/goals/' + key }

async function load(requested = String(route.query.id ?? '')) {
  const seq = ++sequence
  const next = await read<Goal[]>('/goals')
  const key = next.find(g => g.id === requested)?.id ?? next.find(g => g.state === 'active')?.id ?? next[0]?.id
  const current = key ? await read<Progress>(path(key) + '/progress') : undefined
  if (seq !== sequence) return
  goals.value = next
  detail.value = current
  editing.value = undefined
  adding.value = false
  ready.value = true
}

async function run(job: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try { await job() } catch (e) { error.value = explain(e) }
  finally { busy.value = false }
}
onMounted(() => run(() => load()))
watch(() => route.query.id, () => run(() => load()))

async function update(change?: object, action?: string) {
  const target = goal.value!
  const url = path(target.id)
  const tag = '"' + target.id + '.' + target.version + '"'
  const response = change
    ? await write<{ impact: string }>('patch', url, change, tag)
    : await write<{ impact: string }>('post', url + '/transitions', {
      version: target.version, action, outcome_ids: action === 'complete' ? detail.value?.outcomes.map(o => o.id) : [],
    })
  message.value = response.data.data.impact
  await load(target.id)
  await account.revalidate(true)
}

function save() {
  const { title, criteria, priority, deadline, experience } = editing.value!
  void run(() => update({ title, criteria, priority, deadline: deadline || null, experience }))
}
function decide(action: string) {
  if (action === 'complete' && !window.confirm('即使还有未做的练习，也由你决定是否达成。确认完成这个目标？')) return
  if (action === 'archive' && !window.confirm('归档后退出日常安排，保留已有的达成状态和记录。确认归档？')) return
  void run(() => update(undefined, action))
}

function removeGoal() {
  const target = goal.value!
  void run(async () => {
    const info = await read<{ impact: string; retention_days: number; version: number; etag: string; counts: { shared_tasks: number } }>(
      '/deletion-impact', { kind:'goal', id: target.id })
    if (info.version !== target.version) { error.value = '目标已更新，请刷新核对。'; return }
    if (!window.confirm(info.impact + '\n共用任务 ' + info.counts.shared_tasks + ' 项。确认将「' + target.title + '」移入回收站 ' + info.retention_days + ' 天？')) return
    await write('delete', path(target.id), undefined, info.etag)
    message.value = '目标已移入回收站。'
    await load()
    await account.revalidate(true)
    if (route.query.id === target.id) await router.replace('/goals')
  })
}

function editTask(action: string, row?: Task, ordinal?: number) {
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
  await run(async () => {
    const graph = await read<Graph>('/knowledge/graph', { domain_id: goal.value?.domain_id })
    available.value = graph.nodes.filter(n => !detail.value?.tasks.some(t => t.topic_id === n.id))
  })
}
function chooseTopic() {
  item.value = ''
  chapters.value = []
  if (topic.value) void run(async () => {
    const node = await read<TopicDetail>('/knowledge/topics/' + topic.value, { for_goal_id: goal.value?.id })
    chapters.value = node.materials
    item.value = chapters.value[0]?.item_id ?? ''
  })
}
</script>

<template>
  <section class="guide">
    <div class="section-title">
      <div><p class="caption">学习中 {{ count }} · 共 {{ goals.length }} 个目标</p><h1>全部目标</h1></div>
      <RouterLink class="primary create" to="/goals/new"><Plus :size="16" />新建学习目标</RouterLink>
    </div>
    <div v-if="error" class="study-alert" role="alert">{{ error }}
      <button class="quiet" @click="run(() => load())">刷新核对</button>
    </div>
    <p v-if="message" role="status" class="study-banner">{{ message }}
      <RouterLink to="/calendar" class="study-link">核对周计划</RouterLink>
    </p>
    <p v-if="!ready && !error" role="status">正在读取学习目标…</p>
    <div v-else-if="goal && detail" class="guide-grid" :inert="busy">
      <div class="guide-list" aria-label="选择学习目标">
        <button v-for="g in goals" :key="g.id" :aria-pressed="goal.id === g.id"
          @click="router.replace({path: '/goals', query:{id:g.id}})">
          <span>{{ g.title }}<small>{{ kinds[g.kind] }} · {{ stateNames[g.state] }}</small></span>
          <ChevronRight :size="16" />
        </button>
      </div>
      <article class="guide-detail">
        <div class="guide-line">
          <span class="badge">{{ stateNames[goal.state] }}</span><span>{{ kinds[goal.kind] }}型 · 优先级 {{ goal.priority }}</span>
          <span v-if="goal.deadline">计划于 {{ goal.deadline }} 前完成</span>
        </div>
        <h2>{{ goal.title }}</h2>
        <p>{{ goal.criteria }}</p>
        <p v-if="goal.experience" class="guide-note">本人填写的基础 · {{ goal.experience }}</p>
        <p v-if="detail.achieved_at">本人确认达成于 {{ new Date(detail.achieved_at).toLocaleDateString() }}</p>
        <div class="guide-line">
          <RouterLink v-if="routeReady" class="study-link" :to="path(goal.id)">{{ goal.state === 'pending' ? '继续选材' : '查看路线' }}</RouterLink>
          <RouterLink class="study-link" :to="{path:'/knowledge',query:{goal_id:goal.id}}">知识图谱</RouterLink>
          <RouterLink class="study-link" :to="{path:'/resources',query:{goal_id:goal.id}}">关联材料</RouterLink>
          <button v-if="!['completed','archived'].includes(goal.state)" class="study-link" @click="editing={...goal}">编辑目标</button>
        </div>
        <form v-if="editing" class="guide-form" @submit.prevent="save">
          <label>学习目标<input v-model.trim="editing.title" maxlength="200" required /></label>
          <label>完成条件<textarea v-model.trim="editing.criteria" maxlength="1000" rows="2" required></textarea></label>
          <label>已有基础<textarea v-model="editing.experience" rows="2" maxlength="400"></textarea></label>
          <div class="guide-line">
            <label>优先级<select v-model="editing.priority"><option v-for="v in [5,4,3,2,1]" :key="v" :value="v">{{ v }}</option></select></label>
            <label>目标日期<input v-model="editing.deadline" type="date" /></label>
          </div>
          <div class="guide-line"><button class="primary">保存修改</button><button type="button" class="quiet" @click="editing=undefined">取消</button></div>
        </form>
        <section class="guide-part">
          <h3>练习与知识依据 · 已完成 {{ detail.completed }} / {{ detail.total }}</h3>
          <p class="guide-note">练习完成和知识掌握分开记录。只在本目标内调整，若影响前置关系，系统会提示。</p>
          <ol class="guide-rows">
            <li v-for="(t,i) in detail.tasks" :key="t.id">
              <div>
                <RouterLink v-if="t.topic_id" class="study-link" :to="{ path: '/knowledge', query: { topic_id: t.topic_id, goal_id: goal.id } }">{{ t.title }}</RouterLink>
                <strong v-else>{{ t.title }}</strong>
                <small>{{ t.skipped ? '已跳过' : t.task_needs_review ? '完成依据待复核' : t.state === 'completed' ? '已完成' : '待练习' }} · {{ t.level ? levels[t.level] : '暂无自评' }}{{ t.needs_review ? ' · 知识判断待复核' : '' }}{{ t.uses > 1 ? ' · 共用' : '' }}</small>
                <RouterLink v-if="t.task_needs_review" class="study-link" to="/privacy?tab=bin">复核完成依据</RouterLink>
              </div>
              <div v-if="t.state !== 'completed' && goal.state === 'active'" class="guide-line">
                <button v-if="i && detail.tasks[i-1].stage === t.stage" class="quiet" :aria-label="'上移' + t.title" @click="editTask('move',t,detail.tasks[i-1].ordinal)"><ArrowUp :size="16" /></button>
                <button v-if="detail.tasks[i+1]?.stage === t.stage" class="quiet" :aria-label="'下移' + t.title" @click="editTask('move',t,detail.tasks[i+1].ordinal)"><ArrowDown :size="16" /></button>
                <button class="study-link" @click="editTask(t.skipped ? 'restore' : 'skip',t)">{{ t.skipped ? '恢复练习' : '跳过' }}</button>
                <button class="quiet" @click="editTask('remove',t)">移除</button>
              </div>
              <button v-else-if="goal.state === 'active' && t.skipped && !t.task_needs_review"
                class="study-link" @click="editTask('restore', t)">恢复已完成的练习</button>
            </li>
          </ol>
          <button v-if="routeReady && goal.state==='active'" class="secondary" @click="toggleAdd">{{ adding ? '收起' : '补充练习' }}</button>
          <form v-if="adding" class="guide-form" @submit.prevent="editTask('add')">
            <label>知识点<select v-model="topic" required @change="chooseTopic"><option value="">请选择</option><option v-for="n in available" :key="n.id" :value="n.id">{{ n.name }}</option></select></label>
            <label v-if="chapters.length">章节<select v-model="item" required><option v-for="ch in chapters" :key="ch.item_id" :value="ch.item_id">{{ ch.resource_title }} · {{ ch.title }}</option></select></label>
            <p v-else-if="topic" class="guide-note">缺少合格的章节，可以先从资源库导入。</p>
            <button class="primary" :disabled="!item">加入路线</button>
          </form>
        </section>
        <section class="guide-part">
          <h3>学习成果 · {{ detail.outcomes.length }}</h3>
          <p v-for="o in detail.outcomes" :key="o.id">{{ o.title }} · {{ o.origin === 'self' ? '本人自述' : '可核对来源' }}</p>
          <RouterLink class="study-link" :to="{path:'/outcomes',query:{goal_id:goal.id}}">查看或记录成果</RouterLink>
          <h3>未解决的困难 · {{ detail.difficulties.length }}</h3>
          <p v-for="d in detail.difficulties" :key="d.id">{{ d.description }}</p>
        </section>
        <section class="guide-part">
          <h3>下一步由你决定</h3>
          <p class="guide-note">暂停后保留位置，恢复时请重新核对可用时间。归档不会自动记为达成。</p>
          <div class="guide-line">
            <button v-if="goal.state==='active'" class="secondary" @click="decide('pause')">暂停目标</button>
            <button v-if="goal.state==='paused'" class="primary" @click="decide('resume')">恢复学习</button>
            <button v-if="['active','paused'].includes(goal.state)" class="secondary" @click="decide('complete')">确认达成</button>
            <button v-if="!['pending','archived'].includes(goal.state)" class="quiet" @click="decide('archive')">归档</button>
            <button class="quiet guide-danger" @click="removeGoal">移入回收站</button>
          </div>
        </section>
      </article>
    </div>
    <p v-else-if="ready" class="guide-detail">还没有目标。可以直接选择月报预设，或手填想学的内容。</p>
    <RouterLink to="/privacy?tab=bin" class="study-link">查看回收站</RouterLink>
  </section>
</template>
