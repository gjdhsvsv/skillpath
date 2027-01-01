<script setup lang="ts">
import { ArrowDown, ArrowUp, Plus, Trash2 } from '@lucide/vue'
import { kinds, locators, type Draft, type Topics } from './library'

defineProps<{ topics: Topics }>()
const draft = defineModel<Draft>({ required: true })

function chapter() {
  draft.value.items.push({ title: '', location: null, minutes: null, url: null, device: 'any', topics: [] })
}
function move(index: number, offset: number) {
  const items = draft.value.items
  const [selected] = items.splice(index, 1)
  items.splice(index + offset, 0, selected)
}
</script>

<template>
  <div class="lib-editor">
    <div class="lib-fields">
      <label class="lib-wide">资料名称<input v-model="draft.title" required maxlength="200" /></label>
      <label>资料类型
        <select v-model="draft.kind">
          <option v-for="(title, key) in kinds" :key="key" :value="key">{{ title }}</option>
        </select>
      </label>
      <label>作者或机构<input v-model="draft.metadata.author" maxlength="200" placeholder="未知可留空" /></label>
      <label class="lib-wide">资料网址
        <input v-model.trim="draft.url" type="url" maxlength="2048" placeholder="可留空。仅支持 http 或 https" />
      </label>
      <label>来源<input v-model="draft.metadata.source" maxlength="200" placeholder="出版社、平台或出处" /></label>
      <label>适用范围<input v-model="draft.metadata.audience" maxlength="200" placeholder="例如，有表格基础的初学者" /></label>
      <label>语言
        <select v-model="draft.metadata.language">
          <option :value="null">未注明</option><option value="zh-CN">中文</option>
          <option value="en">英文</option><option value="other">其他</option>
          <option v-if="draft.metadata.language && !['zh-CN','en','other'].includes(draft.metadata.language)"
            :value="draft.metadata.language">{{ draft.metadata.language }}</option>
        </select>
      </label>
      <label>难度
        <select v-model="draft.metadata.difficulty">
          <option :value="null">未注明</option>
          <option v-for="n in 5" :key="n" :value="n">{{ n }} / 5</option>
        </select>
      </label>
      <label>费用<input v-model.number="draft.metadata.cost" type="number" min="0" step="0.01" max="9999999999.99" placeholder="免费填 0，未知留空" /></label>
      <label>币种<input v-model.trim="draft.metadata.currency" :required="Number(draft.metadata.cost) > 0" maxlength="3" pattern="[A-Za-z]{3}" placeholder="如 CNY" /></label>
      <label>预计总时长（分钟）<input v-model.number="draft.metadata.minutes" type="number" min="1" max="100000" /></label>
    </div>
    <div class="lib-line">
      <h3>章节与知识点</h3>
      <button type="button" class="secondary" @click="chapter"><Plus :size="16" />添加章节</button>
    </div>
    <p class="lib-note">没有目录时可按整份资料保存。填写章节、用时和知识点后才可匹配任务。分秒、页码、章节或项目步骤都可用来定位。</p>
    <article v-for="(item, index) in draft.items" :key="item.id || index" class="lib-chapter">
      <div class="lib-line">
        <strong>第 {{ index + 1 }} 项</strong>
        <div class="lib-actions">
          <button type="button" class="quiet" :disabled="!index" :aria-label="'上移第' + (index+1) + '项'" @click="move(index, -1)"><ArrowUp :size="16" /></button>
          <button type="button" class="quiet" :disabled="index === draft.items.length-1" :aria-label="'下移第' + (index+1) + '项'" @click="move(index, 1)"><ArrowDown :size="16" /></button>
          <button type="button" class="quiet lib-danger" @click="draft.items.splice(index, 1)"><Trash2 :size="15" />移除章节</button>
        </div>
      </div>
      <div class="lib-fields">
        <label>章节标题<input v-model="item.title" required maxlength="200" /></label>
        <label>定位<input v-model="item.location" maxlength="200" :placeholder="locators[draft.kind]" /></label>
        <label>章节用时（分钟）<input v-model.number="item.minutes" type="number" min="1" max="100000" /></label>
        <label>设备
          <select v-model="item.device"><option value="any">设备不限</option><option value="computer">需要电脑</option></select>
        </label>
        <label class="lib-wide">章节网址<input v-model.trim="item.url" type="url" maxlength="2048" placeholder="留空沿用资料网址" /></label>
      </div>
      <div v-for="(match, mi) in item.topics" :key="mi" class="lib-fields lib-mapping">
        <label>知识点
          <select v-model="match.topic_id" required>
            <option value="" disabled>选择知识点</option>
            <option v-if="match.topic_id && !topics[match.topic_id]" :value="match.topic_id">待核对 · {{ match.topic_id }}</option>
            <option v-for="(name, code) in topics" :key="code" :value="code"
              :disabled="item.topics.some((other,j) => j!==mi && other.topic_id === code)">
              {{ name }} · {{ code }}
            </option>
          </select>
        </label>
        <label>覆盖方式
          <select v-model="match.coverage"><option value="concept">概念讲解</option><option value="practice">动手实践</option></select>
        </label>
        <label class="lib-wide">怎样算完成
          <textarea v-model="match.guidance" rows="2" required maxlength="600" placeholder="例如，能从月报中筛出同一门店的行，再核对金额。"></textarea>
        </label>
        <button type="button" class="quiet lib-danger" @click="item.topics.splice(mi,1)">移除这一映射</button>
      </div>
      <button type="button" class="quiet" @click="item.topics.push({topic_id:'',coverage:'concept',guidance:''})"><Plus :size="15" />关联知识点</button>
    </article>
  </div>
</template>
