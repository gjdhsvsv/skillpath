<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAccount } from './store'
import { describe, price, useLibrary, type Candidate, type Comparison, type Context, type Recommendations, type Suggestion } from './library'

const props = defineProps<{ context: Context; goalId: string }>()
const emit = defineEmits<{ open: [string]; create: []; changed: [] }>()
const { busy, issue, notice, read, save, perform } = useLibrary()
const route=useRoute()
const account=useAccount()
const goals=computed(()=>props.context.goals.filter(g=>g.state==='active'))
const goal=ref(goals.value.find(g=>g.id===props.goalId)?.id || goals.value[0]?.id || '')
const stages=computed(()=>props.context.stages.filter(s=>s.goal_id===goal.value))
const stage=ref<number|undefined>(stages.value[0]?.ordinal)
const preferred=ref('')
const minutes=ref<number|string>('')
const level=ref<number|null>(null)
const free=ref(false)
const request=computed(()=>({ goal_id:goal.value, stage:stage.value, free_only:free.value,
  preferred_language:preferred.value||null, max_difficulty:level.value, session_min:Number(minutes.value)||null }))
const results=ref<Recommendations>()
const preview=ref<Comparison>()
const target=ref<Candidate>()
const start=ref('')
const sharedAccepted=ref(false)
const repairsShared=computed(()=>preview.value?.requirements.some(task=>task.repair_shared))
const reason=ref('')
const difficulty=ref('')
const support=ref<Suggestion[]>()
const selectedStart=computed(()=>preview.value?.choices.find(item=>item.item_id===start.value))
const recommendedStart=computed(()=>preview.value?.choices.find(item=>item.item_id===preview.value?.suggested_start))
const confirmedStart=ref<Suggestion>()
const unit=computed(()=>target.value?.kind==='course'?'节':'项')
const focusTopics=computed(()=>selectedStart.value?.focus_topic_ids.map(id=>props.context.topics[id]).join('、'))
const familiarTopics=computed(()=>preview.value?.familiar.filter(i=>i.item_id===start.value)
  .map(i=>props.context.topics[i.topic_id]).join('、'))
const impacts=computed(()=>preview.value?.requirements.map(task=>{
  const chapter = task.option_ids.includes(start.value)
    ? target.value?.chapters.find(c=>c.item_id===start.value && c.topic_id===task.topic_id) || task.chapter
    : task.chapter
  const warning = chapter ? task.schedule_warnings[chapter.item_id] : undefined
  return {...task, chapter, warning, change:!!chapter && chapter.item_id!==task.old_item}
}))

watch(start,()=>{ sharedAccepted.value=false })
watch(goal,()=>{ stage.value=stages.value[0]?.ordinal })
watch(request,()=>{ results.value=preview.value=target.value=undefined; notice.value=issue.value='' })

function recommend() {
  if (!goal.value || stage.value===undefined) return
  void perform(async()=>{
    preview.value=undefined
    results.value=await save<Recommendations>('/library/recommendations',request.value)
  })
}
function compare(card: Candidate) {
  void perform(async()=>{
    const data=await save<Comparison>('/resources/'+card.code+'/replacement-previews',request.value)
    preview.value=data
    sharedAccepted.value=false
    target.value=data.items.find(i=>i.code===card.code)
    start.value=data.suggested_start || ''
    reason.value=''
  })
}
function confirm() {
  void perform(async()=>{
    const chosen=selectedStart.value
    if (!preview.value || !target.value || !chosen || (repairsShared.value && !sharedAccepted.value)) return
    await save('/resources/'+target.value.code+'/replacements',{
      ...request.value, input_revision:preview.value.input_revision, start_item_id:chosen.item_id,
      confirm_shared:!!repairsShared.value && sharedAccepted.value,
      reason:reason.value.trim() || null,
    })
    confirmedStart.value=chosen.prerequisites.length ? undefined : chosen
    results.value=preview.value=target.value=undefined
    notice.value='已换课。起点为「'+chosen.title+'」'+(chosen.location?' · '+chosen.location:'')+'。原有进度和周计划已保留。'
    if (chosen.prerequisites.length) notice.value+='请先完成「'+chosen.prerequisites.join('、')+'」。'
    await account.revalidate(true)
    emit('changed')
  })
}
function help() {
  support.value=undefined
  if (!difficulty.value) return
  void perform(async()=>{
    const suggestions=await read<{items:Suggestion[]}>('/library/support',{difficulty_id:difficulty.value})
    support.value=suggestions.items
  })
}
onMounted(()=>{
  const item=props.context.difficulties.find(d=>d.id===route.query.difficulty_id)
  if (item) { difficulty.value=item.id; help() }
  else recommend()
})
watch(()=>props.context,()=>{
  if (!goals.value.some(g=>g.id===goal.value)) goal.value=goals.value[0]?.id || ''
  if (!stages.value.some(s=>s.ordinal===stage.value)) stage.value=stages.value[0]?.ordinal
  const item=props.context.difficulties.find(d=>d.id===route.query.difficulty_id)
  if (item && difficulty.value!==item.id) { difficulty.value=item.id; help() }
})
</script>

