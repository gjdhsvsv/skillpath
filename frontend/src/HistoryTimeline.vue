<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { ArrowDownUp, ChevronLeft, ChevronRight } from '@lucide/vue'
import { client, explain, type Result } from './api'
import { hitLabel, useLiveSearch, type Hit } from './historySearch'
import { lessonPath } from './lesson'
import { contextualTitle } from './lessonContent'
import { useAccount } from './store'

type Material = NonNullable<Hit['extra']>['material']
type Step = {
  id: string; basis: 'original' | 'observed' | 'added' | null; original: number | null
  current_order: number; title: string; skipped: boolean; material: Material; current_item?: string
  template_code: string | null; topic_code: string
}
type Entry = Omit<Hit, 'id' | 'extra' | 'related'> & {
  identity: string; extra: NonNullable<Hit['extra']>
  goal_titles: string[]; related?: Entry[]
}
type Timeline = { total: number; items: Entry[]; route: Step[]; expires_at: string | null; now: string }
const props = defineProps<{start:string; end:string; goalId?:string}>()
const account = useAccount()
const owner = account.session?.csrf_token
const history = window.history
// Save only a list position on the current browser entry, never a body, search or chapter.
const scope = [props.start,props.end,props.goalId].join('/')
const origin = history.state?.timeline
let back = origin?.scope === scope ? origin : undefined
const page = ref<number>(back?.page || 1)
const oldest = ref<boolean>(!!back?.oldest)
const timeline = ref<Timeline>()
const heading = ref<HTMLElement>()
const list = ref<HTMLElement>()
const issue = ref('')
const pending = ref(false)
const pages = computed(() => Math.ceil((timeline.value?.total || 0)/20))
const label = (entry:Entry) => entry.source === 'change' ? '正式换课' :
  entry.source === 'browse' ? (entry.extra.origin === 'peek' ? '临时查阅 · 仅打开过' : '仅打开过') :
  hitLabel(entry)
function chapter(m: Material) {
  return [m?.resource_title || (m?.personal ? '个人材料' : m?.resource_id), m?.title || m?.item_id,
    m?.location, m?.version ? '版本 ' + m.version : ''].filter(Boolean).join(' · ')
}
function lengthText(s?: number | null) {
  if (s == null) return '未计时'
  if (!s || s < 60) return s + ' 秒'
  return Math.floor(s/60) + ' 分钟' + (s%60 ? ' ' + s%60 + ' 秒' : '')
}
function remember(index:number) {
  history.replaceState({...history.state,timeline:{scope,page:page.value,oldest:oldest.value,index}},'')
}
function reveal(el?: HTMLElement | null) {
  el?.focus({preventScroll:true})
  el?.scrollIntoView({block:'center'})
}
let revision = 0
onBeforeUnmount(() => { revision++ })
const expire = useLiveSearch(() => { void load() })
async function load(focus = false) {
  const id = ++revision
  const since = performance.now()
  const live = () => revision === id && owner === account.session?.csrf_token
  issue.value = ''
  pending.value = true
  timeline.value = undefined
  try {
    const {data} = await client.get<Result<Timeline>>('/history/timeline',{baseURL:'/api/v2',
      params:{start:props.start,end:props.end,goal_id:props.goalId,page:page.value,oldest:oldest.value}})
    if (!live()) return
    const result = data.data
    if (!result.items.length && page.value > 1) {
      page.value = Math.max(1,Math.ceil(result.total/20))
      return void load(focus)
    }
    timeline.value = result
    expire({expires:result.expires_at,checked_at:result.now},since)
    await nextTick()
    if (!live()) return
    if (back) {
      const row = list.value?.querySelectorAll<HTMLElement>('article')[back.index]
      back = undefined
      history.replaceState({...history.state,timeline:undefined},'')
      reveal(row || heading.value)
    } else if (focus) reveal(heading.value)
  } catch (err) { if (live()) issue.value = explain(err) }
  finally { if (live()) pending.value = false }
}
function turn(n:number) {
  page.value = n
  void load(true)
}
void load()
</script>

