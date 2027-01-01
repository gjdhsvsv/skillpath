<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Bookmark, BookmarkCheck, RefreshCw } from '@lucide/vue'
import type { Options, Preset } from './learning'
import type { Idea } from './discovery'
import { comparePresets, confirmedProposal, coverageFor, outcome, proposal,
  type Comparison, type Proposal, type StartChoice } from './presetCoverage'
import { useAccount } from './store'
import DiscoveryPreferences from './DiscoveryPreferences.vue'

const props = defineProps<{
  presets:Preset[]; source:Idea; writable:boolean; favorites:string[]; canSave:boolean
}>()
const emit = defineEmits<{ choose:[id:string, choice:Proposal]; favorite:[id:string] }>()
const account = useAccount()
const token = account.session!.csrf_token
const filters = ref<Options>(props.source.preferences)
const previousStart = props.source.template_id === 'excel-monthly' &&
  (props.source.preferences.known_topic_ids.length || props.source.start !== 'default')
const start = ref<StartChoice>(previousStart ? 'current' : 'default')
const revision = ref(0)
const comparison = ref<Comparison>()
const failed = ref(false)
const loading = ref(false)
const s4 = computed(() => !!account.session?.learning_mode?.features.includes('s4_learning'))
const proposals = computed(() => Object.fromEntries(props.presets.map(p => [
  p.id, proposal(p.id,props.source,filters.value,start.value),
])))
const routes = computed(() => Object.fromEntries(Object.entries(proposals.value).map(([id,v]) => [id,v.preferences])))
const active = computed(() => props.writable && comparison.value?.writable)
const rows = computed(() => props.presets.map(p => {
  const item = comparison.value?.routes[p.id]
  const info = item ? coverageFor(p.id,item,s4.value) : undefined
  return { ...p, info, outcome:info && outcome(p.id,info,s4.value) }
}))
watch([routes, s4, () => props.writable, revision], ([options], _old, invalidate) => {
  const controller = new AbortController()
  const valid = () => !controller.signal.aborted && token === account.session?.csrf_token
  comparison.value = undefined
  failed.value = false
  loading.value = true
  const timer = setTimeout(async () => {
    try {
      const result = await comparePresets(options,token,controller.signal)
      if (!valid()) return
      if (result.s4_learning !== s4.value || (props.writable && !result.writable)) {
        await account.revalidate()
        if (!valid()) return
        if (result.s4_learning !== s4.value) { failed.value = true; return }
      }
      comparison.value = result
    } catch {
      if (valid()) failed.value = true
    } finally {
      if (valid()) loading.value = false
    }
  },120)
  invalidate(() => { clearTimeout(timer); controller.abort() })
}, { immediate:true, flush:'sync' })
function choose(id:string) {
  const row = comparison.value?.routes[id]
  if (!active.value || !row) return
  if (row.removed.length && !window.confirm('第 ' + row.removed.join('、') +
    ' 阶段的手选材料不再适用于当前条件。按列表结果重新匹配这些阶段？取消会保留原草稿和选材。')) return
  emit('choose', id, confirmedProposal(proposals.value[id]!, row.removed))
}
</script>

