<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft, ArrowRight, Pencil, RefreshCw, SlidersHorizontal, Trash2,
} from '@lucide/vue'
import { useAccount } from './store'
import { isPilotReadOnly } from './pilot'
import { useStudy } from './study'
import { explain, status } from './api'
import {
  learning, MONTHLY, optionsOf, requestWriter, type Domain, type Form, type Goal, type GoalSuggestion, type Preview, type Route,
} from './learning'
import { useGoalDraft, useGoalPresets } from './useGoalDraft'
import LearningStages from './LearningStages.vue'
import RouteGaps from './RouteGaps.vue'
import GoalTrail from './GoalTrail.vue'
import LessonEntry from './LessonEntry.vue'
import GoalAssistant from './GoalAssistant.vue'
import GoalTabs from './GoalTabs.vue'
import GoalPreview from './GoalPreview.vue'
import DiscoveryView from './DiscoveryView.vue'
import './goals.css'

const account = useAccount()
const readOnly = computed(() => isPilotReadOnly(account.session?.learning_mode))
const discover = computed(() => readOnly.value || account.session?.learning_mode?.features?.includes('discovery_v2'))
const personalStart = computed(() => !!account.session?.learning_mode?.member)
const lessons = computed(() => readOnly.value || account.session?.learning_mode?.features.includes('lesson_v2'))
const mainNode = ref('')
const flow = useStudy()
const route = useRoute()
const router = useRouter()
const sessionToken = account.session!.csrf_token
const api = learning(sessionToken)
const routeWriter = requestWriter(sessionToken, '/api/v2')
const allowGaps = computed(() => account.session?.learning_mode?.member
  && account.session.learning_mode.features.includes('route_gaps'))
const domains = ref<Domain[]>([])
const domain = computed(() => domains.value.find(d => d.id === 'python'))
const selectedDomain = computed(() => domains.value.find(d => d.id === form.domain_id))
const goal = ref<Goal>()
const preview = ref<Preview>()
const confirmed = ref<Route>()
const routeRevision = ref(flow.recordRevision)
const recordsChanged = computed(() => routeRevision.value !== flow.recordRevision)
const ready = ref(false)
const busy = ref(false)
const committing = ref(false)
const issue = ref('')
const result = ref<HTMLElement>()
const preferences = ref<HTMLDetailsElement>()
const preferredStage = ref<number>()
const mediaLabels = {
  course: '课程', video: '视频', book: '教材', document: '文档',
  project: '项目', tutorial: '教程', reference: '参考资料',
}
const modes = [
  { label: '使用预设', value: 'preset' },
  { label: '一句话描述', value: 'sentence' },
  { label: '手动填写', value: 'manual' },
] as const

const form = reactive<Form>({
  kind: 'project', domain_id: 'python', priority: 3, experience: '', target_topic_ids: [],
  media_types: [], excluded_media_types: [],
  required_level: 'applied', reuse_confirmed: true,
  mode: 'preset', template_id: null, analysis_id: null, description: '', title: '', criteria: '', deadline: null,
  known_topic_ids: [], language: 'any', free_only: true, preferred_language: null,
  session_min: null, selected_resources: {},
})
onBeforeRouteLeave(to => !committing.value || !account.session || to.path === '/login')
const props = defineProps<{ newDraftKey?: string }>()
const editor = useGoalDraft(api, form, props.newDraftKey)
const { presets, preset, startingPoints, changeMode, editSuggestion, restore } = useGoalPresets(form, domain)
const sessionMinutes = computed({
  get: () => form.session_min ?? '',
  set: (value: string | number) => { form.session_min = value === '' ? null : Number(value) },
})
const { message, error, conflict } = editor
const plan = computed(() => preview.value?.plan)
const reviewing = computed(() => !!plan.value && !!preview.value)
const practice = computed(() => !!preset.value && preset.value.id === MONTHLY)

