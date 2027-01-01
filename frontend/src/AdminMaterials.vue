<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Plus, RefreshCw, Search } from '@lucide/vue'
import LibraryEditor from './LibraryEditor.vue'
import { client, type Result } from './api'
import {
  useLibrary, kinds, states, material, emptyMaterial, describe,
  type Draft, type Document, type Review, type Summary, type Topics, type Page,
} from './library'
import type { History as ActivityHistory, ServiceJob } from './service'
import './library.css'

const { busy, issue, notice, read, save, perform } = useLibrary()
const tabs = { pending:'待审核', catalog:'公共资料', published:'已通过', rejected:'已拒绝' }
const operations = { create:'新增', update:'修订', withdraw:'下架' }
const tab = ref<keyof typeof tabs>('pending')
const mode = ref<'list'|'edit'|'bulk'|'review'|'import'>('list')
const page = ref(1)
const more = ref(false)
const search = ref('')
const topics = ref<Topics>({})
const reviews = ref<Review[]>([])
const materials = ref<Summary[]>([])
const review = ref<Review>()
const target = ref<Document>()
const drafts = ref<Draft[]>([])
const reason = ref('')
const bulk = ref('')
const accepted = ref<ActivityHistory['items']>([])
const cursor = ref<string|null>(null)
const suggestions = ref<ServiceJob['result']>(null)
const payload = computed(() => drafts.value.map(material))
const dirty = computed(() => review.value && JSON.stringify(payload.value)!==JSON.stringify(review.value.items.map(material)))
const pending = computed(() => review.value?.state==='pending')
const reviewPath = '/admin/material-reviews'
const sample = JSON.stringify([{
  kind:'book', title:'资料名称', metadata:{ source:'出版社', language:'zh-CN', cost:0 },
  items:[{ title:'字典基础', location:'第 3 页', minutes:15,
    topics:[{ topic_id:'py.dict', coverage:'concept', guidance:'能用键查找对应的值' }] }],
}], null, 2)

async function catalog(n: number) {
  const result = await read<Page<Summary> & {topics:Topics}>('/admin/materials', { q:search.value, page:n })
  topics.value = result.topics
  return result
}
async function show(next=tab.value, n=1) {
  if (next==='catalog') {
    const data = await catalog(n)
    materials.value=data.items
    more.value=data.more
  } else {
    const data = await read<Page<Review>>(reviewPath, {state:next,page:n})
    reviews.value=data.items
    more.value=data.more
  }
  tab.value=next
  page.value=n
  mode.value='list'
  review.value=target.value=undefined
  suggestions.value=cursor.value=null
  accepted.value=[]
  bulk.value=reason.value=''
  drafts.value=[]
}
function openReview(doc:Review) {
  review.value=doc
  target.value=doc.target
  drafts.value=doc.items.map(material)
  reason.value=bulk.value=''
  suggestions.value=null
  mode.value='review'
}
function open(id:string) {
  void perform(async()=>{
    await catalog(1)
    openReview(await read<Review>(reviewPath+'/'+id))
  })
}
function prepare(doc?: Summary, withdraw=false) {
  void perform(async()=>{
    await catalog(1)
    target.value=doc ? await read<Document>('/admin/materials/'+doc.id) : undefined
    if (withdraw && target.value) {
      openReview(await save<Review>(reviewPath,{operation:'withdraw',target_id:doc!.id,
        base_version:target.value.version,items:[]}))
      notice.value='已生成下架申请。核对版本后再确认下架。'
      return
    }
    drafts.value=[target.value?material(target.value):emptyMaterial()]
    mode.value='edit'
  })
}
function caseTemplate() {
  void perform(async () => {
    const res = await client.get<Result<Document[]>>('/admin/case-practices', { baseURL:'/api/v2' })
    bulk.value = JSON.stringify(res.data.data, null, 2)
    mode.value = 'bulk'
  })
}
function submit() {
  void perform(async()=>{
    let items:unknown=payload.value
    if (mode.value==='bulk') {
      try { items=JSON.parse(bulk.value) }
      catch { issue.value='目录格式有误，请检查引号、逗号和括号。'; return }
      if (!Array.isArray(items) || !items.length || items.length>25) {
        issue.value='请提供由 1 到 25 份资料组成的数组。'
        return
      }
      await catalog(1)
    }
    const entry=review.value
    const targetDoc=target.value
    const data=entry ? await save<Review>(reviewPath+'/'+entry.id,{items},entry.etag)
      : await save<Review>(reviewPath,targetDoc ? {operation:'update',target_id:targetDoc.id,
        base_version:targetDoc.version,items} : {operation:'create',items})
    openReview(data)
    notice.value='目录已存入待审区，核对后方可发布。'
  })
}
function decide(decision:'reject'|'publish') {
  void perform(async()=>{
    const entry=review.value!
    openReview(await save<Review>(reviewPath+'/'+entry.id+'/decisions',{
      version:entry.version,decision,reason:reason.value.trim()||null,
    }))
    notice.value=decision==='reject' ? '已拒绝，原目录保持不变。'
      : entry.operation==='withdraw' ? '已下架，保留原有使用历史。' : '已发布到公共资料库。'
  })
}
// Only request a previously accepted, public catalog suggestion after an explicit click.
function activity() {
  void perform(async()=>{
    const data=await read<ActivityHistory>('/me/ai-activity',{cursor:cursor.value||undefined})
    accepted.value=data.items.filter(it=>it.job_id && it.purpose==='resource_mapping' && it.decision==='accept')
    cursor.value=data.next_cursor
    mode.value='import'
  })
}
function importSuggestion(id:string) {
  void perform(async()=>{
    const job=await read<ServiceJob>('/service-jobs/'+id)
    if (!job.public_review || job.purpose!=='resource_mapping' || job.decision!=='accept'
        || job.status!=='succeeded' || !job.result?.chapters?.length) {
      issue.value='只能使用本人已确认且仍然有效的公共目录候选。'
      return
    }
    await catalog(1)
    suggestions.value=job.result
    const draft=emptyMaterial()
    draft.items=job.result.chapters.map(c=>({
      title:c.title, minutes:null, device:'any', url:null, location:null,
      topics:c.topic_codes.map(code=>({topic_id:code,coverage:'concept',guidance:''})),
    }))
    drafts.value=[draft]
    mode.value='edit'
  })
}
onMounted(()=>perform(()=>show()))
</script>

