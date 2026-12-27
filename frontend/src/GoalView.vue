<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft, ArrowRight, CheckCircle2, ExternalLink, FileSpreadsheet,
  ListChecks, RefreshCw, SlidersHorizontal, Trash2,
} from '@lucide/vue'
import { useAccount } from './store'
import { explain, status } from './api'
import { learning, optionsOf, type Domain, type Form, type Goal, type Preview, type Route } from './learning'
import { useGoalDraft } from './useGoalDraft'
import LearningStages from './LearningStages.vue'
import GoalAssistant from './GoalAssistant.vue'
import StartStudy from './StartStudy.vue'
import './goals.css'

const account = useAccount()
const route = useRoute()
const router = useRouter()
const sessionToken = account.session!.csrf_token
const api = learning(sessionToken)
const domain = ref<Domain>()
const goal = ref<Goal>()
const preview = ref<Preview>()
const confirmed = ref<Route>()
const ready = ref(false)
const busy = ref(false)
const committing = ref(false)
const issue = ref('')
const result = ref<HTMLElement>()
const preset = computed(() => domain.value?.presets[0])
const modes = [
  { label: '使用预设', value: 'preset' },
  { label: '一句话描述', value: 'sentence' },
  { label: '手动填写', value: 'manual' },
] as const

const form = reactive<Form>({
  mode: 'preset', analysis_id: null, description: '', title: '', criteria: '', deadline: null,
  known_topic_ids: [], language: 'any', free_only: true, preferred_language: null,
  session_min: null, selected_resources: {},
})
onBeforeRouteLeave(to => !committing.value || !account.session || to.path === '/login')
const editor = useGoalDraft(api, form)
const sessionMinutes = computed({
  get: () => form.session_min ?? '',
  set: (value: string | number) => { form.session_min = value === '' ? null : Number(value) },
})
const { message, error, conflict } = editor
const plan = computed(() => preview.value?.plan)
const steps = computed(() => (confirmed.value?.stages ?? plan.value?.stages ?? []).flatMap(s => s.steps))
const first = computed(() => steps.value.find(s => s.state !== 'completed'))
const minutes = computed(() => steps.value.reduce((sum, step) => sum + step.minutes, 0))

function mode(value: Form['mode']) {
  form.analysis_id = null
  form.mode = value
  form.title = value === 'preset' ? preset.value!.title : ''
  form.criteria = value === 'preset' ? preset.value!.criteria : ''
  issue.value = ''
}
watch(form, () => { preview.value = undefined }, { flush: 'sync' })
watch(() => [form.language, ...form.known_topic_ids], () => {
  form.selected_resources = {}
  if (form.language !== 'any') form.preferred_language = null
}, { flush: 'sync' })

