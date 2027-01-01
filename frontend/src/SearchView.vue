<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter, useRoute } from 'vue-router'
import { ArrowLeft, ChevronLeft, ChevronRight, Search } from '@lucide/vue'
import { useAccount } from './store'
import { read, type Graph } from './progress'
import type { Goal } from './learning'
import { explain } from './api'
import { edited, filters, frame, findHistory, hitLabel, parseScope, saveFrame, searchFields, searchRequest, useLiveSearch,
  type Hit, type Matches, type Place } from './historySearch'

const route = useRoute()
const router = useRouter()
const account = useAccount()
const allowed = computed(() => !!account.session?.learning_mode?.member)
const token = computed(() => account.session?.csrf_token || '')
const goals = ref<Goal[]>([])
const topics = ref<Graph['nodes']>([])
const results = ref<Matches>()
const issue = ref('')
const notice = ref('')
const movedTo = ref('')
const pending = ref(false)
const detail = computed(() => !!route.query.item)
const item = computed(() => detail.value ? results.value?.items[0] : undefined)
const applied = ref(searchFields())
const form = ref(searchFields())
const changed = computed(() => edited(form.value, applied.value))
const formError = ref('')
watch(form, () => { formError.value = '' }, {deep:true})
const controls = ref<HTMLFormElement>()
const list = ref<HTMLElement>()
const heading = ref<HTMLElement>()
const details = ref<HTMLElement>()
const enabledGoal = (id:string) => goals.value.find(g => g.id === id)
const goalTitle = (id:string) => enabledGoal(id)?.title || '关联目标'
const topicTitle = (id:string) => topics.value.find(t => t.id === id)?.name
const page = computed(() => results.value?.page || 1)
const pages = computed(() => Math.max(1,Math.ceil((results.value?.total || 0)/20)))
const key = () => String(window.history.state?.lookup || window.history.state?.searchSlot || '')
const privateLink = () => !!window.history.state?.lookup || /^#[a-f0-9-]{36}$/i.test(route.hash)
const summary = computed(() => {
  const a = applied.value
  const period = a.start && a.end ? a.start + ' 至 ' + a.end : a.start ? '从 ' + a.start + ' 起' : a.end ? '截至 ' + a.end : ''
  return [a.q && '“' + a.q + '”', a.kind !== 'all' && filters[a.kind as keyof typeof filters],
    a.goal_id && goalTitle(a.goal_id), a.topic_id && (topicTitle(a.topic_id) || '指定知识点'), period]
    .filter(Boolean).join(' · ') || '全部学习内容'
})
const value = (name:string) => typeof route.query[name] === 'string' ? route.query[name] : ''
let tick = 0
onUnmounted(() => tick++)
const setExpiry = useLiveSearch(() => { void load(true) })
const original = computed(() => {
  const e = item.value?.extra
  if (!e?.node_goal || !e.node_id) return
  return { path:'/goals/'+e.node_goal+'/learn',query:{ step:e.node_id,lookback:'1',
    exercise:e.exercise && e.exercise !== 'step' ? e.exercise : undefined } }
})

