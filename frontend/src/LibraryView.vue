<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, BookOpen, Bookmark, ChevronRight, ExternalLink, FileText, Play, Plus, Search } from '@lucide/vue'
import { useAccount } from './store'
import { status } from './api'
import LibraryEditor from './LibraryEditor.vue'
import LibraryCompare from './LibraryCompare.vue'
import LibraryHistory from './LibraryHistory.vue'
import {
  useLibrary, describe, kinds, locators, material, emptyMaterial, states,
  type Summary, type Document, type History, type Impact, type Page, type Context, type Suggestion,
} from './library'
import './library.css'

const route = useRoute()
const router = useRouter()
const account = useAccount()
const { read, save, remove, perform, busy, issue, notice } = useLibrary()
const tabs = { mine: '我的资源', recommend: '为我推荐', public: '探索资源' }
const tab = ref<keyof typeof tabs>('mine')
const mode = ref<'browse'|'detail'|'edit'|'direct'>('browse')
const context = ref<Context>({ goals: [], topics: {}, stages: [], difficulties: [] })
const selectedGoal = computed(() => typeof route.query.goal_id === 'string' ? route.query.goal_id : '')
const routePending = ref(true)
const direct = computed(() => route.query.resource_id !== undefined)
const comparisonOpen = ref(true)
const stageKey = ref('')
const position = ref('')
const newChapter = ref<Suggestion>()
const comparePane = ref<HTMLElement>()
const filters = ref({ q:'', kind:'', topic_id:'', language:'', difficulty:'', max_cost:'' })
const page = ref(1)
const list = ref<Page<Summary>>({items:[],more:false})
const detail = ref<Document>()
const detailPane = ref<HTMLElement>()
const requestedTopic = computed(() => direct.value && typeof route.query.topic_id === 'string' ? route.query.topic_id : '')
const linkedChapter = computed(() => {
  const topic = requestedTopic.value
  if (!topic || !context.value.topics[topic] || detail.value?.id !== route.query.resource_id) return
  return detail.value?.items.find(item =>
    !item.unmapped.includes(topic) && item.topics.some(m => m.topic_id === topic))
})
watch(linkedChapter, chapter => {
  if (!chapter) return
  const section = detailPane.value?.querySelector<HTMLElement>('.lib-chapter[aria-current="location"]')
  section?.focus({ preventScroll: true })
  section?.scrollIntoView?.({ block: 'center' })
}, { flush: 'post' })
const history = ref<History>()
const impact = ref<Impact>()
const password = ref('')
const confirmed = ref(false)
const draft = ref(emptyMaterial())
const goalIds = ref<string[]>([])
const verified = ref(false)
const links = computed(() => [draft.value.url, ...draft.value.items.map(i => i.url)].filter(Boolean))
const eligible = computed(() => context.value.goals.filter(g => ['active','pending'].includes(g.state)))
function editableGoals(ids: string[]) {
  return ids.filter(id => eligible.value.some(goal => goal.id === id))
}
const currentTitle = computed(() => context.value.goals.find(g => g.id===selectedGoal.value)?.title)
const positions = ref<Record<string,string>>({})
const stageId = (stage: Context['stages'][number]) => stage.goal_id + ':' + stage.ordinal
const inUse = computed(() => context.value.stages.filter(s =>
  (!selectedGoal.value || s.goal_id === selectedGoal.value) && list.value.items.some(row => row.id === s.resource_id)))
const activeStage = computed(() => inUse.value.find(s => stageId(s) === stageKey.value) ?? inUse.value[0])
const primary = computed(() => tab.value === 'mine'
  ? list.value.items.find(row => row.id === activeStage.value?.resource_id) : undefined)
const others = computed(() => list.value.items.filter(row => row.id !== primary.value?.id))
const comparing = computed(() => !!primary.value && comparisonOpen.value)
const validCode = (id: unknown): id is string => typeof id === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$/.test(id)

