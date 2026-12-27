<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, ExternalLink, Search } from '@lucide/vue'
import { explain } from './api'
import { requestWriter, type Goal } from './learning'
import { levels, read, type Graph, type Level, type TopicDetail } from './progress'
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
const filtered = computed(() => graph.value.nodes.filter(t =>
  [t.id,t.name,t.description].some(s => s.toLowerCase().includes(q.value.trim().toLowerCase()))))
const edges = computed(() => graph.value.edges.filter(e => e.source === focused.value?.id || e.target === focused.value?.id))
const previous = computed(() => edges.value.filter(e => e.kind === 'required' && e.target === focused.value?.id))
const next = computed(() => edges.value.filter(e => e.kind === 'required' && e.source === focused.value?.id))
const related = computed(() => edges.value.filter(e => e.kind !== 'required'))
const name = (id: string) => graph.value.nodes.find(t => t.id === id)?.name ?? id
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
    // A stale link must never turn an assessment into a write on a different topic.
    const id = route.query.topic_id !== undefined
      ? map.nodes.find(t => t.id === route.query.topic_id)?.id
      : map.nodes.find(t => t.needs_review)?.id ?? map.nodes[0]?.id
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
watch(() => route.fullPath, () => { notice.value = ''; q.value = ''; void load() }, { immediate:true })
// Observe only the list. Rotating a phone can switch between columns and a horizontal strip.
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
  if (!busy.value) void router.replace({ path:'/knowledge', query: { topic_id:id, goal_id:goal || undefined } })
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
  <section class="guide">
    <div class="section-title">
      <div><p class="caption">个人学习依据</p><h1>知识图谱</h1></div>
      <select class="guide-select" :value="goalId" aria-label="图谱范围" :disabled="busy"
        @change="navigate(undefined, ($event.target as HTMLSelectElement).value)">
        <option value="">全部知识</option>
        <option v-for="g in goals" :key="g.id" :value="g.id">{{ g.title }}</option>
      </select>
    </div>
    <p v-if="issue" class="study-alert" role="alert">{{ issue }} <button class="quiet" @click="load">刷新核对</button></p>
    <p v-if="!ready && !issue" role="status">正在读取知识关系…</p>
    <div v-if="ready && graph.nodes.length" class="guide-grid" :inert="busy">
      <div>
        <label class="topic-search"><Search :size="16" /><input v-model="q" placeholder="查找知识点" aria-label="查找知识点" /></label>
        <div ref="topicList" class="guide-list" aria-label="知识点列表">
          <button v-for="t in filtered" :key="t.id" :aria-pressed="t.id === focused?.id" @click="navigate(t.id)">
            <span>{{ t.name }}<small>{{ levels[t.level] }}{{ t.needs_review ? ' · 待复核' : '' }}{{ t.review_requested ? ' · 待复习' : '' }}</small></span>
          </button>
          <p v-if="!filtered.length" class="guide-note">未匹配到知识点。</p>
        </div>
      </div>
      <p v-if="!focused" class="guide-detail" role="status">
        这个知识点可能已合并、停用，或不在当前范围内。请从列表重新选择，再填写判断。
      </p>
      <article v-else class="guide-detail">
        <p class="caption">{{ focused.domain_id }} · 难度 {{ focused.difficulty }} / 5 · 约 {{ focused.minutes }} 分钟</p>
        <h2>{{ focused.name }}</h2>
        <p>{{ focused.description }}</p>
        <div class="topic-chain" aria-label="前置与后续关系">
          <div>
            <small>前置</small>
            <button v-for="e in previous" :key="e.source" @click="navigate(e.source)">{{ name(e.source) }}</button>
            <span v-if="!previous.length">无</span>
          </div>
          <ArrowRight :size="18" />
          <div class="focus-node"><strong>{{ focused.name }}</strong><small>{{ levels[focused.level] }}</small></div>
          <ArrowRight :size="18" />
          <div>
            <small>后续</small>
            <button v-for="e in next" :key="e.target" @click="navigate(e.target)">{{ name(e.target) }}</button>
            <span v-if="!next.length">无</span>
          </div>
        </div>
        <div v-if="related.length" class="guide-line">
          <button v-for="e in related" :key="e.source + e.target + e.kind" class="study-link"
            @click="navigate(e.source === focused.id ? e.target : e.source)">
            {{ e.kind === 'contains' && e.target === focused.id ? '属于' : relation[e.kind] }} · {{ name(e.source === focused.id ? e.target : e.source) }}
          </button>
        </div>
        <p v-if="goalId" class="guide-note">图中仅显示本目标涉及的知识。知识判断属于个人，可供其他目标复用。</p>
        <section class="guide-part">
          <h3>我的判断 · {{ levels[focused.level] }}</h3>
          <p v-if="notice" class="study-banner" role="status">{{ notice }}</p>
          <p v-if="focused.needs_review" class="study-alert" role="status">依据有变化，原判断暂时保留。可以稍后再复核。</p>
          <p v-if="!focused.evidence.length" class="guide-note">还未填写判断。系统不会根据用时自动判定掌握。</p>
          <form class="guide-form" @submit.prevent="save">
            <label>当前掌握程度
              <select v-model="level"><option v-for="(title,key) in levels" :key="key" :value="key">{{ title }}</option></select>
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
          <h3>关联练习与材料</h3>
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
    <p v-else-if="ready" class="guide-detail">这一范围还没有已关联的知识点，可以切回全部知识。</p>
  </section>
</template>

<style scoped>
.topic-search { display:flex; align-items:center; gap:10px; padding:2px 14px; background:var(--surface); border:1px solid var(--field); border-radius:var(--radius); margin-bottom:12px; }
.topic-search input { background:none; width:100%; min-width:0; min-height:44px; border:0; }
.topic-search:focus-within { outline:2px solid var(--green); outline-offset:1px; }
.topic-search input:focus-visible { outline:0; }
.topic-chain { display:grid; grid-template-columns:1fr auto 1fr auto 1fr; gap:9px; color:var(--green); align-items:center; text-align:center; margin:24px 0; }
.topic-chain > div { display:grid; gap:6px; min-width:0; }
.topic-chain button,.focus-node { padding:10px 8px; border-radius:var(--radius); }
.topic-chain button { background:var(--surface); border:1px solid var(--border); color:var(--green); min-height:44px; overflow-wrap:anywhere; }
.topic-chain button:hover { background:var(--soft); border-color:var(--green); }
.focus-node { background:var(--green); color:var(--surface); padding-block:16px; }
.focus-node small { color:var(--surface); }
@media(max-width:540px) {
  .topic-chain { grid-template-columns:1fr; justify-items:center; }
  .topic-chain > div { width:100%; }
  .topic-chain svg { transform:rotate(90deg); }
}
</style>