// During browser Back the destination already owns history.state. Keep the
// outgoing frame ID separately so its form and anchor stay with its own entry.
let current = ''
let metadata = false
function place():Place {
  const active = document.activeElement
  const y = window.scrollY
  if (detail.value) {
    return { y, index:Array.from(details.value?.querySelectorAll('a') || []).findIndex(el => el === active) }
  }
  const index = Array.from(list.value?.querySelectorAll('button[data-item]') || []).findIndex(el => el === active)
  const control = active?.getAttribute('data-filter') || undefined
  return { key:results.value?.items[index]?.key,index,y,control }
}
function remember(keepEdit:boolean) {
  const owner = frame(token.value,current)
  if (!owner || !results.value) return
  if (detail.value) owner.detail = place()
  else {
    owner.anchor = place()
    owner.edit = keepEdit && changed.value ? { ...form.value } : undefined
  }
}
onBeforeRouteLeave(() => remember(true))
onBeforeRouteUpdate(to => remember(!!to.query.item))
async function restore(anchor:Place, seq:number) {
  await nextTick()
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  if (tick !== seq || !results.value) return
  if (changed.value && controls.value?.contains(document.activeElement)) return
  let target:HTMLElement | undefined
  if (detail.value) {
    target = details.value?.querySelectorAll('a')[anchor.index] || details.value
  } else if (anchor.key) {
    const rows = results.value.items
    let index = rows.findIndex(i => i.key === anchor.key)
    if (index === -1) {
      index = Math.min(anchor.index,rows.length-1)
      notice.value = '原条目已失效或暂不可见。' + (rows.length ? '已定位到相邻内容。' : '当前范围没有其他结果。')
      movedTo.value = rows[index]?.key || ''
      await nextTick()
      if (tick !== seq) return
    }
    target = list.value?.querySelectorAll<HTMLElement>('button[data-item]')[index]
  } else if (anchor.control) {
    target = Array.from(document.querySelectorAll<HTMLElement>('.search-page [data-filter]'))
      .find(el => el.dataset.filter===anchor.control && !el.matches(':disabled'))
  }
  target ??= heading.value
  target?.focus({ preventScroll:true })
  window.scrollTo({top:anchor.y,behavior:'instant'})
  if (target && target !== details.value) {
    const rect = target.getBoundingClientRect()
    if (rect.top < 78 || rect.bottom > innerHeight) target.scrollIntoView({block:'center'})
  }
}
async function load(live=false) {
  const seq = ++tick
  const auth = token.value
  if (!auth || !allowed.value || route.path !== '/search') {
    results.value = undefined
    form.value = searchFields()
    applied.value = searchFields()
    goals.value = []
    topics.value = []
    return
  }
  // Plain links have no private keyword. A return slot lets them restore
  // focus too, without making the link expire on a normal reload.
  let location = key()
  const lookup = privateLink()
  if (!lookup && !frame(auth,location) && !detail.value) {
    location = saveFrame(auth,'')
    window.history.replaceState({...window.history.state,searchSlot:location},'')
  }
  current = location
  const owner = frame(auth,location)
  const anchor = live && results.value ? place() : detail.value ? owner?.detail : owner?.anchor
  const valid = () => seq === tick && auth === token.value && allowed.value && route.path === '/search'
  issue.value = notice.value = movedTo.value = ''
  results.value = undefined
  if (!live) {
    metadata = false
    goals.value = []
    topics.value = []
    formError.value = ''
    form.value = { q:owner?.q || '',goal_id:value('goal_id'),topic_id:value('topic_id'),
      kind:value('kind') || 'all',start:value('start'),end:value('end') }
    applied.value = { ...form.value }
  }
  const since = performance.now()
  try {
    pending.value = true
    const scope = parseScope(route.query)
    if (!live) {
      applied.value = searchFields({...scope,q:owner?.q})
      form.value = { ...(owner?.edit ?? applied.value) }
    }
    if (!metadata) {
      const [owned,graph] = await Promise.all([read<Goal[]>('/goals'),read<Graph>('/knowledge/graph')])
      if (!valid()) return
      goals.value = owned
      topics.value = graph.nodes
      metadata = true
    }
    if (lookup && !owner) {
      issue.value = '上次的搜索条件已过期，请确认筛选后重新搜索。'
      return
    }
    const answer = await findHistory(auth,{...scope,q:owner?.q})
    if (!valid()) return
    results.value = answer
    setExpiry(answer,since)
    pending.value = false
    if (anchor) await restore(anchor, seq)
    else if (!live) await restore({ y:0,index:-1 },seq)
  } catch (err) {
    if (valid()) issue.value = err instanceof Error && !('isAxiosError' in err) ? err.message : explain(err)
  } finally { if (valid()) pending.value = false }
}
watch([() => route.fullPath,token,allowed], () => { void load() }, {immediate:true})
function submit(target=1, reset=false) {
  if (!token.value || pending.value || !allowed.value) return
  try {
    const { q, query } = searchRequest(reset ? searchFields() : form.value,applied.value,target)
    const lookup = saveFrame(token.value,q)
    // Copied links never supply a private term. Keep keyword-free filters
    // reusable even when the tab's in-memory history no longer exists.
    void router.push(q ? {path:'/search',query,hash:'#'+lookup,state:{lookup}} :
      {path:'/search',query,hash:'#filters-'+lookup,state:{searchSlot:lookup}})
  } catch (err) {
    formError.value = err instanceof Error ? err.message : '请核对筛选条件。'
    controls.value?.scrollIntoView({block:'center'})
  }
}
function undo() {
  form.value = { ...applied.value }
  controls.value?.querySelector('input')?.focus()
}
function open(hit: Hit) {
  const owner = frame(token.value,current)
  if (!owner) return
  owner.detail = undefined
  void router.push({ path:'/search',query:{...route.query,item:hit.key}, state:{lookup:current, fromSearch:true} })
}
function back() {
  if (window.history.state?.fromItem) { router.back(); return }
  if (window.history.state?.fromSearch && frame(token.value,key())) { router.back(); return }
  const query = privateLink() ? {} : {...route.query,item:undefined}
  void router.replace({path:'/search',query,state:{lookup:null,fromSearch:false}})
}
const relatedPath = (item:string) => ({path:'/search',query:{item,goal_id:value('goal_id')||undefined},state:{fromItem:true}})
const at = (t:string) => new Date(t).toLocaleString('zh-CN',{hour12:false})
</script>