function mode(value: Form['mode'], id?: string) {
  preferredStage.value = undefined
  changeMode(value, id)
  issue.value = ''
}
watch(form, () => { preview.value = undefined }, { flush: 'sync' })
watch(() => form.domain_id, () => {
  if (!ready.value) return
  form.target_topic_ids = []
  form.known_topic_ids = []
}, { flush: 'sync' })
watch(() => [form.language, form.free_only, ...form.excluded_media_types, ...form.known_topic_ids,
  ...form.target_topic_ids, form.required_level, form.reuse_confirmed], () => {
  // Restore the entire draft first. JSON field order must not invalidate saved choices.
  if (!ready.value) return
  form.selected_resources = {}
  form.media_types = form.media_types?.filter(code => !form.excluded_media_types.includes(code))
  if (form.language !== 'any') form.preferred_language = null
}, { flush: 'sync' })

onMounted(load)
async function load() {
  issue.value = ''
  try {
    domains.value = await api.domains()
    if (route.params.id) {
      const current = await api.goal(String(route.params.id))
      if (current.has_route === false && ['completed', 'archived'].includes(current.state)) {
        await router.replace({ path: '/goals', query: { id: current.id } })
        return
      }
      goal.value = current
      form.domain_id = current.domain_id
      form.kind = current.kind
      if (current.state !== 'pending') confirmed.value = await api.route(current.id)
      else {
        form.mode = current.template_id ? 'preset' : 'manual'
        form.template_id = current.template_id
        Object.assign(form, current.options)
        restore()
        if (!discover.value) await showPreview(false)
      }
    } else {
      mode('preset')
      const defaults = domain.value?.defaults
      if (!route.query.draft && defaults) {
        form.preferred_language = defaults.preferred_language ?? null
        form.free_only = defaults.free_only ?? true
        form.media_types = defaults.media_types ?? []
        form.session_min = defaults.session_min ?? null
        form.experience = defaults.foundation ?? ''
      }
      await editor.open(restore)
    }
    ready.value = true
  } catch (err) {
    issue.value = explain(err)
  }
}

async function afterBinding() {
  const id = goal.value?.id
  if (!id) return
  issue.value = ''
  try {
    const [detail, updated] = await Promise.all([api.goal(id), api.route(id)])
    if (route.params.id !== id || account.session?.csrf_token !== sessionToken) return
    goal.value = detail
    confirmed.value = updated
  } catch (err) {
    issue.value = '刷新路线时遇到问题。' + explain(err)
  }
}

// A record may arrive while the first route is loading. Never reopen the draft to refresh progress.
watch([() => flow.recordRevision, () => confirmed.value?.goal_id], refreshRoute)
async function refreshRoute() {
  const id = confirmed.value?.goal_id
  if (!id || route.params.id !== id || !recordsChanged.value) return
  const revision = flow.recordRevision
  const current = () => revision === flow.recordRevision && route.params.id === id && account.session?.csrf_token === sessionToken
  issue.value = ''
  try {
    const updated = await api.route(id)
    if (!current()) return
    confirmed.value = updated
    routeRevision.value = revision
  } catch (err) {
    if (current()) issue.value = '学习记录已更新，路线进度暂未刷新。' + explain(err)
  }
}

async function showPreview(focus = true) {
  if (busy.value) return
  busy.value = true
  issue.value = ''
  try {
    if (!goal.value && !(await editor.flush(true))) return
    const revision = flow.recordRevision
    preview.value = goal.value
      ? await api.previewSaved(goal.value, optionsOf(form))
      : await api.preview(form)
    routeRevision.value = revision
    if (focus) {
      preferredStage.value = undefined
      await nextTick()
      result.value?.focus({ preventScroll: true })
      result.value?.scrollIntoView({ block: 'start' })
    }
  } catch (err) {
    issue.value = explain(err)
  } finally {
    busy.value = false
  }
}

async function revise(field?: 'foundation' | 'language' | 'deadline') {
  preview.value = undefined
  await nextTick()
  if (field && preferences.value) {
    preferences.value.open = true
    const input = preferences.value.querySelector<HTMLElement>('[data-field="' + field + '"]')
      ?? preferences.value.querySelector<HTMLElement>('[data-field="language"]')
    input?.focus({ preventScroll: true })
    input?.scrollIntoView({ block: 'center' })
  } else {
    result.value?.focus({ preventScroll: true })
    result.value?.scrollIntoView({ block: 'start' })
  }
}

async function choose(ordinal: number, id: string) {
  preferredStage.value = ordinal
  form.selected_resources = { ...form.selected_resources, [ordinal]: id }
  await showPreview(false)
}

