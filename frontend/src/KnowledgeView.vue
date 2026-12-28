<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ExternalLink, Search, X } from '@lucide/vue'
import KnowledgeMap from './KnowledgeMap.vue'
import { explain } from './api'
import { requestWriter, type Goal } from './learning'
import { levels, read, type Graph, type Level, type Topic, type TopicDetail } from './progress'
import { useAccount } from './store'

const route = useRoute()
const router = useRouter()
const account = useAccount()
const write = requestWriter(account.session!.csrf_token)
const goals = ref<Goal[]>([])
const graph = ref<Graph>({ nodes: [], edges: [] })
const topicList = ref<HTMLElement>()
const focused = ref<TopicDetail>()
const goalId = computed(() => typeof route.query.goal_id === 'string' ? route.query.goal_id : '')
const q = ref('')
const filter = ref<Level | 'review' | 'check' | ''>('')
const listing = ref(false)
const checking = ref(false)
const detailOpen = ref(true)
const editor = ref<HTMLSelectElement>()
const associations = ref<HTMLElement>()
const currentGoal = computed(() => goals.value.find(g => g.id === goalId.value)
  ?? goals.value.find(g => g.state === 'active') ?? goals.value[0])
const showList = computed(() => listing.value || !!q.value.trim() || !!filter.value || !focused.value)
const issue = ref('')
const notice = ref('')
const ready = ref(false)
const busy = ref(false)
const reason = ref('')
const review = ref(false)
const confirm = ref(false)
const level = ref<Level>('unknown')
const selected = ref<string[]>([])
const relation = { contains: '包含', shared: '共享', related: '相关', required: '前置' }
const filtered = computed(() => {
  const search = q.value.trim().toLowerCase()
  return graph.value.nodes.filter(t => {
    if (search && ![t.id, t.name, t.description].some(s => s.toLowerCase().includes(search))) return false
    if (filter.value === 'review') return t.review_requested
    if (filter.value === 'check') return t.needs_review
    return !filter.value || filter.value === t.level
  })
})
const nodes = computed(() => new Map(graph.value.nodes.map(t => [t.id, t])))
const required = computed(() => {
  const parents = new Map<string, Topic[]>()
  for (const e of graph.value.edges) {
    const topic = nodes.value.get(e.source)
    if (e.kind !== 'required' || !topic) continue
    if (!parents.has(e.target)) parents.set(e.target, [])
    parents.get(e.target)!.push(topic)
  }
  return parents
})
const previous = computed(() => required.value.get(focused.value?.id ?? '') ?? [])
const next = computed(() => graph.value.nodes.filter(t => required.value.get(t.id)?.some(p => p.id === focused.value?.id)))
const related = computed(() => graph.value.edges.filter(e => e.kind !== 'required'
  && (e.source === focused.value?.id || e.target === focused.value?.id)))
