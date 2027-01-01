<script setup lang="ts">
import type { History } from './library'
defineProps<{ history: History }>()
</script>

<template>
  <section class="lib-history">
    <h3>使用与版本历史</h3>
    <p v-if="!history.records.length && !history.positions.length && !history.versions.length && !history.changes.length">还没有历史记录。</p>
    <p v-for="(p,index) in history.positions" :key="'pos'+index">我的位置 · {{ p.title }} · {{ p.position }}</p>
    <p v-for="r in history.records" :key="r.id">{{ r.local_day }} · {{ r.title }} · {{ r.position || r.location || '未记录位置' }}</p>
    <p v-for="(c,index) in history.changes" :key="'change'+index">
      {{ c.goal }} · {{ c.old_title || '原资料' }} → {{ c.new_title || '已删除的资料' }}
      {{ c.start_title ? ' · 起点 '+c.start_title : '' }}{{ c.reason ? ' · '+c.reason : '' }}
    </p>
    <details v-for="v in history.versions" :key="v.version">
      <summary>第 {{ v.version }} 版 · {{ v.title }}</summary>
      <p v-for="i in v.items" :key="i.id || i.title">{{ i.title }} · {{ i.location || '未注明位置' }}</p>
    </details>
  </section>
</template>
