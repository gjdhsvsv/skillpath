<script setup lang="ts">
import { Play } from '@lucide/vue'
import { useStudy } from './study'

const props = defineProps<{ taskId: string; title: string; compact?: boolean; material?: { item_id: string } | null }>()
const flow = useStudy()
</script>

<template>
  <div class="launch-study">
    <button :class="compact ? 'quiet' : 'secondary'" :disabled="flow.busy"
      :aria-label="compact ? '开始学习：' + title : '开始学习'"
      @click="flow.open({task_id:props.taskId, title:props.title, material:props.material})">
      <Play :size="15" />开始学习
    </button>
  </div>
</template>
