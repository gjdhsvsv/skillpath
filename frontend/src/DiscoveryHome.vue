<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowRight, Bookmark, Compass, Library, Plus } from '@lucide/vue'
import { client, type Result } from './api'
import { listDrafts, type Goal } from './learning'
import { getDiscovery, findCase, restoreIdea } from './discovery'
import { calendarApi } from './calendar'
import { homePlan } from './homePlan'
import { isPilotReadOnly } from './pilot'
import { useHomeSection } from './homeSection'
import { useAccount } from './store'
import { useRoute } from 'vue-router'
import { lessonPath, reviewPath } from './lesson'
import LessonEntry from './LessonEntry.vue'
import DiscoveryView from './DiscoveryView.vue'
import FragmentStudy from './FragmentStudy.vue'
import LegacyDraftList from './LegacyDraftList.vue'

const account = useAccount()
const route = useRoute()
const readOnly = computed(() => isPilotReadOnly(account.session?.learning_mode))
const { data: calendar, failed: scheduleFailed, load: loadSchedule } = useHomeSection(
  () => calendarApi(account.session!.csrf_token).load(),
)
const schedule = computed(() => homePlan(calendar.value))
const { data: state, failed: discoveryFailed, load: loadDiscovery } = useHomeSection(getDiscovery)
const { data: goals, failed: goalsFailed, load: loadGoals } = useHomeSection(
  async () => (await client.get<Result<Goal[]>>('/goals')).data.data,
)
const { data: firstPage, failed: draftsFailed, load: loadDrafts } = useHomeSection(() => listDrafts(undefined, true))
const drafts = computed(() => firstPage.value?.data)
const primary = ref('')
const idea = computed(() => restoreIdea(state.value?.draft ?? null))
const active = computed(() => goals.value?.filter(g => g.state === 'active') ?? [])
const pending = computed(() => goals.value?.filter(g => g.state === 'pending') ?? [])
const paused = computed(() => goals.value?.filter(g => g.state === 'paused') ?? [])
const finished = computed(() => goals.value?.filter(g => ['completed','archived'].includes(g.state)) ?? [])
// The authenticated workspace already knows whether a lesson may be available.
// Fetch its precise location without waiting for the full goal list.
const knownGoals = computed(() => goals.value ?? account.workspace?.goals)
const hasLesson = computed(() => knownGoals.value?.some(g => g.state === 'active'))
watch(hasLesson, shown => { if (shown) void loadSchedule() }, { immediate:true })
// Avoid showing an interactive card that will disappear on a first visit.
// Any evidence of an existing workspace suffices, even if another read failed.
const showFragments = computed(() => knownGoals.value?.length || drafts.value?.length ||
  state.value?.draft || state.value?.dismissed || state.value?.favorites.length)
const ready = computed(() => !!state.value && !!goals.value && !!drafts.value)
// Wait before choosing a dashboard that would immediately yield to the welcome screen.
const decidingWelcome = computed(() => !ready.value && !goalsFailed.value && !draftsFailed.value &&
  !discoveryFailed.value && (route.query.explore || (!readOnly.value && !showFragments.value)))
const empty = computed(() => ready.value && !goals.value?.length && !drafts.value?.length && !state.value?.draft)
const welcome = computed(() => !!route.query.explore ||
  (!readOnly.value && empty.value && !state.value?.dismissed && !state.value?.favorites.length))
const favorite = computed(() => state.value?.favorites.find(id => findCase(id)))
const noRoute = ref(false)
const action = computed(() => {
  if (hasLesson.value) return noRoute.value ? 'goals' : 'active'
  if (pending.value.length) return 'pending'
  if (idea.value) return 'draft'
  if (drafts.value?.length) return 'legacy'
  if (favorite.value) return 'favorites'
  if (paused.value.length) return 'paused'
  if (finished.value.length) return 'finished'
  if (empty.value) return 'empty'
  if (ready.value && state.value?.draft && !idea.value) return 'unsupported'
})
const feature = (kind: string) => action.value === kind ? kind : undefined
const button = (kind: string, index = 0) => !index && feature(kind) ? 'primary' : 'secondary'
function load() {
  void loadGoals()
  void loadDiscovery()
  void loadDrafts()
}
onMounted(load)
</script>

