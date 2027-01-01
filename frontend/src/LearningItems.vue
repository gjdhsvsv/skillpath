<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useAccount } from './store'
import { client, explain, type Result } from './api'
import { requestWriter } from './learning'
import { lessonPath } from './lesson'
import { recoveryAdvice } from './privacy'

const props = defineProps<{ bin: boolean }>()
const labels = { position: '主线位置', note: '步骤笔记', bookmark: '步骤收藏', exercise: '题目收藏',
  solution: '解法', correction: '订正', method: '我的办法' }
type Item = { id: string; kind: keyof typeof labels; goal_title: string; node_title: string; text: string
  node_id: string; goal_id: string; exercise_code?: string; edition?: number
  version: number; expires_at?: string }
type List = { items: Item[]; has_more: boolean }
const account = useAccount()
const token = account.session!.csrf_token
const write = requestWriter(token, '/api/v2')
const restore = computed(() => account.session?.learning_mode?.features.includes('resume_v2'))
const practice = computed(() => account.session?.learning_mode?.features.includes('s4_learning'))
const base = '/me/learning-items'
const list = ref<List>()
const pending = ref<Item>()
const page = ref(0)
const query = ref('')
const filter = ref('')
const busy = ref(false)
const issue = ref('')
const restored = ref(false)
const password = ref<HTMLInputElement>()
let alive = true
onUnmounted(() => { alive = false })
const valid = () => alive && !account.locked && token === account.session?.csrf_token
async function run(fn: () => Promise<void>) {
  if (!valid() || busy.value) return
  busy.value = true
  issue.value = ''
  restored.value = false
  try { await fn() } catch (err) { if (valid()) issue.value = explain(err) } finally { busy.value = false }
}
function confirmRemoval(item?: Item) {
  if (password.value) password.value.value = ''
  restored.value = false
  pending.value = item
}
async function load(index: number): Promise<void> {
  confirmRemoval()
  const params = { trash: props.bin, offset: index * 6, limit: 6, q: filter.value }
  const response = await client.get<Result<List>>(base, { baseURL: '/api/v2', params })
  if (!valid()) return
  if (index && !response.data.data.items.length) return await load(index - 1)
  page.value = index
  list.value = response.data.data
}
function search() {
  filter.value = query.value.trim()
  void run(() => load(0))
}
onMounted(search)
function decide(item: Item, action: 'trash' | 'restore' | 'purge') {
  if (action === 'purge' && (!password.value?.value || pending.value !== item)) return
  const proof = action === 'purge' ? { confirm: true, current_password: password.value!.value } : {}
  if (password.value) password.value.value = ''
  void run(async () => {
    const send = action === 'purge' ? requestWriter(token, '/api/v2') : write
    await send('post', base + '/' + item.id + '/decisions', {
      kind: item.kind, version: item.version, action, ...proof,
    })
    if (!valid()) return
    await load(page.value)
    if (valid()) restored.value = action === 'restore'
  })
}
</script>

<template>
  <section class="pr-panel items" :aria-busy="busy" aria-label="主线位置、步骤笔记、练习与收藏">
    <h2>{{ bin ? '已移除的' : '' }}主线位置、步骤笔记、练习与收藏</h2>
    <p>移入回收站后保留 30 天，期间不包含在导出包内。要重新填写同一目标的位置，可先恢复或永久删除原位置。</p>
    <form class="pr-row" @submit.prevent="search">
      <input v-model="query" maxlength="200" placeholder="搜索步骤或内容" aria-label="搜索步骤或内容" />
      <button class="secondary" :disabled="busy">查找</button>
    </form>
    <p v-if="issue" role="alert">{{ issue }}</p>
    <p v-if="restored" role="status" class="pr-feedback">已恢复。<RouterLink to="/privacy?tab=export">去导出并核对</RouterLink></p>
    <p v-if="list && !list.items.length">没有找到相关内容。</p>
    <article v-for="item in list?.items" :key="item.id">
      <strong>{{ labels[item.kind] }} · {{ item.goal_title }} / {{ item.node_title }}</strong>
      <p v-if="item.edition">{{ item.exercise_code === 'step' ? '本步练习' : '月报练习 ' + item.exercise_code }} · 第 {{ item.edition }} 版</p>
      <p v-if="item.text">{{ item.text }}</p>
      <p v-if="item.expires_at">保留至 {{ new Date(item.expires_at).toLocaleString() }}</p>
      <div class="pr-row">
        <RouterLink v-if="practice && !bin && item.exercise_code"
          :to="{ path:lessonPath(item.goal_id), query:{ step:item.node_id, exercise:item.exercise_code } }">回到这道题</RouterLink>
        <button v-if="!bin" class="quiet" :disabled="busy" @click="decide(item, 'trash')">移入回收站</button>
        <template v-else-if="pending !== item">
          <button v-if="item.exercise_code ? practice : restore" class="secondary" :disabled="busy" @click="decide(item, 'restore')">恢复</button>
          <button class="quiet" :disabled="busy" @click="confirmRemoval(item)">永久删除</button>
        </template>
      </div>
      <form v-if="pending === item" @submit.prevent="decide(item, 'purge')">
        <p class="pr-error">永久删除后无法恢复。{{ recoveryAdvice }}</p>
        <p v-if="!(item.exercise_code ? practice : restore)">当前暂停恢复。请取消，保留条目并在到期前恢复。</p>
        <label>当前密码
          <input :ref="el => { password = el as HTMLInputElement | undefined }" type="password" :disabled="busy" autocomplete="current-password" required maxlength="256" />
        </label>
        <div class="pr-row pr-submit">
          <button v-if="item.exercise_code ? practice : restore" type="button" class="secondary" :disabled="busy" @click="decide(item, 'restore')">返回并恢复</button>
          <button type="button" class="quiet" :disabled="busy" @click="confirmRemoval()">取消</button>
          <button class="secondary pr-danger" :disabled="busy">确认永久删除</button>
        </div>
      </form>
    </article>
    <div v-if="page || list?.has_more" class="pr-row">
      <button class="quiet" :disabled="busy || page === 0" @click="run(() => load(page - 1))">上一页</button>
      <button class="quiet" :disabled="busy || !list?.has_more" @click="run(() => load(page + 1))">下一页</button>
    </div>
  </section>
</template>

<style scoped>
.items { display: grid; gap: 12px; margin-block: 18px; }
.items article { padding-top: 10px; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.items article p { white-space: pre-wrap; }
</style>
