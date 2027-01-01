<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeftRight, BookOpen, Check, ChevronRight, ExternalLink, Plus } from '@lucide/vue'
import { kinds } from './progress'
import { useAccount } from './store'
import type { Preview, PreviewStage } from './learning'

const account = useAccount()
const props = defineProps<{
  goal: Preview['goal']
  stages: PreviewStage[]
  saved: boolean
  busy: boolean
  preferredStage?: number
}>()
const emit = defineEmits<{
  select: [ordinal: number, resource: string]
  preferences: [field: 'foundation' | 'language' | 'deadline']
}>()
const selected = ref(props.preferredStage)
const stage = computed(() => props.stages.find(s => s.ordinal === selected.value)
  ?? props.stages.find(s => s.steps.length) ?? props.stages[0])
const first = computed(() => stage.value?.steps[0])
const minutes = computed(() => props.stages.flatMap(s => s.steps).reduce((sum, step) => sum + step.minutes, 0))
const panel = ref<'chapters' | 'choices'>()
function focusStage(item: PreviewStage) {
  selected.value = item.ordinal
  panel.value = undefined
}
function language(code: string) {
  return code === 'en' ? '英文' : code === 'zh-CN' ? '中文' : code
}
</script>

<template>
  <div class="goal-preview-grid">
    <section class="goal-sheet sketch">
      <span class="goal-kind">{{ kinds[goal.kind] }}型目标</span>
      <div class="goal-line sketch-heading">
        <h2>{{ goal.title }}</h2>
        <slot name="edit" />
      </div>
      <p class="goal-criteria"><span>完成标志</span>{{ goal.criteria }}</p>
      <div class="goal-line sketch-caption">
        <h2>初步路线</h2>
        <small>{{ stages.length }} 个阶段 · 约 {{ minutes }} 分钟</small>
      </div>
      <ol class="sketch-list">
        <li v-for="s in stages" :key="s.ordinal" :class="{ chosen: s === stage }">
          <span class="sketch-number" aria-hidden="true">{{ s.ordinal }}</span>
          <div class="sketch-name">
            <h3><button type="button" :aria-pressed="s === stage" :disabled="busy"
              @click="focusStage(s)">{{ s.title }}</button></h3>
            <small v-if="s.steps.some(step => step.title !== s.title)" class="sketch-topics">
              <span v-for="step in s.steps" :key="step.topic_id">{{ step.title }}</span>
            </small>
            <small v-if="s.skipped.length" class="sketch-skip">
              <Check :size="14" />{{ account.session?.learning_mode?.member ? '本次跳过' : '已会，跳过' }}{{ s.skipped.join('、') }}
            </small>
          </div>
          <div class="sketch-milestone">
            {{ s.milestone }}
            <a v-if="s === stage && first?.material?.url" class="goal-text" target="_blank"
              rel="noopener noreferrer" :href="first.material.url">
              {{ first.material.title }} <ExternalLink :size="14" />
            </a>
            <small v-if="s.gaps.length" class="sketch-gap">缺少 {{ s.gaps.length }} 项材料</small>
          </div>
        </li>
      </ol>
    </section>

    <div class="preview-options">
      <section v-if="stage" class="goal-sheet preview-material" aria-live="polite">
        <h2><BookOpen :size="21" />{{ stage.primary ? '建议从这份材料开始' : '本阶段材料' }}</h2>
        <strong v-if="stage.primary">{{ stage.primary.title }}</strong>
        <p v-if="first?.material && first.material.resource_title === stage.primary?.title">
          {{ language(first.material.language) }} · 第一步约 {{ first.minutes }} 分钟
        </p>
        <p v-if="stage.primary">{{ stage.primary.reason }}</p>
        <p v-else-if="!stage.steps.length">本阶段已跳过，无需再选材料。</p>
        <p v-else>暂未选定主材料，请核对各步的章节和缺口。</p>
        <p v-for="gap in stage.gaps" :key="gap" class="sketch-gap">{{ gap }}</p>
        <div v-if="stage.steps.length" class="goal-line material-actions">
          <button type="button" class="goal-text" :aria-expanded="panel === 'chapters'"
            @click="panel = panel === 'chapters' ? undefined : 'chapters'">
            {{ panel === 'chapters' ? '收起目录' : '查看目录' }}
          </button>
          <button v-if="stage.alternatives.length" type="button" class="goal-text" :aria-expanded="panel === 'choices'"
            @click="panel = panel === 'choices' ? undefined : 'choices'">
            {{ panel === 'choices' ? '收起备选' : '更换材料' }}
          </button>
        </div>
        <ol v-if="panel === 'chapters'" class="material-rows">
          <li v-for="step in stage.steps" :key="step.topic_id">
            <b>{{ step.title }}</b> · {{ step.minutes }} 分钟{{ step.device === 'computer' ? ' · 电脑' : '' }}
            <p>{{ step.completion_rule }}</p>
            <template v-if="step.material">
              <a v-if="step.material.url" class="goal-text" :href="step.material.url" target="_blank"
                rel="noopener noreferrer">{{ step.material.title }} <ExternalLink :size="14" /></a>
              <p v-else>{{ step.material.title }} · {{ step.material.location || '线下材料' }}</p>
              <small>{{ step.material.resource_title }} · {{ language(step.material.language) }}</small>
            </template>
            <p>{{ step.reason }}</p>
          </li>
        </ol>
        <ul v-if="panel === 'choices'" class="material-rows">
          <li v-for="other in stage.alternatives" :key="other.resource_id">
            <b>{{ other.title }}</b>
            <p>{{ other.reason }}</p>
            <button type="button" class="goal-text" :disabled="busy"
              @click="emit('select', stage.ordinal, other.resource_id)">
              <ArrowLeftRight :size="16" />换用这份材料
            </button>
          </li>
        </ul>
      </section>
      <section class="goal-sheet preview-adjust">
        <div class="goal-line"><h2>进一步个性化</h2><small>可跳过</small></div>
        <button type="button" :disabled="busy" @click="emit('preferences', 'foundation')">
          <Plus :size="18" />{{ account.session?.learning_mode?.member ? '起点' : '已会内容' }}与选材偏好<ChevronRight :size="17" />
        </button>
        <button type="button" :disabled="busy" @click="emit('preferences', 'language')">
          <Plus :size="18" />设置语言、形式和费用<ChevronRight :size="17" />
        </button>
        <button v-if="!saved" type="button" :disabled="busy" @click="emit('preferences', 'deadline')">
          <Plus :size="18" />{{ goal.deadline ? '修改目标截止日期' : '添加目标截止日期' }}<ChevronRight :size="17" />
        </button>
      </section>
    </div>
  </div>
</template>
