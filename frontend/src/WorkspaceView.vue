<script setup lang="ts">
import { ArrowRight, ChartColumn, Check, FileSpreadsheet, Layers, Clock3, Compass } from '@lucide/vue'
import { useAccount } from './store'

const account = useAccount()
</script>

<template>
  <section v-if="account.workspace" aria-labelledby="workspace">
    <div class="section-title">
      <div>
        <p class="caption">个人学习空间</p>
        <h1 id="workspace">我的工作台</h1>
      </div>
      <span class="badge">{{ account.workspace.goals.length ? '预置双目标示例' : '本机演示' }}</span>
    </div>

    <div v-if="!account.workspace.goals.length" class="empty">
      <div>
        <span class="tile"><Compass :size="25" /></span>
        <h2>还没有学习目标</h2>
        <p>先看看一份门店月报，了解这次 Python 练习要解决的问题。</p>
        <RouterLink class="primary" to="/exercises">查看练习素材 <ArrowRight :size="18" /></RouterLink>
      </div>
      <img src="/path.svg" alt="" />
    </div>
    <div v-else class="goals">
      <article v-for="(goal, index) in account.workspace.goals" :key="goal.id" class="goal">
        <span class="tile">
          <ChartColumn v-if="index === 0" :size="24" />
          <FileSpreadsheet v-else :size="24" />
        </span>
        <h2>{{ goal.title }}</h2>
        <p>{{ goal.criteria }}</p>
        <div class="progress-label">
          <span>任务进度</span>
          <b>已完成 {{ goal.completed_count }} / {{ goal.task_count }}</b>
        </div>
        <progress :value="goal.completed_count" :max="goal.task_count || 1" :aria-label="goal.title + '任务进度'"></progress>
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
        <strong><Clock3 :size="17" />{{ account.workspace.recent.duration_sec / 60 }} 分钟</strong>
      </article>
      <p v-if="account.workspace.recent.goal_count > 1">同一次学习会更新两个目标的进度，用时只计一次。</p>
    </section>
  </section>
</template>
