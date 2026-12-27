<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowRight, BookOpen, Check, Layers, Clock3, Compass, Plus, PencilLine } from '@lucide/vue'
import { useAccount } from './store'
import { listDrafts, type DraftBrief } from './learning'
import { explain } from './api'
import StudyBoard from './StudyBoard.vue'
import { duration, needsTimerAction } from './study'

const account = useAccount()
const drafts = ref<DraftBrief[]>([])
const cursor = ref<string | null>(null)
const issue = ref('')
const loading = ref(false)

async function loadDrafts() {
  loading.value = true
  try {
    const page = await listDrafts(cursor.value || undefined)
    drafts.value.push(...page.data)
    cursor.value = page.meta.next_cursor
    issue.value = ''
  } catch (err) {
    issue.value = explain(err)
  } finally {
    loading.value = false
  }
}
onMounted(loadDrafts)
</script>

<template>
  <section v-if="account.workspace" aria-labelledby="workspace">
    <div class="section-title">
      <div>
        <p class="caption">个人学习空间</p>
        <h1 id="workspace">我的工作台</h1>
      </div>
      <RouterLink v-if="account.workspace.goals.length" class="secondary create" to="/goals/new"><Plus :size="17" />新建学习目标</RouterLink>
      <RouterLink v-else class="badge" to="/goals">全部目标</RouterLink>
    </div>

    <section v-if="drafts.length || issue" aria-label="目标草稿" class="drafts">
      <article v-for="draft in drafts" :key="draft.key">
        <PencilLine :size="18" />目标草稿
        <time :datetime="draft.saved_at">{{ new Date(draft.saved_at).toLocaleString('zh-CN') }}</time>
        <RouterLink :to="{ path: '/goals/new', query: { draft: draft.key } }">继续编辑 <ArrowRight :size="16" /></RouterLink>
      </article>
      <p v-if="issue" role="alert">{{ issue }}</p>
      <button v-if="cursor || issue" class="quiet" :disabled="loading" @click="loadDrafts">{{ issue ? '重试' : '更多草稿' }}</button>
    </section>
    <StudyBoard v-if="account.workspace.goals.some(g => g.state === 'active') ||
      account.workspace.study.sessions.some(needsTimerAction)" />
    <div v-else-if="!account.workspace.goals.length" class="empty">
      <div>
        <span class="tile"><Compass :size="25" /></span>
        <h2>还没有学习目标</h2>
        <p>从合并门店月报开始，看看第一步要学什么、用哪份材料。不用先安排时间。</p>
        <div class="welcome-actions">
          <RouterLink class="primary" to="/goals/new">新建学习目标 <ArrowRight :size="18" /></RouterLink>
          <RouterLink class="quiet" to="/exercises">查看练习素材</RouterLink>
        </div>
      </div>
      <img src="/path.svg" alt="" />
    </div>
    <div v-if="account.workspace.goals.length" class="goals">
      <article v-for="goal in account.workspace.goals" :key="goal.id" class="goal">
        <div class="goal-description">
          <h2><BookOpen :size="20" aria-hidden="true" />{{ goal.title }}</h2>
          <p>{{ goal.criteria }}</p>
        </div>
        <div v-if="goal.state === 'active'" class="goal-progress">
          <div class="progress-label">
            <span>任务进度</span>
            <b>已完成 {{ goal.completed_count }} / {{ goal.task_count }}</b>
          </div>
          <progress :value="goal.completed_count" :max="goal.task_count || 1" :aria-label="goal.title + '任务进度'"></progress>
        </div>
        <p v-else class="pending">已保存目标，路线待确认</p>
        <div class="goal-actions">
          <RouterLink v-if="!goal.is_sample" class="goal-link" :to="'/goals/' + goal.id">
            {{ goal.state === 'pending' ? '继续选材' : '查看路线' }} <ArrowRight :size="16" />
          </RouterLink>
          <span v-else class="badge example">双目标示例</span>
          <RouterLink class="study-link" :to="{ path: '/goals', query: { id: goal.id } }">管理目标</RouterLink>
        </div>
      </article>
    </div>
    <section v-if="account.workspace.recent" class="recent" aria-labelledby="recent">
      <h2 id="recent">最近学习</h2>
      <article>
        <span class="done"><Check :size="18" /></span>
        <div class="record-name">
          <h3>{{ account.workspace.recent.title }}</h3>
          <time :datetime="account.workspace.recent.local_day">{{ account.workspace.recent.local_day }}</time>
        </div>
        <span v-if="account.workspace.recent.goal_count > 1" class="association">
          <Layers :size="16" />{{ account.workspace.recent.goal_count }} 个目标共用
        </span>
        <strong><Clock3 :size="17" />{{ account.workspace.recent.duration_sec === null ? '用时未填' : duration(account.workspace.recent.duration_sec) }}</strong>
      </article>
      <p v-if="account.workspace.recent.goal_count > 1">同一次学习会更新关联目标的进度，用时只计一次。</p>
    </section>
  </section>
</template>
