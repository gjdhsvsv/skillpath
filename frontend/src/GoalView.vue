<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft, ArrowRight, CheckCircle2, ExternalLink, FileSpreadsheet,
  ListChecks, RefreshCw, SlidersHorizontal, Trash2,
} from '@lucide/vue'
import { useAccount } from './store'
import { explain, status } from './api'
import {
  learning, MONTHLY, optionsOf, type Domain, type Form, type Goal, type GoalSuggestion, type Preview, type Route,
} from './learning'
import { useGoalDraft, useGoalPresets } from './useGoalDraft'
import LearningStages from './LearningStages.vue'
import GoalAssistant from './GoalAssistant.vue'
import StartStudy from './StartStudy.vue'
import './goals.css'

const account = useAccount()
const route = useRoute()
const router = useRouter()
const sessionToken = account.session!.csrf_token
const api = learning(sessionToken)
const domains = ref<Domain[]>([])
const domain = computed(() => domains.value.find(d => d.id === 'python'))
const selectedDomain = computed(() => domains.value.find(d => d.id === form.domain_id))
const goal = ref<Goal>()
const preview = ref<Preview>()
const confirmed = ref<Route>()
const ready = ref(false)
const busy = ref(false)
const committing = ref(false)
const issue = ref('')
const result = ref<HTMLElement>()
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
const editor = useGoalDraft(api, form)
const { presets, preset, startingPoints, changeMode, editSuggestion, restore } = useGoalPresets(form, domain)
const sessionMinutes = computed({
  get: () => form.session_min ?? '',
  set: (value: string | number) => { form.session_min = value === '' ? null : Number(value) },
})
const { message, error, conflict } = editor
const plan = computed(() => preview.value?.plan)
const steps = computed(() => (confirmed.value?.stages ?? plan.value?.stages ?? []).flatMap(s => s.steps))
const first = computed(() => steps.value.find(s => s.state !== 'completed' && s.state !== 'skipped'))
const minutes = computed(() => steps.value.reduce((sum, step) => sum + (step.state === 'skipped' ? 0 : step.minutes), 0))

