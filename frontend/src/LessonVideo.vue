<script setup lang="ts">
import { computed } from 'vue'
import { CirclePlay, ExternalLink } from '@lucide/vue'
import { localDemo } from './demo'
import { useAccount } from './store'
import type { Step } from './learning'

const props = defineProps<{ material: Step['material'] }>()
const account = useAccount()

// Optional links for the reviewed local syntax demo, never ranked as courses.
const clips: Record<string, { part: number; title: string; duration: string }> = {
  'v1-run': { part: 7, title: '第一个 Python 程序', duration: '05:08' },
  'v1-values': { part: 16, title: '变量', duration: '12:15' },
  'v1-text': { part: 69, title: '字符串的定义和操作', duration: '22:24' },
  'v1-lists': { part: 63, title: '列表的定义语法', duration: '10:37' },
  'v1-branch': { part: 30, title: 'if 语句', duration: '10:28' },
  'v1-loop': { part: 43, title: 'for 循环', duration: '10:16' },
}
const clip = computed(() => {
  if (!localDemo || !account.workspace?.demo_videos ||
    !props.material?.url?.startsWith('https://docs.python.org/')) return
  return clips[props.material.item_id]
})
</script>

<template>
  <a v-if="clip" class="intro-video" target="_blank" rel="noopener noreferrer"
    :href="'https://www.bilibili.com/video/BV1qW4y1a7fU?p=' + clip.part">
    <CirclePlay :size="19" />
    <span>视频 · {{ clip.title }} <ExternalLink :size="14" />
      <small>黑马程序员 · 哔哩哔哩 · {{ clip.duration }}</small>
    </span>
  </a>
</template>

<style scoped>
.intro-video { display: inline-flex; align-items: flex-start; gap: 9px; min-height: 44px; font-weight: 600; }
.intro-video > svg { margin-top: 4px; }
.intro-video span svg { vertical-align: middle; }
.intro-video small { display: block; font-weight: 400; }
.intro-video:hover { text-decoration: underline; text-underline-offset: 4px; }
</style>
