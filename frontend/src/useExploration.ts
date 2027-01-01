import { computed, nextTick, onMounted, onScopeDispose, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { explain, status } from './api'
import { useAccount } from './store'
import { learning, type Domain, type Goal, type GoalKind, type Options, type Preview } from './learning'
import { filterValues, type Proposal } from './presetCoverage'
import { compareChoices } from './discoveryChoices'
import { lessonPath } from './lesson'
import { byKind, canPlan, cases, discoveryApi, findCase, getDiscovery, initialIdea, restoreIdea, savedIdea,
  scopeFor, toggleStep, type Discovery, type Example, type Idea, type Starting, type View } from './discovery'
import { useDiscoveryDraft } from './useDiscoveryDraft'

export function useExploration(props: { savedGoal?: Goal; initial?: Discovery; embedded?: boolean }, dismissed: () => void) {
  const account = useAccount()
  const router = useRouter()
  const route = useRoute()
  const token = account.session!.csrf_token
  const api = discoveryApi(token)
  const state = ref<Discovery>()
  const domains = ref<Domain[]>([])
  const domain = computed(() => domains.value.find(d => d.id === 'python'))
  const idea = ref<Idea>(initialIdea())
  const prior = ref<Goal>()
  const goal = computed(() => props.savedGoal || prior.value)
  const savedScope = computed(() => !!(goal.value?.template_id || goal.value?.options.target_topic_ids.length))
  const draft = useDiscoveryDraft(api,idea,state)
  const { valid, owned, committing, stale, flush, claim, release, patch } = draft
  const view = ref<View>('start')
  const backTo = ref<View>('start')
  const origin = ref<View>('start')
  const selected = ref<Example>()
  const order = ref(0)
  const busy = ref(false)
  const ready = ref(false)
  const message = ref('')
  const issue = ref('')
  const routeIssue = ref('')
  const preview = ref<Preview>()
  const checking = ref(false)
  const controlVersion = ref(0)
  const recommendation = ref('')
  const pickingScope = ref(false)
  const saved = computed(() => restoreIdea(state.value?.draft ?? null))
  const writable = computed(() => state.value?.writable && account.session?.learning_mode?.features?.includes('discovery_v2'))
  const available = (key: string) => !!state.value?.available_templates.includes(key)
  const presets = computed(() => domain.value?.presets ?? [])
  const comparisonSource = computed(() => {
    const i = idea.value
    if (owned.value || goal.value || !saved.value?.template_id || i.source) return i
    const defaults = initialIdea(domain.value?.defaults)
    // Returning from the homepage should compare the saved scope, including
    // its start and materials. Keep any new preferences chosen before the list.
    return JSON.stringify(filterValues(i.preferences)) === JSON.stringify(filterValues(defaults.preferences))
      ? saved.value : { ...saved.value, preferences:{ ...saved.value.preferences, ...filterValues(i.preferences) } }
  })
  const examples = computed(() => {
    if (view.value === 'saved') return cases.filter(c => state.value?.favorites.includes(c.id))
    if (view.value === 'choices') return ['append','match','group'].map(k => byKind(k)!)
    if (view.value === 'uses') return cases.filter(c => ['append','files','basics','analysis','chart','fast'].includes(c.kind))
    const all = cases.filter(c => available(c.id) || c.id === 'case-rename')
    return all.length <= 3 ? all : [...all.slice(order.value), ...all.slice(0,order.value)].slice(0,3)
  })
  const previewSource = computed(() => view.value === 'plan' && idea.value.title.trim() && canPlan(idea.value)
    ? JSON.stringify(idea.value) : '')
  let seq = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  onScopeDispose(() => { clearTimeout(timer); seq++ })
  watch(previewSource, () => {
    clearTimeout(timer)
    seq++
    routeIssue.value = ''
    preview.value = undefined
    checking.value = !!previewSource.value
    if (checking.value) timer = setTimeout(() => void evaluate(false), 180)
  }, { flush: 'sync' })
  async function evaluate(repair = true) {
    clearTimeout(timer)
    const expected = previewSource.value
    const request = ++seq
    if (!expected) return
    checking.value = true
    routeIssue.value = ''
    try {
      const result = await api.preview(idea.value, goal.value)
      if (valid() && seq === request && previewSource.value === expected) preview.value = result
    } catch (err) {
      if (!valid() || seq !== request) return
      routeIssue.value = explain(err)
      if (writable.value && status(err) === 422 && Object.keys(idea.value.preferences.selected_resources).length) {
        routeIssue.value += ' 已保留原选择。重新预览可核对哪些材料还能用。'
        if (repair) await revise(() => {})
      }
    } finally {
      if (seq === request) checking.value = false
    }
  }
  async function run(action: () => Promise<void>) {
    if (busy.value || !valid()) return
    busy.value = true
    issue.value = message.value = ''
    try { await action() }
    catch (err) { if (valid()) issue.value = explain(err) }
    finally { busy.value = false }
  }
  // Build a private proposal first. Cancelled changes must never reach draft autosave.
  async function revise(change: (next: Idea) => void, done?: () => void) {
    if (!writable.value || stale.value || busy.value) { controlVersion.value++; return }
    await run(async () => {
      let applied = false
      const before = idea.value
      const original = JSON.stringify(before)
      const next: Idea = JSON.parse(original)
      try {
        change(next)
        if (Object.keys(before.preferences.selected_resources).length) {
          next.preferences.selected_resources = {}
          const proposed = canPlan(next) ? await api.preview(next, goal.value) : undefined
          if (!valid() || stale.value || !writable.value || before !== idea.value || JSON.stringify(before) !== original) return
          const match = compareChoices(before, next, preview.value, proposed)
          if (match.prompt && !window.confirm(match.prompt)) {
            message.value = '已保留原来的设置和手选材料。'
            return
          }
          next.preferences.selected_resources = match.kept
        }
        idea.value = next
        applied = true
        done?.()
      } finally {
        if (!applied) controlVersion.value++
      }
    })
  }
  function show(next: View) {
    if (next !== 'presets') pickingScope.value = false
    // Only this history entry is resumable. Never put a phrase or draft in the URL or storage.
    if (!props.embedded && !goal.value && (view.value === 'plan' || next === 'plan')) {
      window.history.replaceState({ ...window.history.state, resumeDiscovery: next === 'plan' }, '')
    }
    message.value = issue.value = ''
    view.value = next
    window.scrollTo(0,0)
  }
  function resume() {
    const current = saved.value
    if (!current) { issue.value = '没有可恢复的探索草稿。'; return }
    release()
    idea.value = current
    selected.value = findCase(current.source)
    backTo.value = ['uses','choices','presets','saved','start'].includes(current.return_to) ? current.return_to : 'start'
    origin.value = selected.value ? 'sample' : backTo.value
    show('plan')
    if (writable.value) claim(true)
    message.value = '已恢复上次的想法和本次偏好。'
  }
  function sample(card: Example, from = view.value) {
    if (from !== 'sample') backTo.value = from
    selected.value = card
    if (!idea.value.tried.includes(card.id)) idea.value.tried.push(card.id)
    show('sample')
  }
  function useTemplate(i: Idea, key: string | null, proposedTitle?: string, keepDetails = false) {
    const preset = presets.value.find(p => p.id === key)
    i.template_id = preset?.id ?? null
    i.preferences.known_topic_ids = []
    i.preferences.selected_resources = {}
    i.step_overrides = {}
    if (i.template_id) i.preferences.required_level = 'applied'
    i.source = key ?? ''
    i.domain_id = 'python'
    if (!goal.value && !keepDetails) {
      i.kind = key === 'python-basics' || key === 'python-fast' || key === 'case-rename' || !key ? 'skill' : 'project'
      i.title = (proposedTitle || preset?.title || findCase(key)?.title || i.phrase).trim().slice(0,200)
      i.criteria = ''
      i.preferences.required_level = 'applied'
    }
    scopeFor(i,key === 'case-rename' ? 'fix' : 'default')
    if (key && view.value === 'sample' && !available(key)) i.template_id = null
  }
  function allowChange(key: string | null, title?: string) {
    const stored = saved.value
    if (!state.value?.draft) return true
    if (stored && stored.source === (key ?? '') && stored.phrase === idea.value.phrase) {
      const current = idea.value
      resume()
      if (current.source && current.source === stored.source) {
        idea.value.preferences = current.preferences
        idea.value.tried = [...new Set([...stored.tried,...current.tried])]
      }
      return false
    }
    if (window.confirm('已保存“' + (stored?.title || '上次的想法') +
      '”。用这次选择替换这份探索草稿？取消会回到原草稿。')) {
      if (stored && key && key === stored.source) {
        const phrase = idea.value.phrase
        resume()
        idea.value.phrase = phrase
        idea.value.title = (title || phrase || stored.title).trim().slice(0,200)
        return false
      }
      return true
    }
    if (stored) resume()
    return false
  }
  async function plan(key: string | null, title?: string, proposal?: Proposal) {
    if (!writable.value || goal.value || !allowChange(key,title)) return
    origin.value = view.value
    if (view.value !== 'sample') backTo.value = view.value
    idea.value.return_to = backTo.value
    selected.value = findCase(key)
    useTemplate(idea.value,key,title)
    if (proposal) Object.assign(idea.value,proposal)
    show('plan')
    claim()
    if (props.embedded && !route.query.explore) await router.replace({ path:'/workspace', query:{ explore:'1' } })
    await flush()
  }
  function enterPlan(key: string | null, title?: string) { void run(() => plan(key,title)) }
  async function pickScope() {
    if (!await flush()) return
    pickingScope.value = true
    show('presets')
  }
  function choosePreset(id: string, proposal?: Proposal) {
    if (pickingScope.value && !savedScope.value) {
      void revise(i => {
        useTemplate(i,id,undefined,true)
        if (proposal) Object.assign(i,proposal)
        if (!i.title.trim()) i.title = presets.value.find(p => p.id === id)?.title || ''
      }, () => {
        selected.value = findCase(id)
        show('plan')
      })
    } else if (!goal.value && writable.value) {
      if (proposal && saved.value?.source === id && saved.value.template_id === id) {
        const phrase = idea.value.phrase
        const change = !!phrase && phrase !== saved.value.phrase
        if (change && !window.confirm('用这次输入替换原草稿的目标名称？取消可保留原草稿。')) return
        resume()
        if (change) {
          idea.value.phrase = phrase
          idea.value.title = phrase.trim().slice(0,200)
        }
        Object.assign(idea.value,proposal)
        origin.value = backTo.value = 'presets'
        idea.value.return_to = 'presets'
      } else void run(() => plan(id,undefined,proposal))
    }
  }
  function interpret(text = idea.value.phrase) {
    void run(async () => {
      const input = text.trim()
      recommendation.value = ''
      if (!input) { show('uses'); return }
      idea.value.phrase = text
      idea.value.original ||= text
      const found = await api.intent(input)
      if (!valid()) return
      recommendation.value = found.related_template_id || ''
      if (found.kind === 'python') { show('uses'); return }
      if (found.kind === 'clarify') { show('choices'); return }
      if (found.kind === 'match' || found.kind === 'group') {
        sample(byKind(found.kind)!, 'choices')
        return
      }
      if (found.kind === 'rename' && found.available) { await plan('case-rename', input); return }
      if (found.template_id && found.available) {
        if (available(found.template_id)) await plan(found.template_id,input)
        else if (findCase(found.template_id)) sample(findCase(found.template_id)!, 'uses')
        else { show('presets'); message.value = '这个方向的材料尚未齐全。可手填目标或另选方向。' }
        return
      }
      show('uses')
      message.value = '还不能确定最合适的路线。可以选一种用途，或保留原话手动填写。'
    })
  }
  function back() {
    void run(async () => {
      if (pickingScope.value) { show('plan'); return }
      if (goal.value) {
        if (view.value === 'presets') show('plan')
        else await router.push({ path:'/goals', query:{ id:goal.value.id } })
        return
      }
      if (view.value === 'plan') {
        if (!await flush()) return
        release()
        if (origin.value === 'sample' && !selected.value) show(backTo.value)
        else show(origin.value)
      } else if (view.value === 'sample') show(backTo.value)
      else show('start')
    })
  }
  function changePreferences(value: Options) {
    const current = idea.value.preferences
    const next = { ...value, selected_resources: current.selected_resources }
    if (value.language === current.language && value.free_only === current.free_only &&
        String(value.excluded_media_types) === String(current.excluded_media_types)) {
      if (writable.value && !busy.value && !stale.value) idea.value.preferences = next
      else controlVersion.value++
      return
    }
    return revise(i => { i.preferences = { ...next, selected_resources: {} } })
  }
  function globalDefaults() {
    if (!window.confirm('将语言偏好、优先形式、费用和每次时长保存到学习档案？严格语言和排除条件只用于这一次。')) return
    void run(async () => {
      await api.makeDefault(idea.value.preferences)
      message.value = '已更新学习档案中的选材偏好。'
    })
  }
  function startAt(point: Starting) {
    return revise(i => {
      if (i.source === 'case-rename' && point !== 'fix') i.source = 'excel-monthly'
      scopeFor(i,point)
    }, () => { selected.value = findCase(idea.value.source) })
  }
  function toggleSkipped(id: string) {
    return revise(i => toggleStep(i, id))
  }
  function resetSkipped() {
    return revise(i => {
      i.step_overrides = {}
      i.preferences.known_topic_ids = []
      i.start = 'default'
    })
  }
  function switchToFix() {
    return revise(i => {
      i.source = 'case-rename'
      if (!i.title.trim()) i.title = '核对月报表头'
      scopeFor(i,'fix')
    }, () => { selected.value = byKind('rename') })
  }
  function changeKind(kind: GoalKind) {
    return revise(i => {
      i.kind = kind
      i.preferences.required_level = !i.template_id && kind === 'course' ? 'understood' : 'applied'
    })
  }
  function editScope(domainId?: string) {
    return revise(i => {
      if (domainId) i.domain_id = domainId
      i.source = ''
      i.template_id = null
      i.start = 'default'
      i.step_overrides = {}
      i.preferences.target_topic_ids = []
      i.preferences.known_topic_ids = []
      delete i.preferences.focus_only
      if (!goal.value) i.preferences.required_level = i.kind === 'course' ? 'understood' : 'applied'
    }, () => { selected.value = undefined })
  }
  function toggleTopic(id: string) {
    return revise(i => {
      const topics = i.preferences.target_topic_ids
      i.preferences.target_topic_ids = topics.includes(id) ? topics.filter(t => t !== id) : [...topics,id]
      i.preferences.known_topic_ids = []
      delete i.preferences.focus_only
    })
  }
  function favorite(key: string) {
    void run(async () => {
      const f = state.value!.favorites
      const remove = f.includes(key)
      if (await patch({ favorites:remove ? f.filter(x => x !== key) : [...f,key] }))
        message.value = remove ? '已取消收藏。' : '已收藏。下次可从学习首页继续。'
    })
  }
  function discard() {
    if (!window.confirm('删除这份探索草稿？收藏和已保存的目标不受影响。')) return
    void run(async () => {
      if (!await patch({ draft: null })) return
      release()
      idea.value = initialIdea(domain.value?.defaults)
      selected.value = undefined
      show('start')
    })
  }
  function skip() {
    void run(async () => {
      if (!await patch({ dismissed:true })) return
      if (props.embedded) {
        if (route.query.explore) await router.replace('/workspace')
        dismissed()
      } else await router.push('/workspace')
    })
  }
  async function home() {
    if (!await flush()) return
    await router.push('/workspace')
    if (props.embedded) {
      if (!state.value?.draft && !state.value?.favorites.length) show('start')
      dismissed()
    }
  }
  function saveIdea() {
    void run(async () => {
      if (!owned.value) await plan(selected.value?.id ?? null, idea.value.phrase || selected.value?.title)
      if (owned.value && await flush()) message.value = '想法已保存。还没有创建目标或学习任务。'
    })
  }
  function finish(only: boolean) {
    void run(async () => {
      const shown = preview.value
      if (!writable.value || !idea.value.title.trim() || (!only && (!shown?.plan || checking.value))) return
      if (!goal.value && (!owned.value || !await flush())) return
      const i = idea.value
      if (!goal.value && i.template_id === 'excel-monthly') {
        const found = await api.intent(i.title)
        if (!valid()) return
        if (found.kind === 'match' || found.kind === 'group') {
          const operation = found.kind === 'match' ? '按编号补列' : '分组汇总'
          if (!window.confirm('目标名称看起来是想' + operation + '，当前路线是逐行追加。仍然选择逐行追加吗？取消可保留原文并重新选择。')) {
            message.value = '已保留原文。可以换一种合并方式，或自行选择学习内容。'
            return
          }
        }
      }
      committing.value = true
      let target = goal.value
      try {
        if (!target) {
          target = await api.create(idea.value,state.value!.version)
          if (!valid()) return
          prior.value = target
          release()
          state.value = { ...state.value!, version:state.value!.version + 1, draft:null }
        }
        if (!only && shown) await api.confirm(target,idea.value,shown)
      } catch (err) {
        if (!valid()) return
        if (status(err) === 409) stale.value = true
        issue.value = (target && !props.savedGoal ? '目标已保存，路线尚待确认。' : '') + explain(err)
        return
      } finally { committing.value = false }
      if (!valid() || !target) return
      await account.revalidate(true)
      if (valid()) {
        if (only) await home()
        else await router.push(lessonPath(target.id))
      }
    })
  }
  async function init() {
    await run(async () => {
      const [current, all] = await Promise.all([props.initial || getDiscovery(), learning(token).domains()])
      if (!valid()) return
      state.value = current
      domains.value = all
      ready.value = true
      idea.value = initialIdea(domain.value?.defaults)
      if (goal.value) {
        idea.value = savedIdea(goal.value)
        selected.value = findCase(idea.value.source)
        show('plan')
      } else if (!props.embedded && window.history.state?.resumeDiscovery && current.draft) resume()
      else if (route.query.favorites) show('saved')
      else if (typeof route.query.case === 'string') {
        const s = findCase(route.query.case)
        if (s) sample(s, 'saved')
        else show('presets')
      } else if (route.query.presets) show('presets')
      else if (route.query.resume || (route.query.explore && current.draft)) resume()
      else if (route.query.manual) await plan(null)
    })
  }
  onMounted(init)
  function chooseResource(ordinal: number, id: string) {
    if (!writable.value || busy.value || stale.value) return
    const stage = preview.value?.plan?.stages.find(s => s.ordinal === ordinal)
    if (stage?.alternatives.some(material => material.resource_id === id))
      idea.value.preferences.selected_resources[ordinal] = id
  }
  function reload() {
    if (draft.dirty.value && !window.confirm('放弃此窗口未保存的修改，重新加载服务器内容？')) return
    release()
    if (goal.value) { window.location.reload(); return }
    void run(async () => {
      state.value = await getDiscovery()
      if (saved.value) resume()
      else { idea.value = initialIdea(domain.value?.defaults); show('start') }
    })
  }
  async function reclassify() {
    const title = idea.value.title
    if (goal.value || !title.trim() || !await flush()) return
    release()
    show('start')
    await nextTick()
    interpret(title)
  }
  return { state,domains,domain,idea,goal,savedScope,view,selected,order,busy,ready,message,issue,routeIssue,
    preview,checking,recommendation,saved,writable,available,presets,comparisonSource,examples,evaluate,show,resume,sample,enterPlan,
    choosePreset,interpret,back,changePreferences,globalDefaults,startAt,favorite,discard,skip,saveIdea,finish,init,
    chooseResource,changeKind,editScope,toggleTopic,switchToFix,toggleSkipped,resetSkipped,controlVersion,
    reload,reclassify,home,pickScope,...draft }
}
