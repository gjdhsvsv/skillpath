<script setup lang="ts">
import { ref } from 'vue'
import { explain } from './api'
import { entryLabel, kinds, useJournalApi, type Journal, type RecordEntry, type WrittenKind } from './journal'
import { useJournalEditor } from './journalEditor'
import JournalDraftStatus from './JournalDraftStatus.vue'
import JournalRecordLookup from './JournalRecordLookup.vue'

const props = defineProps<{ kind: WrittenKind; original?: Journal; draftKey?: string
  today: string; records: RecordEntry[]; recordId?: string; history?: boolean }>()
const emit = defineEmits<{ saved: [entry: Journal]; close: []; found: [items: RecordEntry[]] }>()
const api = useJournalApi()
const old = props.original
const form = ref({ title: old?.title ?? '', body: old?.body ?? '', local_day: old?.local_day ?? props.today,
  record_ids: old?.record_ids.slice() ?? (props.recordId ? [props.recordId] : []) })
const editor = useJournalEditor(props.kind, form, props.draftKey ?? old?.id, old?.version ?? null,
  !!props.draftKey, old?.etag)
const busy = ref(false)
const issue = ref('')

async function save() {
  if (busy.value || editor.blocked.value || !form.value.body.trim()) return
  busy.value = true
  issue.value = ''
  try {
    if (!await editor.flush(true)) return
    const input = { ...form.value, title: form.value.title.trim() || null, draft: editor.source.value }
    const result = old
      ? await api.write<Journal>('patch', '/journals/' + old.id, input, old.etag)
      : await api.write<Journal>('post', '/journals', { ...input, kind: props.kind })
    editor.done()
    emit('saved', result)
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
async function close() { if (await editor.leave()) emit('close') }
</script>

<template>
  <form class="study-panel journal-fields" @submit.prevent="save">
    <h2>{{ old ? '编辑' : '写' }}{{ kinds[kind] }}</h2>
    <fieldset class="journal-fields" :disabled="busy || !editor.ready.value || editor.stale.value">
      <div class="journal-columns">
        <label>标题（选填）<input v-model="form.title" maxlength="200" /></label>
        <label>日期<input v-model="form.local_day" type="date" :max="today" required /></label>
      </div>
      <label>{{ kinds[kind] }}正文
        <textarea class="journal-text" v-model="form.body" rows="7" maxlength="20000" required
          :placeholder="kind === 'journal' ? '例如，今天看了半小时教程，又花 20 分钟练习合并表格。还不清楚怎样处理重名列。' : '随手记下要点、步骤，或下次想验证的问题。'"></textarea>
      </label>
      <p class="study-note">{{ kind === 'journal' ? '先保存原文，再按需提取活动。只写日志不会增加用时。' : '笔记只保存文字和关联，不提取活动。' }}</p>
      <details v-if="records.length" class="journal-extra">
        <summary>关联已有学习记录（已选 {{ form.record_ids.length }} 条）</summary>
        <JournalRecordLookup v-if="history" :day="form.local_day" @found="emit('found',$event)" />
        <div class="journal-record-select">
          <label v-for="r in records" :key="r.id" class="journal-check">
            <input type="checkbox" v-model="form.record_ids" :value="r.id" /> {{ entryLabel(r) }}
          </label>
        </div>
      </details>
    </fieldset>
    <fieldset :disabled="busy"><JournalDraftStatus :editor="editor" /></fieldset>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
    <div class="study-line">
      <button class="primary" :disabled="busy || editor.blocked.value || !form.body.trim()">保存{{ kinds[kind] }}</button>
      <button class="quiet" type="button" :disabled="busy" @click="close">返回列表</button>
    </div>
  </form>
</template>
