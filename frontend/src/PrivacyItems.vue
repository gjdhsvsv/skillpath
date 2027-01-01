<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RefreshCw, RotateCcw } from '@lucide/vue'
import { useAccount } from './store'
import {
  countNames, deletionImpact, kinds, organize, readBin, readPersonal, recover, recoveryAdvice, reviewTask,
  usePrivacyRequest, type Entry, type Impact, type Kind, type PendingTask,
} from './privacy'

const props = defineProps<{ bin: boolean }>()
const account = useAccount()
const facts = computed(() => !!account.session?.learning_mode?.member)
const { busy, error, message, run, valid } = usePrivacyRequest()
const kind = ref<Kind | ''>(props.bin ? '' : 'goal')
const day = ref('')
const choices = computed(() => (Object.keys(kinds) as Kind[]).filter(k =>
  k === 'use' ? props.bin && facts.value : props.bin || k !== 'summary'))
const entries = ref<Entry[]>([])
const review = ref('')
const pending = ref<PendingTask[]>([])
const page = ref(1)
const cursors: (string | undefined)[] = [undefined]
const more = ref(false)
const chosen = ref<Impact>()
const mode = ref<'check' | 'purge'>('check')
const confirmed = ref(false)
const password = ref<HTMLInputElement>()
const states: Record<string, string> = {
  pending: '待确认', active: '学习中', paused: '已暂停', completed: '已达成', archived: '已归档',
}
const time = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function remaining(value: string) {
  const days = Math.ceil((Date.parse(value) - Date.now()) / 86400000)
  return days > 0 ? '还剩约 ' + days + ' 天' : '已到期'
}
function reset() {
  chosen.value = undefined
  confirmed.value = false
  mode.value = 'check'
  if (password.value) password.value.value = ''
}
function load(target = 1, notice = '') {
  reset()
  entries.value = []
  more.value = false
  review.value = ''
  pending.value = []
  if (target === 1) cursors.length = 1
  void run(async (token, signal) => {
    if (props.bin) {
      const { data, meta } = await readBin(kind.value, target, signal)
      if (!valid(token)) return
      entries.value = data
      more.value = meta.has_more
      pending.value = meta.pending_tasks
      if (facts.value && meta.review_tasks) {
        review.value = '有 ' + meta.review_tasks + ' 项任务的完成依据发生变化。'
      } else if (!facts.value && (meta.review_tasks || meta.review_topics)) {
        review.value = '有 ' + meta.review_tasks + ' 项任务、' + meta.review_topics + ' 个知识点需要复核。请对照学习记录检查原判断。'
      }
    } else if (kind.value) {
      const data = await readPersonal(kind.value, target, cursors[target - 1], day.value, signal)
      if (!valid(token)) return
      entries.value = data.items
      more.value = !!(data.has_more || data.next_cursor)
      cursors[target] = data.next_cursor || undefined
    }
    page.value = target
    message.value = notice
  })
}
async function reviewCompletion(task: PendingTask, reopen: boolean) {
  if (task.review_goals) return
  const action = reopen ? '将这项任务改为待学习' : '保留这项任务的完成状态'
  if (busy.value || !window.confirm('确认' + action + '？所有关联目标会共用这个结果。')) return
  reset()
  let done = false
  await run(async (token, signal) => {
    await reviewTask(token, signal, task, reopen)
    done = valid(token)
  }, true)
  if (done) load(1, reopen ? '任务已改为待学习。请去日历重新预览安排。' : '已保留完成状态。')
}
function inspect(entry: Entry) {
  reset()
  void run(async (token, signal) => {
    const data = await deletionImpact(entry.kind, entry.id, signal)
    if (!valid(token)) return
    if (data.version !== entry.version || data.recoverable !== props.bin) {
      error.value = '内容已变化，请刷新列表再核对。'
      return
    }
    chosen.value = data
  })
}
async function decide(action: 'archive' | 'trash' | 'restore' | 'purge') {
  const item = chosen.value
  if (!item || busy.value) return
  const secret = password.value?.value
  if (action === 'purge' && (!confirmed.value || !secret || mode.value !== 'purge')) return
  if (password.value) password.value.value = ''
  confirmed.value = false
  let notice = ''
  await run(async (token, signal) => {
    if (props.bin) {
      const result = await recover(token, signal, item, action === 'purge' ? secret : undefined)
      if (!valid(token)) return
      notice = result ? '已恢复' + result.restored.join('、') + '。' + result.not_restored.join('') : '已彻底删除。'
    } else {
      await organize(token, signal, item, action === 'archive')
      if (!valid(token)) return
      notice = action === 'archive' ? '已归档，仍可查阅。' : '已移入回收站，30 天内可恢复。'
    }
  }, true)
  if (notice) load(1, notice)
  else reset()
}
onMounted(() => load())
</script>

