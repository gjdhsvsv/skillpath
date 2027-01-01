<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { explain } from './api'
import { requestWriter } from './learning'
import { read } from './progress'
import { useAccount } from './store'

type Topic = { code:string; name:string; description:string; domain_id:string; difficulty:number; minutes:number; active:boolean; merged_into:string | null }
type Catalog = {
  version: number; group_minimum: number | null; topics: Topic[]
  domains: {code:string; title:string; active:boolean}[]
  edges: {source:string; target:string; kind:string}[]
}
type Review = { input_revision:string; topics:number; domains:number; merges:number; edges:number; group_minimum:number | null; warnings:string[] }
const writer = requestWriter(useAccount().session!.csrf_token)
const url = '/admin/knowledge'
const catalog = ref<Catalog>()
const error = ref('')
const status = ref('')
const busy = ref(false)
const mode = ref('topic')
const preview = ref<Review>()
const draft = ref<Record<string, unknown>>()
const selection = ref('')
const source = ref('')
const target = ref('')
const relation = ref('required')
const remove = ref(false)
const group = ref<number|string>('')
const domain = ref({ code:'',title:'',active:true })
const topic = ref(blank())
const bulk = ref('{"domains":[],"topics":[],"edges":[],"merges":[]}')
const relations: Record<string,string> = { required:'前置', related:'概念相关', shared:'共享', contains:'包含' }
const modes = [
  ['topic','知识点'], ['domain','学习领域'], ['edge','知识关系'], ['merge','合并编号'],
  ['batch','批量导入'], ['group','匿名统计门槛'],
]
const enabled = computed(() => catalog.value?.topics.filter(t => t.active) ?? [])
function blank() {
  return { code:'',name:'',description:'',domain_id:'python',minutes:15,difficulty:2,active:true }
}
function choose() {
  const current = catalog.value?.topics.find(t => t.code === selection.value)
  const next = blank()
  if (current) {
    const { merged_into, ...fields } = current
    Object.assign(next,fields)
  }
  topic.value = next
}
function invalidate() { preview.value = undefined; draft.value = undefined; status.value = ''; error.value = '' }
watch([mode,selection,topic,domain,bulk,source,target,relation,remove,group], invalidate, {deep:true, flush:'sync'})
async function run(job:()=>Promise<void>) {
  if (busy.value) return
  busy.value = true
  status.value = error.value = ''
  try { await job() } catch(err) { error.value = err instanceof SyntaxError ? 'JSON 格式错误，请核对引号和逗号。' : explain(err) }
  finally { busy.value = false }
}
function load() {
  void run(async () => {
    catalog.value = await read<Catalog>(url)
    group.value = catalog.value.group_minimum ?? ''
    invalidate()
    choose()
  })
}
load()
function input() {
  const pair = { source:source.value, target:target.value }
  if (mode.value === 'batch') return JSON.parse(bulk.value)
  if (mode.value === 'group') return {group_minimum:group.value==='' ? null : Number(group.value)}
  if (mode.value === 'edge') return { edges:[{ ...pair, kind:relation.value,remove:remove.value }] }
  if (mode.value === 'merge') return { merges:[pair] }
  if (mode.value === 'domain') return { domains:[domain.value] }
  return { topics:[topic.value] }
}
function review() {
  void run(async () => {
    const batch = { ...input(), version:catalog.value!.version }
    preview.value = (await writer<Review>('post',url+'/previews',batch)).data.data
    draft.value = batch
  })
}
function publish() {
  void run(async () => {
    if (!preview.value || !draft.value) return
    catalog.value = (await writer<Catalog>('post',url+'/decisions',{
      batch:draft.value, input_revision:preview.value.input_revision,
    })).data.data
    selection.value = ''
    choose()
    domain.value = {code:'',title:'',active:true}
    group.value = catalog.value.group_minimum ?? ''
    invalidate()
    status.value = '公共知识库已更新到第 ' + catalog.value.version + ' 版。'
  })
}
</script>