watch(primary, async (row, _, cleanup) => {
  position.value = ''
  if (!row?.history || !validCode(row.id)) return
  let live = true
  cleanup(() => { live = false })
  try {
    const data = await read<History>('/resources/' + encodeURIComponent(row.id) + '/history')
    if (!live) return
    const bookmark = data.positions[0]
    const last = data.records[0]
    if (bookmark) position.value = '书签 · ' + bookmark.title + ' · ' + bookmark.position
    else if (last) position.value = [last.local_day, last.title, last.position || last.location].filter(Boolean).join(' · ')
  } catch {
    if (live) position.value = '暂时无法读取上次位置'
  }
})

function selectGoal(id: string) {
  void router.replace({ path: '/resources', query: { goal_id: id || undefined } })
}
async function showComparison() {
  comparisonOpen.value = true
  await nextTick()
  comparePane.value?.focus()
}

watch(links, (next, old) => {
  if (JSON.stringify(next)!==JSON.stringify(old)) verified.value = false
}, { flush:'sync' })

async function loadPage(number = 1) {
  if (tab.value === 'recommend') return
  const params = Object.fromEntries(Object.entries(filters.value).filter(([,v])=>v!==''))
  const scope=tab.value==='public' && filters.value.topic_id ? 'all' : tab.value
  list.value = await read('/resources', { ...params, scope, page:number,
    goal_id: tab.value === 'mine' ? selectedGoal.value || undefined : undefined })
  page.value = number
}

function changeTab(next: keyof typeof tabs) {
  if (busy.value) return
  tab.value=next
  mode.value='browse'
  issue.value=notice.value=''
  detail.value=impact.value=undefined
  password.value=''
  filters.value={q:'',kind:'',topic_id:'',language:'',difficulty:'',max_cost:''}
  list.value={items:[],more:false}
  if (direct.value) selectGoal(selectedGoal.value)
  else if (next!=='recommend') void perform(()=>loadPage())
}
async function loadContext() {
  context.value=await read<Context>('/library/context')
}
async function refreshMaterials() {
  await loadContext()
  if (tab.value === 'mine') await loadPage()
}
watch(notice, text => { if (!text) newChapter.value = undefined }, { flush: 'sync' })
function afterReplacement(message: string, chapter?: Suggestion) {
  void perform(async () => {
    if (tab.value === 'mine') {
      notice.value = message
      newChapter.value = chapter
    }
    await refreshMaterials()
  })
}
async function readDetail(code: string) {
  const doc = await read<Document>('/resources/' + encodeURIComponent(code))
  if (!routePending.value) show(doc)
}
// useLibrary serialises operations. Keep a pending route until an earlier request finishes.
watch(() => route.fullPath, () => { routePending.value = true })
watch([routePending, busy], ([pending, working]) => {
  if (!pending || working) return
  routePending.value = false
  mode.value = direct.value ? 'direct' : 'browse'
  detail.value = history.value = impact.value = undefined
  stageKey.value = password.value = ''
  comparisonOpen.value = true
  filters.value = { q:'', kind:'', topic_id:'', language:'', difficulty:'', max_cost:'' }
  list.value = { items: [], more: false }
  const { resource_id: code, topic_id: topic, difficulty_id: difficulty } = route.query
  if (direct.value) tab.value = 'mine'
  else if (typeof topic === 'string' && topic) {
    tab.value = 'public'
    filters.value.topic_id = topic
  } else if (difficulty) tab.value = 'recommend'
  else if (tab.value !== 'recommend') tab.value = 'mine'
  void perform(async () => {
    if (code !== undefined && !validCode(code)) {
      issue.value = '资料编号无效，请返回列表重新选择。'
      return
    }
    await loadContext()
    if (routePending.value) return
    if (code !== undefined) await readDetail(code)
    else await loadPage()
  })
}, { immediate: true })

