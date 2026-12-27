<script setup lang="ts">
import { ExternalLink, BookOpen, Check, ArrowLeftRight } from '@lucide/vue'
import type { PreviewStage, Route } from './learning'

defineProps<{
  stages: (PreviewStage | Route['stages'][number])[]
  busy: boolean
}>()
defineEmits<{ select: [ordinal: number, resource: string] }>()
</script>

<template>
  <ol class="stages">
    <li v-for="stage in stages" :key="stage.ordinal" class="stage">
      <span class="marker">{{ stage.ordinal }}</span>
      <section>
        <h3>{{ stage.title }}</h3>
        <p class="milestone">{{ stage.milestone }}</p>
        <div v-if="'primary' in stage">
          <p v-if="stage.skipped.length" class="skipped">
            <Check :size="16" />已会，跳过{{ stage.skipped.join('、') }}
          </p>
          <div v-if="stage.primary" class="material">
            <strong><BookOpen :size="17" />主选 · {{ stage.primary.title }}</strong>
            <p>{{ stage.primary.reason }}</p>
            <details v-if="stage.alternatives.length">
              <summary>查看备选（{{ stage.alternatives.length }}）</summary>
              <div v-for="other in stage.alternatives" :key="other.resource_id" class="alternative">
                <b>{{ other.title }}</b>
                <p>{{ other.reason }}</p>
                <button class="secondary" :disabled="busy" @click="$emit('select', stage.ordinal, other.resource_id)">
                  <ArrowLeftRight :size="15" />换用这份材料
                </button>
              </div>
            </details>
          </div>
        </div>
        <p v-else-if="stage.primary_title" class="chapter-label">主选 · {{ stage.primary_title }}</p>
        <p v-else-if="!stage.steps.length" class="skipped"><Check :size="16" />已会，跳过本阶段</p>
        <ul class="steps">
          <li v-for="step in stage.steps" :key="step.topic_id">
            <div class="step-title">
              <b>{{ step.title }}<span v-if="step.state === 'skipped'"> · 已跳过</span><span v-if="step.state === 'completed'"> · 已完成</span><span v-if="step.state === 'review'"> · 完成依据待复核</span></b><span>{{ step.minutes }} 分钟{{ step.device === 'computer' ? ' · 电脑' : '' }}</span>
            </div>
            <p>{{ step.completion_rule }}</p>
            <template v-if="step.material">
              <a v-if="step.material.url" :href="step.material.url" target="_blank" rel="noopener noreferrer">
                {{ step.material.title }} <ExternalLink :size="14" />
              </a>
              <span v-else>{{ step.material.title }} · {{ step.material.location || '线下材料' }}</span>
              <span class="chapter-lang">{{ step.material.language === 'en' ? '英文' : step.material.language === 'zh-CN' ? '中文' : step.material.language }}</span>
              <small>{{ step.material.resource_title }} · {{ step.reason }}</small>
            </template>
            <p v-else class="issue">{{ 'primary' in stage ? step.reason : '该章节已下架，请暂用其他材料。' }}</p>
          </li>
        </ul>
      </section>
    </li>
  </ol>
</template>