<template>
  <DiscoveryView v-if="state && welcome" embedded :initial="state" @dismissed="load" />
  <p v-else-if="decidingWelcome" role="status">正在准备可试用的示例…</p>
  <section v-else class="discovery-home" aria-label="学习首页">
    <header>
      <h1>你好，{{ account.session?.account.username }}</h1>
      <div class="actions">
        <RouterLink v-if="hasLesson && !readOnly" class="secondary" to="/records?manual=1"><Plus :size="17"/>补录学习</RouterLink>
        <RouterLink class="secondary" to="/explore"><Compass :size="18"/>探索方向</RouterLink>
      </div>
    </header>
    <LessonEntry v-if="hasLesson" home :schedule="schedule" :read-only="readOnly"
      @goal="primary = $event" @absent="noRoute = true" />
    <p v-if="hasLesson && scheduleFailed" class="issue" role="alert">暂时无法读取日程。
      <button type="button" class="quiet" @click="loadSchedule">重试读取日程</button>
    </p>
    <section v-if="action === 'favorites'" class="sheet" data-home-action="favorites">
      <h2><Bookmark :size="18" />从收藏中继续</h2>
      <article>
        <span>{{ findCase(favorite)?.title }}</span>
        <RouterLink class="primary" :to="{path:'/explore',query:{case:favorite}}">查看案例 <ArrowRight :size="16"/></RouterLink>
      </article>
    </section>
    <FragmentStudy v-if="hasLesson && showFragments && account.session?.learning_mode?.features.includes('s4_learning')" />
    <div class="grid">
      <div class="stack">
        <p v-if="goalsFailed" class="sheet issue" role="alert">
          暂时无法读取学习目标。
          <button type="button" class="secondary" @click="loadGoals">重试读取目标</button>
        </p>
        <p v-else-if="!goals" role="status">正在读取学习目标…</p>
        <section v-if="pending.length" class="sheet" :data-home-action="feature('pending')">
          <h2>待规划</h2>
          <p>目标已保存。确认路线后才创建学习任务，日历由你自己安排。</p>
          <article v-for="(g,i) in pending" :key="g.id">
            <RouterLink :to="{path:'/goals', query:{id:g.id}}">{{ g.title }}</RouterLink>
            <RouterLink :class="button('pending',i)" :to="'/goals/' + g.id">{{ readOnly ? '查看目标' : '继续规划' }} <ArrowRight :size="16"/></RouterLink>
          </article>
        </section>
        <section v-if="state?.draft" class="sheet" aria-label="探索草稿" :data-home-action="feature('draft') || feature('unsupported')">
          <h2>探索草稿</h2>
          <template v-if="!idea">
            <p role="status">这份草稿的格式暂不支持，原稿仍保留。可以先查看其他内容。</p>
            <RouterLink v-if="feature('unsupported')" class="primary" to="/explore">看看其他方向</RouterLink>
          </template>
          <article v-else>
            <div><span>{{ idea.title || '上次的想法' }}</span><p>探索草稿 · 尚未创建目标</p></div>
            <RouterLink :class="button('draft')" to="/explore?resume=1">{{ readOnly ? '查看草稿' : '继续草稿' }}</RouterLink>
          </article>
        </section>
        <section v-if="!drafts || drafts.length" class="sheet" aria-label="旧目标草稿" :data-home-action="feature('legacy')">
          <p v-if="draftsFailed" class="issue" role="alert">
            暂时无法读取旧目标草稿。
            <button type="button" class="secondary" @click="loadDrafts">重试读取草稿</button>
          </p>
          <p v-else-if="!firstPage" role="status">正在读取旧目标草稿…</p>
          <LegacyDraftList v-else :first="firstPage" :featured="!!feature('legacy')" :read-only="readOnly" @empty="loadDrafts" />
        </section>
        <section v-if="active.length" class="sheet" :data-home-action="feature('goals')">
          <h2>学习中</h2>
          <article v-for="(g,i) in active" :key="g.id">
            <RouterLink :class="!i && feature('goals') ? 'primary' : undefined" :to="{path:'/goals',query:{id:g.id}}">{{ g.title }}</RouterLink>
            <div class="actions">
              <RouterLink v-if="g.has_route !== false" :to="'/goals/' + g.id">查看路线</RouterLink>
              <RouterLink v-if="g.has_route && g.id !== primary" :to="lessonPath(g.id)">{{ readOnly ? '查看学习' : '进入学习' }}</RouterLink>
            </div>
          </article>
        </section>
        <section v-if="paused.length" class="sheet" :data-home-action="feature('paused')">
          <h2>已暂停</h2>
          <article v-for="(g,i) in paused" :key="g.id">
            <span>{{ g.title }}</span>
            <RouterLink :class="button('paused',i)" :to="{path:'/goals',query:{id:g.id}}">{{ readOnly ? '查看目标' : '管理目标' }}</RouterLink>
          </article>
        </section>
        <section v-if="finished.length" class="sheet" :data-home-action="feature('finished')">
          <h2>回看目标</h2>
          <article v-for="(g,i) in finished" :key="g.id">
            <div><small>{{ g.state === 'completed' ? '已达成' : '已归档' }}</small><p>{{ g.title }}</p></div>
            <RouterLink v-if="g.has_route" :class="button('finished',i)" :to="reviewPath(g.id)">回看学习</RouterLink>
            <RouterLink v-else :class="button('finished',i)" :to="{path:'/goals',query:{id:g.id}}">查看目标</RouterLink>
          </article>
        </section>
        <section v-if="action === 'empty' && state" class="sheet empty-state" data-home-action="empty">
          <Compass :size="28"/>
          <h2>{{ state.favorites.length ? '从收藏中挑一个试试' : '还没有学习目标' }}</h2>
          <p>可以先看示例，也可以用一句话说说自己的想法。</p>
          <RouterLink class="primary" to="/explore">重新打开欢迎页 <ArrowRight :size="16"/></RouterLink>
          <RouterLink v-if="!readOnly" to="/goals/new?manual=1">手动填写目标</RouterLink>
        </section>
      </div>
      <div class="stack">
        <p v-if="discoveryFailed" class="sheet issue" role="alert">
          暂时无法读取探索草稿和收藏的案例。
          <button type="button" class="secondary" @click="loadDiscovery">重试读取探索与收藏</button>
        </p>
        <p v-else-if="!state" role="status">正在读取探索草稿和收藏的案例…</p>
        <section v-else class="sheet" aria-label="收藏的案例">
          <h2><Bookmark :size="18" />收藏的案例</h2>
          <p>{{ state.favorites.length ? '这里保存了示例。收藏不会创建目标或任务。' : '看见感兴趣的案例，可以先收藏。' }}</p>
          <RouterLink v-for="id in state.favorites.filter(id => action !== 'favorites' || id !== favorite)" :key="id" class="fav" :to="{path:'/explore',query:{case:id}}">
            {{ findCase(id)?.title || '查看原预设' }} <ArrowRight :size="16"/>
          </RouterLink>
          <RouterLink class="fav" to="/explore?favorites=1">管理案例收藏</RouterLink>
        </section>
        <nav class="sheet" aria-label="常用入口">
          <h2><Library :size="18"/>常用入口</h2>
          <RouterLink class="fav" to="/goals">全部目标与路线</RouterLink>
          <RouterLink v-if="account.session?.learning_mode?.member" class="fav" to="/history">学习回顾</RouterLink>
          <RouterLink v-else class="fav" to="/records">学习记录</RouterLink>
          <RouterLink class="fav" to="/privacy?tab=manage">笔记与步骤收藏</RouterLink>
          <RouterLink class="fav" to="/calendar">查看日历</RouterLink>
        </nav>
      </div>
    </div>
    <FragmentStudy v-if="!hasLesson && showFragments && account.session?.learning_mode?.features.includes('s4_learning')" />
  </section>
