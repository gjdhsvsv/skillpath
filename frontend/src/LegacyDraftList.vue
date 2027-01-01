<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, useId } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { useAccount } from './store'
import { legacyDraftList, type DraftPage } from './legacyDraftList'
import type { DraftBrief } from './learning'

const props = defineProps<{ first: DraftPage; featured?: boolean; readOnly?: boolean }>()
const emit = defineEmits<{ empty: [] }>()
const account = useAccount()
const list = legacyDraftList(props.first)
const { page, rows, showAll, more, edit, dirty, busy, issue, retry, message } = list
const id = useId()
const panel = ref<HTMLElement>()
const heading = ref<HTMLElement>()
const row = (index:number) => panel.value?.querySelectorAll('article')[index]
const date = new Intl.DateTimeFormat('zh-CN', { dateStyle:'medium', timeStyle:'medium', hour12:false })

function canLeave() {
  return !account.session || (!busy.value || !edit.value) &&
    (!dirty.value || window.confirm('草稿名还未保存。确定放弃此次改名吗？'))
}
function warn(event:BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = true }
}
onBeforeRouteLeave(to => {
  if (!canLeave()) return false
  if (to.path !== '/goals/new') return true
  const index = rows.value.findIndex(d => d.key === to.query.draft)
  const link = row(index)?.querySelector('a')
  if (link) list.remember(rows.value[index].key, index, link.getBoundingClientRect().top)
  return true
})
const unregister = account.onBeforeLogout(async () => canLeave())
onUnmounted(() => {
  unregister()
  window.removeEventListener('beforeunload', warn)
})
onMounted(async () => {
  window.addEventListener('beforeunload', warn)
  const point = await list.restore()
  if (!point) return
  if (!rows.value.length) { emit('empty'); return }
  await nextTick()
  requestAnimationFrame(() => {
    const link = row(point.index)?.querySelector('a')
    if (!link || account.locked || document.activeElement !== document.body) return
    link.focus({ preventScroll:true })
    const top = Math.max(90, Math.min(point.top,window.innerHeight - link.offsetHeight - 16))
    window.scrollBy({ top:link.getBoundingClientRect().top - top, behavior:'instant' })
  })
})
async function turn(action:Parameters<typeof list.turn>[0]) {
  if (!canLeave()) return
  if (!await list.turn(action)) {
    await nextTick()
    panel.value?.querySelector<HTMLElement>('[role=alert]')?.focus()
    return
  }
  if (!rows.value.length) { emit('empty'); return }
  await nextTick()
  heading.value?.focus({ preventScroll:true })
  heading.value?.scrollIntoView({ block:'start' })
}
async function start(d:DraftBrief) {
  list.start(d)
  await nextTick()
  panel.value?.querySelector('input')?.focus()
}
async function finish(index:number, save:boolean) {
  if (busy.value || (save && !await list.rename())) return
  if (!save) list.clear()
  await nextTick()
  row(index)?.querySelector('button')?.focus()
}
</script>

<template>
  <div ref="panel" class="legacy-drafts" :aria-busy="busy">
    <header>
      <h2 ref="heading" tabindex="-1">旧目标草稿</h2>
      <button v-if="showAll" class="quiet" :disabled="busy || !!edit" @click="turn('toggle')">
        {{ page.expanded ? '收起列表' : '查看全部' }}
      </button>
    </header>
    <p>尚未创建目标。按保存时间从新到旧排列，时间以本机为准。</p>
    <p v-if="page.expanded" role="status">第 {{ page.cursors.length + 1 }} 页 · 本页 {{ rows.length }} 份</p>
    <p v-if="message" role="status">{{ message }}</p>
    <div v-if="issue && !edit" role="alert" tabindex="-1" class="issue">
      {{ issue }}
      <button v-if="retry" class="secondary" :disabled="busy" @click="turn('retry')">重试读取这页</button>
    </div>
    <article v-for="(d,i) in rows" :key="d.key">
      <div :id="id + i">
        <strong>{{ d.label?.alias || '目标草稿' }}</strong>
        <span v-if="d.label"> · {{ d.label.code }}</span>
        <time :datetime="d.saved_at">{{ date.format(new Date(d.saved_at)) }}</time>
      </div>
      <div class="actions">
        <button v-if="d.label && !readOnly" class="quiet" :disabled="busy || !!edit" :aria-describedby="id + i"
          @click="start(d)">{{ d.label.alias ? '改名' : '命名' }}</button>
        <RouterLink :class="featured && !i ? 'primary' : 'secondary'" :aria-describedby="id + i"
          :to="{ path:'/goals/new', query:{ draft:d.key } }">{{ readOnly ? '查看旧草稿' : '继续编辑' }}</RouterLink>
      </div>
      <form v-if="edit?.row.key === d.key" @submit.prevent="finish(i,true)" @keydown.esc.prevent="finish(i,false)">
        <label>草稿名
          <input v-model="edit.alias" :disabled="busy" maxlength="40" autocomplete="off" :aria-describedby="id+'-note'" />
        </label>
        <p :id="id+'-note'">仅用于自己在首页识别，留空可清除。请避免填写私人信息。改名不更改学习目标或草稿正文。</p>
        <div v-if="issue" role="alert" class="issue">
          {{ issue }}
          <button v-if="retry" type="button" class="secondary" :disabled="busy" @click="turn('retry')">重新读取本页</button>
        </div>
        <div class="actions">
          <button type="submit" class="primary" :disabled="busy || !dirty || !!retry">
            {{ busy ? '正在保存…' : edit.alias.trim() ? '保存草稿名' : '清除草稿名' }}
          </button>
          <button type="button" class="quiet" :disabled="busy" @click="finish(i,false)">取消</button>
        </div>
      </form>
    </article>
    <nav v-if="page.expanded && (page.cursors.length || more)" aria-label="旧目标草稿翻页">
      <button class="secondary" :disabled="busy || !!edit || !page.cursors.length" @click="turn('previous')">上一页</button>
      <span>第 {{ page.cursors.length + 1 }} 页</span>
      <button class="secondary" :disabled="busy || !!edit || !more" @click="turn('next')">下一页</button>
    </nav>
  </div>
</template>

<style scoped>
.legacy-drafts,form { display:grid; gap:10px; min-width:0; }
header,article,nav,.actions { display:flex; flex-wrap:wrap; align-items:center; gap:6px 12px; }
header,article,nav { justify-content:space-between; }
h2 { font-size:18px; scroll-margin-top:112px; }
article,nav { border-top:1px solid var(--line); padding:12px 0 2px; }
article > div { min-width:0; }
article .actions { margin-left:auto; }
strong { font-weight:600; }
time,p,span { color:var(--muted); font-size:var(--text-aux); }
time { display:block; margin-top:3px; }
form { flex-basis:100%; padding:12px; background:var(--subtle); border-radius:10px; }
input { display:block; width:100%; min-width:0; margin-top:6px; }
a:not(.primary),button.quiet { color:var(--green); }
.issue { overflow-wrap:anywhere; scroll-margin-top:112px; }
</style>
