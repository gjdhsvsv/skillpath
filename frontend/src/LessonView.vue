<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, ArrowLeft, Bookmark, Check, ChevronDown, NotebookPen } from '@lucide/vue'
import { useRoute, useRouter } from 'vue-router'
import { explain, status } from './api'
import { MONTHLY, requestWriter } from './learning'
import { lessonAccess, lessonChoices, lessonPath, loadLesson, reviewPath, type Lesson, type Mainline } from './lesson'
import { useAccount } from './store'
import { useStudy } from './study'
import BrowsingControls from './BrowsingControls.vue'
import LessonContent from './LessonContent.vue'
import OneShotAdvice from './OneShotAdvice.vue'
import LessonMemo from './LessonMemo.vue'
import LessonPractice from './LessonPractice.vue'
import LessonMaterials from './LessonMaterials.vue'
import SharedMark from './SharedMark.vue'
import { groups, type PracticeGroup } from './practiceMonthly'
import MaterialFeedback from './MaterialFeedback.vue'
import S2Timer from './S2Timer.vue'

const account = useAccount()
const token = account.session!.csrf_token
const owner = account.session!.account.id
const has = (flag: string) => account.session?.learning_mode?.features.includes(flag)
const write = requestWriter(token, '/api/v2')
const transition = requestWriter(token)
const flow = useStudy()
const route = useRoute()
const router = useRouter()
const goalId = String(route.params.id)
const path = '/goals/' + goalId
const plan = ref<Lesson>()
const index = computed(() => plan.value?.nodes.findIndex(n => n.node_id === plan.value?.selected) ?? -1)
const step = computed(() => plan.value?.nodes[index.value])
const s4 = computed(() => !!has('s4_learning'))
const exercise = ref<PracticeGroup>('01')
const practice = ref<InstanceType<typeof LessonPractice>>()
const retired = computed(() => monthly.value && !!plan.value?.available_exercises &&
  !plan.value.available_exercises.includes(exercise.value))
const invalidGroup = ref(false)
const materials = ref<InstanceType<typeof LessonMaterials>>()
const access = computed(() => plan.value && step.value && lessonAccess(plan.value.template_id, step.value, s4.value))
const choices = computed(() => plan.value && lessonChoices(plan.value, index.value, s4.value))
const following = computed(() => choices.value?.next || choices.value?.alternative)
const adjacent = computed(() => following.value?.index === index.value + 1)
const lookback = computed(() => route.query.lookback === '1')
const active = computed(() => !lookback.value && plan.value?.goal_state === 'active' && has('lesson_v2'))
const monthly = computed(() => plan.value?.template_id === MONTHLY)
const memo = ref<InstanceType<typeof LessonMemo>>()
const legacy = ref<InstanceType<typeof BrowsingControls>>()
const browsing = computed(() => s4.value ? materials.value?.reader : legacy.value)
const peekHost = ref<HTMLElement>()
const picker = ref<HTMLDetailsElement>()
const heading = ref<HTMLElement>()
const confirmation = ref<HTMLElement>()
const finishing = ref(false)
const timing = computed(() => flow.study?.sessions.some(s => s.blocking_goal_ids?.includes(goalId)))
const busy = ref(false)
const issue = ref('')
const message = ref('')
const position = ref('')
let present = true
const valid = () => present && token === account.session?.csrf_token
onUnmounted(() => { present = false })

