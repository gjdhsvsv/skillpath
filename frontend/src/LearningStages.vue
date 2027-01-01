<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronRight, ExternalLink, Flag, Lightbulb, Play } from '@lucide/vue'
import { MONTHLY, type Goal, type Route, type Step, type TopicOption } from './learning'
import { stateNames } from './progress'
import { useStudy } from './study'
import { useAccount } from './store'
import { isPilotReadOnly } from './pilot'
import StartStudy from './StartStudy.vue'
import { lessonPath } from './lesson'
import { contextualTitle } from './lessonContent'

type Stage = Route['stages'][number]
const props = defineProps<{ goal: Goal; stages: Stage[]; topics?: TopicOption[]; mainNode?: string }>()
const flow = useStudy()
const account = useAccount()
const pilot = computed(() => !!account.session?.learning_mode?.member)
const readOnly = computed(() => isPilotReadOnly(account.session?.learning_mode))
const lessons = computed(() => readOnly.value || account.session?.learning_mode?.features?.includes('lesson_v2'))
const label = (s: Step) => lessons.value ? contextualTitle(props.goal.template_id, s.topic_id, s.title) : s.title
const active = computed(() => props.goal.state === 'active')
const steps = computed(() => props.stages.flatMap(s => s.steps).filter(s => s.state !== 'skipped'))
const completed = computed(() => steps.value.filter(s => s.state === 'completed').length)
const totalMinutes = computed(() => steps.value.reduce((sum, step) => sum + step.minutes, 0))
const current = computed(() => {
  if (lessons.value && props.mainNode) return steps.value.find(s => s.node_id === props.mainNode)
  const pending = steps.value.filter(s => s.state !== 'completed')
  const live = flow.active
  if (!live || live.recommendation_id) return pending[0]
  return pending.find(s => s.task_id === live.task_id) ?? pending[0]
})
const currentStage = computed(() => props.stages.find(s => current.value && s.steps.includes(current.value)))
const activity = computed(() => flow.study?.tasks.find(t => !t.recommendation_id && t.task_id === current.value?.task_id
  && t.goal_ids.includes(props.goal.id) && t.material?.item_id === current.value?.material?.item_id))
const session = computed(() => flow.study?.sessions.find(s => !s.recommendation_id && s.task_id === current.value?.task_id))
const position = computed(() => session.value?.position ?? activity.value?.position)
const topic = computed(() => props.topics?.find(t => t.id === current.value?.topic_id))
const expanded = ref(new Set([currentStage.value?.ordinal ?? props.stages.at(-1)?.ordinal]))
watch(() => currentStage.value?.ordinal, ordinal => {
  if (ordinal !== undefined) expanded.value.add(ordinal)
})

function toggle(ordinal: number) {
  if (expanded.value.has(ordinal)) expanded.value.delete(ordinal)
  else expanded.value.add(ordinal)
}
function stateOf(stage: Stage) {
  const included = stage.steps.filter(step => step.state !== 'skipped')
  if (!stage.steps.length) return '无待做练习'
  if (!included.length) return '已跳过'
  if (included.some(s => s.state === 'review')) return '待复核'
  if (included.every(s => s.state === 'completed')) return '已完成'
  if (stage === currentStage.value) {
    if (active.value) return '进行中'
    return props.goal.state === 'paused' ? '已暂停' : '未完成'
  }
  return '待学习'
}
function timeLabel(step: Step) {
  if (step !== current.value || !activity.value) return step.minutes + ' 分钟'
  const { estimate_source, estimated_min } = activity.value
  if (estimated_min === null) return '剩余时间待定'
  return (estimate_source === 'user' || estimate_source === 'position' ? '预计还需 ' : '约 ') + estimated_min + ' 分钟'
}
</script>

