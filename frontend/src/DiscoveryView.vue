<script setup lang="ts">
import { computed } from 'vue'
import { ArrowLeft, ArrowRight, Bookmark, BookmarkCheck, ChevronRight, CircleHelp, Compass, RefreshCw } from '@lucide/vue'
import type { Goal, GoalKind } from './learning'
import { routeCoverage, scopeDescription } from './discoveryCoverage'
import { byKind, canPlan, findCase, type Discovery } from './discovery'
import { useExploration } from './useExploration'
import { useAccount } from './store'
import DiscoveryCases from './DiscoveryCases.vue'
import DiscoverySample from './DiscoverySample.vue'
import ChartTrial from './ChartTrial.vue'
import CasePractice from './CasePractice.vue'
import OneShotAdvice from './OneShotAdvice.vue'
import DiscoveryPlan from './DiscoveryPlan.vue'
import DiscoveryPreferences from './DiscoveryPreferences.vue'
import PresetList from './PresetList.vue'

const props = defineProps<{ initial?: Discovery; embedded?: boolean; savedGoal?: Goal }>()
const emit = defineEmits<{ dismissed: [] }>()
const { state,domains,domain,idea,goal,savedScope,view,selected,order,busy,ready,message,issue,routeIssue,
  preview,checking,recommendation,saved,writable,available,presets,comparisonSource,examples,evaluate,show,resume,sample,enterPlan,
  choosePreset,interpret,back,changePreferences,globalDefaults,startAt,favorite,discard,skip,saveIdea,finish,init,
  chooseResource,changeKind,editScope,toggleTopic,switchToFix,toggleSkipped,resetSkipped,controlVersion,
  reload,reclassify,home,pickScope,owned,dirty,saving,problem,stale,flush,release } = useExploration(props,() => emit('dismissed'))
const sampleOnly = computed(() => selected.value && !available(selected.value.id) && selected.value.kind !== 'rename')
const monthly = computed(() => ['excel-monthly','case-rename'].includes(idea.value.source))
const selectedDomain = computed(() => domains.value.find(d => d.id === idea.value.domain_id))
const account = useAccount()
const extensions = computed(() => account.session?.learning_mode?.features.includes('s6_extension'))
const info = computed(() => routeCoverage(preview.value, account.session?.learning_mode?.features.includes('s4_learning')))
const cautious = computed(() => !info.value.hasChapters || info.value.startUnavailable)
const hasGaps = computed(() => info.value.chapters.length < info.value.steps.length)
const brief = computed(() => scopeDescription(info.value))
const analogy = computed(() => {
  if (selected.value?.kind === 'match') return '保留原表行数，按相同的编号补一列。下面用工号和工资作类比，换成客户编号和地址也是同一思路。'
  if (selected.value?.kind === 'group') return '按门店把多笔明细合为每店一行。下面用三家店的销售额作类比。'
  return ''
})
const starting = computed(() => domain.value?.starting_points.filter(t => presets.value.find(p => p.id === idea.value.template_id)?.topic_ids?.includes(t.id)))
const favoriteLabel = computed(() => state.value?.favorites.includes(selected.value?.id ?? '') ? '取消收藏' : '收藏案例')
const knownCards = computed(() => (state.value?.favorites || []).filter(id => !findCase(id)))
const fromText = computed(() => idea.value.original || idea.value.phrase)
function resetInput() { idea.value.phrase = idea.value.original }
async function leavePlan() {
  if (!await flush()) return false
  release()
  return true
}
async function compare() { if (await leavePlan()) show('choices') }
async function justLook() { if (selected.value && await leavePlan()) sample(selected.value,'start') }
function jumpToPreview() {
  document.getElementById('route-overview')?.focus()
}
</script>