async function run(fn: () => Promise<void>) {
  if (busy.value || !valid()) return
  busy.value = true
  issue.value = message.value = ''
  try { await fn() } catch (err) {
    if (valid()) issue.value = status(err) === 404 ? '这一步暂时不可用，请回到路线选择其他步骤。' : explain(err)
  } finally { busy.value = false }
}
async function move(p: Lesson, node: string, text = '') {
  const { data } = await write<Mainline>('put', path + '/resume', {
    node_id: node, position: text, position_version: p.resume.position_version, route_version: p.route_version,
  })
  p.resume = data.data
}
const canMove = (p: Lesson) => !lookback.value && has('lesson_v2') && has('resume_v2') && p.goal_state === 'active' && !p.resume.in_trash
const param = (name: string) => typeof route.query[name] === 'string' ? route.query[name] as string : undefined
function show(p: Lesson) {
  if (p.selected !== plan.value?.selected) {
    lastRecord = undefined
    retryRecord.value = !!pendingKey(p.selected)
  }
  const requested = p.selected === param('step') ? param('exercise') : undefined
  // A read-only deep link overrides the displayed group for this visit only.
  const code = requested || p.practice_position?.exercise_code
  invalidGroup.value = !!code && !!p.practice_position && !groups.some(g => g === code)
  exercise.value = groups.find(g => g === code) ?? groups.find(g => p.available_exercises?.includes(g)) ?? '01'
  plan.value = p
  position.value = p.selected === p.resume.node_id ? p.resume.position ?? '' : ''
}
async function protectPractice() {
  return !practice.value || await practice.value.guard()
}
async function open() {
  await run(async () => {
    if (plan.value && !await protectPractice()) return
    const selected = { step: param('step'), task: param('task') }
    const p = await loadLesson(goalId, selected)
    if (!valid() || !p) return
    show(p)
    if (canMove(p) && p.selected !== p.resume.node_id) {
      await move(p, p.selected)
    }
    if (!lookback.value && (selected.step || selected.task) && p.resume.node_id === p.selected && valid()) {
      await router.replace(lessonPath(goalId))
    }
  })
}
onMounted(open)
watch(() => [route.query.step, route.query.task], () => {
  if (route.path === lessonPath(goalId) && (param('task') || param('step'))) void open()
})
async function refresh() {
  const node = step.value?.node_id
  const p = await loadLesson(goalId, { step: node })
  if (valid() && p && node === step.value?.node_id) {
    // Reload the chapter without silently adopting a newer mainline from a different tab.
    if (plan.value) p.resume = plan.value.resume
    plan.value = p
  }
}
function goToMaterials() {
  const target = document.getElementById('lesson-materials')
  if (!target) return
  target.tabIndex = -1
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'start' })
}
function choose(node: string) {
  void run(async () => {
    const p = plan.value
    if (!p || !await protectPractice() || (memo.value && !await memo.value.flush()) || !valid()) return
    const next = await loadLesson(goalId, { step: node })
    if (!valid() || !next) return
    if (canMove(p) && canMove(next) && node !== p.resume.node_id) {
      await move(p, node)
      next.resume = p.resume
    }
    if (!valid()) return
    if (picker.value) picker.value.open = false
    show(next)
    finishing.value = false
    await nextTick()
    heading.value?.focus()
    window.scrollTo(0, 0)
  })
}
function savePosition() {
  void run(async () => {
    await move(plan.value!, step.value!.node_id, position.value)
    message.value = '已保存，下次可从这里继续。'
  })
}
// Keep only the attempt ID, never the lesson title, a date, or the session token.
const pending = new Map<string, string>()
const retryRecord = ref(false)
const pendingName = (node:string) => ['skillpath.quick.v1',owner,goalId,node].join(':')
function pendingKey(node: string) {
  if (pending.has(node)) return pending.get(node)
  try { return sessionStorage.getItem(pendingName(node)) } catch { return null }
}
function remember(node:string, key?:string) {
  if (key) pending.set(node,key)
  else pending.delete(node)
  try {
    if (key) sessionStorage.setItem(pendingName(node),key)
    else sessionStorage.removeItem(pendingName(node))
  } catch { /* Retries in the mounted page still have the same key. */ }
}
let lastRecord: { at: number; receipt: string } | undefined
function refreshMarks(text: string) {
  void run(async () => { await refresh(); message.value = text })
}
function save(kind: 'record' | 'mark' | 'bookmarks', decision?: boolean) {
  void run(async () => {
    const s = step.value!
    const p = plan.value!
    const node = s.node_id
    if (kind === 'record') {
      if (lastRecord && performance.now() - lastRecord.at < 600) { message.value = lastRecord.receipt; return }
      const key = pendingKey(node) || crypto.randomUUID()
      remember(node,key)
      retryRecord.value = true
      const { data } = await write<{local_day:string}>('post', '/activities', {
        source: 'quick', origin_key:key, intent:'record_only', title:s.title, goal_id:goalId, node_id:node,
      }, undefined, key)
      remember(node)
      if (!valid() || step.value?.node_id !== node) return
      retryRecord.value = false
      message.value = '已记录一次学习，未计时。归属日 ' + data.data.local_day + '（账号本地日期）。'
      lastRecord = { at:performance.now(), receipt:message.value }
      flow.recordRevision++
      if (step.value?.node_id === node && has('s5_history')) practice.value?.reload()
    } else {
      await write('post', path + '/route/nodes/' + node + '/' + kind, kind === 'mark'
        ? { checked: decision ?? !s.checked, route_version: p.route_version,
          expected_review: has('s6_extension') ? s.needs_review : undefined } : {})
      await refresh()
      message.value = kind === 'bookmarks' ? '已收藏，在数据管理中可以找到。' :
        (decision ?? !s.checked) ? '只在这个目标中勾选了这一步。' : '已撤销本目标的勾选。'
    }
  })
}
async function finish() {
  finishing.value = true
  await nextTick()
  confirmation.value?.focus()
}
function complete() {
  void run(async () => {
    if (timing.value || !await protectPractice() || (memo.value && !await memo.value.flush()) || !valid()) return
    await transition('post', path + '/transitions',
      { action: 'complete', version: plan.value!.goal_version, outcome_ids: [] })
    if (valid()) await router.push(reviewPath(goalId))
    if (account.session?.csrf_token === token) await account.revalidate(true)
  })
}
</script>

