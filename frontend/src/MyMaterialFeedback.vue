<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { client, explain, type Result } from './api'
import { requestWriter } from './learning'
import { useAccount } from './store'

type Vote = { resource_id: string; resource_version: number; version: number; title: string | null; helpful: boolean }
const rows = ref<Vote[]>([])
const issue = ref('')
const busy = ref(false)
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
let alive = true
onUnmounted(() => { alive = false })
const current = () => alive && token === account.session?.csrf_token
async function refresh(item?: Vote) {
  if (!current() || busy.value) return
  busy.value = true
  issue.value = ''
  try {
    if (item) {
      await write('put', '/materials/' + encodeURIComponent(item.resource_id) + '/feedback', {
        resource_version: item.resource_version, version: item.version, helpful: null,
      })
      if (!current()) return
    }
    const response = await client.get<Result<{ items: Vote[] }>>('/me/material-feedback', { baseURL: '/api/v2' })
    if (current()) rows.value = response.data.data.items
  } catch (err) { if (current()) issue.value = explain(err) }
  finally { busy.value = false }
}
onMounted(() => refresh())
</script>

<template>
  <section v-if="rows.length || issue" class="pr-panel">
    <h2>我的材料评价</h2>
    <p>撤回后会立即移除这条评价，保留其他笔记与记录。</p>
    <div v-for="item in rows" :key="item.version" class="pr-row pr-between">
      <span>{{ item.title || ('旧版材料 · ' + item.resource_id) }} · {{ item.helpful ? '有帮助' : '没帮上' }}</span>
      <button class="quiet" :disabled="busy" @click="refresh(item)">撤回评价</button>
    </div>
    <div v-if="issue" role="alert">{{ issue }} <button class="quiet" @click="refresh()">刷新</button></div>
  </section>
</template>