<template>
  <section class="library" aria-labelledby="materials-heading">
    <div class="lib-line">
      <div><p class="caption">目录与映射</p><h2 id="materials-heading">公共资料审核</h2></div>
      <div v-if="mode==='list'" class="lib-actions">
        <button class="quiet" :disabled="busy" @click="activity">读取已确认目录</button>
        <button class="secondary" :disabled="busy" @click="mode='bulk'">批量导入</button>
        <button class="secondary" :disabled="busy" @click="caseTemplate">载入文件整理练习草案</button>
        <button class="primary" :disabled="busy" @click="prepare()"><Plus :size="16" />登记公共资料</button>
      </div>
      <button v-else class="secondary" :disabled="busy" @click="perform(()=>show(tab,page))">返回列表</button>
    </div>
    <p v-if="issue" role="alert" class="lib-warning">{{ issue }}
      <button v-if="review" class="quiet" :disabled="busy" @click="open(review.id)">读取最新审核单</button>
    </p>
    <p v-if="notice" role="status" class="lib-success">{{ notice }}</p>
    <template v-if="mode==='list'">
      <div class="lib-tabs" aria-label="公共资料范围">
        <button v-for="(name,key) in tabs" :key="key" :disabled="busy" :aria-pressed="tab===key"
          @click="perform(()=>show(key))">{{ name }}</button>
        <button :disabled="busy" @click="perform(()=>show(tab,page))"><RefreshCw :size="14" />刷新</button>
      </div>
      <template v-if="tab==='catalog'">
        <form class="lib-position" @submit.prevent="perform(()=>show())">
          <label>查找公共资料<input v-model.trim="search" maxlength="200" placeholder="名称、作者、章节或来源" /></label>
          <button class="secondary" :disabled="busy"><Search :size="16" />查询</button>
        </form>
        <div class="lib-panel lib-list">
          <p v-if="!busy && !materials.length">未找到公共资料。</p>
          <article v-for="doc in materials" :key="doc.id" class="lib-line">
            <div><p class="lib-note">{{ kinds[doc.kind] }} · {{ states[doc.status] }} · 第 {{ doc.version }} 版</p>
              <h3>{{ doc.title }}</h3><p class="lib-note">{{ describe(doc.metadata) }}</p></div>
            <div class="lib-actions">
              <button class="secondary" :disabled="busy" @click="prepare(doc)">{{ doc.status==='withdrawn'?'修订后重新上架':'查看与修订' }}</button>
              <button v-if="doc.status==='published'" class="quiet lib-danger" :disabled="busy" @click="prepare(doc,true)">申请下架</button>
            </div>
          </article>
        </div>
      </template>
      <div v-else class="lib-panel lib-list">
        <p v-if="!busy && !reviews.length">本页暂无审核单。可手工登记公共资料，也可批量提交目录。</p>
        <article v-for="entry in reviews" :key="entry.id" class="lib-line">
          <div><p class="lib-note">{{ operations[entry.operation] }} · 第 {{ entry.version }} 版审核单</p>
            <h3>{{ entry.titles.join('、') || '下架公共资料' }}</h3><p v-if="entry.reason">{{ entry.reason }}</p></div>
          <button class="secondary" :disabled="busy" @click="open(entry.id)">{{ tab==='pending'?'核对审核单':'查看详情' }}</button>
        </article>
      </div>
      <div v-if="page>1 || more" class="lib-actions">
        <button class="quiet" :disabled="busy || page===1" @click="perform(()=>show(tab,page-1))">上一页</button>
        第 {{ page }} 页
        <button class="quiet" :disabled="busy || !more" @click="perform(()=>show(tab,page+1))">下一页</button>
      </div>
    </template>

    <section v-else-if="mode==='import'" class="lib-panel lib-stack">
      <h3>本人已确认的目录建议</h3>
      <p class="lib-note">仅读取已有审核建议，不会发起分析。仅公共目录可带入编辑区，需再次核实出处、章节位置和知识映射。</p>
      <p v-if="!accepted.length">这一页没有已确认的目录建议。</p>
      <button v-for="it in accepted" :key="it.id" class="secondary" :disabled="busy"
        @click="importSuggestion(it.job_id!)">{{ new Date(it.created_at).toLocaleString('zh-CN') }} · 核对目录</button>
      <button v-if="cursor" class="quiet" :disabled="busy" @click="activity">查看更早的建议</button>
    </section>
    <form v-else-if="mode==='bulk'" class="lib-panel lib-stack" @submit.prevent="submit">
      <h3>批量提交待审目录</h3>
      <p>一次提交 1 至 25 份公共资料。请勿粘贴私人内容。未知知识点会先隔离，校正后才可发布。</p>
      <details><summary>查看 JSON 格式示例</summary><pre>{{ sample }}</pre></details>
      <label>资料数组<textarea v-model="bulk" rows="12" required spellcheck="false"></textarea></label>
      <button class="primary" :disabled="busy">提交待审</button>
    </form>

    <form v-else class="lib-panel lib-stack" @submit.prevent="submit">
      <div v-if="review" class="lib-line">
        <h3>{{ operations[review.operation] }} · {{ tabs[review.state] }}</h3><span>第 {{ review.version }} 版审核单</span>
      </div>
      <section v-if="target" class="lib-history">
        <h3>{{ target.title }} · 第 {{ target.version }} 版 · {{ states[target.status] }}</h3>
        <p v-if="review">申请基于第 {{ review.base_version }} 版。{{ review.operation==='withdraw'?'下架后停止推荐，历史仍可查。':'' }}</p>
        <details><summary>查看目前的公共目录</summary>
          <p v-for="item in target.items" :key="item.id">{{ item.position }} · {{ item.title }} · {{ item.location || '无定位' }}</p>
        </details>
      </section>
      <section v-if="suggestions" class="lib-warning">
        <p>已带入建议章节。请核实实际出处与用时，并逐项确认知识点和完成要求。无法识别的知识点未写入映射。</p>
        <p v-for="c in suggestions.chapters" :key="c.title">{{ c.title }} · {{ c.topic_names.join('、') }}
          {{ c.unknown_topics.length ? ' · 未匹配 '+c.unknown_topics.join('、') : '' }}</p>
        <p v-for="gap in suggestions.gaps" :key="gap">缺口 · {{ gap }}</p>
      </section>
      <p v-for="msg in review?.issues" :key="msg" class="lib-warning">{{ msg }}</p>
      <fieldset v-for="(_,idx) in drafts" :key="idx" :disabled="busy || (!!review && !pending)">
        <legend>资料 {{ idx+1 }} / {{ drafts.length }}</legend>
        <LibraryEditor v-model="drafts[idx]" :topics="topics" />
      </fieldset>
      <button v-if="!review || (pending && review.operation!=='withdraw')" class="secondary"
        :disabled="busy || (!!review && !dirty)">{{ review?'保存校正并重新检查':'提交待审' }}</button>
      <template v-if="pending && review">
        <p class="lib-note">{{ dirty?'有未保存修改，请先保存校正。':'请核对来源、链接、章节与知识映射后再决定。审核会一次处理整张申请。' }}</p>
        <label>审核说明（可选）<textarea v-model="reason" maxlength="400" rows="2" :disabled="busy"></textarea></label>
        <div class="lib-actions">
          <button type="button" class="primary" :disabled="busy || dirty || !!review.issues.length" @click="decide('publish')">
            {{ review.operation==='withdraw'?'确认下架':'确认发布' }}
          </button>
          <button type="button" class="quiet lib-danger" :disabled="busy" @click="decide('reject')">拒绝申请</button>
        </div>
      </template>
      <p v-else-if="review?.reason">审核说明 · {{ review.reason }}</p>
    </form>
  </section>
</template>