<template>
  <section class="explore" aria-label="探索学习方向">
    <div v-if="issue || problem" class="issue" role="alert">
      {{ issue || problem }}
      <button v-if="!ready" class="quiet" @click="init">重试</button>
      <RouterLink v-else-if="goal && !props.savedGoal" class="x-link" :to="'/goals/' + goal.id">继续规划这个目标</RouterLink>
      <button v-else-if="stale || goal" class="quiet" @click="reload">重新读取</button>
      <button v-else-if="problem" class="quiet" @click="flush()">重试保存</button>
    </div>
    <p v-if="!ready && !issue" role="status">正在准备可试用的示例…</p>
    <template v-if="ready && state">
      <nav class="x-line">
        <button v-if="view !== 'start'" type="button" class="x-link" @click="back" :disabled="busy">
          <ArrowLeft :size="17"/>{{ goal && view === 'plan' ? '目标详情' : '返回' }}
        </button>
        <span v-else class="mark"><Compass :size="17"/> 找到想学的事</span>
        <div class="x-actions">
          <span v-if="owned" role="status" class="x-muted">{{ problem || dirty ? '草稿尚未保存' : saving ? '正在保存…' : '草稿已保存' }}</span>
          <button v-if="saved && !owned && !goal" class="x-link" @click="resume">{{ writable ? '继续草稿' : '查看草稿' }}</button>
          <RouterLink v-if="!goal && view !== 'saved'" class="x-link" to="/explore?favorites=1"><Bookmark :size="16"/>案例收藏（{{ state.favorites.length }}）</RouterLink>
          <button v-if="view === 'start' && writable" type="button" class="x-link" @click="skip">先跳过</button>
          <button v-else-if="view !== 'start'" class="x-link" @click="home">学习首页</button>
        </div>
      </nav>
      <p v-if="!writable" class="notice">当前只能查看，已保存的想法和收藏仍可找回。</p>
      <p v-if="message" role="status" class="notice">{{ message }}</p>
      <div :inert="busy" :aria-busy="busy">
        <template v-if="view === 'start'">
          <div class="welcome">
            <h1>今天，想学点什么？</h1>
            <p>可以说一个想法、一件想解决的事，也可以先看看别人怎么做。</p>
            <form class="phrase" @submit.prevent="interpret()">
              <input v-model="idea.phrase" :readonly="!writable" aria-label="想学什么" maxlength="1000" placeholder="比如，想用 Python 合并月报" />
              <button type="submit" class="primary" :disabled="!writable">看看方向 <ArrowRight :size="18"/></button>
            </form>
            <div class="quick">
              <button @click="show('uses')">还没想好，随便看看</button>
              <button v-if="writable" @click="interpret('想学 Python')">想学 Python</button>
              <button v-if="writable" @click="interpret('用 Python 自动合并 Excel 月报')">自动合并 Excel 月报</button>
            </div>
            <p class="x-muted">「看看方向」在 SkillPath 内识别，不调用外部 AI。试用或收藏不会创建目标。</p>
            <OneShotAdvice v-if="writable && account.session?.learning_mode?.features.includes('s6_extension')"
              purpose="goal_parse" :phrase="idea.phrase" @adopt="idea.phrase = $event" />
          </div>
          <div class="x-line">
            <h2>先看一个小例子</h2>
            <button class="x-link" type="button" @click="order = (order+1) % (state.available_templates.filter(id => findCase(id)).length+1)">
              <RefreshCw :size="15"/> 换一批
            </button>
          </div>
          <DiscoveryCases :cards="examples" :favorites="state.favorites" :writable="!!writable" @open="sample($event)" @favorite="favorite" />
          <div class="x-footer">
            <button class="x-link" @click="show('presets')">查看全部预设 <ChevronRight :size="15"/></button>
            <button v-if="writable" class="x-link" @click="enterPlan(null,idea.phrase)">手动填写目标 <ChevronRight :size="15"/></button>
          </div>
        </template>
        <template v-else-if="view === 'uses' || view === 'choices' || view === 'saved'">
          <header class="x-heading">
            <p v-if="idea.phrase && view !== 'saved'">你的想法 · {{ idea.phrase }}</p>
            <h1>{{ view === 'uses' ? '想用 Python 做什么？' : view === 'choices' ? '合并后，你希望得到什么？' : '收藏的案例' }}</h1>
            <p>{{ view === 'uses' ? '选一个用途先试试。暂时没有合适方向，也可以从基础开始。' : view === 'choices' ?
              '看看最后需要多几行、多几列，还是每家店只留一行。' : '收藏保留了示例，不会新增学习任务。' }}</p>
          </header>
          <DiscoveryCases :cards="examples" :favorites="state.favorites" :writable="!!writable" :simple="view === 'choices'" @open="sample($event)" @favorite="favorite" />
          <div v-for="key in knownCards" v-show="view === 'saved'" :key="key" class="x-line">
            <button class="x-link" @click="choosePreset(key)">{{ presets.find(p => p.id === key)?.title || '原预设暂不可用' }}</button>
            <button v-if="writable" class="quiet" @click="favorite(key)">取消收藏</button>
          </div>
          <p v-if="view === 'saved' && !state.favorites.length" class="x-panel">还没收藏案例。遇到想再试一次的例子，就点书签图标。</p>
          <div class="x-footer">
            <button class="x-link" @click="show('start')">{{ view === 'saved' ? '浏览其他方向' : '修改原话' }}</button>
            <button v-if="view !== 'saved' && writable" class="x-link" @click="enterPlan(null,idea.phrase)">手动填写目标</button>
          </div>
        </template>
        <template v-else-if="view === 'presets'">
          <header class="x-heading"><h1>从预设路线开始</h1><p>先看每条路线能做什么，再决定要不要预览。只有确认后才会建立正式路线。</p></header>
          <PresetList :presets="presets" :source="comparisonSource" :writable="!!writable" :can-save="!goal"
            :favorites="state.favorites" @favorite="favorite" @choose="choosePreset"/>
        </template>
        <template v-else-if="view === 'sample' && selected">
          <header class="x-heading">
            <div class="x-line"><span class="mark">{{ selected.label }}</span>
              <button class="x-link" v-if="writable" @click="favorite(selected.id)">
                <BookmarkCheck v-if="state.favorites.includes(selected.id)" :size="17"/><Bookmark v-else :size="17"/>
                {{ favoriteLabel }}
              </button>
            </div>
            <h1>{{ selected.kind === 'match' ? '按编号补一列，保留原来的行数' : selected.kind === 'group' ? '按门店分组，每家店留一行' : selected.title }}</h1>
            <p v-if="idea.phrase">你的想法 · {{ idea.phrase }}</p>
            <p v-if="analogy">{{ analogy }}</p>
          </header>
          <div class="columns">
            <div class="x-panel">
              <DiscoverySample :kind="selected.kind" />
              <ChartTrial v-if="extensions && selected.kind === 'chart'" standalone :preferences="idea.preferences" />
              <CasePractice v-if="extensions && selected.kind === 'files' && account.session?.learning_mode?.features.includes('s4_learning')"
                :template-id="selected.id" :preferences="idea.preferences" />
              <button v-if="selected.kind === 'append'" class="x-link" @click="sample(byKind('rename')!)">为什么有人只算出 200 元？</button>
            </div>
            <div class="x-stack">
              <section class="x-panel x-stack">
                <h2>接下来想怎么做？</h2>
                <p v-if="sampleOnly">这里有可试用的示例，暂时没有完全匹配的可推荐路线。可以先保存想法，或自己选择知识点。</p>
                <p v-else>可以先看一版适合自己的路线，再决定是否开始。</p>
                <button v-if="!sampleOnly" class="primary" :disabled="!writable" @click="enterPlan(selected.id)">我想学这个 <ArrowRight :size="17"/></button>
                <button v-else class="primary" :disabled="!writable" @click="enterPlan(selected.id,idea.phrase || selected.title)">保留原意，手动编辑</button>
                <button v-if="writable && selected.kind === 'group' && recommendation && available(recommendation)" class="secondary"
                  @click="enterPlan(recommendation)">另看相关的销售分析路线</button>
                <button class="secondary" v-if="writable" @click="saveIdea">保存为草稿</button>
                <p>收藏只保留案例。保存草稿后，可在首页“上次的想法”找回原话与选项。</p>
                <button class="x-link" @click="show('uses')">换个方向</button>
              </section>
              <DiscoveryPreferences :value="idea.preferences" :busy="busy || !writable" @update="changePreferences" @global="globalDefaults"/>
              <button class="x-link" v-if="['append','group','match'].includes(selected.kind)" @click="show('choices')">比较追加、匹配与汇总</button>
            </div>
          </div>
        </template>
        <template v-else-if="view === 'plan'">
          <header class="x-heading">
            <p v-if="goal">待规划 · 目标已经保存</p>
            <h1>{{ goal ? goal.title : idea.preferences.focus_only ? '只排查表头与金额差异' : '看看这条路线' }}</h1>
            <div v-if="fromText && !goal" class="x-actions">
              <p>最初的想法 · {{ fromText }}</p>
              <button v-if="view && fromText !== idea.phrase" class="x-link" @click="resetInput">找回原话</button>
            </div>
            <p v-if="idea.tried.length">试过的案例 · {{ idea.tried.map(id => findCase(id)?.label).filter(Boolean).join('、') }}</p>
          </header>
          <div v-if="preview?.plan && info.first" class="quick-preview">
            <span>{{ brief }}</span><button type="button" class="x-link" @click="jumpToPreview">查看可学内容与保存选项</button>
          </div>
          <div class="columns plan">
            <fieldset class="x-stack" :key="controlVersion" :disabled="!writable || busy" aria-label="本次路线选项">
              <section v-if="selected" class="x-panel">
                <div class="x-line">
                  <h2>{{ selected.label }} · 示例</h2>
                  <button v-if="!goal" class="x-link" @click="favorite(selected.id)">{{ favoriteLabel }}</button>
                </div>
                <p v-if="analogy">{{ analogy }}</p>
                <p v-if="selected.kind === 'chart'">{{ goal?.options.chart_sample === 'monthly' ? '练习 03 和 04 的五笔明细已按门店求和。' : '独立样表已按门店汇总。' }}画图和输出图片的配套内容请看路线预览。</p>
                <p v-if="selected.kind === 'basics' && !info.hasChapters">从一笔购物账开始，看看 Python 怎样处理数量和金额。在路线预览中可以直接试算。</p>
                <DiscoverySample v-else :kind="idea.preferences.focus_only ? 'rename' : selected.kind" compact :chart-monthly="goal?.options.chart_sample === 'monthly'"/>
                <button v-if="!goal && ['append','match','group'].includes(selected.kind)" class="x-link" @click="compare">换一种合并方式</button>
              </section>
              <section v-if="!goal || !savedScope" class="x-panel x-stack">
                <template v-if="!goal">
                  <label class="field">学习目标
                    <input v-model="idea.title" aria-label="学习目标" maxlength="200" placeholder="例如，弄懂怎样统一两张表的列名"/>
                  </label>
                  <button v-if="idea.title.trim()" class="x-link" @click="reclassify">按这句话重新找方向</button>
                  <label class="field">学习方式
                    <select :value="idea.kind" aria-label="学习方式" @change="changeKind(($event.target as HTMLSelectElement).value as GoalKind)">
                      <option value="skill">掌握一项技能</option>
                      <option value="course">按课程章节学习</option>
                      <option value="project">解决具体任务</option>
                    </select>
                  </label>
                  <p v-if="idea.kind === 'course'">沿章节顺序安排，可以自主跳看。</p>
                  <p v-else-if="idea.kind === 'skill'">能解释、试过或自己觉得够用就可以停下，不需要交作品。</p>
                  <details class="more">
                    <summary>补充目标信息（可选）</summary>
                    <label class="field">想做到什么程度<textarea v-model="idea.criteria" rows="2" maxlength="1000" placeholder="留空也可以继续" /></label>
                    <label class="field">已有经验<input v-model="idea.experience" maxlength="400"/></label>
                    <label class="field">优先级<select v-model.number="idea.priority"><option v-for="n in 5" :value="n" :key="n">{{ n }}</option></select></label>
                    <label class="field">目标日期<input v-model="idea.deadline" type="date"/></label>
                  </details>
                </template>
                <template v-if="!savedScope && !idea.template_id && !idea.preferences.focus_only">
                  <h2>选择学习内容</h2>
                  <p v-if="!canPlan(idea)">可以先只保存目标，之后再挑选合适的知识点或路线。</p>
                  <label v-if="domains.length > 1 && !goal" class="field">领域
                    <select :value="idea.domain_id" @change="editScope(($event.target as HTMLSelectElement).value)">
                      <option v-for="d in domains" :key="d.id" :value="d.id">{{ d.title }}</option>
                    </select>
                  </label>
                  <details class="more">
                    <summary>自选知识点（{{ idea.preferences.target_topic_ids.length }}）</summary>
                    <div class="topic-list">
                      <label v-for="t in selectedDomain?.topics" :key="t.id" class="check">
                        <input type="checkbox" :checked="idea.preferences.target_topic_ids.includes(t.id)" :value="t.id" @change="toggleTopic(t.id)"/> {{ t.name }}
                      </label>
                    </div>
                  </details>
                  <button v-if="idea.domain_id === 'python'" class="secondary" @click="pickScope">从预设中选一条</button>
                  <button v-if="!goal && idea.domain_id === 'python'" class="x-link" @click="switchToFix">只排查表头问题</button>
                </template>
                <template v-else-if="!goal">
                  <p>当前范围 · {{ idea.preferences.focus_only ? '局部排错 · 统一表头' :
                    presets.find(p => p.id === idea.template_id)?.title || '自选知识点' }}</p>
                  <button class="x-link" @click="editScope()">解除预设，自己选内容</button>
                </template>
                <button v-else-if="goal && !savedScope" class="x-link" @click="editScope()">重新选内容</button>
              </section>
              <section v-if="idea.template_id || idea.preferences.focus_only" class="x-panel x-stack">
                <h2>从哪里开始？</h2>
                <div class="pills">
                  <template v-if="!idea.preferences.focus_only || !goal">
                    <button :aria-pressed="idea.start === 'default'" @click="startAt('default')">从头开始</button>
                    <button :aria-pressed="idea.start === 'new'" @click="startAt('new')">第一次运行</button>
                    <button :aria-pressed="idea.start === 'simple'" @click="startAt('simple')">能跑简单程序</button>
                    <button v-if="monthly" :aria-pressed="idea.start === 'read'" @click="startAt('read')">已经能读表</button>
                  </template>
                  <button v-if="monthly && !goal" :aria-pressed="idea.start === 'fix'" @click="startAt('fix')">合计少了 50 元？只查表头</button>
                  <button v-if="selected && !goal" @click="justLook">先看看</button>
                </div>
                <div v-if="idea.start === 'new'" class="notice">
                  <strong>第一次运行 Python</strong>
                  <p>可以先看样表，无需安装。想自己运行时，在终端输入 <code>python --version</code>，Windows 也可用 <code>py</code>，macOS 或 Linux 可用 <code>python3</code>。</p>
                  <p>把 <code>print(12 * 3)</code> 保存为 <code>price.py</code>，在同一目录运行 <code>python price.py</code>。看到 36 就可以继续，找不到文件时先核对目录。</p>
                </div>
                <p v-if="idea.preferences.focus_only">只看统一表头这一步，核对列名、含义和单位。其他脚本问题可解除预设后自己选内容。</p>
                <p v-else-if="idea.start === 'simple'">能运行简单程序时可以跳过环境说明。读表和字典仍按你的选择保留，不会自动略过。</p>
                <p v-if="brief" role="status">{{ brief }}</p>
                <button v-if="idea.preferences.known_topic_ids.length && !idea.preferences.focus_only" class="x-link" @click="resetSkipped()">恢复全部步骤</button>
                <details class="more" v-if="starting?.length && !idea.preferences.focus_only">
                  <summary>自己选要略过的步骤</summary>
                  <label v-for="t in starting" :key="t.id" class="check">
                    <input type="checkbox" :checked="idea.preferences.known_topic_ids.includes(t.id)" :value="t.id" @change="toggleSkipped(t.id)"/> {{ t.name }}
                  </label>
                </details>
              </section>
              <DiscoveryPreferences :value="idea.preferences" :busy="busy || !writable" @update="changePreferences" @global="globalDefaults"/>
            </fieldset>
            <div class="x-stack">
              <div id="route-overview" class="x-panel" aria-live="polite" tabindex="-1">
                <DiscoveryPlan v-if="preview?.plan" :idea="idea" :info="info" :writable="!!writable" @select="chooseResource"/>
                <p v-else-if="checking">正在核对适合这条路线的资料…</p>
                <div v-else-if="routeIssue" class="issue">{{ routeIssue }} <button class="quiet" @click="evaluate()">重新预览</button></div>
                <div v-else class="no-route">
                  <CircleHelp :size="24"/><h2>先保留这个想法</h2>
                  <p>{{ !idea.title.trim() ? '给目标起一个名字。' : '还没选择合适的课程或知识点，可以只保存目标，等以后再规划。' }}</p>
                </div>
              </div>
              <div class="x-panel x-stack decisions">
                <div v-if="preview?.plan && info.first">
                  <h2>{{ cautious ? '先试用或稍后再选' : '准备开始了吗？' }}</h2>
                  <p v-if="hasGaps">确认后会保留待补步骤。{{ !info.firstUsable ? '目前只能查看路线，尚无可学步骤。' : info.steps.length > 1 ? '可以随时换到其他步骤。' : '可以先看这一步的示例。' }}</p>
                  <p>确认才会在首页“学习中”建立路线。不会自动排日历或启动计时。</p>
                </div>
                <button v-if="preview?.plan && info.first" :class="cautious ? 'secondary' : 'primary'" data-action="confirm"
                  :disabled="!writable || checking || stale || !idea.title.trim()" @click="finish(false)">
                  {{ hasGaps ? '保留缺口并确认路线' : '确认路线' }} · {{ info.steps.length }} 步<ArrowRight :size="17"/>
                </button>
                <template v-if="!goal">
                  <button :class="cautious && !info.firstUsable ? 'primary' : 'secondary'" data-action="pending"
                    :disabled="!writable || stale || !idea.title.trim()" @click="finish(true)">保存为待规划目标</button>
                  <p>只保存目标，可从首页“待规划”继续。暂不创建任务或日程。</p>
                  <div class="x-line" v-if="owned">
                    <button class="x-link" :disabled="!writable || stale" data-action="draft" @click="home">保留草稿，稍后再选</button>
                    <button class="quiet" :disabled="!writable" @click="discard">删除草稿</button>
                  </div>
                  <p v-if="owned">草稿自动保存到首页“上次的想法”，不会创建目标。</p>
                </template>
                <p v-else>当前目标已在首页“待规划”。确认前，本次调整只在当前页面预览。</p>
                <p v-if="issue || problem" class="issue">{{ issue || problem }}</p>
                <RouterLink v-if="issue && goal && !props.savedGoal" class="x-link" :to="'/goals/' + goal.id">继续规划这个目标</RouterLink>
              </div>
            </div>
          </div>
        </template>
        <div v-if="view === 'start' || view === 'uses' || view === 'choices'" class="bottom-prefs">
          <DiscoveryPreferences :value="idea.preferences" :busy="busy || !writable" @update="changePreferences" @global="globalDefaults"/>
        </div>
      </div>
    </template>
  </section>
</template>
<style scoped src="./discovery.css"></style>