<template>
  <section class="sheet journey" aria-labelledby="timeline-title">
    <header>
      <h2 ref="heading" id="timeline-title" tabindex="-1">实际经历</h2>
      <button class="quiet" :disabled="pending" @click="oldest = !oldest; turn(1)">
        <ArrowDownUp :size="16" /> {{ oldest ? '从最早看起' : '最近在前' }}
      </button>
    </header>
    <p class="hint">按记录归属日排列。相关笔记、问题与订正放在同一次学习里。浏览和换课不计入学习时长。</p>
    <p v-if="issue" role="alert">{{ issue }} <button class="quiet" @click="load()">重新读取</button></p>
    <p v-else-if="pending" role="status">正在读取经历…</p>
    <template v-if="timeline">
      <details v-if="timeline.route.length" class="suggestion">
        <summary>{{ timeline.route.some(n => n.basis === 'original') ? '对照最初建议顺序' : '对照已留存的路线' }} · 全路线</summary>
        <p class="hint">仅供对照，顺序不代表学习要求。旧路线从首次留存时起展示。</p>
        <ol>
          <li v-for="s in timeline.route" :key="s.id">
            <strong>{{ contextualTitle(s.template_code,s.topic_code,s.title) }}</strong>
            <span v-if="s.basis === 'added'"> · 后来添加</span>
            <span v-else-if="s.basis !== 'original'"> · {{ s.basis ? '升级时留存' : '仅有当前顺序' }}</span>
            <span v-if="s.skipped"> · 当前略过</span>
            <span v-else-if="s.original && s.original !== s.current_order"> · 现为第 {{ s.current_order }} 步</span>
            <small v-if="s.material">{{ chapter(s.material) }}{{ s.material.item_id !== s.current_item ? '（配套已变更）' : '' }}</small>
          </li>
        </ol>
      </details>
      <p v-if="!timeline.total">这段时间还没有可见的经历。可以换一个日期范围看看。</p>
      <div v-else ref="list" class="stream">
        <article v-for="(e, i) in timeline.items" :key="e.key" tabindex="-1" :data-source="e.source">
          <header>
            <span class="type">{{ label(e) }}</span>
            <span v-if="e.source === 'record'">{{ lengthText(e.extra.seconds) }}{{ e.extra.duration_mode === 'estimated' ? '（估时）' : '' }}</span>
            <time>{{ e.day }}</time>
          </header>
          <h3>{{ e.title }}</h3>
          <small v-if="!goalId && e.goal_titles.length">{{ e.goal_titles.join('、') }}</small>
          <p v-if="e.source === 'change' && !e.body" class="hint">未留存换课说明</p>
          <small v-if="e.extra.material" class="chapter">当时的章节 · {{ chapter(e.extra.material) }}</small>
          <small v-else-if="e.source === 'record' || e.source === 'node' || e.source === 'difficulty'">
            {{ e.extra.item_id ? '当时的章节编号 ' + e.extra.item_id + ' · 未留存版本' : '未留存原章节' }}
          </small>
          <p v-if="e.body && e.body.length <= 200" class="text">{{ e.body }}</p>
          <details v-else-if="e.body"><summary>展开全文</summary><p class="text">{{ e.body }}</p></details>
          <small v-if="e.extra.records?.length">已关联 {{ e.extra.records.length }} 次学习</small>
          <details v-for="child in e.related" :key="child.key" class="related">
            <summary>{{ label(child) }}{{ child.extra.edition ? ' · 第 ' + child.extra.edition + ' 版' : '' }} · {{ child.title }}</summary>
            <small>{{ child.day }}{{ child.extra.records ? ' · 关联 ' + child.extra.records.length + ' 次学习，仅列在其中一次' : '' }}</small>
            <p class="text">{{ child.body }}</p>
          </details>
          <footer @click="remember(i)">
            <RouterLink v-if="e.extra.node_goal && e.extra.node_id" :to="{path:lessonPath(e.extra.node_goal),
              query:{step:e.extra.node_id,lookback:'1',exercise:e.extra.exercise || undefined}}">
              回看这一步的当前内容
            </RouterLink>
            <RouterLink v-if="e.source === 'use' && e.goals[0]" :to="{path:'/goals',query:{id:e.goals[0],reuse:e.identity}}">查看再次使用</RouterLink>
            <RouterLink v-if="e.source === 'outcome'" :to="{path:'/outcomes',query:{id:e.identity}}">查看成果</RouterLink>
            <RouterLink v-if="e.source === 'journal'" :to="{path:'/journals',query:{id:e.identity,goal_id:goalId,start,end}}">查看日志</RouterLink>
          </footer>
        </article>
      </div>
      <footer v-if="pages > 1">
        <button class="quiet" :disabled="page < 2 || pending" @click="turn(page-1)"><ChevronLeft :size="16"/>上一页</button>
        <span>{{ page }} / {{ pages }}</span>
        <button class="quiet" :disabled="page >= pages || pending" @click="turn(page+1)">下一页<ChevronRight :size="16"/></button>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.journey { display:grid;grid-template-columns:minmax(0,1fr);gap:14px;overflow-wrap:anywhere }
.journey :is(h2,h3,p) {margin:0}
.journey h2 {font-size:1.15rem}
.journey h3 {font-size:1.02rem}
header,footer {display:flex;gap:8px 16px;align-items:center;flex-wrap:wrap}
.journey>header,.journey>footer {justify-content:space-between}
footer:empty {display:none}
.hint,small,time {color:var(--muted);line-height:1.65}
small {display:block}
summary,a {cursor:pointer;color:var(--green);font-weight:600;line-height:1.7}
.suggestion {background:var(--soft);border-radius:12px;padding:12px 16px}
li {margin:8px 0}
.stream {margin-left:6px;border-left:2px solid var(--line)}
article {padding:0 0 20px 20px;display:grid;grid-template-columns:minmax(0,1fr);gap:6px;position:relative}
article:last-child {padding-bottom:0}
article::before {position:absolute;content:'';width:10px;height:10px;border-radius:50%;left:-6px;top:7px;background:var(--green)}
article[data-source=browse]::before {background:var(--muted)}
article header {font-size:.87rem}
.type {color:var(--green);font-weight:700}
time {margin-left:auto;font-variant-numeric:tabular-nums}
.related {border-left:3px solid var(--line);padding-left:12px}
.text {white-space:pre-wrap;line-height:1.7}
@media(max-width:560px){ article{padding-left:14px} time{margin-left:0} .journey{padding:14px} }
</style>
