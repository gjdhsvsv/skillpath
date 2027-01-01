<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { Download } from '@lucide/vue'
import { isExercisePack } from './lessonContent'
import type { PackFile } from './practiceMonthly'

const props = defineProps<{ file: PackFile }>()
const downloading = ref(false)
const failed = ref(false)
let request: AbortController | undefined
function reset() {
  request?.abort()
  request = undefined
  failed.value = downloading.value = false
}
watch(() => props.file.path, reset)
onBeforeUnmount(reset)
async function download() {
  if (downloading.value) return
  const controller = new AbortController()
  const file = props.file
  request = controller
  downloading.value = true
  failed.value = false
  const timeout = setTimeout(() => controller.abort(), 10000)
  try {
    const response = await fetch(file.path, { signal: controller.signal, mode: 'same-origin', redirect: 'error' })
    if (!response.ok) throw new Error()
    const blob = await response.blob()
    if (blob.size > 1024 * 1024 || !isExercisePack(await blob.arrayBuffer(), file.names) || controller.signal.aborted)
      throw new Error()
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = file.path.endsWith('/practice.zip') ? '甲乙门店练习表.zip' : file.path.split('/').pop()!
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch {
    if (request === controller) failed.value = true
  } finally {
    clearTimeout(timeout)
    if (request === controller) downloading.value = false
  }
}
</script>

<template>
  <div class="download">
    <button type="button" class="secondary" :disabled="downloading" @click="download">
      <Download :size="16" aria-hidden="true" />
      {{ downloading ? '正在获取练习表…' : file.label + ' · ZIP' }}
    </button>
    <p v-if="failed" role="status">暂时无法下载，可继续对照页面示例练习，稍后重试。</p>
  </div>
</template>
<style scoped>
.download { font-size:var(--text-aux); min-width:0; }
.download button { min-height:42px; padding:7px 11px; font-size:inherit; }
.download p { margin-top:6px; padding:9px; background:var(--amber-soft); border-radius:8px; color:var(--amber); }
</style>
