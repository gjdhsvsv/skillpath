<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { client, type Result } from './api'
import type { Options } from './learning'

type Item = {
  resource_id: string; item_id: string; topic_id: string; version: number
  resource_title: string; title: string; location: string; minutes: number
  guidance: string; stage: number; stage_title: string
}
type Practices = {items: Item[]; unavailable: string[]}
const props = defineProps<{ templateId: string; goalId?: string; topicId?: string; preferences?: Options }>()
const result = ref<Practices>()
const failed = ref(false)
const items = computed(() => (result.value?.items ?? []).filter(item =>
  (!props.topicId || props.topicId === item.topic_id) && !props.preferences?.known_topic_ids.includes(item.topic_id)))
let version = 0
async function refresh() {
  const v = ++version
  const prefs = props.preferences
  failed.value = false
  try {
    const response = await client.get<Result<Practices>>('/case-practices/' + props.templateId, {
      baseURL: '/api/v2',
      params:{ goal_id:props.goalId, language:prefs?.language, free_only:prefs?.free_only,
        exclude_project:prefs?.excluded_media_types.includes('project') },
    })
    if (v === version) result.value = response.data.data
  } catch {
    if (v === version) { result.value = undefined; failed.value = true }
  }
}
watch(() => [props.templateId, props.goalId, props.preferences], () => {
  result.value = undefined
  void refresh()
}, {immediate:true,deep:true})
onMounted(() => {
  window.addEventListener('focus',refresh)
  window.addEventListener('pageshow',refresh)
})
onUnmounted(() => {
  version++
  window.removeEventListener('focus',refresh)
  window.removeEventListener('pageshow',refresh)
})
</script>

<template>
  <div v-if="items.length || !topicId || result?.unavailable.includes(topicId) || failed" class="case-practice">
    <p v-if="failed">补充练习暂时无法读取。<button class="quiet" type="button" @click="refresh">重试</button></p>
    <p v-else-if="topicId && result?.unavailable.includes(topicId)">
      原练习已下架或版本已变，原来的记录和备忘仍保留。
      <RouterLink :to="{path:'/history', query:{goal_id:goalId}}">查看当时的学习记录</RouterLink>
    </p>
    <p v-else-if="!topicId && result && !items.length">当前没有符合条件的补充练习，可先体验上方示例或收藏案例。</p>
    <details v-for="item in items" :key="item.item_id + '-' + item.version">
      <summary>可选练习 · 第 {{ item.stage }} 阶段 · {{ item.stage_title }} · {{ item.minutes }} 分钟</summary>
      <p>{{ item.resource_title }} · {{ item.location }}</p>
      <strong>{{ item.title }}</strong>
      <details>
        <summary>直接看思路</summary>
        <p>{{ item.guidance }}</p>
      </details>
      <RouterLink :to="{path:'/resources',query:{resource_id:item.resource_id, topic_id:item.topic_id}}">在资源库定位这一节</RouterLink>
    </details>
  </div>
</template>

<style scoped>
.case-practice { display:grid; gap:12px; min-width:0; margin:16px 0; font-size:var(--text-aux); overflow-wrap:anywhere; }
.case-practice > details { border-top:1px solid var(--line); padding-top:12px; }
details > * + * { display:block; margin-top:10px; }
summary,a { cursor:pointer; color:var(--green); }
p { color:var(--muted); }
</style>