<template>
  <section class="comparison" aria-label="比较预设路线">
    <DiscoveryPreferences :value="filters" :busy="false" temporary @update="filters = $event"/>
    <div class="key">
      <p>按当前起点逐步统计。章节和示例都有时，只计入章节。资料筛选适用于章节，站内示例为中文。</p>
      <button class="refresh" type="button" :disabled="loading" @click="revision++">
        <RefreshCw :size="14"/>{{ failed ? '重新核对' : '刷新匹配' }}
      </button>
    </div>
    <p v-if="failed" role="alert">暂时无法核对章节和示例。请重新核对，或返回后保留原想法。</p>
    <p v-else-if="!presets.length" role="status">当前没有已安装的预设，可以返回后手动填写目标。</p>
    <p v-else-if="loading" role="status">正在匹配各条路线的章节和示例…</p>
    <div class="rows" v-if="presets.length" :aria-busy="loading">
      <article v-for="p in rows" :key="p.id" class="preset-row" :data-template="p.id">
        <div class="route">
          <div class="title">
            <strong>{{ p.title }}</strong>
            <span v-if="p.info" class="grade" :class="{partial:p.info.counts.missing}">{{ p.info.grade }}</span>
          </div>
          <p v-if="p.info">{{ p.outcome }}</p>
          <label v-if="p.id === 'excel-monthly'" class="start">月报起点
            <select v-model="start">
              <option v-if="previousStart" value="current">保留上次的起点</option>
              <option value="default">从头开始</option>
              <option value="read">已经能读表</option>
            </select>
          </label>
          <div v-if="p.info" class="coverage">
            <span data-count="chapter">{{ p.info.counts.chapter }} 步有配套章节</span>
            <span data-count="example">{{ p.info.counts.example }} 步仅有站内示例</span>
            <span data-count="missing">{{ p.info.counts.missing }} 步两者都待补</span>
          </div>
          <p v-if="p.info" class="scope">
            共 {{ p.info.total }} 步<span v-if="p.info.first"> · 从「{{ p.info.first }}」开始</span><span v-if="p.info.english"> · {{ p.info.english }} 步配英文资料</span>
          </p>
          <p v-if="p.info?.removed.length">预览时将重新匹配第 {{ p.info.removed.join('、') }} 阶段的手选材料，可以取消。</p>
          <p v-if="!p.info && !failed && !loading">当前无法核对这条预设。请刷新匹配或返回后重新选择。</p>
        </div>
        <div class="actions">
          <button v-if="canSave && writable" type="button" class="favorite" :disabled="comparison?.writable === false"
            :aria-pressed="favorites.includes(p.id)" @click="emit('favorite',p.id)">
            <component :is="favorites.includes(p.id) ? BookmarkCheck : Bookmark" :size="16"/>
            {{ favorites.includes(p.id) ? '取消收藏' : '收藏' }}
          </button>
          <button type="button" class="secondary" :disabled="!p.info || !active" @click="choose(p.id)">预览路线</button>
        </div>
      </article>
    </div>
    <p class="scope">每步都有内容且章节占多数时标为“可跟练”，其余完整路线标为“主要靠示例”。站内示例可直接查看，教学复核待确认。</p>
  </section>
</template>

<style scoped>
.comparison { display:grid; gap:14px; min-width:0; }
.rows { background:var(--surface); border:1px solid var(--line); border-radius:14px; padding-inline:clamp(14px,2vw,26px); }
.preset-row,.key,.actions,.title,.coverage,.start,.refresh,.favorite { display:flex; gap:8px 14px; align-items:center; flex-wrap:wrap; }
.preset-row,.key { justify-content:space-between; }
.preset-row { padding-block:20px; }
.preset-row + .preset-row { border-top:1px solid var(--line); }
.route { display:grid; min-width:0; gap:6px; flex:1 1 440px; }
.key p { flex:1 1 380px; }
p,.start { font-size:var(--text-aux); color:var(--muted); line-height:1.6; }
.grade { border-radius:6px; padding:3px 9px; font-size:13px; background:var(--soft); color:var(--green); }
.partial { background:var(--subtle); color:var(--ink); }
.refresh,.favorite { color:var(--green); font-size:var(--text-aux); gap:6px; min-height:36px; }
.coverage { font-size:14px; gap:5px 18px; font-weight:550; }
.coverage span { display:flex; align-items:center; gap:6px; }
.coverage span::before { content:""; width:7px; height:7px; background:var(--green); border-radius:50%; }
.coverage [data-count=example]::before { background:transparent; border:1.5px solid var(--green); }
.coverage [data-count=missing]::before { background:var(--muted); }
.scope { font-size:13px; }
.start select { padding:6px 9px; background:var(--surface); border:1px solid var(--border); border-radius:7px; color:var(--ink); }
@media(max-width:850px){.actions { margin-left:auto; } .preset-row { gap:12px } }
</style>