<template>
  <section class="search-page" aria-labelledby="search-title">
    <h1 id="search-title">检索学习内容</h1>
    <button v-if="detail" class="study-link" @click="back"><ArrowLeft :size="16"/> 返回检索结果</button>
    <form v-else-if="allowed" ref="controls" class="sheet search-filters" role="search" @submit.prevent="submit()">
      <label class="words">关键词
        <input v-model="form.q" data-filter="q" type="search" autocomplete="off" maxlength="200" placeholder="搜标题、正文、订正、题目或成果"/>
      </label>
      <label>类型
        <select v-model="form.kind" data-filter="kind" aria-label="类型">
          <option v-if="!Object.hasOwn(filters,form.kind)" :value="form.kind">无效类型</option>
          <option v-for="(name,id) in filters" :key="id" :value="id">{{ name }}</option>
        </select>
      </label>
      <label>目标
        <select v-model="form.goal_id" data-filter="goal_id" aria-label="目标">
          <option value="">全部目标</option>
          <option v-if="form.goal_id && !enabledGoal(form.goal_id)" :value="form.goal_id">指定目标不可用</option>
          <option v-for="g in goals" :key="g.id" :value="g.id">{{ g.title }}</option>
        </select>
      </label>
      <label>知识点
        <select v-model="form.topic_id" data-filter="topic_id" aria-label="知识点">
          <option value="">全部知识点</option>
          <option v-if="form.topic_id && !topicTitle(form.topic_id)" :value="form.topic_id">指定知识点不可用</option>
          <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.name }}</option>
        </select>
      </label>
      <label>开始日期<input v-model="form.start" data-filter="start" type="date" /></label>
      <label>结束日期<input v-model="form.end" data-filter="end" type="date" /></label>
      <div class="filter-buttons">
        <button class="primary" data-filter="apply" :disabled="pending"><Search :size="16" /> 搜索</button>
        <button class="study-link" data-filter="clear" type="button" :disabled="pending" @click="submit(1,true)">重置筛选</button>
      </div>
      <p v-if="formError" class="range-error study-alert" role="alert">{{ formError }}</p>
    </form>
    <p v-if="issue" role="alert" class="study-alert">{{ issue }}</p>
    <p v-else-if="pending && !results" role="status">正在查找…</p>
    <p v-if="notice && !movedTo" role="status" class="notice">{{ notice }}</p>
    <article v-if="item" ref="details" class="sheet search-detail" tabindex="-1">
      <p class="meta">{{ hitLabel(item) }} · {{ item.day || '资料目录' }}
        <template v-if="item.at_time"> · {{ at(item.at_time) }}（设备时间）</template>
        <template v-if="item.extra?.edition"> · 第 {{ item.extra.edition }} 次</template>
      </p>
      <h2>{{ item.title }}</h2>
      <p v-if="item.source==='record'">{{ item.extra?.seconds == null ? '未记录时长' : (item.extra.duration_mode === 'estimated' ? '按估时记录 · ' : '') + item.extra.seconds + ' 秒' }}</p>
      <p v-if="item.source==='browse'">打开过{{ item.extra?.origin === 'external' ? '站外材料' : '材料' }}，这里只记录了打开时间。</p>
      <p class="body">{{ item.body }}</p>
      <p v-if="item.extra?.material" class="chapter">当时章节 ·
        {{ item.extra.material.personal ? '本人资料' : [item.extra.material.resource_title,item.extra.material.title,item.extra.material.location].filter(Boolean).join(' · ') }}
        · 版本 {{ item.extra.material.version }}</p>
      <p v-else-if="item.extra?.item_id && item.source !== 'browse'">原章节 {{ item.extra.item_id }} · 当时版本未留存</p>
      <p v-else-if="item.source==='node'">当时章节未留存。</p>
      <div class="actions">
        <RouterLink v-if="original" class="primary" :to="original">{{ item.extra?.exercise ? '回看原案例' : '回看这一步' }}</RouterLink>
        <RouterLink v-if="item.source==='journal'" class="secondary" :to="{path:'/journals',query:{id:item.id,goal_id:value('goal_id')||undefined,start:value('start')||undefined,end:value('end')||undefined}}">打开日志与笔记</RouterLink>
        <RouterLink v-if="item.source==='use'" class="secondary" :to="{path:'/goals',query:{id:item.goals[0],reuse:item.id}}">查看使用经历</RouterLink>
        <RouterLink v-if="item.source==='outcome'" class="secondary"
          :to="['completed','archived'].includes(item.extra?.goal_state || '') ? {path:'/goals',query:{id:item.goals[0],outcome:item.id}} : {path:'/outcomes',query:{id:item.id,goal_id:item.goals[0]}}">查看成果</RouterLink>
        <RouterLink v-if="item.source==='topic'" class="secondary" :to="{path:'/knowledge',query:{topic_id:item.id}}">查看知识关系</RouterLink>
        <RouterLink v-if="item.source==='resource' || item.source==='browse'" class="secondary" :to="{path:'/resources',query:{resource_id:item.extra?.resource_id || item.id}}">查看当前资源</RouterLink>
        <RouterLink v-for="id in (item.extra?.records || (item.extra?.record ? [item.extra.record] : []))"
          :key="id" class="study-link" :to="relatedPath('record~'+id)">查看关联活动</RouterLink>
        <RouterLink v-if="item.extra?.outcome" class="study-link" :to="relatedPath('outcome~'+item.extra.outcome)">查看关联成果</RouterLink>
      </div>
      <section v-if="item.related?.length">
        <h3>这次活动的相关内容</h3>
        <p v-for="row in item.related" :key="row.key">
          <RouterLink class="study-link" :to="relatedPath(row.key)">{{ hitLabel(row) }} · {{ row.title }} · {{ row.day }}</RouterLink>
        </p>
      </section>
      <div class="actions">
        <RouterLink v-for="id in item.goals" :key="id" class="study-link" :to="{path:'/goals',query:{id}}">{{ goalTitle(id) }}</RouterLink>
        <RouterLink v-for="id in Array.from(new Set(item.topics)).filter(topicTitle)" :key="id" class="study-link"
          :to="{path:'/knowledge',query:{goal_id:value('goal_id')||undefined,topic_id:id,start:value('start')||undefined,end:value('end')||undefined}}">{{ topicTitle(id) }}</RouterLink>
      </div>
    </article>
    <section v-else-if="results && !detail" ref="list" class="sheet matches" aria-label="检索结果">
      <div v-if="changed" class="edit-notice notice" role="status">
        <span>筛选已修改，下方仍显示上次的结果。应用后从第 1 页查看。</span>
        <button type="button" class="study-link" @click="undo">撤销修改</button>
      </div>
      <p class="applied">当前范围 · {{ summary }}</p>
      <h2 ref="heading" tabindex="-1" aria-live="polite">{{ results.total }} 条结果 · 第 {{ page }} / {{ pages }} 页</h2>
      <p v-if="!results.total">当前范围未找到内容。可以修改关键词、类型或日期。</p>
      <button v-for="hit in results.items" :key="hit.key" :data-item="hit.key" class="match" @click="open(hit)">
        <span v-if="movedTo===hit.key" class="notice" role="status">{{ notice }}</span>
        <span class="meta">{{ hitLabel(hit) }} · {{ hit.day || '资料目录' }}
          <template v-for="g in hit.goals" :key="g"> · {{ goalTitle(g) }}</template>
        </span>
        <strong>{{ hit.title }}</strong>
        <span v-if="hit.body" class="extract">{{ hit.body }}</span>
        <span v-if="hit.extra?.material?.title" class="meta">当时章节 · {{ hit.extra.material.title }}</span>
      </button>
      <div v-if="changed" class="actions apply-changes">
        <button type="button" class="primary" :disabled="pending" @click="submit()">应用筛选，从第 1 页查看</button>
      </div>
      <nav v-else-if="pages>1" class="actions" aria-label="翻阅检索结果">
        <button class="secondary" data-filter="previous" :disabled="page===1 || pending" @click="submit(page-1)"><ChevronLeft :size="16"/>上一页</button>
        <span>{{ page }} / {{ pages }}</span>
        <button class="secondary" data-filter="next" :disabled="page===pages || pending" @click="submit(page+1)">下一页<ChevronRight :size="16"/></button>
      </nav>
    </section>
  </section>