onMounted(async () => {
  try {
    domain.value = await api.domain()
    if (route.params.id) {
      const current = await api.goal(String(route.params.id))
      goal.value = current
      if (current.state === 'active') confirmed.value = await api.route(current.id)
      else {
        Object.assign(form, current.options)
        await showPreview(false)
      }
    } else {
      mode('preset')
      await editor.open()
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
      : await api.preview(form, preset.value!.id)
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

function editCandidate({ title, criteria, analysis_id }: { title: string; criteria: string | null; analysis_id?: string }) {
  mode('manual')
  form.analysis_id = analysis_id ?? null
  form.title = title
  form.criteria = criteria ?? ''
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
      <p class="caption">Python · 已确认路线</p>
      <h1>{{ goal.title }}</h1>
      <p>{{ goal.criteria }}</p>
      <section v-if="first" class="first-step">
        <div>
          <span class="caption">{{ first === steps[0] ? '从这里开始' : '接下来' }} · {{ first.minutes }} 分钟</span>
          <h2>{{ first.title }}</h2>
          <p>{{ first.completion_rule }}</p>
        </div>
        <div class="actions">
          <a v-if="first.material" class="primary" :href="first.material.url" target="_blank" rel="noopener noreferrer">
            {{ first === steps[0] ? '打开第一节' : '打开下一节' }} <ExternalLink :size="16" />
          </a>
          <StartStudy v-if="first.task_id" :title="first.title" :task-id="first.task_id" />
          <RouterLink to="/exercises" class="secondary">查看练习素材</RouterLink>
          <RouterLink to="/calendar" class="secondary">安排学习时间</RouterLink>
        </div>
      </section>
      <h2>学习路线 <small>{{ steps.length }} 步 · 约 {{ minutes }} 分钟</small></h2>
      <LearningStages :stages="confirmed.stages" :busy="false" />
    </div>
    <div v-else-if="ready && domain && preset" class="editor-grid">
      <form class="goal-form" @submit.prevent="showPreview()">
        <p class="caption">Python · 项目练习</p>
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
                  placeholder="我想用 Python 把门店的 Excel 月报合并到一起。"></textarea>
              </label>
              <p class="hint">预览只在本机匹配月报练习。你可以修改建议，或直接使用预设。</p>
              <GoalAssistant :api="api" :form="form" :current-draft="currentDraft"
                @adopt="editCandidate" />
            </template>
            <template v-else>
              <button v-if="form.analysis_id" class="inline-link" type="button" @click="mode('manual')">
                放弃 AI 建议，重新手填
              </button>
              <label>学习目标
                <input v-model="form.title" maxlength="200" placeholder="例如，合并不同门店的月报" required />
              </label>
              <label>怎样算完成
                <textarea v-model="form.criteria" rows="3" maxlength="1000" placeholder="留空沿用月报练习的完成条件"></textarea>
              </label>
            </template>
          </template>
          <template v-else>
            <h2>{{ goal.title }}</h2>
            <p>{{ goal.criteria }}</p>
          </template>
          <details class="constraints">
            <summary><SlidersHorizontal :size="16" />已会内容与选材偏好 <small>选填</small></summary>
            <div class="constraints-body">
              <p>已会的基础可以跳过</p>
              <label v-for="topic in domain.starting_points" :key="topic.id" class="check">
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
              <p class="hint">本次仅推荐已复核的免费材料。</p>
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
          <button v-if="!goal && form.mode === 'sentence'" class="inline-link" @click="editCandidate(preview.goal)">编辑建议</button>
          <div v-if="plan.gaps.length" class="issue" role="status">
            有 {{ plan.gaps.length }} 项缺少合适的材料。可以调整语言限制，或先保存目标。
          </div>
          <div class="actions">
            <button v-if="!plan.gaps.length" class="primary" :disabled="busy" @click="accept(false)">
              <CheckCircle2 :size="17" />{{ goal ? '确认路线' : '确认目标和路线' }}
            </button>
            <button v-if="!goal" class="secondary" :disabled="busy" @click="accept(true)">只保存目标</button>
          </div>
          <p class="hint">确认后即可打开第一节。你可以稍后再安排学习时间。</p>
          <LearningStages :stages="plan.stages" :busy="busy" @select="choose" />
        </template>
        <template v-else-if="preview?.missing.length">
          <h2>还需要确认一下</h2>
          <p v-for="(question, i) in preview.missing" :key="i">{{ question }}</p>
          <button class="secondary" @click="mode('preset')">使用月报预设</button>
        </template>
        <div v-else class="route-intro">
          <div class="file-art" aria-hidden="true">
            <div><FileSpreadsheet :size="26" />门店甲</div>
            <div><FileSpreadsheet :size="26" />门店乙</div>
            <ArrowRight :size="22" />
            <div><ListChecks :size="26" />汇总表</div>
          </div>
          <p class="caption">本次练习</p>
          <h2>{{ preset.title }}</h2>
          <p>从几份列名不同的表格出发，用 Python 得到一份能核对、下个月还能复用的汇总表。</p>
          <RouterLink class="inline-link" to="/exercises">查看练习素材 <ArrowRight :size="15" /></RouterLink>
          <p class="hint">预览会列出每一步的章节、用时和练习要求。确认前不会生成正式任务。</p>
        </div>
      </section>
    </div>
  </section>
</template>