function editCandidate(suggestion: GoalSuggestion) {
  editSuggestion(suggestion)
  issue.value = ''
  window.scrollTo(0, 0)
}

async function currentDraft() {
  if (await editor.flush(true)) return editor.draft.value
}

async function accept(saveOnly: boolean) {
  const shown = preview.value
  if (busy.value || !shown?.plan || shown.input_revision === null) return
  const withGaps = shown.plan.gaps.length > 0
  if (withGaps && !saveOnly && !allowGaps.value) return
  issue.value = ''
  busy.value = true
  committing.value = true
  try {
    if (!goal.value) {
      if (!(await editor.flush(true)) || !editor.draft.value) return
      goal.value = await api.create(shown.goal, editor.draft.value)
      editor.close()
    }
    if (!saveOnly && account.session?.csrf_token === sessionToken) {
      const id = goal.value.id
      if (withGaps) {
        await routeWriter('post', `/goals/${id}/routes`, {
          ...shown.goal.options, input_revision: shown.input_revision,
          goal_version: goal.value.version, accept_gaps: true,
        })
      }
      const routeData = withGaps ? await api.route(id) : await api.confirm(id, shown.input_revision, shown.goal.options)
      if (route.params.id === goal.value.id) {
        goal.value = await api.goal(goal.value.id)
        confirmed.value = routeData
        window.scrollTo(0, 0)
      }
    }
  } catch (err) {
    issue.value = (goal.value ? '目标已保存，可回工作台核对。' : '') + explain(err)
    if (status(err) === 409 && goal.value) preview.value = undefined
  } finally {
    committing.value = false
    // A created goal owns the next URL even if the route response was lost.
    if (goal.value && !route.params.id && account.session?.csrf_token === sessionToken) {
      await router.replace(saveOnly ? '/workspace' : '/goals/' + goal.value.id)
    }
    busy.value = false
  }
}

