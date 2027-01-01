<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { lessonAccess, lessonPath, loadLesson, type Lesson } from './lesson'
import { explain } from './api'
import { useAccount } from './store'
import BrowsingControls from './BrowsingControls.vue'
import ChartTrial from './ChartTrial.vue'

const id = String(useRoute().params.id)
const extensions = useAccount().session?.learning_mode?.features.includes('s6_extension')
const s4 = useAccount().session?.learning_mode?.features.includes('s4_learning')
const history = useAccount().session?.learning_mode?.features.includes('s5_history')
const plan = ref<Lesson | null>()
const issue = ref('')
const node = (key: string | null) => plan.value?.nodes.find(n => n.node_id === key)
async function refresh() {
  try { plan.value = await loadLesson(id) }
  catch (error) { issue.value = explain(error) }
}
onMounted(refresh)
</script>

<template>
  <section class="lookback">
    <nav>
      <RouterLink :to="{path:'/goals',query:{id}}">目标详情</RouterLink>
      <RouterLink :to="'/goals/' + id">查看原路线</RouterLink>
      <RouterLink v-if="history" :to="{path:'/history',query:{goal_id:id}}">对照建议路线与实际经历</RouterLink>
    </nav>
    <p v-if="issue" class="issue" role="alert">{{ issue }}</p>
    <template v-if="plan">
      <header>
        <p>{{ plan.goal_state === 'completed' ? '已达成' : plan.goal_state === 'archived' ? '已归档' : '学习回看' }}
          {{ plan.achieved_at ? ' · ' + new Date(plan.achieved_at).toLocaleDateString() : '' }}</p>
        <h1>{{ plan.goal_title }}</h1>
        <template v-if="node(plan.resume.node_id)">
          <h2>上次停在「{{ node(plan.resume.node_id)?.title }}」</h2>
          <p v-if="plan.resume.position">{{ plan.resume.position }}</p>
          <RouterLink class="primary" :to="lessonPath(id)">回到这一步</RouterLink>
        </template>
        <p v-else>没有可用的上次位置，仍可从原路线查阅。</p>
      </header>
      <ChartTrial v-if="extensions && plan.template_id === 'excel-monthly'" :goal-id="id" />
      <section>
        <h2>最近的备忘</h2>
        <p v-if="!plan.notes.length">没有留下备忘。</p>
        <article v-for="note in plan.notes" :key="note.id">
          <strong>{{ node(note.node_id)?.title || '原步骤' }}</strong>
          <p class="writing">{{ note.text }}</p>
          <RouterLink v-if="node(note.node_id)" :to="{path:lessonPath(id),query:{step:note.node_id}}">
            {{ ['completed','archived'].includes(plan.goal_state) ? '回看这一步' : '从这里继续学习' }}
          </RouterLink>
        </article>
        <RouterLink to="/privacy?tab=manage">管理笔记与收藏</RouterLink>
      </section>
      <section>
        <h2>路线中的材料</h2>
        <details v-for="n in plan.nodes" :key="n.node_id">
          <summary>{{ n.title }} · {{ n.material?.title || lessonAccess(plan.template_id, n, s4).label }}</summary>
          <template v-if="n.material">
            <p>{{ n.material.resource_title }} · {{ n.material.location }}</p>
            <BrowsingControls :chapter="n.material" :goal-id="id" @missing="refresh" />
          </template>
          <p v-else-if="!lessonAccess(plan.template_id, n, s4).example">暂无符合条件的章节或站内示例。</p>
          <RouterLink v-if="lessonAccess(plan.template_id, n, s4).example"
            :to="{path:lessonPath(id),query:{step:n.node_id}}">查看这一步的中文示例</RouterLink>
        </details>
      </section>
    </template>
  </section>
</template>

<style scoped>
.lookback { max-width:840px; margin:auto; display:grid; gap:20px; overflow-wrap:anywhere; }
nav { display:flex; justify-content:space-between; }
header,section:not(.lookback) { padding:clamp(18px,3vw,32px); border-radius:var(--radius); }
header { background:var(--soft); }
section:not(.lookback) { background:var(--surface); border:1px solid var(--line); }
h1 { margin:8px 0 18px; font-size:clamp(24px,3vw,30px); }
h2 { font-size:18px; }
article,details { border-top:1px solid var(--line); margin:14px 0; padding:12px 0 0; }
a:not(.primary),header > p { color:var(--green); font-size:var(--text-aux); }
.primary { margin-top:14px; }
summary { cursor:pointer; }
.writing { white-space:pre-wrap; margin:6px 0; }
</style>
