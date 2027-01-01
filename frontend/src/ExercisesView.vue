<script setup lang="ts">
import { Download, FolderOpen } from '@lucide/vue'

const packs = [
  { id: 'practice', title: '读取两家门店的月报', text: '查看每份表的表头和行数，统一同义字段，再合并明细。' },
  { id: 'reorder', title: '换一组门店文件', text: '在新目录中运行脚本，检查列的顺序变化是否影响结果。' },
  { id: 'rename', title: '再试一组列名', text: '用这组新表替换上一组，检查金额是否出现在同一列。' },
  { id: 'extra', title: '追加一家门店', text: '将这份文件放进第 3 步的目录，不改脚本，重新运行并逐行核对。' },
]
</script>

<template>
  <section aria-labelledby="exercises">
    <div class="section-title">
      <div><p class="caption">练习素材 · Python</p><h1 id="exercises">合并 Excel 月报</h1></div>
      <span class="badge">合成数据</span>
    </div>
    <div class="instructions">
      <FolderOpen :size="23" />
      <p>在电脑上解压每组文件，使用自己的 Python 环境练习。只读取当前输入目录，把汇总表保存在目录外。</p>
    </div>
    <ol class="packs">
      <li v-for="(pack, index) in packs" :key="pack.id">
        <span class="number">0{{ index + 1 }}</span>
        <div><h2>{{ pack.title }}</h2><p>{{ pack.text }}</p></div>
        <a :href="'/exercises/' + pack.id + '.zip'" :download="pack.title + '.zip'" class="secondary"
          :aria-label="'下载' + pack.title"><Download :size="17" />下载 ZIP</a>
      </li>
    </ol>
  </section>
</template>