<template>
  <section class="pr-panel" :aria-busy="busy">
    <h2>{{ bin ? '回收站' : '整理学习内容' }}</h2>
    <p v-if="bin">回收站内容不会导出。移入后保留 30 天，到期不可恢复。以下截止时间按本机时区显示。</p>
    <p v-else>想保留历史，可以归档目标或成果。移入回收站后将从日常列表和导出包中排除，30 天内可恢复。</p>
    <div class="pr-row pr-tools">
      <label>类别
        <select v-model="kind" :disabled="busy" @change="day = ''; load()">
          <option v-if="bin" value="">全部类别</option>
          <option v-for="key in choices" :key="key" :value="key">{{ kinds[key] }}</option>
        </select>
      </label>
      <label v-if="!bin && kind === 'record'">学习日期
        <input v-model="day" type="date" :disabled="busy" @change="load()" />
      </label>
      <button class="secondary" :disabled="busy" @click="load()"><RefreshCw :size="15" />刷新列表</button>
    </div>
    <p v-if="!bin && kind === 'record'">显示最近 100 条。可按学习日期查看更早的记录。</p>
    <p v-if="review" class="pr-warning">{{ review }}
      <template v-if="!facts"><RouterLink to="/knowledge">核对知识判断</RouterLink> · </template><RouterLink to="/goals">查看目标任务</RouterLink>
    </p>
    <details v-if="pending.length" class="pr-review">
      <summary>复核任务完成状态</summary>
      <p>原完成记录已移除。可以先恢复记录，也可以直接核对任务。复核不会补记用时或自动启用旧计划。每次最多展示 20 项。</p>
      <ul class="pr-list">
        <li v-for="task in pending" :key="task.id" class="pr-row pr-between">
          <div class="pr-info"><h3>{{ task.title }}</h3><p>关联 {{ task.goal_count }} 个目标</p></div>
          <div v-if="task.review_goals" class="pr-info">
            <p>请在以下目标中分别核对这一步，其他目标的勾选不会改变。</p>
            <div class="pr-row">
              <RouterLink v-for="goal in task.review_goals" :key="goal.id"
                :to="{ path: '/goals/' + goal.id, query: { review_node: goal.node_id } }">
                核对「{{ goal.title }}」
              </RouterLink>
            </div>
          </div>
          <template v-else>
            <button class="secondary" :disabled="busy" @click="reviewCompletion(task, false)">仍已完成</button>
            <button class="secondary" :disabled="busy" @click="reviewCompletion(task, true)">重新学习</button>
          </template>
        </li>
      </ul>
    </details>
    <p v-if="error" role="alert" class="pr-feedback pr-error">{{ error }}</p>
    <p v-if="message" role="status" class="pr-feedback">{{ message }}
      <RouterLink v-if="!bin && message.includes('回收站')" to="/privacy?tab=bin">查看回收站</RouterLink>
      <RouterLink v-if="bin && message.startsWith('已恢复')" to="/privacy?tab=export">去导出并核对</RouterLink>
    </p>
    <p v-if="busy" role="status">正在核对本人数据…</p>
    <ul v-if="entries.length" class="pr-list">
      <li v-for="item in entries" :key="item.kind + item.id">
        <div class="pr-row pr-between">
          <div class="pr-info">
            <h3>{{ item.title }}</h3>
            <p>{{ kinds[item.kind] }}
              <span v-if="item.local_day"> · {{ item.local_day }}</span>
              <span v-if="item.state"> · {{ states[item.state] }}</span>
              <span v-if="item.archived"> · 已归档</span>
              <span v-if="item.expires_at"> · {{ time.format(new Date(item.expires_at)) }} 到期 · {{ remaining(item.expires_at) }}</span>
            </p>
          </div>
          <button class="secondary" :disabled="busy" :aria-expanded="chosen?.id === item.id"
            @click="chosen?.id === item.id ? reset() : inspect(item)">
            {{ chosen?.id === item.id ? '收起' : bin ? '恢复或清理' : '查看删除影响' }}
          </button>
        </div>
        <div v-if="chosen?.id === item.id && chosen.kind === item.kind" class="pr-impact">
          <h3>影响范围</h3>
          <p>{{ chosen.impact }}</p>
          <p v-if="bin && item.kind === 'goal'">原本在学习的目标会先恢复为暂停状态。请手动恢复学习，再到日历预览新安排。</p>
          <dl class="pr-row">
            <template v-for="(count, key) in chosen.counts" :key="key">
              <div v-if="!facts || key !== 'review_topics'">
                <dt>{{ countNames[key] || key }}</dt><dd>{{ count }}</dd>
              </div>
            </template>
          </dl>
          <div v-if="!bin" class="pr-row">
            <button v-if="item.kind === 'goal' && ['active', 'paused', 'completed'].includes(item.state || '')
              || item.kind === 'outcome' && !item.archived" class="secondary" :disabled="busy" @click="decide('archive')">归档</button>
            <button class="secondary pr-danger" :disabled="busy" @click="decide('trash')">确认移入回收站</button>
            <button class="quiet" :disabled="busy" @click="reset">取消</button>
          </div>
          <div v-else-if="mode === 'check'" class="pr-row">
            <button class="primary" :disabled="busy" @click="decide('restore')"><RotateCcw :size="16" />恢复</button>
            <button class="secondary pr-danger" :disabled="busy" @click="mode = 'purge'">彻底删除</button>
          </div>
          <form v-else @submit.prevent="decide('purge')">
            <p class="pr-error">彻底删除后无法恢复。{{ recoveryAdvice }}</p>
            <label class="pr-check"><input v-model="confirmed" type="checkbox" required :disabled="busy" />已核对以上影响，确认永久删除</label>
            <label>当前密码<input ref="password" type="password" autocomplete="current-password"
              :disabled="busy" maxlength="256" required /></label>
            <div class="pr-row pr-submit">
              <button type="button" class="secondary" :disabled="busy" @click="decide('restore')">返回并恢复</button>
              <button type="button" class="quiet" :disabled="busy" @click="reset">取消</button>
              <button class="primary pr-delete" :disabled="busy || !confirmed">验证并永久删除</button>
            </div>
          </form>
        </div>
      </li>
    </ul>
    <p v-else-if="!error && !busy" class="pr-empty">{{ bin ? '暂无可恢复的内容。' : '这个类别下还没有内容。' }}</p>
    <div v-if="page > 1 || more" class="pr-row pr-pages">
      <button class="secondary" :disabled="busy || page === 1" @click="load(page - 1)">上一页</button>
      第 {{ page }} 页
      <button class="secondary" :disabled="busy || !more" @click="load(page + 1)">下一页</button>
    </div>
  </section>
</template>