<template>
  <div class="learning-route">
    <ol class="route-stages" aria-label="学习路线">
      <li v-for="stage in stages" :key="stage.ordinal" :class="{
        'is-current': stage === currentStage, 'is-finished': stateOf(stage) === '已完成',
      }">
        <span class="stage-dot" aria-hidden="true"><Check v-if="stateOf(stage) === '已完成'" :size="16" /></span>
        <section class="goal-sheet stage-body">
          <div class="stage-header">
            <span class="stage-no">{{ String(stage.ordinal).padStart(2, '0') }}</span>
            <h3>
              <button :aria-expanded="expanded.has(stage.ordinal)" :aria-controls="'stage-' + stage.ordinal"
                @click="toggle(stage.ordinal)">{{ stage.title }}</button>
            </h3>
            <span class="stage-state">{{ stateOf(stage) }}</span>
            <ChevronDown :size="19" :class="{ opened: expanded.has(stage.ordinal) }" aria-hidden="true" />
          </div>
          <div v-show="expanded.has(stage.ordinal)" :id="'stage-' + stage.ordinal" class="stage-content">
            <ul class="route-steps">
              <li v-for="step in stage.steps" :key="step.task_id" :class="{ 'current-step': step === current }">
                <span class="step-dot" :class="step.state" aria-hidden="true">
                  <Check v-if="step.state === 'completed'" :size="16" />
                </span>
                <div class="step-info">
                  <h2 v-if="step === current">{{ label(step) }}</h2>
                  <strong v-else>{{ label(step) }}</strong>
                  <span v-if="step.state === 'skipped'"> · 已跳过</span>
                  <span v-if="step.state === 'completed'"> · 已完成</span>
                  <span v-if="step.state === 'review'"> · 完成依据待复核</span>
                  <p v-if="!lessons && step === current && position" class="route-position">上次记录 · {{ position }}</p>
                  <p class="step-meta">
                    {{ timeLabel(step) }}{{ step.device === 'computer' ? ' · 电脑' : '' }}
                    <template v-if="step.material">
                      · <a v-if="step.material.url" :href="step.material.url" target="_blank" rel="noopener noreferrer">
                        <span>{{ step.material.title }}</span><ExternalLink :size="13" aria-hidden="true" />
                      </a>
                      <span v-else>{{ step.material.title }} · {{ step.material.location || '线下材料' }}</span>
                    </template>
                  </p>
                  <p v-if="!step.material" class="step-gap">该章节已下架，请暂用其他材料。</p>
                  <details v-if="!lessons || goal.template_id === MONTHLY" class="step-reading">
                    <summary>练习要求与材料</summary>
                    <p>{{ step.completion_rule }}</p>
                    <p v-if="step.material">
                      {{ stage.primary_title === step.material.resource_title ? '主选 · ' : '' }}{{ step.material.resource_title }}
                      · {{ step.material.language === 'zh-CN' ? '中文' : step.material.language === 'en' ? '英文' : step.material.language }}
                    </p>
                    <p>{{ step.reason }}</p>
                  </details>
                </div>
                <template v-if="active && (step === current || (pilot && step.state !== 'skipped'))">
                  <RouterLink v-if="step.state === 'review'" class="secondary"
                    :to="pilot && step.node_id ? { path: '/goals/' + goal.id, query: { review_node: step.node_id } } : '/privacy?tab=bin'">
                    复核完成依据
                  </RouterLink>
                  <RouterLink v-if="lessons && step.node_id" class="secondary"
                    :to="{path: lessonPath(goal.id), query: {step: step.node_id}}">打开步骤</RouterLink>
                  <template v-else-if="!readOnly && step.task_id && step.material && (pilot || step.state !== 'review')">
                    <button v-if="step === current && position && activity" class="primary" :disabled="flow.busy" @click="flow.open(activity)">
                      <Play :size="15" />继续学习
                    </button>
                    <StartStudy v-else :compact="step !== current" :task-id="step.task_id" :title="step.title" :material="step.material" />
                  </template>
                  <RouterLink v-else-if="!readOnly && step.state !== 'review'" class="secondary" :to="{ path: '/resources', query: { goal_id: goal.id } }">重新选材</RouterLink>
                </template>
              </li>
            </ul>
            <p v-if="!stage.steps.length" class="stage-empty">本阶段没有待做练习。</p>
            <p class="stage-milestone"><Flag :size="19" /><strong>阶段实践</strong>{{ stage.milestone }}</p>
          </div>
        </section>
      </li>
    </ol>

    <aside class="route-aside" aria-label="目标进度与说明">
      <section class="goal-sheet route-progress">
        <h2>目标进度</h2>
        <strong v-if="steps.length">已完成 {{ completed }} / {{ steps.length }} 项练习</strong>
        <strong v-else>暂无计入进度的练习</strong>
        <progress v-if="steps.length" :value="completed" :max="steps.length" aria-label="已完成练习"></progress>
        <p>{{ stages.length }} 个阶段<template v-if="steps.length"> · 练习约 {{ totalMinutes }} 分钟</template></p>
        <p v-if="!active">目标{{ stateNames[goal.state] }}。已有的练习记录仍可查看。</p>
        <p v-else-if="pilot && !steps.length">路线已保留。可以先记下想法，合适的资料到位后再选。</p>
        <p v-else-if="!current">请对照最终成果核对完成条件，由你确认是否达成。</p>
        <div class="progress-links">
          <RouterLink v-if="active && (!pilot || steps.some(s => s.material))" to="/calendar" class="goal-text">安排学习时间</RouterLink>
          <RouterLink v-if="goal.template_id === MONTHLY" to="/exercises" class="goal-text">查看练习素材</RouterLink>
          <RouterLink v-if="!current" :to="{ path: '/outcomes', query: { goal_id: goal.id } }" class="goal-text">查看或记录成果</RouterLink>
        </div>
      </section>
      <section v-if="current" class="goal-sheet route-reason">
        <h2><Lightbulb :size="22" />为什么学这一步？</h2>
        <p v-if="topic?.description">{{ topic.description }}</p>
        <p v-if="!lessons || goal.template_id === MONTHLY">{{ current.reason }}</p>
        <div class="reason-links">
          <RouterLink v-if="lessons" :to="lessonPath(goal.id)">进入当前步骤 <ChevronRight :size="17" /></RouterLink>
          <a v-else-if="current.material?.url" :href="current.material.url" target="_blank" rel="noopener noreferrer">
            {{ current === steps[0] ? '打开第一节' : '打开下一节' }} <ExternalLink :size="16" aria-hidden="true" />
          </a>
          <RouterLink :to="{ path: '/knowledge', query: { goal_id: goal.id, topic_id: current.topic_id } }">
            查看前置知识 <ChevronRight :size="17" />
          </RouterLink>
          <RouterLink :to="{ path: '/resources', query: { goal_id: goal.id } }">
            查看或更换材料 <ChevronRight :size="17" />
          </RouterLink>
        </div>
      </section>
    </aside>
  </div>
</template>