function show(doc: Document) {
  detail.value=doc
  history.value=impact.value=undefined
  mode.value='detail'
  password.value=''
  confirmed.value=false
  positions.value=Object.fromEntries(doc.items.map(i=>[i.id,i.saved_position || '']))
}
function open(code: string) {
  if (validCode(code)) void perform(() => readDetail(code))
}
function edit(doc?: Document) {
  detail.value=doc
  issue.value=notice.value=password.value=''
  impact.value=undefined
  draft.value=doc ? material(doc) : emptyMaterial()
  verified.value=doc?.status==='published'
  goalIds.value=editableGoals(doc?.goal_ids ?? [selectedGoal.value])
  mode.value='edit'
}
function back() {
  issue.value=notice.value=password.value=''
  if (mode.value==='edit' && detail.value) show(detail.value)
  else if (direct.value) selectGoal(selectedGoal.value)
  else {
    mode.value='browse'
    if (tab.value!=='recommend') void perform(()=>loadPage(page.value))
  }
}
function store() {
  void perform(async()=>{
    const old=detail.value
    const body={ ...material(draft.value), verified:verified.value, goal_ids:
      old && JSON.stringify(editableGoals(old.goal_ids))===JSON.stringify(goalIds.value) ? undefined : goalIds.value }
    const doc=await save<Document>(old ? '/resources/'+old.id : '/resources',body,old?.etag)
    if (!old) tab.value='mine'
    show(doc)
    notice.value='私人资料已保存，只有你可见。关联目标不会自动更换主课。'
    await account.revalidate(true)
  })
}
function remember(item: Document['items'][number]) {
  void perform(async()=>{
    const doc=await save<Document>('/resources/'+detail.value!.id+'/items/'+item.id+'/position',
      {position:positions.value[item.id]},item.position_etag)
    detail.value=doc
    clearImpact()
    positions.value[item.id]=doc.items.find(i=>i.id===item.id)?.saved_position || ''
    notice.value='已记录这份资料中的个人位置。'
  })
}
function clearImpact() {
  impact.value=undefined
  password.value=''
  confirmed.value=false
}
function previewDeletion() {
  void perform(async()=>{
    const doc=detail.value!
    const result=await read<Impact>('/resources/'+doc.id+'/deletion-impact')
    if (result.version!==doc.version) {
      show(await read<Document>('/resources/'+doc.id))
      issue.value='资料已更新，请核对最新版后重新查看删除影响。'
      return
    }
    impact.value=result
  })
}
function destroy() {
  void perform(async()=>{
    if (!confirmed.value || !impact.value || impact.value.id!==detail.value?.id) return
    try {
      await remove(impact.value,password.value)
    } catch (err) {
      if (status(err)!==412) throw err
      clearImpact()
      issue.value='资料或使用情况已变化，未删除。请重新查看删除影响并确认。'
      return
    } finally { password.value='' }
    detail.value=impact.value=history.value=undefined
    draft.value=emptyMaterial()
    mode.value='browse'
    tab.value='mine'
    notice.value='已删除私人资料。学习记录和已完成的任务均已保留。'
    await account.revalidate(true)
    if (direct.value) selectGoal(selectedGoal.value)
    else await loadPage()
  })
}
function goalNames(ids: string[]) {
  return context.value.goals.filter(g=>ids.includes(g.id)).map(g=>g.title).join('、')
}
</script>