</template>

<style scoped>
.discovery-home { max-width:1140px; margin:auto; overflow-wrap:anywhere; }
header,.actions,article,.fav,h2 { display:flex; align-items:center; flex-wrap:wrap; gap:10px; }
header,article,.fav { justify-content:space-between; }
header { margin:14px 0 24px; }
h1 { font-size:clamp(23px,3vw,30px); }
h2 { font-size:18px; }
p,small { color:var(--muted); font-size:var(--text-aux); margin-top:5px; }
.grid { display:grid; grid-template-columns:minmax(0,1.9fr) minmax(260px,1fr); gap:22px; }
.stack,.sheet { display:grid; gap:18px; align-content:start; min-width:0; }
.issue { display:flex; gap:12px; align-items:center; flex-wrap:wrap; justify-content:space-between; }
.sheet { border:1px solid var(--line); border-radius:14px; background:var(--surface); padding:clamp(18px,2vw,26px); gap:12px; }
.sheet[data-home-action] { background:var(--soft); border-color:transparent; }
.discovery-home > .sheet { margin-bottom:18px; }
article,.fav { border-top:1px solid var(--line); padding:12px 0 2px; }
.fav { font-size:var(--text-aux); }
a:not(.primary) { color:var(--green); }
a:not(.primary):hover { text-decoration:underline; }
.empty-state { padding:40px; justify-items:start; }
.empty-state > svg { color:var(--green); }
@media(max-width:820px){ .grid { grid-template-columns:minmax(0,1fr); } .empty-state { padding:22px; } }
</style>