<template>
  <div class="lib-stack">
    <p v-if="issue" role="alert" class="lib-warning">{{ issue }}</p>
    <p v-if="notice" role="status" class="lib-success">
      {{ notice }}
      <a v-if="confirmedStart?.url" :href="confirmedStart.url" target="_blank" rel="noopener noreferrer">打开起点章节</a>
      <button v-else-if="confirmedStart" class="quiet" @click="emit('open',confirmedStart.resource_id)">查看起点目录</button>
      <RouterLink to="/workspace">返回工作台</RouterLink>
    </p>
    <section class="lib-panel lib-stack" v-if="context.difficulties.length">
      <h2>从困难找补充材料</h2>
      <label>选择未解决的问题
        <select v-model="difficulty" :disabled="busy" @change="help"><option value="">暂不选择</option>
          <option v-for="(d,idx) in context.difficulties" :key="d.id" :value="d.id">{{ idx + 1 }} · {{ d.title || context.topics[d.topic_id || ''] }}</option>
        </select>
      </label>
      <p v-if="support && !support.length">没有可用的补充章节，可以先登记一份资料。</p>
      <div class="lib-line" v-for="i in support" :key="i.item_id+i.topic_id">
        <div><p class="lib-note">{{ i.prerequisite ? '前置基础' : '相关练习' }} · {{ context.topics[i.topic_id] }} · {{ price(i) }}</p>
          <b>{{ i.resource_title }} · {{ i.title }}</b><p>{{ i.guidance }}</p></div>
        <button class="secondary" @click="emit('open', i.resource_id)">查看目录</button>
      </div>
    </section>
    <p v-if="!goals.length" class="lib-panel">暂无学习中的目标。可先创建目标并确认路线，再按阶段选材。 <RouterLink to="/goals/new">新建目标</RouterLink></p>
    <form v-else class="lib-panel" @submit.prevent="recommend">
      <fieldset class="lib-filters" :disabled="busy">
        <label class="lib-long">学习目标<select v-model="goal"><option v-for="g in goals" :key="g.id" :value="g.id">{{ g.title }}</option></select></label>
        <label class="lib-long">阶段<select v-model="stage"><option v-for="s in stages" :key="s.ordinal" :value="s.ordinal">{{ s.title }}</option></select></label>
        <label>优先语言<select v-model="preferred"><option value="">沿用目标偏好</option><option value="zh-CN">中文</option><option value="en">英文</option></select></label>
        <label>单次可用分钟<input v-model.number="minutes" type="number" min="1" max="1440" placeholder="沿用原偏好" /></label>
        <label>最高难度<select v-model="level"><option :value="null">不限</option><option v-for="n in 5" :key="n" :value="n">{{ n }} / 5</option></select></label>
        <label class="lib-check"><input type="checkbox" v-model="free" />只看免费</label>
        <button class="primary lib-long" :disabled="stage===undefined">重新匹配</button>
      </fieldset>
      <p class="lib-note" v-if="!stages.length">这个目标暂无可选阶段。</p>
      <p v-else class="lib-note">保留目标本身的语言和费用限制，先满足必做实践，再比较偏好。费用未知的资料不计入免费。</p>
    </form>
    <template v-if="preview && target">
      <article class="lib-panel lib-stack">
        <div class="lib-line"><h2>核对换课影响</h2><button class="quiet" @click="preview=undefined" :disabled="busy">保留原课</button></div>
        <div class="lib-fields">
          <section class="lib-history"><p class="caption">原主课</p>
            <h3>{{ preview.current?.title || '暂未指定主课' }}</h3>
            <p v-if="preview.current">{{ describe(preview.current) }}{{ preview.current.status==='withdrawn'?' · 已下架':'' }}</p>
          </section>
          <section class="lib-history"><p class="caption">候选主课</p><h3>{{ target.title }}</h3><p>{{ describe(target) }}</p></section>
        </div>
        <p v-if="!preview.uncovered.length" class="lib-success">新材料已覆盖本阶段的全部待学要求。</p>
        <p v-for="gap in preview.uncovered" :key="gap.title" class="lib-warning">
          {{ gap.previously_covered?'新增缺口':'两课都缺' }} · {{ gap.title }}
          {{ gap.supplement?'，补充用「'+gap.supplement.resource_title+' · '+gap.supplement.title+'」 · '+price(gap.supplement):'，尚无补充章节' }}
        </p>
        <div v-for="task in impacts" :key="task.task_id" class="lib-line">
          <div><strong>{{ task.title }}</strong>
            <p v-if="task.shared" class="lib-note">也用于{{ task.shared_goals.join('、') }}</p></div>
          <div>
            <p>{{ task.repair_shared?'原章节已失效，共享目标一起换用':task.shared?'共享任务，保留原章':task.busy?'已有会话，保留原章':task.change?'换用':'沿用' }}
              {{ task.chapter ? task.chapter.title+' · '+price(task.chapter) : '缺少材料' }}</p>
            <p v-if="task.warning" class="lib-warning">{{ task.warning }}。确认后请到日历核对安排。</p>
          </div>
        </div>
        <p v-for="text in preview.blocked" :key="text" class="lib-warning">{{ text }}</p>
        <template v-if="!preview.blocked.length">
          <p v-if="!recommendedStart?.prerequisites.length">建议从第 {{ recommendedStart?.position }} {{ unit }}「{{ recommendedStart?.title }}」开始。</p>
          <p v-else>本阶段还有未完成的前置练习。可以先选好章节，完成前置后再开始。</p>
          <label>核对或修改起点
            <select v-model="start" :disabled="busy">
              <option v-for="item in preview.choices" :key="item.item_id" :value="item.item_id">
                第 {{ item.position }} {{ unit }} · {{ item.title }} {{ item.location || '' }}
              </option>
            </select>
          </label>
          <p aria-live="polite">
            <span v-if="selectedStart?.prerequisites.length">请先完成「{{ selectedStart.prerequisites.join('、') }}」。</span>
            <strong v-if="focusTopics">这一{{ unit }}重点学{{ focusTopics }}。</strong>
            <span v-if="familiarTopics">你已掌握{{ familiarTopics }}，可以快速回顾。</span>
          </p>
          <details v-if="preview.familiar.length">
            <summary>查看新课里已掌握的内容</summary>
            <p v-for="item in preview.familiar" :key="item.item_id+':'+item.topic_id">
              第 {{ item.position }} {{ unit }} · {{ context.topics[item.topic_id] }}
            </p>
          </details>
          <label>换课原因（可跳过）<input v-model="reason" :disabled="busy" maxlength="400" /></label>
          <p class="lib-note">不会自动跳过任务或改动已完成记录、知识依据与本周时段。原位置可在使用历史中查看。</p>
          <label v-if="repairsShared" class="lib-check">
            <input type="checkbox" v-model="sharedAccepted" :disabled="busy" />
            确认以上共享任务的关联目标都改用所示章节
          </label>
          <div class="lib-actions"><button class="primary" :disabled="busy || !start || (repairsShared && !sharedAccepted)" @click="confirm">确认换课</button>
            <button class="secondary" :disabled="busy" @click="preview=undefined">取消</button></div>
        </template>
      </article>
    </template>
    <template v-else-if="results">
      <p v-if="results.remaining===0" class="lib-success">本阶段没有待学任务。</p>
      <div v-else-if="!results.items.length || results.gaps.length" class="lib-warning">
        {{ results.gaps.length?'还缺少匹配章节 · '+results.gaps.join('、'):'没有匹配材料。' }}
        <button class="quiet" @click="emit('create')">登记私人资料</button>
      </div>
      <article v-for="(card,i) in results.items" :key="card.code" class="lib-panel lib-stack">
        <div><p class="caption">{{ i===0 && !results.gaps.length?'建议主选':results.gaps.length?'部分覆盖':'备选' }}
          {{ card.code===results.current?.code?' · 当前主课':'' }}{{ card.personal?' · 仅自己可见':'' }}</p>
          <h2>{{ card.title }}</h2><p class="lib-note">{{ describe(card) }}</p></div>
        <p>{{ card.reason }}</p>
        <p v-if="card.gaps.length">需补充 · {{ card.gaps.join('、') }}</p>
        <p v-for="s in card.supplements" :key="s.item_id+s.topic_id" class="lib-note">
          {{ context.topics[s.topic_id] }}可补充「{{ s.resource_title }} · {{ s.title }}」 · {{ price(s) }}
          <button class="quiet" :disabled="busy" @click="emit('open',s.resource_id)">查看资料</button>
        </p>
        <details><summary>匹配到的章节</summary>
          <p v-for="s in card.chapters" :key="s.item_id+s.topic_id">{{ context.topics[s.topic_id] }} · {{ s.title }} · {{ s.minutes }} 分钟 {{ s.location || '' }}</p>
        </details>
        <div class="lib-actions"><button class="secondary" :disabled="busy" @click="compare(card)">
          {{ card.code===results.current?.code?'核对建议起点':'预览换课影响' }}</button>
          <button class="quiet" :disabled="busy" @click="emit('open',card.code)">查看目录</button></div>
      </article>
    </template>
  </div>
</template>