<template>
  <section class="guide guide-detail" aria-label="维护公共知识">
    <h2>公共知识库</h2>
    <p v-if="error" class="study-alert" role="alert">{{ error }} <button class="quiet" @click="load">读取最新版本</button></p>
    <p v-if="status" class="study-banner" role="status">{{ status }}</p>
    <template v-if="catalog">
      <p class="guide-note">第 {{ catalog.version }} 版 · {{ catalog.domains.length }} 个领域 · {{ catalog.topics.length }} 个知识点。调整先预览，确认发布后生效。</p>
      <div class="guide-line">
        <button v-for="[key,title] in modes" :key="key" :class="mode===key?'secondary':'quiet'"
          :aria-pressed="mode===key" :disabled="busy" @click="mode=key">{{ title }}</button>
      </div>
      <form class="guide-form" :inert="busy" @submit.prevent="review">
        <template v-if="mode==='topic'">
          <label>选择已有知识点
            <select v-model="selection" @change="choose">
              <option value="">新增知识点</option>
              <option v-for="t in catalog.topics" :key="t.code" :value="t.code" :disabled="!!t.merged_into">
                {{ t.name }} · {{ t.code }}{{ t.merged_into ? ' 已并入 ' + t.merged_into : t.active?'':' 已停用' }}
              </option>
            </select>
          </label>
          <div class="guide-line">
            <label>所属领域<select v-model="topic.domain_id" :disabled="!!selection">
              <option v-for="d in catalog.domains" :key="d.code" :value="d.code">{{ d.title }}</option>
            </select></label>
            <label>唯一编号<input v-model.trim="topic.code" :disabled="!!selection" required placeholder="py.example" /></label>
            <label>名称<input v-model.trim="topic.name" maxlength="160" required /></label>
          </div>
          <label>说明<textarea v-model.trim="topic.description" rows="2" required maxlength="1200"></textarea></label>
          <div class="guide-line">
            <label>预计分钟<input v-model.number="topic.minutes" type="number" min="1" max="1440" required /></label>
            <label>难度<input v-model.number="topic.difficulty" type="number" min="1" max="5" required /></label>
            <label class="guide-check"><input v-model="topic.active" type="checkbox" />启用</label>
          </div>
        </template>
        <template v-else-if="mode==='domain'">
          <div class="guide-line">
            <button v-for="d in catalog.domains" :key="d.code" type="button" class="study-link" @click="domain={...d}">{{ d.title }}</button>
          </div>
          <label>领域编号<input v-model.trim="domain.code" required placeholder="例如 python" /></label>
          <label>领域名称<input v-model.trim="domain.title" maxlength="160" required /></label>
          <label class="guide-check"><input v-model="domain.active" type="checkbox" />启用</label>
        </template>
        <template v-else-if="mode==='batch'">
          <p>请使用 JSON 数组字段 domains、topics、edges、merges。编号以小写字母开头，可包含小写字母、数字、点和短横线。</p>
          <label>批量变更<textarea v-model="bulk" rows="9" required spellcheck="false"></textarea></label>
          <details><summary>知识点格式示例</summary><pre>{{ JSON.stringify({topics:[{...blank(),code:'py.example',name:'示例',description:'说明'}]},null,2) }}</pre></details>
        </template>
        <template v-else-if="mode==='group'">
          <label>最少参与人数<input type="number" min="5" max="100000" v-model="group" placeholder="留空即停用" /></label>
          <p>默认不参与选材。启用后仅用已授权的匿名公共材料评价，样本不足时只使用个人和材料信息。</p>
        </template>
        <template v-else>
          <div class="guide-line">
            <label>起点<select v-model="source" required><option v-for="n in enabled" :key="n.code" :value="n.code">{{ n.name }}</option></select></label>
            <label v-if="mode==='edge'">关系<select v-model="relation"><option v-for="(v,k) in relations" :key="k" :value="k">{{ v }}</option></select></label>
            <label>{{ mode==='merge'?'并入':'终点' }}<select v-model="target" required><option v-for="n in enabled" :key="n.code" :value="n.code">{{ n.name }}</option></select></label>
          </div>
          <label v-if="mode==='edge'" class="guide-check"><input type="checkbox" v-model="remove" />移除此关系</label>
          <p v-else>保留原编号和历史引用，公共关系转向新编号。发布前请核对关联材料。</p>
          <details><summary>查看现有关系列表</summary>
            <p v-for="e in catalog.edges" :key="e.source+e.kind+e.target">{{ e.source }} → {{ e.target }} · {{ relations[e.kind] }}</p>
          </details>
        </template>
        <button class="secondary">预览变更</button>
      </form>
      <section v-if="preview" class="guide-part">
        <h3>待确认的变更</h3>
        <p>更新 {{ preview.domains }} 个领域、{{ preview.topics }} 个知识点，合并 {{ preview.merges }} 项，生效后共 {{ preview.edges }} 条关系。群体最低样本量为 {{ preview.group_minimum ?? '未设置' }}。</p>
        <p v-for="warning in preview.warnings" :key="warning" class="study-alert">{{ warning }}</p>
        <div class="guide-line">
          <button class="primary" :disabled="busy" @click="publish">确认发布</button>
          <button class="quiet" :disabled="busy" @click="invalidate">放弃本次预览</button>
        </div>
      </section>
    </template>
  </section>
</template>