const name = (id: string) => nodes.value.get(id)?.name ?? id
// Only required edges inside the requested graph are relevant to this check.
const prerequisites = computed(() => {
  const found = new Set([focused.value?.id])
  const queue = [...previous.value]
  const topics: Topic[] = []
  for (const t of queue) {
    if (found.has(t.id)) continue
    found.add(t.id)
    topics.push(t)
    queue.push(...(required.value.get(t.id) ?? []))
  }
  return topics
})
const revisit = (t: Topic) => t.needs_review || t.review_requested || !['understood', 'applied'].includes(t.level)
const suggestion = computed(() => prerequisites.value.find(revisit))
const last = computed(() => focused.value?.records[0])
function focusGraph() {
  q.value = filter.value = ''
  listing.value = false
  detailOpen.value = true
}
function browse(goal: string) {
  focusGraph()
  checking.value = false
  listing.value = true
  if (goal !== goalId.value) navigate(undefined, goal)
}
function checkPrerequisites() {
  const open = !checking.value || showList.value
  focusGraph()
  checking.value = open
}
let generation = 0
async function load() {
  const ticket = ++generation
  issue.value = ''
  ready.value = false
  const scope = { goal_id: goalId.value || undefined }
  try {
    const [list, map] = await Promise.all([read<Goal[]>('/goals'), read<Graph>('/knowledge/graph', scope)])
    if (generation !== ticket) return
    goals.value = list
    graph.value = map
    const middle = map.edges.find(e => e.kind === 'required' && required.value.has(e.source))?.source
    // A stale link must never turn an assessment into a write on a different topic.
    const id = route.query.topic_id !== undefined
      ? map.nodes.find(t => t.id === route.query.topic_id)?.id
      : map.nodes.find(t => t.needs_review)?.id ?? map.nodes.find(t => t.level === 'struggling')?.id
        ?? map.nodes.find(t => t.level === 'learning')?.id ?? middle ?? map.nodes[0]?.id
    const detail = id ? await read<TopicDetail>('/knowledge/topics/' + id, scope) : undefined
    if (generation !== ticket) return
    focused.value = detail
    level.value = detail?.level ?? 'unknown'
    review.value = detail?.review_requested ?? false
    confirm.value = false
    reason.value = ''
    selected.value = []
    ready.value = true
  } catch (err) { if (generation === ticket) issue.value = explain(err) }
}
watch(() => route.fullPath, () => {
  if (route.query.topic_id !== undefined) listing.value = false
  notice.value = q.value = filter.value = ''
  checking.value = false
  detailOpen.value = true
  void load()
}, { immediate:true })
// Keep the selected topic in view when the list reflows in a narrow window.
function revealSelection(list: HTMLElement) {
  const active = list.querySelector('button[aria-pressed=true]')
  if (!active) return
  const box = list.getBoundingClientRect()
  const item = active.getBoundingClientRect()
  if (item.left < box.left) list.scrollLeft += item.left - box.left - 1
  else if (item.right > box.right) list.scrollLeft += item.right - box.right + 1
  if (item.top < box.top) list.scrollTop += item.top - box.top - 1
  else if (item.bottom > box.bottom) list.scrollTop += item.bottom - box.bottom + 1
}
watch(topicList, (list, _, cleanup) => {
  if (!list) return
  const observer = new ResizeObserver(() => revealSelection(list))
  observer.observe(list)
  cleanup(() => observer.disconnect())
}, { flush: 'post' })
function navigate(id?: string, goal = goalId.value) {
  if (busy.value) return
  if (id) {
    focusGraph()
    checking.value = false
    if (id === focused.value?.id && id === route.query.topic_id) {
      void nextTick(() => document.getElementById('topic-title')?.focus())
      return
    }
  }
  void router.replace({ path:'/knowledge', query: { topic_id:id, goal_id:goal || undefined } })
}
async function save() {
  const topic = focused.value
  if (!topic || busy.value || !reason.value.trim()) return
  busy.value = true
  notice.value = issue.value = ''
  try {
    const result = await write<TopicDetail>('post','/knowledge/topics/' + topic.id + '/assessments', {
      progress_version: topic.progress_version, level:level.value, reason:reason.value.trim(),
      evidence_refs:selected.value, review_requested:review.value, confirm_conflict:confirm.value,
    })
    notice.value = result.data.data.needs_review ? '新依据已保留。与原判断不一致，请核对后确认。' : '知识判断已记录，已确认的路线保持不变。'
    await load()
  } catch (err) { issue.value = explain(err) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="guide knowledge" aria-labelledby="knowledge-title">
    <div class="section-title">
      <div>
        <h1 id="knowledge-title">知识图谱</h1>
        <label class="scope">{{ goalId ? '当前目标' : '图谱范围' }}
          <select :value="goalId" aria-label="图谱范围" :disabled="busy"
            @change="listing = false; navigate(undefined, ($event.target as HTMLSelectElement).value)">
            <option value="">全部知识</option>
            <option v-for="g in goals" :key="g.id" :value="g.id">{{ g.title }}</option>
          </select>
        </label>
      </div>
      <div class="map-tools">
        <button class="primary" :disabled="!ready || !focused || busy"
          :aria-expanded="checking && !showList" @click="checkPrerequisites">检查前置知识</button>
        <label class="topic-search">
          <Search :size="18" aria-hidden="true" />
          <input v-model="q" type="search" placeholder="搜索知识点" aria-label="查找知识点" :disabled="busy"
            @keydown.esc="focusGraph" />
        </label>
      </div>
    </div>
    <div class="map-tabs" role="group" aria-label="图谱视图">
      <button :aria-pressed="showList && !goalId" :disabled="busy" @click="browse('')">全局知识</button>
      <button :aria-pressed="showList && !!goalId" :disabled="busy || !currentGoal"
        :title="currentGoal?.title" @click="browse(currentGoal?.id ?? '')">当前目标</button>
      <button :aria-pressed="!showList" :disabled="busy || !focused" @click="focusGraph">知识聚焦</button>
    </div>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }} <button class="quiet" @click="load">刷新核对</button></p>
    <p v-if="!ready && !issue" role="status">正在读取知识关系…</p>
    <div v-if="ready && graph.nodes.length" class="map-grid" :class="{ 'map-wide': !detailOpen, 'map-focused': !showList }" :inert="busy">
      <div class="map-column">
        <div class="map-panel guide-detail">
          <div class="map-heading">
            <h2>{{ showList ? '知识点列表' : focused?.name + '附近的知识' }}</h2>
            <select v-model="filter" aria-label="筛选状态">
              <option value="">筛选状态</option>
              <option v-for="(label, key) in levels" :key="key" :value="key">{{ label }}</option>
              <option value="check">待复核</option><option value="review">待复习</option>
            </select>
          </div>
          <template v-if="!showList && focused">
            <section v-if="checking" class="prerequisites" aria-label="前置知识检查">
              <p v-if="!prerequisites.length">当前范围内没有必要前置。</p>
              <p v-else>本范围内共 {{ prerequisites.length }} 项必要前置，建议回顾 {{ prerequisites.filter(revisit).length }} 项。</p>
              <div v-for="t in prerequisites" :key="t.id" class="map-heading">
                <button class="study-link" @click="navigate(t.id)">{{ t.name }} · {{ levels[t.level] }}{{ t.needs_review ? ' · 待复核' : '' }}{{ t.review_requested ? ' · 待复习' : '' }}</button>
                <RouterLink v-if="revisit(t)" class="study-link" :to="{path:'/resources',query:{topic_id:t.id}}">找补学材料</RouterLink>
              </div>
            </section>
            <KnowledgeMap :previous="previous" :current="focused" :next="next" @select="navigate" />
          </template>
          <div v-else class="map-heading list-info">
            <span>{{ filtered.length }} 个知识点</span>
            <button v-if="q || filter" class="study-link" @click="q = filter = ''; listing = true">清除筛选</button>
          </div>
        </div>
        <div class="map-directory" :class="{ listing: showList }">
          <button v-if="!detailOpen && focused" class="study-link" @click="detailOpen = true">查看「{{ focused.name }}」详情</button>
          <div v-if="!showList && related.length && focused" class="guide-line">
            <button v-for="e in related" :key="e.source + e.target + e.kind" class="study-link"
              @click="navigate(e.source === focused.id ? e.target : e.source)">
              {{ e.kind === 'contains' && e.target === focused.id ? '属于' : relation[e.kind] }} · {{ name(e.source === focused.id ? e.target : e.source) }}
            </button>
          </div>
          <p v-if="goalId" class="guide-note">图中仅显示本目标涉及的知识。知识判断属于个人，可供其他目标复用。</p>
          <h2 v-if="!showList">知识点列表</h2>
          <div ref="topicList" class="guide-list" aria-label="知识点列表">
            <button v-for="t in filtered" :key="t.id" :aria-pressed="t.id === focused?.id" @click="navigate(t.id)">
              <span>{{ t.name }}<small>{{ levels[t.level] }}{{ t.needs_review ? ' · 待复核' : '' }}{{ t.review_requested ? ' · 待复习' : '' }}</small></span>
            </button>
            <p v-if="!filtered.length" class="guide-note">未匹配到知识点。</p>
          </div>
        </div>
      </div>
      <div v-show="detailOpen" class="map-column" @keydown.esc="detailOpen = false">
        <p v-if="!focused" class="guide-detail" role="status">
          这个知识点可能已合并、停用，或不在当前范围内。请从列表重新选择，再填写判断。
        </p>
        <article v-else class="guide-detail overview">
          <div class="map-heading">
            <h2 id="topic-title" tabindex="-1">{{ focused.name }}</h2>
            <button class="close" aria-label="关闭知识详情" @click="detailOpen = false"><X :size="21" /></button>
          </div>
          <div class="indicators">
            <span :class="{ warning: focused.level === 'struggling' }">{{ levels[focused.level] }}</span>
            <span v-if="focused.needs_review" class="warning">待复核</span>
            <span v-if="focused.review_requested">待复习</span>
          </div>
          <p>{{ focused.description }}</p>
          <section class="summary">
            <h3 v-if="last">上次学习 · {{ last.local_day }}</h3>
            <h3 v-else>学习依据</h3>
            <p v-if="last">{{ last.title }}{{ last.feeling ? ' · ' + last.feeling : '' }}</p>
            <p v-else-if="focused.evidence.length">{{ focused.evidence[0].reason }}</p>
            <p v-else>还没有关联记录，可先登记已有经验。</p>
            <RouterLink class="study-link" :to="{path:'/records',query:{goal_id: goalId || undefined}}">查看学习记录</RouterLink>
          </section>
          <section class="summary">
            <template v-if="suggestion">
              <h3>可以先回顾「{{ suggestion.name }}」</h3>
              <p class="guide-note">{{ levels[suggestion.level] }} · 约 {{ suggestion.minutes }} 分钟</p>
            </template>
            <template v-else>
              <h3>{{ focused.materials.length ? '相关材料 · '+focused.materials[0].title : '查看相关学习材料' }}</h3>
              <p class="guide-note">{{ focused.materials[0]?.resource_title || focused.domain_id }} · 难度 {{ focused.difficulty }} / 5 · 约 {{ focused.minutes }} 分钟</p>
            </template>
            <div class="detail-actions">
              <RouterLink class="primary" :to="{path:'/resources',query:{topic_id:suggestion?.id ?? focused.id}}">{{ suggestion ? '查找补学材料' : '查看学习材料' }}</RouterLink>
              <RouterLink class="secondary" to="/calendar">查看学习日历</RouterLink>
              <button class="study-link" @click="editor?.focus()">修改掌握状态</button>
              <button class="study-link" @click="associations?.focus()">查看关联目标</button>
            </div>
          </section>
        </article>
        <article v-if="focused" class="guide-detail assessment">
          <p class="caption">{{ focused.domain_id }} · 难度 {{ focused.difficulty }} / 5 · 约 {{ focused.minutes }} 分钟</p>
          <section class="guide-part">
            <h3>我的判断 · {{ levels[focused.level] }}</h3>
            <p v-if="notice" class="study-banner" role="status">{{ notice }}</p>
            <p v-if="focused.needs_review" class="study-alert" role="status">依据有变化，原判断暂时保留。可以稍后再复核。</p>
            <p v-if="!focused.evidence.length" class="guide-note">还未填写判断。系统不会根据用时自动判定掌握。</p>
            <form class="guide-form" @submit.prevent="save">
              <label>当前掌握程度
                <select ref="editor" v-model="level"><option v-for="(title,key) in levels" :key="key" :value="key">{{ title }}</option></select>
              </label>
              <label>判断依据<textarea v-model="reason" rows="2" maxlength="800" required placeholder="例如，已能独立核对列名，但换一批数据还需要参考示例。"></textarea></label>
              <details v-if="focused.records.length">
                <summary>引用学习记录（选填）</summary>
                <label v-for="r in focused.records" :key="r.id" class="guide-check">
                  <input v-model="selected" :value="r.id" type="checkbox" />{{ r.local_day }} · {{ r.title }} · {{ r.feeling || '未填感受' }}
                </label>
              </details>
              <label class="guide-check"><input v-model="review" type="checkbox" />标记为待复习</label>
              <label v-if="focused.needs_review" class="guide-check"><input v-model="confirm" type="checkbox" />已核对冲突依据，以这次判断为准</label>
              <button class="primary" :disabled="!reason.trim()">保存判断</button>
            </form>
            <ol class="guide-rows">
              <li v-for="entry in focused.evidence" :key="entry.id">
                <div><strong>{{ levels[entry.level] }} · {{ entry.reason }}</strong>
                <small>本人填写 · {{ new Date(entry.created_at).toLocaleString() }} · 引用 {{ entry.evidence_refs.length }} 条记录</small></div>
              </li>
            </ol>
          </section>
          <section class="guide-part">
            <h3 ref="associations" tabindex="-1">关联练习与材料</h3>
            <p v-for="t in focused.tasks" :key="t.goal_id + t.id">
              <RouterLink class="study-link" :to="{path:'/goals',query:{id:t.goal_id}}">{{ t.goal }}</RouterLink> · {{ t.title }} · {{ t.skipped ? '已跳过' : t.state==='review' ? '待复核' : t.state==='completed' ? '已完成' : '待练习' }}
            </p>
            <p v-if="!focused.tasks.length" class="guide-note">暂无关联练习。</p>
            <ol class="guide-rows">
              <li v-for="m in focused.materials" :key="m.item_id">
                <span>{{ m.resource_title }}</span>
                <a v-if="m.url" class="study-link" :href="m.url" target="_blank" rel="noopener noreferrer">{{ m.title }} <ExternalLink :size="15" /></a>
                <span v-else>{{ m.title }} · {{ m.location || '线下材料' }}</span>
              </li>
            </ol>
            <RouterLink class="study-link" :to="{path:'/resources',query:{topic_id:focused.id}}">在资源库中查看</RouterLink>
          </section>
        </article>
      </div>
    </div>
    <p v-else-if="ready" class="guide-detail">这一范围还没有已关联的知识点，可以切回全部知识。</p>
  </section>