function mode(value: Form['mode'], id?: string) {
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

onMounted(async () => {
  try {
    domains.value = await api.domains()
    if (route.params.id) {
      const current = await api.goal(String(route.params.id))
      goal.value = current
      form.domain_id = current.domain_id
      form.kind = current.kind
      if (current.state !== 'pending') confirmed.value = await api.route(current.id)
      else {
        form.mode = current.template_id ? 'preset' : 'manual'
        form.template_id = current.template_id
        Object.assign(form, current.options)
        restore()
        await showPreview(false)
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
})

async function showPreview(focus = true) {
  if (busy.value) return
  busy.value = true
  issue.value = ''
  try {
    if (!goal.value && !(await editor.flush(true))) return
    preview.value = goal.value
      ? await api.previewSaved(goal.value, optionsOf(form))
      : await api.preview(form)
    if (focus) {
      await nextTick()
      result.value?.focus({ preventScroll: true })
      if (window.matchMedia('(max-width: 820px)').matches) {
        result.value?.scrollIntoView({ block: 'start' })
      }
    }
  } catch (err) {
    issue.value = explain(err)
  } finally {
    busy.value = false
  }
}

async function choose(ordinal: number, id: string) {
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
      const routeData = await api.confirm(goal.value.id, shown.input_revision, shown.goal.options)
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
  <section class="goal-view">
    <div class="editor-head">
      <RouterLink to="/workspace" aria-label="返回工作台"><ArrowLeft :size="16" />工作台</RouterLink>
      <span role="status">{{ message }}</span>
      <button v-if="ready && !goal && editor.draft.value" :disabled="busy" class="quiet" @click="discard">
        <Trash2 :size="15" />放弃草稿
      </button>
    </div>
    <p v-if="issue" class="issue" role="alert">{{ issue }}</p>
    <p v-if="!ready && !issue" role="status">正在准备学习材料…</p>
    <div v-if="ready && confirmed && goal" class="route-read">
      <p class="caption">{{ selectedDomain?.title }} · 已确认路线</p>
      <h1>{{ goal.title }}</h1>
      <p>{{ goal.criteria }}</p>
      <div class="study-line goal-tools">
        <RouterLink :to="{path: '/goals', query: {id: goal.id}}" class="study-link">管理目标与任务</RouterLink>
        <RouterLink :to="{path: '/knowledge', query: {goal_id: goal.id}}" class="study-link">查看知识图谱</RouterLink>
        <RouterLink :to="{path: '/resources', query: {goal_id: goal.id}}" class="study-link">查看或更换材料</RouterLink>
      </div>
      <section v-if="first && goal.state === 'active'" class="first-step">
        <div>
          <span class="caption">{{ first === steps[0] ? '从这里开始' : '接下来' }} · {{ first.minutes }} 分钟</span>
          <h2>{{ first.title }}</h2>
          <p>{{ first.completion_rule }}</p>
        </div>
        <div class="actions">
          <span v-if="first.material && !first.material.url">{{ first.material.title }} · {{ first.material.location || '线下材料' }}</span>
          <a v-if="first.material?.url" class="primary" :href="first.material.url" target="_blank" rel="noopener noreferrer">
            {{ first === steps[0] ? '打开第一节' : '打开下一节' }} <ExternalLink :size="16" />
          </a>
          <RouterLink v-if="first.state === 'review'" to="/privacy?tab=bin" class="secondary">复核完成依据</RouterLink>
          <StartStudy v-else-if="first.task_id && first.material" :title="first.title" :task-id="first.task_id" :material="first.material" />
          <RouterLink v-else class="secondary" :to="{path: '/resources', query: {goal_id: goal.id}}">重新选材</RouterLink>
          <RouterLink v-if="goal.template_id === MONTHLY" to="/exercises" class="secondary">查看练习素材</RouterLink>
          <RouterLink to="/calendar" class="secondary">安排学习时间</RouterLink>
        </div>
      </section>
      <h2>学习路线 <small>{{ steps.length }} 步 · 约 {{ minutes }} 分钟</small></h2>
      <LearningStages :stages="confirmed.stages" :busy="false" />
    </div>
    <div v-else-if="ready && domain" class="editor-grid">
      <form class="goal-form" @submit.prevent="showPreview()">
        <p class="caption">{{ selectedDomain?.title }} · {{ form.kind === 'project' ? '项目练习' : form.kind === 'course' ? '课程学习' : '技能学习' }}</p>
        <h1>{{ goal ? '继续选材' : '新建学习目标' }}</h1>
        <fieldset :disabled="busy">
          <template v-if="!goal">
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
              <GoalAssistant :api="api" :form="form" :current-draft="currentDraft"
                @adopt="editCandidate({ source: 'ai', goal: $event })" />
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
                请核对完成条件和时间要求。目标日期可在「已会内容与选材偏好」中设置。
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
                <label v-if="form.target_topic_ids.length">学习要求
                  <select v-model="form.required_level">
                    <option value="understood">能理解并解释</option><option value="applied">能独立应用</option>
                  </select>
                </label>
              </template>
            </template>
          </template>
          <template v-else>
            <h2>{{ goal.title }}</h2>
            <p>{{ goal.criteria }}</p>
          </template>
          <details class="constraints">
            <summary><SlidersHorizontal :size="16" />已会内容与选材偏好 <small>选填</small></summary>
            <div class="constraints-body">
              <label v-if="!goal">已有基础
                <textarea v-model="form.experience" rows="2" maxlength="400" placeholder="例如，学过 C，第一次使用 Python"></textarea>
                <span class="hint">仅作背景记录。其他语言的经验不会自动转成已掌握的知识点。</span>
              </label>
              <label v-if="!goal">优先级
                <select v-model="form.priority"><option v-for="v in [5,4,3,2,1]" :key="v" :value="v">{{ v }}{{ v === 3 ? ' · 默认' : v === 5 ? ' · 最高' : '' }}</option></select>
              </label>
              <label class="check"><input v-model="form.reuse_confirmed" type="checkbox" />复用已确认的能力</label>
              <p v-if="startingPoints.length">已会的基础可以跳过，最后的练习会保留。</p>
              <label v-for="topic in startingPoints" :key="topic.id" class="check">
                <input v-model="form.known_topic_ids" type="checkbox" :value="topic.id" />
                {{ topic.name }}
              </label>
              <label>可用语言
                <select v-model="form.language">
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
                <input v-model="form.deadline" type="date" />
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
          <button class="primary preview-btn" :disabled="conflict">
            {{ busy ? '处理中…' : '预览学习路线' }}<ArrowRight :size="17" />
          </button>
        </fieldset>
        <div v-if="error" class="issue" role="alert">
          {{ error }}
          <button v-if="!conflict" type="button" class="quiet" @click="editor.flush(true)"><RefreshCw :size="15" />重试</button>
          <RouterLink v-else to="/workspace">返回工作台核对</RouterLink>
        </div>
      </form>
      <section ref="result" class="route-result" tabindex="-1" aria-label="路线预览">
        <template v-if="preview && plan">
          <p class="caption">{{ plan.stages.length }} 个阶段 · {{ steps.length }} 步 · 约 {{ minutes }} 分钟</p>
          <h2>{{ preview.goal.title }}</h2>
          <p>{{ preview.goal.criteria }}</p>
          <button v-if="!goal && form.mode === 'sentence'" class="inline-link"
            @click="editCandidate({ source: 'local', goal: preview.goal })">编辑建议</button>
          <div v-if="plan.gaps.length" class="issue" role="status">
            有 {{ plan.gaps.length }} 项缺少合适的材料。请核对语言、费用和排除的材料形式，或导入自己的材料。
            <RouterLink class="study-link" to="/resources">导入材料</RouterLink>
          </div>
          <div class="actions">
            <button v-if="!plan.gaps.length" class="primary" :disabled="busy" @click="accept(false)">
              <CheckCircle2 :size="17" />{{ goal ? '确认路线' : '确认目标和路线' }}
            </button>
            <button v-if="!goal" class="secondary" :disabled="busy" @click="accept(true)">只保存目标</button>
          </div>
          <p v-if="!plan.gaps.length" class="hint">确认后即可打开第一节。你可以稍后再安排学习时间。</p>
          <LearningStages :stages="plan.stages" :busy="busy" @select="choose" />
        </template>
        <template v-else-if="preview?.missing.length">
          <h2>还需要确认一下</h2>
          <p v-for="(question, i) in preview.missing" :key="i">{{ question }}</p>
          <button v-if="presets.length" class="secondary" @click="mode('preset')">
            {{ presets.length === 1 && presets[0].id === MONTHLY ? '使用月报预设' : '选择预设目标' }}
          </button>
        </template>
        <div v-else-if="form.mode === 'manual' && form.target_topic_ids.length" class="route-intro">
          <p class="caption">自选路线 · {{ selectedDomain?.title }}</p>
          <h2>{{ goal?.title || form.title || '为自己定一个可检验的目标' }}</h2>
          <p>已选 {{ form.target_topic_ids.length }} 个知识点。预览会列出需要的基础、可用材料和练习顺序。</p>
        </div>
        <div v-else class="route-intro">
          <div v-if="preset?.id === MONTHLY" class="file-art" aria-hidden="true">
            <div><FileSpreadsheet :size="26" />门店甲</div>
            <div><FileSpreadsheet :size="26" />门店乙</div>
            <ArrowRight :size="22" />
            <div><ListChecks :size="26" />汇总表</div>
          </div>
          <p class="caption">本次练习</p>
          <h2>{{ goal?.title || form.title || preset?.title || '为自己定一个可检验的目标' }}</h2>
          <template v-if="preset?.id === MONTHLY">
            <p>从几份列名不同的表格出发，用 Python 得到一份能核对、下个月还能复用的汇总表。</p>
            <RouterLink class="inline-link" to="/exercises">查看练习素材 <ArrowRight :size="15" /></RouterLink>
          </template>
          <p v-else>{{ goal?.criteria || form.criteria || preset?.criteria || '想一想学完后要做出什么成果，以及怎样检查它。' }}</p>
          <p class="hint">预览会列出每一步的章节、用时和练习要求。确认前不会生成正式任务。</p>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.original-goal { overflow-wrap: anywhere; }
.original-goal p { color: var(--ink); white-space: pre-wrap; margin: 6px 0; }
</style>