</template>

<style scoped>
.search-page,.search-filters,.search-detail,.match,.search-filters label {display:grid;min-width:0;gap:14px}
.search-page {max-width:1120px;margin:auto}
.search-page h2 {font-size:20px}
.search-page>.study-link {justify-self:start;display:flex;gap:5px;align-items:center}
.sheet {background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:clamp(16px,2vw,26px);min-width:0}
.search-filters {grid-template-columns:repeat(4,minmax(0,1fr));align-items:end}
.words {grid-column:span 2}
.search-filters label {font-size:var(--text-aux);color:var(--muted);gap:6px}
.search-filters input,.search-filters select {max-width:100%;width:100%;min-width:0;border:1px solid var(--border);background:var(--surface);font-size:15px;font-weight:400;color:var(--ink);min-height:44px;border-radius:8px;padding:8px 10px}
.filter-buttons {display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.filter-buttons .primary {flex-grow:1}
.matches h2 {margin-bottom:14px}
.applied,.edit-notice {overflow-wrap:anywhere;font-size:var(--text-aux);margin-bottom:10px}
.applied {color:var(--muted)}
.edit-notice {display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.range-error {grid-column:1/-1}
.apply-changes {justify-content:center;margin-top:16px}
.search-filters {scroll-margin-top:80px}
.match {border-top:1px solid var(--line);width:100%;text-align:left;padding:16px 10px;gap:6px;overflow-wrap:anywhere;color:var(--ink);scroll-margin:96px}
.match strong {font-size:17px}
.match:hover,.match:focus-visible,.chapter,.notice {background:var(--soft)}
.match:focus {outline:2px solid var(--green);outline-offset:-2px;border-radius:10px}
.meta,.extract {color:var(--muted);font-size:var(--text-aux)}
.extract {display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.search-page .actions {display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.matches nav {justify-content:center;margin-top:14px}
.chapter,.notice {border-radius:10px;padding:12px}
.body {white-space:pre-wrap;line-height:1.8}
.search-detail {overflow-wrap:anywhere}
@media(max-width:900px){.search-filters{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:480px){.search-filters{grid-template-columns:minmax(0,1fr)}.words{grid-column:auto}}
</style>
