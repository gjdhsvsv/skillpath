<script setup lang="ts">
import { ref } from 'vue'
import { outcomes, useActivityMode } from './study'
import { type ActivityForm, type Options } from './journal'
import TimeInput from './TimeInput.vue'

const form = defineModel<ActivityForm>({ required: true })
const { recordOnly } = useActivityMode()
defineProps<{ options: Options }>()
const unknown = ref(form.value.duration_sec === null)
function changeDuration() { if (unknown.value) form.value.duration_sec = null }
</script>
<template>
  <div class="journal-fields">
    <label>学习内容<input v-model="form.title" required maxlength="200" placeholder="例如，在纸上推演了一次合并表格" /></label>
    <div class="journal-columns">
      <label>学习日期<input type="date" v-model="form.local_day" :max="options.today" required /></label>
      <p v-if="recordOnly" class="study-note">仅保存学习经历，任务勾选保持不变。</p>
      <label v-else>这次的结果<select v-model="form.result">
        <option v-for="(text, value) in outcomes" :key="value" :value="value">{{ text }}</option>
      </select></label>
    </div>
    <label class="journal-check"><input type="checkbox" v-model="unknown" @change="changeDuration" /> 记不清时长，单独计次</label>
    <TimeInput v-if="!unknown" label="实际学习" v-model="form.duration_sec" />
    <details class="journal-extra" :open="!!form.topic_ids.length || !!form.position">
      <summary>关联目标、知识点或学习材料（选填）</summary>
      <div class="journal-fields">
        <label v-if="options.tasks.length">相关任务<select v-model="form.task_id">
          <option :value="null">独立学习</option>
          <option v-for="task in options.tasks" :key="task.id" :value="task.id">{{ task.title }}</option>
        </select></label>
        <fieldset v-if="options.goals.some(g => g.state === 'active')" class="journal-choices">
          <legend>相关目标（可多选）</legend>
          <label v-for="g in options.goals.filter(g => g.state === 'active')" :key="g.id">
            <input v-model="form.goal_ids" type="checkbox" :value="g.id" /> {{ g.title }}
          </label>
        </fieldset>
        <p v-if="form.task_id" class="study-note">自动关联任务所在的学习中目标，任务完成状态保持不变。</p>
        <fieldset v-if="options.topics.length" class="journal-choices">
          <legend>学到的知识点（可多选）</legend>
          <label v-for="t in options.topics" :key="t.id"><input type="checkbox" v-model="form.topic_ids" :value="t.id" /> {{ t.title }}</label>
        </fieldset>
        <label v-if="options.materials.length">学习材料<select v-model="form.item_id">
          <option :value="null">暂不关联材料</option>
          <option v-for="item in options.materials" :key="item.id" :value="item.id">{{ item.title }}</option>
        </select></label>
        <label>学到哪里<input v-model="form.position" maxlength="240" placeholder="例如，教材第 18 页" /></label>
      </div>
    </details>
  </div>
</template>
