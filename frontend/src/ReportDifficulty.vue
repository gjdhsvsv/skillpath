<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { MessageCircleQuestion, Check } from '@lucide/vue'
import { useAccount } from './store'
import { useStudy, type ReportDetails, type Feedback } from './study'
import { categoryKeys, labels, type Category } from './journal'
import './journal.css'
import { explain } from './api'
import ReviewConsent from './ReviewConsent.vue'

const props = defineProps<{ sessionId?: string; recordId?: string; recordRevision?: number; recordModel?: string | null }>()
const emit = defineEmits<{ saved: [value: ReportDetails] }>()
const account = useAccount()
const flow = useStudy()
const id = props.sessionId ?? props.recordId!
const previous = flow.unsent[id]?.body
// Keep the same editor (including unsaved permission changes) until cancel or success.
const editor = ref<'closed' | 'open' | 'collapsed'>(previous ? 'open' : 'closed')
const instant = computed(() => account.session?.learning_mode?.features.includes('s4_learning'))
const helping = ref(!!previous)
function toggle() {
  if (instant.value) helping.value = !helping.value
  else editor.value = editor.value === 'open' ? 'collapsed' : 'open'
}
const category = ref<Category>(previous?.category ?? 'knowledge')
const extra = ref<Category[]>(previous?.categories?.filter(c => c !== category.value) ?? [])
const allowReview = computed(() => category.value === 'knowledge' && !extra.value.length)
watch(category, value => { extra.value = extra.value.filter(c => c !== value) })
const description = ref(previous?.description ?? '')
const error = ref('')
const saving = computed(() => !!flow.reporting[id])
const revision = ref(0)

function close() {
  editor.value = 'closed'
  category.value = 'knowledge'
  extra.value = []
  description.value = error.value = ''
  revision.value = 0
  delete flow.unsent[id]
}

// A retry started on the home page may finish after this form has been reopened.
watch(() => flow.unsent[id]?.key, (key, prior) => {
  if (prior && !key) close()
})

async function submit() {
  if (saving.value) return
  error.value = ''
  try {
    const categories = extra.value.length ? [category.value, ...extra.value] : undefined
    const input: Feedback = {
      category: category.value, description: description.value.trim(),
      ...(categories ? { categories } : {}),
      review_auth_rev: allowReview.value ? (props.recordRevision ?? revision.value) : 0,
      session_id: props.sessionId, record_id: props.recordId,
    }
    const result = await flow.report(input)
    emit('saved', result)
    await account.revalidate(true)
  } catch (err) {
    error.value = explain(err)
  }
}
</script>

<template>
  <div class="study-report">
    <button type="button" class="quiet" :aria-expanded="instant ? helping : editor === 'open'" :disabled="saving" @click="toggle">
      <MessageCircleQuestion :size="17" />遇到困难
    </button>
    <div v-if="instant && helping" class="study-fields">
      <p>可以只查一下，随时回到原来的步骤。</p>
      <details>
        <summary>例子能看懂，自己做却对不上？</summary>
        <p>先挑一行，按示例核对输入、列名、单位和输出。找到第一处不同就可以停下来。</p>
      </details>
      <details>
        <summary>月报只算出 200 元？</summary>
        <p>甲店的「金额」是 120 和 80，乙店的 50 在「金额（元）」里。含义和单位一致时，可以用字典把「金额（元）」映射成「金额」，再合并三行，合计 250 元。</p>
        <RouterLink class="study-link" to="/exercises">查看月报样表</RouterLink>
      </details>
      <details>
        <summary>现在不方便操作电脑？</summary>
        <p>先看站内示例或上次的备忘。也可回首页选“不便上机”，只看一小段。</p>
      </details>
      <RouterLink v-if="recordId" class="study-link" :to="{path:'/journals',query:{record_id:recordId}}">用关联笔记记下我的办法</RouterLink>
      <button class="quiet" type="button" :disabled="saving" :aria-expanded="editor === 'open'"
        @click="editor = editor === 'open' ? 'collapsed' : 'open'">
        {{ editor === 'open' ? '收起反馈' : '另存一条困难反馈（可选）' }}
      </button>
    </div>
    <form v-if="editor !== 'closed'" v-show="editor === 'open' && (!instant || helping)" class="study-fields" @submit.prevent="submit">
      <p>是什么让你停了下来？</p>
      <div class="study-line journal-choices" role="radiogroup" aria-label="主要困难">
        <label v-for="c in categoryKeys" :key="c">
          <input type="radio" :value="c" v-model="category" :disabled="saving" /> {{ labels[c] }}
        </label>
      </div>
      <details>
        <summary>还有其他原因吗？可多选{{ extra.length ? '（另选 ' + extra.length + ' 项）' : '' }}</summary>
        <div class="study-line journal-choices">
          <label v-for="c in categoryKeys.filter(k => k !== category)" :key="c">
            <input type="checkbox" v-model="extra" :value="c" :disabled="saving" /> {{ labels[c] }}
          </label>
        </div>
      </details>
      <label>困难描述
        <textarea v-model="description" :disabled="saving" rows="2" maxlength="600" :placeholder="category === 'knowledge'
          ? '选填，例如两份月报的列名不同，不知道如何对应' : '选填，例如电脑无法打开文件'"></textarea>
      </label>
      <p class="study-note">{{ allowReview ? '保留原问题，可以先复习再回到原任务。' :
        category === 'environment' && !extra.length ? '保留进度，等设备合适再继续。' : '本次仅在本机保存，多种原因合为一条反馈。' }}</p>
      <ReviewConsent v-if="!recordId" v-show="allowReview" @revision="revision = $event" />
      <template v-else-if="allowReview">
        <p v-if="recordRevision" class="study-note">保存新困难会将描述发送给 {{ recordModel }}。请勿填写隐私信息，可在本页顶部撤回授权。</p>
        <p v-else class="study-note">本次仅在本机保存。</p>
      </template>
      <p v-if="error" class="study-alert" role="alert">{{ error }}</p>
      <div class="study-line">
        <button type="submit" class="secondary" :disabled="saving"><Check :size="16" />保存困难</button>
        <button type="button" class="quiet" :disabled="saving" @click="close()">取消</button>
      </div>
    </form>
  </div>
</template>