<template>
  <section class="lesson-view" :data-topic="step?.topic_id" :data-has-chapter="!!step?.material">
    <nav class="lesson-bar">
      <button v-if="lookback" type="button" class="quiet" @click="$router.back()">返回查看的位置</button>
      <RouterLink :to="path"><ArrowLeft :size="16" /> 学习路线</RouterLink>
      <RouterLink :to="{path:'/goals',query:{id:goalId}}">{{ plan?.goal_title || '目标详情' }}</RouterLink>
    </nav>
    <p v-if="issue" class="issue" role="alert">{{ issue }}
      <button class="quiet" :disabled="busy" @click="open">重新读取</button>
    </p>
    <p v-if="!plan && !issue" role="status">正在读取步骤…</p>
    <template v-if="plan && step">
      <div class="lesson-top">
        <div>
          <span>第 {{ step.stage }} 阶段 · {{ step.stage_title }}</span>
          <div class="lesson-title">
            <h1 ref="heading" tabindex="-1">{{ step.title }}</h1>
            <button v-if="memo?.hasMemo" class="memo-anchor" :aria-controls="memo.fieldId" @click="memo.focusMemo()">
              <NotebookPen :size="15" />看上次的备忘
            </button>
          </div>
        </div>
        <details ref="picker">
          <summary>第 {{ index + 1 }} / {{ plan.nodes.length }} 步 · 切换步骤 <ChevronDown :size="16" /></summary>
          <div class="lesson-list">
            <small v-if="s4">换一项任务只需选步骤。想换个讲法，可在步骤内看其他材料。</small>
            <button v-for="(n,i) in plan.nodes" :key="n.node_id" :disabled="busy || step.node_id === n.node_id"
              :aria-current="step.node_id === n.node_id ? 'step' : undefined" @click="choose(n.node_id)">
              {{ i + 1 }} · {{ n.title }} {{ n.checked ? '✓' : '' }}
              <small>{{ lessonAccess(plan.template_id, n, s4).label }}</small>
            </button>
          </div>
        </details>
      </div>
      <p v-if="plan.resume.in_trash">主线位置已移入回收站。仍可浏览，<RouterLink to="/privacy?tab=bin">恢复后</RouterLink>再保存位置。</p>
      <p v-else-if="!active">当前仅供查阅，切换步骤不影响上次位置。 <RouterLink :to="reviewPath(goalId)">回看学习</RouterLink></p>
      <div class="lesson-columns">
        <div class="lesson-reader">
          <div v-if="access?.example" class="available">
            <span>站内中文{{ monthly && ['py.read', 'py.rename'].includes(step.topic_id) ? '讲解与样表' : '示例' }}</span>
            <span v-if="step.material">另有{{ step.material.language === 'en' ? '英文' : step.material.language === 'zh-CN' ? '中文' : '配套' }}章节</span>
            <span v-else>配套章节暂缺</span>
            <button v-if="s4" type="button" class="jump" @click="goToMaterials">
              {{ step.material ? '看章节或临时换个讲法' : '查看可选材料' }}
            </button>
            <button v-if="choices?.chapter" class="jump" :disabled="busy" @click="choose(choices.chapter.step.node_id)">
              去第 {{ choices.chapter.index + 1 }} 步看章节 · {{ choices.chapter.step.title }}
            </button>
          </div>
          <LessonContent :key="step.node_id" :monthly="monthly" :template-id="plan.template_id"
            :s6="!!has('s6_extension')" :goal-id="goalId" :chart-monthly="plan.chart_sample === 'monthly'"
            :s4="s4" :can-record-method="!!active && !retired" :initial-group="exercise" :available-exercises="plan.available_exercises" @practice="exercise = $event" @method="practice?.method()"
            :topic-id="step.topic_id" :title="step.title" :has-material="!!step.material">
            <template #drafts>
              <p v-if="invalidGroup" role="status">原练习组已不可用。这里只展示其他示例。已保存的解法仍可从学习回顾或个人数据中查看。</p>
              <div v-if="active && canMove(plan) && !retired && practice?.point && plan.resume.node_id === step.node_id"
                class="exercise-point" aria-live="polite">
                <span v-if="practice.point.exercise_code === exercise">下次从第 {{ exercise }} 组继续</span>
                <template v-else>
                  <span v-if="practice.point.exercise_code">上次保留在第 {{ practice.point.exercise_code }} 组</span>
                  <button type="button" class="jump" :disabled="practice.disabled" @click="practice.keepGroup()">下次从本组继续</button>
                </template>
                <span v-if="practice.pointError" role="alert">{{ practice.pointError }}
                  <button class="jump" :disabled="practice.disabled" @click="practice.reload()">重新核对位置</button>
                </span>
              </div>
              <div v-if="practice?.notices.length" class="draft-notices" role="status">
                <button v-for="item in practice.notices" :key="item.code" class="jump" @click="practice?.focus(item.code)">
                  {{ item.label }}
                </button>
              </div>
            </template>
            <template #dictionary>
              <button class="quiet" :disabled="browsing?.busy" :aria-expanded="!!browsing?.detail" @click="browsing?.peek()">
                {{ browsing?.detail ? '收起字典' : '临时查字典' }}
              </button>
              <div ref="peekHost" class="lesson-dictionary" />
            </template>
          </LessonContent>
          <OneShotAdvice v-if="active && has('s6_extension')" :key="'advice-' + step.node_id"
            purpose="difficulty_review" :monthly="monthly" />
          <LessonPractice v-if="account.session?.learning_mode?.member && lessonAccess(plan.template_id, step, true).example" :key="step.node_id" ref="practice"
            :goal-id="goalId" :node-id="step.node_id" :code="monthly ? exercise : 'step'" :writable="!!active && s4"
            :resume="plan.resume" :available-exercises="plan.available_exercises"
            :moving="busy" @choose="exercise = $event" />
          <LessonMaterials v-if="s4" :key="step.node_id" ref="materials" :plan="plan" :step="step" :read-only="lookback"
            :peek-host="peekHost" :before-apply="protectPractice" @changed="run(refresh)" />
          <div v-else class="lesson-chapter" :class="{ reference: access?.example }">
            <template v-if="step.material">
              <strong>{{ step.material.kind === 'reference' ? '查用法' : '配套章节' }} · {{ step.material.language === 'en' ? '英文' : '中文' }}</strong>
              <p>{{ step.material.title }} · {{ step.material.resource_title }} {{ step.material.location }}</p>
            </template>
            <BrowsingControls ref="legacy" :key="step.node_id" :chapter="step.material" :goal-id="goalId" :peek-host="peekHost" lesson
              @missing="run(refresh)" />
          </div>
          <p v-if="following && (!adjacent || !access?.available)" class="lesson-suggestion">
            第 {{ following.index + 1 }} 步「{{ following.step.title }}」有{{ following.label }}，可以自行选择是否前往。
          </p>
          <div class="lesson-actions">
            <RouterLink to="/workspace" class="secondary">今天先到这里</RouterLink>
            <button v-if="following" class="primary" :disabled="busy" @click="choose(following.step.node_id)">
              {{ adjacent ? '下一步' : '去第 ' + (following.index + 1) + ' 步' }} · {{ following.step.title }} <ArrowRight :size="16" />
            </button>
            <RouterLink v-else :to="path" class="primary">回到学习路线</RouterLink>
          </div>
          <p v-if="following && canMove(plan)" class="lesson-caption">切换步骤只保存新位置，不会自动勾选或开始计时。</p>
        </div>
        <aside>
          <div class="lesson-tools">
            <div v-if="lookback" class="lesson-memo">
              <strong>当前步骤的备忘</strong>
              <p>{{ plan.notes.find(n => n.node_id === step?.node_id)?.text || '暂无备忘' }}</p>
              <p>这里显示当前示例和可用章节。历史章节名称以学习回顾中的留存信息为准。</p>
            </div>
            <LessonMemo v-else :key="step.node_id" ref="memo" :goal-id="goalId" :node-id="step.node_id" />
            <details v-if="canMove(plan)" :key="step.node_id" class="lesson-marker">
              <summary>{{ plan.resume.node_id === step.node_id && plan.resume.position || '补充下次开始的位置' }}</summary>
              <input v-model="position" aria-label="下次开始的位置" maxlength="2000" placeholder="例如，接着看第 2 段" />
              <button class="secondary" :disabled="busy" @click="savePosition">保存位置</button>
            </details>
            <div v-if="active" class="lesson-actions">
              <button v-if="has('resume_v2')" class="quiet" :disabled="busy || step.bookmarked" @click="save('bookmarks')">
                <Bookmark :size="15" />{{ step.bookmarked ? '已收藏' : '收藏' }}{{ s4 ? '这一步' : '' }}
              </button>
              <template v-if="has('s6_extension') && has('task_marks') && step.needs_review">
                <button class="quiet" :disabled="busy" @click="save('mark',true)">保留勾选</button>
                <button class="quiet" :disabled="busy" @click="save('mark',false)">设为未勾选</button>
              </template>
              <button v-else-if="has('task_marks')" class="quiet" :disabled="busy" @click="save('mark')">
                <Check :size="15" />{{ step.checked ? '撤销勾选' : '勾选这一步' }}
              </button>
              <button v-if="has('record_only')" class="quiet" :disabled="busy" @click="save('record')">记一次学习，不计时</button>
            </div>
            <p v-if="retryRecord && !busy && has('record_only')" class="lesson-caption" role="status">
              上一次记次还未确认。再次点击只会重试同一笔，已入账的日期不会改变。
            </p>
            <p v-if="active && has('task_marks')" class="lesson-caption">
              <span v-if="has('s6_extension') && step.needs_review">旧完成依据有变化，可自行决定是否保留。</span>
              {{ has('s6_extension') ? '单独勾选只改本目标，不增加学习记录。' : '勾选只标记本目标的这一步，不增加学习记录。' }}
            </p>
            <SharedMark v-if="active && has('task_marks') && has('s6_extension') && step.task_id"
              :goal-id="goalId" :node-id="step.node_id" :version="plan.route_version" :checked="step.checked"
              :disabled="busy" @changed="refreshMarks" />
            <p v-if="message" role="status">{{ message }}</p>
            <S2Timer v-if="active && step.task_id && step.material" :key="step.node_id"
              :task-id="step.task_id" :title="step.title" :material="step.material" />
          </div>
          <details v-if="!lookback && step.material?.resource_id && has('material_feedback')" :key="step.node_id + step.material.item_id" class="lesson-report">
            <summary>{{ s4 ? '反馈原路线章节问题 · ' + step.material.title : '反馈章节问题' }}</summary>
            <MaterialFeedback :key="step.material.material_version" :resource-id="step.material.resource_id"
              :resource-version="step.material.material_version" :resource-title="step.material.resource_title" />
          </details>
          <template v-if="active && has('goal_state')">
            <button v-if="!finishing" class="quiet" @click="finish">我已达到目标</button>
            <section v-else ref="confirmation" tabindex="-1" class="lesson-confirm" aria-label="确认达成目标">
              <h2>已经达到自己的目的了？</h2>
              <p>可以随时结束。保留路线和已保存的备忘，未看的步骤保持原样。</p>
              <S2Timer v-if="timing" :goal-id="goalId" />
              <p v-if="issue" role="alert">{{ issue }}</p>
              <div class="lesson-actions">
                <button class="quiet" :disabled="busy" @click="finishing = false">取消</button>
                <button class="primary" :disabled="busy || timing" @click="complete">确认达成</button>
              </div>
            </section>
          </template>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped>