</template>

<style scoped>
.knowledge { container-type: inline-size; }
.knowledge h2, .knowledge h3 { font-size: var(--text-card); }
.indicators span, .assessment .caption, .map-directory .guide-list small { font-size: var(--text-label); }
.knowledge .section-title { align-items: start; margin-bottom: 10px; }
.knowledge .section-title > *, .map-column, .map-heading > *, .map-directory { min-width: 0; max-width: 100%; }
.map-tools, .map-tabs, .map-heading, .scope, .indicators {
  display: flex; align-items: center; flex-wrap: wrap; gap: 12px;
}
.map-tools { gap: 16px; }
.map-tools .primary { min-width: 180px; font-size: var(--text-body); }
.scope { color: var(--muted); margin-top: 4px; font-size: var(--text-label); gap: 8px; }
.scope select, .map-heading select {
  min-width: 0; max-width: 100%; text-overflow: ellipsis; color: inherit; font-size: var(--text-body); border: none;
  background: transparent; min-height: 38px; cursor: pointer;
}
.scope select { flex: 1; max-width: 310px; }
.knowledge option { color: var(--ink); background: var(--surface); }
.topic-search {
  display: flex; align-items: center; gap: 14px; padding-inline: 14px; width: 200px; height: 46px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
}
.topic-search input { background: none; width: 100%; min-width: 0; min-height: 44px; border: 0; }
.topic-search input::placeholder { color: var(--ink); text-align: center; font-weight: 600; }
.topic-search:focus-within { outline: 2px solid var(--green); outline-offset: 1px; }
.topic-search input:focus-visible { outline: 0; }
.map-tabs { border-bottom: 1px solid var(--line); column-gap: clamp(20px, 4vw, 42px); margin-bottom: 28px; }
.map-tabs button { color: var(--muted); font-size: var(--text-body); min-height: 46px; border-bottom: 4px solid transparent; padding: 6px 0; }
.map-tabs button:hover, .map-tabs button[aria-pressed=true] { color: var(--green); }
.map-tabs button[aria-pressed=true] { border-color: currentColor; font-weight: 600; }
.map-grid { display: grid; grid-template-columns: minmax(0, 694fr) minmax(340px, 405fr); gap: 20px; }
.map-grid.map-wide { grid-template-columns: minmax(0, 1fr); }
.map-column { display: grid; align-content: start; gap: 20px; grid-template-columns: minmax(0, 1fr); }
.knowledge .guide-detail { padding: clamp(16px, 2.65cqw, 30px); }
.map-heading { justify-content: space-between; gap: 8px; }
.map-heading h2 { flex: 1 1 140px; margin: 0; }
.map-heading select { color: var(--green); font-weight: 600; }
.prerequisites { margin-top: 12px; padding: 14px; background: var(--subtle); }
.list-info { margin-top: 12px; color: var(--muted); font-size: var(--text-aux); }
.map-directory .guide-list { max-height: 54vh; }
.map-directory .guide-list p { padding-inline: 14px; }
.close { display: grid; place-items: center; width: 44px; height: 44px; margin-block: -6px; color: var(--muted); }
.close:hover { color: var(--green); background: var(--soft); }
.indicators { margin: 16px 0 24px; }
.indicators span { padding: 3px 10px; background: var(--soft); color: var(--green); border-radius: 4px; font-weight: 600; }
.indicators span + span { background: var(--paper); color: var(--muted); }
.indicators .warning { color: var(--amber); background: var(--amber-soft); }
.overview { font-size: var(--text-body); }
.summary { border-top: 1px solid var(--line); margin-top: 22px; padding-top: 20px; }
.summary h3 { margin: 0 0 12px; }
.summary:first-of-type h3 { color: var(--muted); }
.summary > .study-link { margin-top: 6px; }
.detail-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 10px; margin-top: 20px; }
.detail-actions > * { min-width: 0; padding-inline: 4px; }
.detail-actions > :last-child { justify-self: end; }
.assessment .guide-part:first-of-type { margin-top: 8px; border: 0; padding: 0; }
.assessment :is(select, h3) { scroll-margin-block: 120px; }
.assessment li > *, .prerequisites button { max-width: 100%; min-width: 0; }
@container (min-width: 1000px) {
  .map-focused :is(.overview, .map-panel) { min-height: 620px; }
  .overview { display: flex; flex-direction: column; }
  .overview .summary { margin-block-start: 26px; padding-block-start: 24px; }
  .overview .summary:last-child { margin-top: auto; }
  .overview .summary:first-of-type { margin-bottom: 22px; }
  .detail-actions { margin-top: 26px; gap: 22px 10px; }
}
@container (max-width: 860px) {
  .map-grid { grid-template-columns: minmax(0, 1fr); gap: 16px; }
  .map-column:first-child { display: contents; }
  .map-directory:not(.listing) { order: 2; }
  .map-tabs { margin-bottom: 16px; }
  .map-directory .guide-list { max-height: 38vh; }
}
@container (max-width: 650px) {
  .map-tools { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; width: 100%; }
  .map-tools .primary { min-width: 0; padding-inline: 12px; }
  .topic-search { width: 100%; gap: 4px; padding-inline: 8px; }
  .map-tabs { column-gap: 20px; }
  .knowledge .section-title > :first-child { width: 100%; }
  .scope select { max-width: calc(100% - 90px); flex: 0 1 auto; }
}
</style>
