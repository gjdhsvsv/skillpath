<script setup lang="ts">
import { computed } from 'vue'
import { moment } from './journal'
import type { useJournalEditor } from './journalEditor'

const props = defineProps<{ editor: Omit<ReturnType<typeof useJournalEditor<object>>, 'save'> }>()
const { awaiting, blocked, busy, changed, conflict, draft, error, pending, ready, stale } = props.editor
const excerpt = computed(() => {
  const copy = conflict.value ?? draft.value
  return copy ? Object.entries(copy.content)
    .filter(([key, value]) => key !== 'base_etag' && typeof value === 'string' && value)
    .map(([, value]) => value).join(' · ') : ''
})
function discard() {
  if (window.confirm('放弃草稿并恢复编辑前的内容？')) void props.editor.discard()
}
</script>
<template>
  <div class="journal-draft">
    <p v-if="error" role="alert" class="study-alert">{{ error }}</p>
    <p v-if="stale" class="study-note" role="alert">草稿与当前版本不一致，正文或关联可能已更新。已保留草稿和最新内容，请先复制需要的文字，再决定是否放弃旧草稿。</p>
    <p v-else-if="conflict" class="study-note">另一窗口已保存新版。本页的更改仍在编辑框中，请先比较。</p>
    <p v-else-if="awaiting" class="study-note">发现未提交草稿，正在显示正式内容。</p>
    <details v-if="conflict || awaiting || stale" :open="stale">
      <summary>查看服务端草稿 · {{ moment((conflict ?? draft)!.saved_at) }}</summary>
      <p class="journal-body">{{ excerpt }}</p>
    </details>
    <p v-if="!blocked" class="study-note" role="status">
      {{ pending ? '正在保存草稿…' : changed ? '更改尚未上传' : draft ? '草稿已保存 · ' + moment(draft.saved_at) : '编辑后自动保存草稿' }}
      · 只能找回已上传的版本。
    </p>
    <div class="study-line">
      <button v-if="!ready || conflict" type="button" class="quiet" :disabled="busy" @click="editor.open()">重新读取草稿</button>
      <button v-else-if="awaiting && !stale" type="button" class="secondary" @click="editor.restore()">恢复草稿</button>
      <button v-else-if="!blocked" type="button" class="quiet" :disabled="busy || pending" @click="editor.flush(true)">保存草稿</button>
      <button v-if="draft && !conflict" type="button" class="quiet" :disabled="busy || pending" @click="discard">放弃草稿</button>
    </div>
  </div>
</template>
