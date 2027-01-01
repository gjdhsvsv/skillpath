<script setup lang="ts">
import { ref } from 'vue'
import { explain } from './api'
import { useAccount } from './store'
import { artifactKinds, useJournalApi, type Artifact, type ArtifactFields, type Options } from './journal'
import { useJournalEditor } from './journalEditor'
import JournalDraftStatus from './JournalDraftStatus.vue'

const props = defineProps<{ options: Options; original?: Artifact; goalId?: string; draftKey?: string }>()
const emit = defineEmits<{ saved: [item: Artifact]; close: [] }>()
const api = useJournalApi()
const extended = useAccount().session?.learning_mode?.features.includes('s5_history')
const old = props.original
const form = ref<ArtifactFields>({
  kind: old?.kind ?? 'project', title: old?.title ?? '', local_day: old?.local_day ?? props.options.today,
  description: old?.description ?? '', url: old?.url ?? '', origin: old?.origin ?? 'self',
  ...(extended ? { checklist: old?.checklist ?? '', script_location: old?.script_location ?? '' } : {}),
  goal_id: old ? old.goal_id : props.options.goals.find(g => g.state === 'active' && g.id === props.goalId)?.id ?? null,
  topic_ids: [...(old?.topic_ids ?? [])],
})
const editor = useJournalEditor('outcome', form, props.draftKey ?? old?.id, old?.version ?? null, !!props.draftKey)
const issue = ref('')
const busy = ref(false)

async function save() {
  if (busy.value || editor.blocked.value) return
  if (!form.value.description?.trim() && !form.value.url?.trim() &&
      !(extended && (form.value.checklist?.trim() || form.value.script_location?.trim()))) {
    issue.value = extended ? '请填写一条说明、链接、清单或脚本位置。' : '请至少填写成果说明或网页链接。'
    return
  }
  busy.value = true
  issue.value = ''
  try {
    if (!await editor.flush(true)) return
    const input = { ...form.value, url: form.value.url?.trim() || null,
      ...(extended ? { checklist: form.value.checklist?.trim() || null,
        script_location: form.value.script_location?.trim() || null } : {}),
      description: form.value.description?.trim() || null, draft: editor.source.value }
    const item = old ? await api.write<Artifact>('patch', '/outcomes/' + old.id, input, old.etag)
      : await api.write<Artifact>('post', '/outcomes', input)
    editor.done()
    emit('saved', item)
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
async function close() { if (await editor.leave()) emit('close') }
</script>
<template>
  <form class="study-panel journal-fields" @submit.prevent="save">
    <h2>{{ old ? '编辑' : '登记' }}成果</h2>
    <fieldset class="journal-fields" :disabled="busy || !editor.ready.value">
      <label>成果名称<input v-model="form.title" maxlength="200" placeholder="例如，独立完成三家门店的月报" required /></label>
      <div class="journal-columns">
        <label>类型<select v-model="form.kind">
          <option v-for="(label, key) in artifactKinds" :key="key" :value="key">{{ label }}</option>
        </select></label>
        <label>完成日期<input type="date" v-model="form.local_day" :max="options.today" required /></label>
      </div>
      <label>关联目标<select v-model="form.goal_id">
        <option :value="null">独立成果</option>
        <option v-if="old?.goal_id && !options.goals.some(g => g.id === old?.goal_id)" :value="old.goal_id">保留原目标关联</option>
        <option v-for="g in options.goals.filter(g => g.state === 'active' || g.id === old?.goal_id)" :key="g.id" :value="g.id">{{ g.title }}</option>
      </select></label>
      <fieldset class="journal-choices">
        <legend>来源</legend>
        <label><input type="radio" v-model="form.origin" value="self" /> 本人自述</label>
        <label><input type="radio" v-model="form.origin" value="reference" /> 有可核对链接</label>
      </fieldset>
      <label>成果说明<textarea v-model="form.description" maxlength="20000" rows="4"
        placeholder="做出了什么？怎样判断已经做到？"></textarea></label>
      <label>成果链接<input type="url" v-model="form.url" maxlength="2048" :required="form.origin === 'reference'" placeholder="https://" /></label>
      <template v-if="extended">
        <label>操作清单<textarea v-model="form.checklist" maxlength="20000" rows="3" placeholder="每行一步，写下下次能直接照做的操作"></textarea></label>
        <label>脚本位置<input v-model="form.script_location" maxlength="2000" placeholder="例如，文档 / 月报 / 合并.py" /></label>
      </template>
      <p class="study-note">{{ extended ? '说明、链接、清单、脚本位置至少写一项。脚本只记位置，不上传或运行。' : '说明和链接至少填写一项。' }}只保存引用，不会访问或验证网页。请勿填写含登录信息的链接。</p>
      <details v-if="options.topics.length" class="journal-extra" :open="!!form.topic_ids.length">
        <summary>相关知识点（已选 {{ form.topic_ids.length }} 项）</summary>
        <fieldset class="journal-choices">
          <label v-for="t in options.topics" :key="t.id"><input v-model="form.topic_ids" type="checkbox" :value="t.id" /> {{ t.title }}</label>
        </fieldset>
      </details>
    </fieldset>
    <fieldset :disabled="busy"><JournalDraftStatus :editor="editor" /></fieldset>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }}</p>
    <div class="study-line">
      <button class="primary" :disabled="busy || editor.blocked.value || !form.title.trim()">保存成果</button>
      <button class="quiet" type="button" :disabled="busy" @click="close">返回档案</button>
    </div>
  </form>
</template>
