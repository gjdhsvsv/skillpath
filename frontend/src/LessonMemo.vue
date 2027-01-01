<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref, useId, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useAccount } from './store'
import { useLessonMemo, type LessonNote } from './useLessonMemo'

const props = defineProps<{ goalId: string; nodeId: string }>()
const emit = defineEmits<{ saved: [note: LessonNote]; dirty: [dirty: boolean] }>()
const account = useAccount()
const id = useId()
const field = ref<HTMLTextAreaElement>()
const {
  text, current, draft, dirty, loading, saving, writable, conflict, issue, recovered,
  acknowledged, cached, memoryOnly, open, flush, reconcile, discard,
} = useLessonMemo(props.goalId, props.nodeId, note => emit('saved', note))
const hasMemo = computed(() => !!current.value?.id && !!current.value.text.trim())
const removed = computed(() => !!draft.value?.note_id && draft.value.note_id !== current.value?.id)
const state = computed(() => {
  if (loading.value) return '正在读取…'
  if (saving.value) return '正在保存…'
  if (dirty.value) return '尚未保存'
  if (!writable.value) return '仅供回看'
  return current.value?.id ? '已保存' : '可选'
})

function focusMemo() {
  field.value?.focus({ preventScroll: true })
  field.value?.scrollIntoView({ block: 'center' })
}
function warn(event: BeforeUnloadEvent) {
  if (!dirty.value) return
  event.preventDefault()
  event.returnValue = true
}
function leave() {
  return !account.session || flush()
}
function confirmDiscard() {
  if (window.confirm('放弃本页未保存的文字，重新读取已保存的备忘？')) discard()
}

watch(dirty, value => emit('dirty', value), { flush: 'sync' })
const unregister = account.onBeforeLogout(async () => leave())
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
onMounted(() => {
  window.addEventListener('beforeunload', warn)
  void open()
})
onScopeDispose(() => {
  window.removeEventListener('beforeunload', warn)
  unregister()
})
defineExpose({ flush: () => flush(), focusMemo, hasMemo, fieldId: id })
</script>

<template>
  <section class="lesson-memo" aria-label="步骤备忘">
    <div class="memo-line">
      <label :for="id">给下次的自己</label>
      <span v-if="current || loading" role="status">{{ state }}</span>
    </div>
    <template v-if="current">
      <textarea ref="field" :id="id" v-model="text" rows="3" maxlength="12000" :readonly="!writable"
        placeholder="记下一个发现，或者下次从哪里接着看…" aria-label="步骤备忘" />
      <div v-if="conflict" class="memo-warning" role="alert">
        <strong>{{ removed ? '原笔记已被移除或替换。' : '另一个窗口已保存新版。' }}</strong>
        上方文字尚未写入。
        <template v-if="current.id">
          <p>服务器上的内容</p>
          <blockquote>{{ current.text }}</blockquote>
        </template>
        <button v-if="!removed && writable" type="button" class="secondary" @click="reconcile">
          保留上方文字，核对后再保存
        </button>
        <p v-else>请先复制需要保留的文字，再重新读取。</p>
      </div>
      <p v-else-if="recovered" role="status">已找回本页未保存的文字。请核对后再保存。</p>
      <p v-if="dirty && !writable" role="alert">目前只能查看。请先复制未保存的文字。</p>
    </template>
    <p v-if="issue" class="memo-warning" role="alert">{{ issue }}</p>
    <p v-if="memoryOnly" role="alert">浏览器无法暂存草稿。刷新或关闭前请先复制文字。</p>
    <p v-else-if="dirty && cached && (issue || recovered || conflict)">
      草稿仅在当前登录和标签页内加密暂存，最多可恢复 8 小时。关闭页面前请确认已保存。
    </p>
    <div v-if="current && (writable || dirty)" class="memo-line">
      <button v-if="dirty" type="button" class="quiet" :disabled="saving" @click="confirmDiscard">
        {{ conflict ? '放弃修改，重新读取' : '放弃修改' }}
      </button>
      <span v-else>{{ acknowledged ? '已同步到这一步的笔记。' : '输入后自动保存到步骤笔记。' }}</span>
      <button v-if="!conflict && writable" type="button" class="secondary"
        :disabled="!dirty || saving" @click="flush(true)">
        {{ saving ? '保存中…' : issue ? '重试保存' : '保存备忘' }}
      </button>
    </div>
    <button v-else-if="!current && !loading" type="button" class="secondary" @click="open">重新读取备忘</button>
  </section>
</template>

<style scoped>
.lesson-memo { display: grid; gap: 10px; min-width: 0; color: var(--muted); font-size: var(--text-aux); }
.memo-line { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.memo-line label { color: var(--ink); font-size: 1rem; font-weight: 600; }
.lesson-memo textarea { width: 100%; min-height: 96px; resize: vertical; padding: 12px; border: 1px solid var(--line);
  border-radius: 10px; background: var(--surface); color: var(--ink); line-height: 1.7; font: inherit; }
.lesson-memo p { margin: 0; line-height: 1.65; }
.memo-warning { color: var(--ink); border-left: 3px solid #bb772d; padding-left: 12px; overflow-wrap: anywhere; }
.memo-warning blockquote { white-space: pre-wrap; margin: 6px 0 12px; max-height: 12em; overflow: auto; }
</style>