async function discard() {
  if (!window.confirm('放弃这份草稿？已保存的草稿也会删除。')) return
  busy.value = true
  try {
    await editor.discard()
    await router.replace('/workspace')
  } catch (err) {
    issue.value = explain(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DiscoveryView v-if="ready && goal?.state === 'pending' && discover" :saved-goal="goal" />
  <section v-else class="goal-view">
    <div v-if="issue" class="issue" role="alert">
      {{ issue }}
      <button v-if="!ready" class="quiet" @click="load">重试</button>
      <button v-else-if="confirmed" class="quiet" @click="afterBinding">刷新路线</button>
      <RouterLink v-if="!ready" to="/goals">返回全部目标</RouterLink>
    </div>
    <p v-if="!ready && !issue" role="status">正在准备学习材料…</p>
    <GoalTabs v-if="ready && goal && route.params.id === goal.id" :goal-id="goal.id" :goal="goal" active="route" />
    <LessonEntry v-if="ready && confirmed && goal && lessons" :key="'lesson-' + goal.id + ':' + goal.version"
      :goal-id="goal.id" :read-only="readOnly" @selected="mainNode = $event" />
    <GoalTrail v-if="ready && confirmed && goal && account.session?.learning_mode?.member && (!lessons || route.query.review_node)"
      :key="goal.id" :goal-id="goal.id" :goal-version="goal.version" @changed="afterBinding" />
    <RouteGaps v-if="ready && confirmed && goal && account.session?.learning_mode?.member"
      :key="goal.id + '-' + goal.version" :goal-id="goal.id" :template-id="lessons ? goal.template_id : null" :editable="!!allowGaps && goal.state === 'active'"
      @bound="afterBinding" />
    <LearningStages v-if="ready && confirmed && goal" :stages="confirmed.stages" :goal="goal" :main-node="mainNode" :topics="selectedDomain?.topics" />
    <section v-else-if="ready" ref="result" tabindex="-1" class="route-result"
      :aria-label="preview ? '路线预览' : '填写目标'">
      <div class="goal-line goal-editor-title">
        <div>
          <component :is="goal ? 'h2' : 'h1'">{{ readOnly ? '查看旧草稿' : reviewing ? '先看看这条路线' : goal ? '继续选材' : '新建学习目标' }}</component>
          <p v-if="readOnly">已暂停编辑。你仍可以查看和复制草稿内容。</p>
          <p v-else-if="reviewing">{{ form.description.trim() || '选择阶段查看材料，确认前可以随时修改。' }}</p>
          <p v-else-if="goal">调整{{ personalStart ? '起点' : '已会内容' }}和材料要求，再预览这个目标的路线。</p>
          <p v-else>选一个方向，或写下想独立完成的事。</p>
        </div>
        <button v-if="reviewing && !goal && form.mode === 'manual' && !form.description && !form.analysis_id"
          class="secondary" :disabled="busy" @click="mode('sentence')"><Pencil :size="17" />一句话描述</button>
        <button v-else-if="reviewing" class="secondary" :disabled="busy" @click="revise()">
          <Pencil :size="17" />{{ goal ? '修改选材偏好' : '修改原始描述' }}
        </button>
        <RouterLink v-else class="secondary" to="/workspace" aria-label="返回工作台"><ArrowLeft :size="16" />工作台</RouterLink>
      </div>

      <div v-if="recordsChanged && !committing" class="issue" role="status">
        学习记录已更新，已保留当前输入和选材。请重新预览学习路线。
        <button v-if="reviewing" class="quiet" :disabled="busy || conflict" @click="showPreview()">重新预览</button>
      </div>
      <div v-if="error" class="issue" role="alert">
        {{ error }}
        <button v-if="!conflict" type="button" class="quiet" @click="editor.flush(true)"><RefreshCw :size="15" />重试</button>
        <RouterLink v-else to="/workspace">返回工作台核对</RouterLink>
      </div>
      <div v-if="plan?.gaps.length" class="issue" role="status">
        有 {{ plan.gaps.length }} 项缺少合适的材料。请核对语言、费用和排除的材料形式，或导入自己的材料。
        <RouterLink class="study-link" to="/resources">导入材料</RouterLink>
      </div>

      <div :class="reviewing ? 'goal-review' : 'editor-grid'">
        <GoalPreview v-if="plan && preview" :goal="preview.goal" :stages="plan.stages" :saved="!!goal"
          :busy="busy" :preferred-stage="preferredStage" @select="choose" @preferences="revise">
          <template v-if="!goal" #edit>
            <button v-if="form.mode === 'sentence'" class="goal-text" :disabled="busy"
              @click="editCandidate({ source: 'local', goal: preview.goal })">编辑建议</button>
            <button v-else class="goal-text" :disabled="busy" @click="revise()">编辑目标</button>
          </template>
        </GoalPreview>
        <form v-if="!reviewing || (!goal && form.mode === 'sentence')" class="goal-form"
          :class="{ 'goal-sheet': !reviewing }" @submit.prevent="!reviewing && showPreview()">
          <fieldset :disabled="busy || readOnly">
            <template v-if="!goal && !reviewing">
                <div class="modes" role="group" aria-label="起步方式">
                  <button v-for="item in modes" :key="item.value" type="button"
                    :aria-pressed="form.mode === item.value" @click="form.mode !== item.value && mode(item.value)">
                    {{ item.label }}
                  </button>
                </div>
                <template v-if="form.mode === 'sentence'">
                  <label>想学什么
                    <textarea v-model="form.description" rows="4" maxlength="1000" required
                      placeholder="我想用 Python 做什么？希望最后能独立完成什么？"></textarea>
                  </label>
                  <p class="hint">预览时会在本机尝试匹配已安装的目标。你可以修改建议，或直接使用预设。</p>
                </template>
                <template v-else>
                  <label v-if="form.mode === 'preset' && presets.length > 1">预设目标
                    <select :value="form.template_id" @change="mode('preset', ($event.target as HTMLSelectElement).value)">
                      <option v-for="item in presets" :key="item.id" :value="item.id">{{ item.title }}</option>
                    </select>
                  </label>
                  <aside v-if="form.description.trim()" class="hint original-goal" aria-label="原始目标描述">
                    <strong>对照原话核对完成条件</strong>
                    <p>{{ form.description }}</p>
                    请核对完成条件和时间要求。目标日期可在「{{ personalStart ? '起点' : '已会内容' }}与选材偏好」中设置。
                    <button v-if="preset" class="inline-link" type="button" @click="mode('manual')">解除预设绑定</button>
                  </aside>
                  <button v-if="form.analysis_id" class="inline-link" type="button" @click="mode('manual')">
                    放弃 AI 建议，重新手填
                  </button>
                  <label>学习目标
                    <input v-model="form.title" maxlength="200" placeholder="想独立完成什么？" required />
                  </label>
                  <label>怎样算完成
                    <textarea v-model="form.criteria" rows="3" maxlength="1000" :required="!!form.target_topic_ids.length"
                      :placeholder="form.mode === 'preset' ? '留空沿用预设的完成条件' : '怎样检查自己的成果？'"></textarea>
                  </label>
                  <template v-if="form.mode === 'manual'">
                    <label>目标类型
                      <select v-model="form.kind" @change="form.required_level = form.kind === 'course' ? 'understood' : 'applied'">
                        <option value="project">成果型</option><option value="skill">技能型</option><option value="course">课程型</option>
                      </select>
                    </label>
                    <label v-if="domains.length > 1">学习领域
                      <select v-model="form.domain_id"><option v-for="d in domains" :key="d.id" :value="d.id">{{ d.title }}</option></select>
                    </label>
                    <fieldset class="topic-picks">
                      <legend>想学的知识点</legend>
                      <p class="hint">只选目标即可，系统会补上必需的前置知识。<template v-if="!form.description.trim() && !form.analysis_id">不选时会尝试匹配已安装的目标。</template></p>
                      <label v-for="topic in selectedDomain?.topics" :key="topic.id" class="check">
                        <input v-model="form.target_topic_ids" type="checkbox" :value="topic.id" />{{ topic.name }}
                      </label>
                    </fieldset>
                    <label v-if="form.target_topic_ids.length">{{ personalStart ? '希望怎样学习' : '学习要求' }}
                      <select v-model="form.required_level">
                        <option value="understood">{{ personalStart ? '先理解概念' : '能理解并解释' }}</option><option value="applied">{{ personalStart ? '动手练习' : '能独立应用' }}</option>
                      </select>
                    </label>
                  </template>
                </template>
            </template>
            <!-- Keep an in-flight, explicitly requested suggestion available during local preview. -->
            <GoalAssistant v-if="!goal && form.mode === 'sentence'" :api="api" :form="form"
              :current-draft="currentDraft" @adopt="editCandidate({ source: 'ai', goal: $event })" />
            <template v-if="!reviewing">
                <details ref="preferences" class="constraints">
                  <summary><SlidersHorizontal :size="16" />{{ personalStart ? '起点' : '已会内容' }}与选材偏好 <small>选填</small></summary>
                  <div class="constraints-body">
                    <label v-if="!goal">已有基础
                      <textarea v-model="form.experience" rows="2" maxlength="400" placeholder="例如，学过 C，第一次使用 Python"></textarea>
                      <span class="hint">{{ personalStart ? '仅作背景记录。可以自己选择从哪里开始。' : '仅作背景记录。其他语言的经验不会自动转成已掌握的知识点。' }}</span>
                    </label>
                    <label v-if="!goal">优先级
                      <select v-model="form.priority"><option v-for="v in [5,4,3,2,1]" :key="v" :value="v">{{ v }}{{ v === 3 ? ' · 默认' : v === 5 ? ' · 最高' : '' }}</option></select>
                    </label>
                    <label v-if="!personalStart" class="check"><input data-field="foundation" v-model="form.reuse_confirmed" type="checkbox" />复用已确认的能力</label>
                    <p v-if="startingPoints.length">{{ personalStart ? '勾选这次想跳过的基础内容，最后的练习会保留。' : '已会的基础可以跳过，最后的练习会保留。' }}</p>
                    <label v-for="topic in startingPoints" :key="topic.id" class="check">
                      <input :data-field="personalStart ? 'foundation' : undefined" v-model="form.known_topic_ids" type="checkbox" :value="topic.id" />
                      {{ topic.name }}
                    </label>
                    <label>可用语言
                      <select data-field="language" v-model="form.language">
                        <option value="any">中英文均可</option><option value="zh-CN">仅中文</option><option value="en">仅英文</option>
                      </select>
                    </label>
                    <label v-if="form.language === 'any'">优先语言
                      <select v-model="form.preferred_language">
                        <option :value="null">无偏好</option><option value="zh-CN">中文优先</option><option value="en">英文优先</option>
                      </select>
                    </label>
                    <label>每次想学多久（分钟）
                      <input v-model.number="sessionMinutes" type="number" min="1" max="1440" placeholder="不限" />
                    </label>
                    <label v-if="!goal">目标日期
                      <input data-field="deadline" v-model="form.deadline" type="date" />
                    </label>
                    <label class="check"><input v-model="form.free_only" type="checkbox" />只看已注明免费的材料</label>
                    <details>
                      <summary>优先考虑的材料形式</summary>
                      <p>偏好的形式缺少合适章节时，仍可推荐其他形式。</p>
                      <label v-for="(title, code) in mediaLabels" :key="code" class="check">
                        <input type="checkbox" v-model="form.media_types" :value="code"
                               :disabled="form.excluded_media_types.includes(code)" />{{ title }}
                      </label>
                    </details>
                    <details>
                      <summary>排除的材料形式（已选 {{ form.excluded_media_types.length }} 项）</summary>
                      <p>主课、补充材料和换课都排除这些形式。没有合适的章节时会标明缺口。</p>
                      <label v-for="(title, code) in mediaLabels" :key="code" class="check">
                        <input type="checkbox" v-model="form.excluded_media_types" :value="code" />{{ title }}
                      </label>
                    </details>
                  </div>
                </details>
                <button v-if="!readOnly" class="primary preview-btn" :disabled="conflict">
                  {{ busy ? '处理中…' : '预览学习路线' }}<ArrowRight :size="17" />
                </button>
            </template>
          </fieldset>
        </form>
        <section v-if="!reviewing" class="goal-sheet route-intro" :class="{ 'missing-info': preview?.missing.length }">
          <template v-if="preview?.missing.length">
            <h2>还需要确认一下</h2>
            <p v-for="(question, i) in preview.missing" :key="i">{{ question }}</p>
            <button v-if="presets.length" class="secondary" @click="mode('preset')">
              {{ presets.length === 1 && presets[0].id === MONTHLY ? '使用月报预设' : '选择预设目标' }}
            </button>
          </template>
          <template v-else>
            <span class="goal-kind">{{ selectedDomain?.title }} · {{ form.kind === 'project' ? '成果型' : form.kind === 'course' ? '课程型' : '技能型' }}</span>
            <h2>{{ goal?.title || form.title || preset?.title || '为自己定一个可检验的目标' }}</h2>
            <p>{{ goal?.criteria || form.criteria || preset?.criteria || '想一想学完后要做出什么成果，以及怎样检查它。' }}</p>
            <p v-if="form.mode === 'manual' && form.target_topic_ids.length">已选 {{ form.target_topic_ids.length }} 个知识点，预览时会补上必要的基础。</p>
            <RouterLink v-if="practice" class="inline-link" to="/exercises">查看练习素材 <ArrowRight :size="15" /></RouterLink>
            <p class="hint">预览会列出每一步的章节、用时和练习要求。确认前不会生成正式任务。</p>
          </template>
        </section>
      </div>

      <div v-if="plan && !readOnly" class="goal-confirm">
        <p v-if="plan.gaps.length && allowGaps">保留现有选材条件。暂缺资料的步骤也会留下，稍后可以补选，不会自动安排时间。</p>
        <p v-else>{{ plan.gaps.length ? '补齐材料后才能确认路线。' : '确认后可以安排学习时间，也可以先开始第一项。' }}</p>
        <div class="goal-confirm-actions">
          <button v-if="!goal" class="goal-text" :disabled="busy || conflict" @click="accept(true)">只保存目标</button>
          <button class="secondary" :disabled="busy" @click="revise()">返回修改</button>
          <button v-if="!plan.gaps.length" class="primary" :disabled="busy || conflict || recordsChanged" @click="accept(false)">
            {{ goal ? '确认路线' : '确认目标和路线' }}
          </button>
          <button v-else-if="allowGaps" class="primary" :disabled="busy || conflict || recordsChanged" @click="accept(false)">
            {{ goal ? '保留缺口并确认路线' : '保留缺口并确认目标和路线' }}
          </button>
        </div>
      </div>
      <div v-if="!goal && (message || editor.draft.value)" class="goal-draft-line">
        <span role="status">{{ message }}</span>
        <button v-if="editor.draft.value" :disabled="busy" class="quiet" @click="discard">
          <Trash2 :size="15" />放弃草稿
        </button>
      </div>
    </section>
  </section>
</template>