<template>
  <section class="library library-page" aria-labelledby="library-title">
    <div class="section-title">
      <h1 id="library-title">学习资源库</h1>
      <button v-if="mode==='browse'" class="primary" title="导入资源" :disabled="busy" @click="edit()">
        <Plus :size="19" />登记私人资料
      </button>
      <button v-else class="quiet" :disabled="busy" @click="back"><ArrowLeft :size="16" />{{ mode==='edit' ? '取消编辑' : '返回列表' }}</button>
    </div>
    <div v-if="issue" class="lib-warning" role="alert">{{ issue }}
      <button v-if="detail" class="quiet" @click="open(detail.id)">重新读取原资料</button>
      <button v-else-if="mode==='browse' || mode==='direct'" class="quiet" @click="routePending=true">重新加载</button>
    </div>
    <p v-if="notice" class="lib-success" role="status">
      {{ notice }}
      <a v-if="newChapter?.url" :href="newChapter.url" target="_blank" rel="noopener noreferrer">打开起点章节</a>
      <button v-else-if="newChapter" class="quiet" :disabled="busy" @click="open(newChapter.resource_id)">查看起点目录</button>
    </p>
    <p v-if="routePending || (mode==='direct' && !issue)" role="status">正在读取资料…</p>
    <template v-else-if="mode==='browse'">
      <div class="lib-tabs" role="group" aria-label="资料范围">
        <button v-for="(label,key) in tabs" :key="key" :aria-pressed="tab===key" :disabled="busy" @click="changeTab(key)">{{ label }}</button>
      </div>
      <LibraryCompare v-if="tab==='recommend'" :key="selectedGoal" :context="context" :goal-id="selectedGoal"
        @open="open" @create="edit()" @changed="afterReplacement" @goal="selectGoal" />
      <div v-else class="shelf" :class="{ 'public-shelf': tab==='public', 'with-comparison': comparing }">
        <section v-if="tab==='mine'" class="lib-panel my-shelf">
          <div class="lib-line shelf-title">
            <h2>{{ primary ? '正在使用' : '我的资源' }}</h2>
            <select aria-label="目标" :value="selectedGoal" :disabled="busy"
              @change="selectGoal(($event.target as HTMLSelectElement).value)">
              <option value="">全部目标</option>
              <option v-for="g in context.goals" :key="g.id" :value="g.id">{{ g.title }}</option>
            </select>
          </div>
          <article v-if="primary && activeStage" class="shelf-main">
            <div class="shelf-goal">
              <span>主资源</span>
              {{ goalNames([activeStage.goal_id]) }}
              <small v-if="primary.scope==='private'">仅自己可见</small>
              <span v-if="primary.status!=='published'" class="lib-flag">{{ states[primary.status] }}</span>
            </div>
            <h2>{{ primary.title }}</h2>
            <p v-if="position">{{ position }}</p>
            <p v-else>{{ kinds[primary.kind] }} · {{ primary.item_count }} 项 · {{ describe(primary.metadata) }}</p>
            <select v-if="inUse.length>1" aria-label="正在使用的阶段" :value="stageId(activeStage)"
              :disabled="busy" @change="stageKey=($event.target as HTMLSelectElement).value; comparisonOpen=true">
              <option v-for="s in inUse" :key="stageId(s)" :value="stageId(s)">{{ goalNames([s.goal_id]) }} · {{ s.title }}</option>
            </select>
            <p v-else class="lib-note">{{ activeStage.title }}</p>
            <div class="lib-actions">
              <RouterLink v-if="primary.status==='published'" class="primary" :to="'/goals/' + activeStage.goal_id">
                <Play :size="17" fill="currentColor" />继续学习
              </RouterLink>
              <button class="secondary" :disabled="busy" @click="open(primary.id)">查看目录</button>
              <button class="shelf-compare" :disabled="busy" @click="showComparison">换课</button>
            </div>
          </article>
          <h3 v-if="primary && others.length">其他材料</h3>
          <div class="shelf-list">
            <article v-for="row in others" :key="row.id" class="shelf-row">
              <component :is="row.kind==='document' || row.kind==='reference' ? FileText : BookOpen" :size="21" aria-hidden="true" />
              <div>
                <h2>{{ row.title }}</h2>
                <p class="lib-note">{{ kinds[row.kind] }} · {{ row.item_count }} 项 · {{ row.scope==='private' ? '仅自己可见' : '公共资料' }}
                  <span v-if="row.status!=='published'" class="lib-flag">{{ states[row.status] }}</span>
                </p>
                <p v-if="row.goal_ids.length" class="lib-note">直接关联 · {{ goalNames(row.goal_ids) }}</p>
                <p v-if="row.used_goal_ids.length" class="lib-note">路线使用 · {{ goalNames(row.used_goal_ids) }}</p>
              </div>
              <button :disabled="busy" aria-label="查看目录" title="查看目录" @click="open(row.id)"><ChevronRight :size="18" /></button>
            </article>
          </div>
          <p v-if="!busy && !list.items.length" class="lib-note">还没有匹配的资料。可登记自己的教材、课程或练习，也可以调整筛选条件。</p>
          <button v-if="!primary" class="secondary" :disabled="busy" @click="changeTab('recommend')">为目标选材或换课</button>
        </section>
        <div v-if="comparing && activeStage && primary" ref="comparePane" tabindex="-1" class="shelf-comparison">
          <LibraryCompare :key="stageId(activeStage)+primary.id" :context="context" :goal-id="activeStage.goal_id"
            :stage-ordinal="activeStage.ordinal" :bookmarked="{ code:primary.id, position }"
            @close="comparisonOpen=false" @open="open" @create="edit()" @changed="afterReplacement" @goal="selectGoal" />
        </div>
        <form class="lib-panel lib-filters shelf-search" @submit.prevent="perform(()=>loadPage())">
          <label class="lib-long">搜索资料<input v-model.trim="filters.q" maxlength="200" placeholder="名称、作者、章节或来源" /></label>
          <label class="lib-long">资料类型<select v-model="filters.kind"><option value="">全部类型</option>
            <option v-for="(label,key) in kinds" :key="key" :value="key">{{ label }}</option>
          </select></label>
          <label class="lib-long">知识点<select v-model="filters.topic_id"><option value="">全部知识点</option>
            <option v-for="(name,id) in context.topics" :key="id" :value="id">{{ name }}</option>
          </select></label>
          <label>语言<select v-model="filters.language"><option value="">不限</option><option value="zh-CN">中文</option><option value="en">英文</option></select></label>
          <label>难度<select v-model="filters.difficulty"><option value="">不限</option><option v-for="n in 5" :key="n" :value="n">{{ n }} / 5</option></select></label>
          <label>最高费用<input v-model="filters.max_cost" type="number" min="0" step="0.01" placeholder="免费填 0" /></label>
          <button class="secondary" :disabled="busy"><Search :size="15" />筛选</button>
        </form>
        <template v-if="tab==='public'">
          <p v-if="!busy && !list.items.length" class="lib-panel">没有匹配的资料，可调整筛选条件或登记自己的教材。</p>
          <div v-if="list.items.length" class="lib-panel lib-list">
            <article v-for="row in list.items" :key="row.id" class="lib-line">
              <div>
                <p class="lib-note">{{ kinds[row.kind] }} · {{ row.item_count }} 项 · {{ row.scope==='private' ? '仅自己可见' : '公共资料' }}
                  <span v-if="row.status!=='published'" class="lib-flag">{{ states[row.status] }}</span>
                </p>
                <h2>{{ row.title }}</h2><p class="lib-note">{{ describe(row.metadata) }}</p>
                <p v-if="row.goal_ids.length">直接关联 · {{ goalNames(row.goal_ids) }}</p>
                <p v-if="row.used_goal_ids.length">路线使用 · {{ goalNames(row.used_goal_ids) }}</p>
              </div>
              <button class="secondary" :disabled="busy" @click="open(row.id)">查看目录 <ArrowRight :size="15" /></button>
            </article>
          </div>
        </template>
        <div v-if="page>1 || list.more" class="lib-actions lib-wide">
          <button class="quiet" :disabled="page===1 || busy" @click="perform(()=>loadPage(page-1))">上一页</button>
          第 {{ page }} 页
          <button class="quiet" :disabled="!list.more || busy" @click="perform(()=>loadPage(page+1))">下一页</button>
        </div>
      </div>
    </template>

    <form v-else-if="mode==='edit'" class="lib-panel" @submit.prevent="store">
      <fieldset :disabled="busy" class="lib-stack">
        <legend>{{ detail ? '修改私人资料' : '登记私人资料' }}</legend>
        <p class="lib-note">仅自己可见。资料不会自动发布，不分析或抓取网址。编辑章节会保存原版，已使用原章节的任务需重新选材。</p>
        <LibraryEditor v-model="draft" :topics="context.topics" />
        <label v-if="links.length" class="lib-check"><input v-model="verified" type="checkbox" />我已核对这些网址和来源，允许用于本人的学习推荐。</label>
        <div>
          <h3>关联到目标</h3><p class="lib-note">仅用于归类，可多选。选择主课需要另行确认。</p>
          <label v-for="g in eligible" :key="g.id" class="lib-check"><input type="checkbox" v-model="goalIds" :value="g.id" />{{ g.title }}</label>
          <p v-if="!eligible.length" class="lib-note">暂无可关联目标，仍可保存资料。</p>
          <p v-else class="lib-note">这里只修改待确认和学习中的目标，其他关联会保留。</p>
        </div>
        <div class="lib-actions">
          <button class="primary">保存私人资料</button><button type="button" class="quiet" @click="back">取消</button>
        </div>
      </fieldset>
    </form>

    <template v-else-if="detail">
      <article ref="detailPane" class="lib-panel lib-stack">
        <div class="lib-line">
          <div><p class="caption">{{ kinds[detail.kind] }} · {{ detail.scope==='private'?'仅自己可见':'公共资料' }} · 第 {{ detail.version }} 版</p>
            <h2>{{ detail.title }}</h2></div>
          <button v-if="detail.scope==='private'" class="secondary" :disabled="busy" @click="edit(detail)">编辑资料与关联</button>
        </div>
        <p v-if="detail.status==='withdrawn'" class="lib-warning">这份资料已下架。原学习记录与位置仍可查阅，请重新选择材料。</p>
        <p v-else-if="detail.status==='preview'" class="lib-warning">暂不用于推荐。请核对网址来源，并为已关联知识点的章节补充定位或网址。</p>
        <div>
          <p>{{ describe(detail.metadata) }}{{ detail.metadata.minutes ? ' · 约 '+detail.metadata.minutes+' 分钟' : '' }}</p>
          <p v-if="detail.metadata.source || detail.metadata.author" class="lib-note">来源 · {{ detail.metadata.source || '未注明' }}　作者 · {{ detail.metadata.author || '未注明' }}</p>
          <p v-if="detail.metadata.audience">适用范围 · {{ detail.metadata.audience }}</p>
          <p v-if="detail.goal_ids.length">直接关联 · {{ goalNames(detail.goal_ids) }}</p>
          <p v-if="detail.used_goal_ids.length">路线使用 · {{ goalNames(detail.used_goal_ids) }}</p>
        </div>
        <div class="lib-actions">
          <a v-if="detail.url && detail.status==='published'" class="secondary" :href="detail.url" target="_blank" rel="noopener noreferrer">打开来源 <ExternalLink :size="14" /></a>
          <button class="secondary" @click="changeTab('recommend')">为{{ currentTitle ? '「'+currentTitle+'」' : '目标' }}选材或换课</button>
          <button class="quiet" :disabled="busy" @click="perform(async()=>{ history=await read<History>('/resources/'+detail!.id+'/history') })">查看使用与版本历史</button>
        </div>
        <LibraryHistory v-if="history" :history="history" />
        <p v-if="requestedTopic && !linkedChapter" class="lib-warning">这份资料暂时没有与该知识点对应的章节。可以核对下方目录或返回列表重新选择。</p>
        <section v-for="item in detail.items" :key="item.id" class="lib-chapter"
          :aria-current="item === linkedChapter ? 'location' : undefined"
          :tabindex="item === linkedChapter ? -1 : undefined">
          <p v-if="item === linkedChapter" class="lib-current-topic">当前知识点 · {{ context.topics[requestedTopic] }}</p>
          <div class="lib-line">
            <h3>{{ item.position }} · {{ item.title }}</h3>
            <a v-if="item.url && detail.status==='published'" :href="item.url" target="_blank" rel="noopener noreferrer">打开章节 <ExternalLink :size="14" /></a>
          </div>
          <p class="lib-note">{{ item.location || '未注明位置' }} · {{ item.minutes ? item.minutes+' 分钟' : '估时待补' }} · {{ item.device==='computer'?'需要电脑':'设备不限' }}</p>
          <p v-if="item.task_titles.length">关联任务 · {{ item.task_titles.join('、') }}</p>
          <p v-for="m in item.topics" :key="m.topic_id">
            <span v-if="item.unmapped.includes(m.topic_id) || !context.topics[m.topic_id]" class="lib-flag">待核对 · {{ m.topic_id }}</span>
            <RouterLink v-else :to="{path:'/knowledge',query:{topic_id:m.topic_id,goal_id:currentTitle ? selectedGoal : undefined}}">{{ context.topics[m.topic_id] }}</RouterLink>
            · {{ m.coverage==='practice'?'动手实践':'概念讲解' }} · {{ m.guidance }}
          </p>
          <form v-if="detail.status!=='withdrawn'" class="lib-position" @submit.prevent="remember(item)">
            <label>我的位置<input v-model="positions[item.id]" maxlength="240" :placeholder="locators[detail.kind]" /></label>
            <button class="secondary" :disabled="busy || positions[item.id]===(item.saved_position || '')"><Bookmark :size="15" />记录位置</button>
          </form>
          <p v-else-if="item.saved_position">我的位置 · {{ item.saved_position }}</p>
        </section>
        <button v-if="detail.scope==='private' && !impact" class="quiet lib-danger" :disabled="busy"
          @click="previewDeletion">查看删除影响</button>
        <form v-if="impact" class="lib-stack lib-warning" @submit.prevent="destroy">
          <h3>永久删除这份私人资料</h3>
          <p>将清除 {{ impact.versions }} 份旧版、{{ impact.positions }} 个书签和 {{ impact.goals }} 个直接关联。{{ impact.tasks }} 项任务需核对材料，{{ impact.records }} 条记录会保留用时和结果。</p>
          <p v-if="impact.route_goals">将移除 {{ impact.route_goals }} 个目标路线中的选材，其中 {{ impact.stages }} 个阶段需要重选主课。</p>
          <p v-if="impact.sessions || impact.difficulties || impact.changes">
            将解除 {{ impact.sessions }} 次会话、{{ impact.difficulties }} 条困难和 {{ impact.changes }} 次换课记录对这份资料的引用。
          </p>
          <p v-if="impact.open_sessions">请先结束或放弃使用这份资料的会话。</p>
          <template v-else>
            <label>当前密码<input type="password" autocomplete="current-password" v-model="password" required maxlength="256" /></label>
            <label class="lib-check"><input type="checkbox" v-model="confirmed" required />我已核对影响，确认无法恢复。</label>
            <button class="secondary lib-danger" :disabled="busy || !confirmed || !password">确认删除</button>
          </template>
          <button class="quiet" type="button" :disabled="busy" @click="clearImpact">保留资料</button>
        </form>
      </article>
    </template>
  </section>
</template>

<style scoped>
.lib-chapter[aria-current="location"] { border-color: var(--green); }
.lib-current-topic { color: var(--green); font-weight: 600; }
</style>
