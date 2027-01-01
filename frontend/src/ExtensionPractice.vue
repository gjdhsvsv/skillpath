<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { ChevronDown, Download } from '@lucide/vue'
import { extensionGuide, sharedIdea, type Extension } from './extensionLessons'
import { files, samples } from './extensionSamples'

const props = defineProps<{ templateId: Extension; topicId: string; hasMaterial?: boolean }>()
const title = useId()
const show = ref(false)
const guide = computed(() => extensionGuide(props.templateId, props.topicId))
const html = computed(() => props.templateId === 'html-tables')
const variants = computed(() => samples(props.templateId))
const variant = ref('')
const current = computed(() => variants.value.find(v => v.key === variant.value) ?? variants.value[0])
const pack = computed(() => files(props.templateId, current.value))
const failed = ref(false)
function download(file: { name: string; text: string }) {
  failed.value = false
  try {
    const link = document.createElement('a')
    const url = URL.createObjectURL(new Blob([file.text], {type:'application/octet-stream'}))
    link.href = url
    link.download = file.name
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch {
    failed.value = true
  }
}
</script>

<template>
  <section v-if="guide" class="extension-practice" :data-template="templateId" :data-topic="topicId"
    :aria-labelledby="title">
    <div class="question">
      <small>{{ html ? '静态网页' : '公开 API 模拟响应' }} → CSV · 站内合成示例</small>
      <h2 :id="title">{{ guide.question }}</h2>
      <p>{{ guide.input }}</p>
      <p v-if="sharedIdea[topicId]" class="idea">{{ sharedIdea[topicId] }}</p>
    </div>
    <div>
      <button type="button" class="show-answer" :aria-expanded="show" :aria-controls="title + '-answer'" @click="show = !show">
        {{ show ? '收起解法' : '直接看解法' }} <ChevronDown aria-hidden="true" :size="15"/>
      </button>
      <div v-show="show" :id="title + '-answer'" class="answer">
        <p>{{ guide.answer }}</p>
        <pre><code>{{ guide.code }}</code></pre>
      </div>
    </div>
    <div class="compare">
      <h3>换一份样本，对照结果</h3>
      <p>无需安装、上传或联网。切换只改变下方示例，题目与解法沿用原始样本。</p>
      <div role="group" aria-label="切换离线样本" class="variants">
        <button v-for="v in variants" :key="v.key" type="button" :data-case="v.key"
          :aria-pressed="current.key === v.key" @click="variant = v.key; failed = false">{{ v.label }}</button>
      </div>
      <details class="source" :open="['py.html','py.table','py.json','py.fields'].includes(topicId)">
        <summary>查看{{ html ? '网页源码' : '本地响应正文' }}</summary>
        <pre v-if="current.source"><code>{{ current.source }}</code></pre>
        <p v-else>{{ current.key === 'offline' ? '没有响应，也没有状态码。' : 'HTTP 200，正文长度为 0。' }}</p>
      </details>
      <p class="outcome" aria-live="polite">{{ current.result }}</p>
      <template v-if="current.output">
        <table>
          <caption>读回对照 · {{ pack.target }}</caption>
          <thead><tr><th v-for="name in current.output.fields" :key="name" scope="col">{{ name }}</th></tr></thead>
          <tbody>
            <tr v-for="r in current.output.rows" :key="r[0]">
              <td v-for="(cell, i) in r" :key="i">{{ cell }}</td>
            </tr>
          </tbody>
        </table>
        <details v-if="pack.expected" :open="topicId === 'py.csv'">
          <summary>查看 CSV 原文</summary>
          <pre><code>{{ pack.expected.text }}</code></pre>
        </details>
      </template>
    </div>
    <details class="downloads">
      <summary>用当前样本在电脑上复跑（可选）</summary>
      <p>新建空文件夹，下载同一情境的样本与脚本到一起，保留文件名。换样本时另建文件夹，避免混用旧文件。</p>
      <p v-if="current.key === 'offline'">无响应时样本文件为空，脚本会模拟超时，无需读取文件。</p>
      <p v-else-if="current.key === 'blank'">这个样本特意留空，用于观察空正文。</p>
      <p v-else-if="current.key === 'broken'">这个样本故意缺少末尾符号，用于复现解析失败。</p>
      <div class="variants">
        <button type="button" data-download="fixture" @click="download(pack.fixture)">
          <Download :size="14" aria-hidden="true"/>样本 {{ pack.fixture.name }}
        </button>
        <button type="button" data-download="script" @click="download(pack.script)">
          <Download :size="14" aria-hidden="true"/>脚本 {{ pack.script.name }}
        </button>
      </div>
      <p>在该文件夹的终端运行以下命令。需 Python 3.10 或更高版本，只用标准库。Windows 也可以把 python 改为 py，macOS 或 Linux 可改为 python3。</p>
      <pre><code>python {{ pack.script.name }}</code></pre>
      <template v-if="pack.expected">
        <p>打开同目录的 {{ pack.target }}，与上表逐行核对。脚本会自动回读，重复运行不会追加行。</p>
        <button type="button" data-download="expected" @click="download(pack.expected)">
          <Download :size="14" aria-hidden="true"/>对照 {{ pack.expected.name }}
        </button>
      </template>
      <p v-else>本例会停止并显示原因，不生成 CSV。切换到第一份样本可看成功结果。</p>
      <p v-if="failed" role="alert">浏览器未能发起下载，可展开样本和完整代码复制，或直接阅读页面结果。</p>
      <details>
        <summary>查看完整 Python 代码</summary>
        <pre><code>{{ pack.script.text }}</code></pre>
      </details>
    </details>
    <small>站内练习待教学复核。{{ hasMaterial ? '单独匹配的章节见材料区。' : '当前没有匹配的配套章节。' }}</small>
  </section>
</template>

<style scoped>
.extension-practice, .question, .compare { display:grid; gap:10px; min-width:0; }
.extension-practice { gap:16px; font-size:var(--text-aux); overflow-wrap:anywhere; }
.extension-practice :is(div,section,details,p,pre) { min-width:0; }
h2 { font-size:21px; letter-spacing:0; }
h3 { font-size:var(--text-body); }
small,.question p, .compare > p:not(.outcome),.downloads p { color:var(--muted); }
small { font-size:var(--text-label); }
.question .idea { color:var(--ink); }
button, summary { cursor:pointer; min-height:40px; color:var(--green); font-weight:500; }
button { display:inline-flex; gap:6px; align-items:center; border-radius:9px; border:1px solid var(--line);
  padding:7px 12px; background:var(--surface); font-size:inherit; text-align:left; }
button[aria-pressed=true], .show-answer { background:var(--soft); border-color:var(--green); }
.show-answer[aria-expanded=true] svg { transform:rotate(180deg); }
summary { padding:8px 0; }
.variants { display:flex; flex-wrap:wrap; gap:8px; }
.answer,.compare { padding:14px; border-radius:var(--radius); background:var(--subtle); }
.answer { margin-top:10px; border-left:3px solid var(--green); }
.answer > * + *, .downloads > * + * { margin-top:10px; }
pre { border-radius:9px; border:1px solid var(--line); background:var(--paper); padding:12px;
  white-space:pre-wrap; overflow-wrap:anywhere; max-height:28rem; overflow:auto; }
code { font-family:Consolas, Menlo, monospace; font-size:var(--text-aux); }
table { width:100%; background:var(--surface); border-radius:9px; border:1px solid var(--line); border-spacing:0; }
caption { text-align:left; color:var(--muted); padding-bottom:6px; }
th,td { text-align:left; padding:7px 12px; }
td { border-top:1px solid var(--line); }
tr > :last-child { text-align:right; }
</style>