.lesson-view { width:min(1160px,100%); margin:auto; color:var(--ink); overflow-wrap:anywhere; }
.lesson-bar,.lesson-top,.lesson-actions { display:flex; align-items:center; flex-wrap:wrap; gap:10px 16px; justify-content:space-between }
.lesson-bar { justify-content:flex-start; color:var(--muted); font-size:var(--text-aux); }
.lesson-bar a,.lesson-top summary,.lesson-actions .quiet { display:inline-flex; gap:6px; align-items:center; }
.lesson-bar a:first-child { color:var(--green); }
.lesson-top { padding:24px 0 18px; }
.lesson-title { display:flex; align-items:center; gap:5px 14px; flex-wrap:wrap; }
.lesson-top h1 { font-size:clamp(24px,3vw,32px); margin:5px 0 0; outline:none; }
.memo-anchor,.jump { display:inline-flex; align-items:center; gap:6px; min-height:40px; color:var(--green); font-size:var(--text-aux); }
.memo-anchor:hover,.jump:hover { text-decoration:underline; }
.lesson-top span,.lesson-caption,.lesson-report { color:var(--muted); font-size:var(--text-aux); }
.lesson-top details { position:relative; }
summary { cursor:pointer; font-size:var(--text-aux); color:var(--green); }
.lesson-top summary { background:var(--soft); padding:10px 15px; border-radius:20px; }
.lesson-list { display:grid; position:absolute; right:0; top:calc(100% + 6px); z-index:5; width:max-content; max-width:76vw; max-height:58vh; overflow:auto; background:var(--surface); border:1px solid var(--line); box-shadow:0 8px 24px #1b413412; border-radius:14px; padding:6px; }
.lesson-list button { display:flex; align-items:baseline; flex-wrap:wrap; justify-content:space-between; gap:4px 12px; padding:10px 14px; text-align:left; border-radius:8px; }
.lesson-list small { color:var(--muted); font-size:var(--text-label); }
.lesson-list > small { max-width:21rem; padding:8px 14px; }
.lesson-list button:hover,.lesson-list button[aria-current] { color:var(--green); background:var(--soft); }
.lesson-columns { display:grid; grid-template-columns:minmax(0,1.85fr) minmax(290px,1fr); gap:clamp(14px,2vw,26px); align-items:start; }
.lesson-reader,.lesson-tools,.lesson-confirm { border:1px solid var(--line); border-radius:var(--radius); background:var(--surface); padding:clamp(16px,2vw,28px); min-width:0; }
.exercise-point { display:flex; align-items:center; gap:4px 16px; flex-wrap:wrap; font-size:var(--text-aux); color:var(--muted); }
.exercise-point [role=alert] { color:var(--danger); }
.draft-notices { display:flex; flex-wrap:wrap; gap:4px 16px; background:var(--soft); border-radius:8px; padding:0 12px; }
.available { display:flex; flex-wrap:wrap; align-items:center; gap:5px 12px; color:var(--muted); font-size:var(--text-aux); margin-bottom:12px; }
.available span:first-child { color:var(--green); font-weight:500; }
.lesson-chapter { display:grid; gap:8px; margin-top:14px; color:var(--muted); font-size:var(--text-aux); }
.lesson-chapter.reference { border-top:1px solid var(--line); padding-top:16px; }
.lesson-chapter strong { color:var(--ink); }
.lesson-suggestion { margin-top:16px; padding:12px; border-radius:10px; color:var(--green); background:var(--soft); font-size:var(--text-aux); }
.lesson-dictionary { flex:1 1 100%; font-size:var(--text-aux); color:var(--muted); }
.lesson-dictionary:empty { display:none; }
.lesson-reader > .lesson-actions { margin-top:24px; }
.lesson-caption { margin-top:8px; text-align:right; }
.lesson-tools .lesson-caption { text-align:left; margin:0; }
aside,.lesson-tools,.lesson-confirm,.lesson-marker[open] { display:grid; gap:16px; min-width:0; }
.lesson-tools,.lesson-confirm { gap:14px; font-size:var(--text-aux); }
.lesson-tools > .lesson-actions { border-top:1px solid var(--line); padding-top:10px; gap:4px; }
.lesson-marker input { margin:10px 0; max-width:100%; }
.lesson-confirm h2 { font-size:17px; }
.lesson-report { padding:0 5px; }
@media(max-width:920px){
  .lesson-columns { grid-template-columns: minmax(0,1fr); }
  .lesson-list { right:auto; left:0; }
  .lesson-top { align-items:flex-start; flex-direction:column; }
}
</style>
