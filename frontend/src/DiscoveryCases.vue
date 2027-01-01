<script setup lang="ts">
import { ArrowRight, Bookmark, BookmarkCheck } from '@lucide/vue'
import type { Example } from './discovery'
defineProps<{ cards: Example[]; favorites: string[]; writable: boolean; simple?: boolean }>()
defineEmits<{ open: [card: Example]; favorite: [key:string] }>()
</script>
<template>
  <div class="examples" :class="{simple}">
    <article v-for="card in cards" :key="card.id" :class="'demo-' + card.kind" :data-case="card.id">
      <div class="demo">
        <span>{{ card.label }}</span>
        <button v-if="writable" type="button" :aria-label="(favorites.includes(card.id) ? '取消收藏' : '收藏') + card.title"
          :aria-pressed="favorites.includes(card.id)" @click="$emit('favorite', card.id)">
          <BookmarkCheck v-if="favorites.includes(card.id)" :size="20" fill="currentColor" fill-opacity=".15" />
          <Bookmark v-else :size="20"/>
        </button>
        <div v-if="!simple" class="sketch" aria-hidden="true">
          <template v-if="card.kind === 'files'">
            <div class="file-pair"><span>04_丙.xlsx</span></div>
            <ArrowRight :size="20"/><div class="file-pair"><span>丙.xlsx</span></div>
          </template>
          <template v-else-if="card.kind === 'basics' || card.kind === 'fast'">
            <div class="terminal"><span>● &nbsp;● &nbsp;●</span><code>{{ card.kind === 'basics' ? 'print(12 * 3)' : 'int("12")' }}</code>
              <b>{{ card.kind === 'basics' ? '36' : '12' }}</b></div>
          </template>
          <template v-else-if="card.kind === 'chart'">
            <div class="bars"><i/><i/><i/></div>
          </template>
          <template v-else-if="card.kind === 'append' || card.kind === 'rename'">
            <div class="sheets"><b>甲</b><b>乙</b></div><ArrowRight :size="20"/>
            <div class="table"><span>门店</span><span>金额</span><b>甲</b><b>120</b><b>甲</b><b>80</b><b>乙</b><b>50</b></div>
          </template>
          <div v-else-if="card.kind === 'match'" class="file-pair"><span>工号 → 工资</span></div>
          <div v-else-if="card.kind === 'group'" class="file-pair"><span>5 笔 → 3 家店</span><span>合计 235 元</span></div>
          <div v-else class="file-pair"><span>0 元 ≠ 空白</span></div>
        </div>
      </div>
      <button class="open" type="button" @click="$emit('open',card)">
        <strong>{{ card.title }}</strong><span>{{ card.outcome }}</span>
        <b>看示例 <ArrowRight :size="15"/></b>
      </button>
    </article>
  </div>
</template>
<style scoped>
.examples { display:grid; gap:18px; grid-template-columns:repeat(auto-fit,minmax(min(100%,245px),1fr)); }
article { --demo-bg:#e3eee6; --demo-fg:#2e5845; border-radius:16px; overflow:hidden; background:var(--surface); border:1px solid var(--line); display:flex; flex-direction:column; position:relative; transition:box-shadow .18s,border-color .18s; }
article:hover,article:focus-within { border-color:var(--green); box-shadow:0 5px 20px #264a3d0c; }
.demo-files,.demo-analysis,.demo-match { --demo-bg:#f5ebd7; --demo-fg:#82561b; }
.demo-basics,.demo-chart,.demo-rename { --demo-bg:#e3ebf5; --demo-fg:#37567c; }
.demo { background:var(--demo-bg); color:var(--demo-fg); padding:13px 18px; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; }
.demo > span { font-size:14px; font-weight:600; }
.demo button { z-index:1; display:grid; place-items:center; border-radius:50%; padding:7px; color:inherit; }
.demo button:hover,.demo button[aria-pressed=true] { background:#ffffffad; }
.sketch { width:100%; height:108px; display:flex; justify-content:center; align-items:center; gap:18px; padding-bottom:12px; }
.sheets { position:relative; width:62px; height:65px; }
.sheets b { display:flex; align-items:end; padding:6px 8px; position:absolute; top:0; width:46px; height:58px; border-radius:6px; transform:rotate(-9deg); background:white; border:1px solid #c8dace; box-shadow:0 2px 5px #163e2710; }
.sheets b + b { transform:rotate(7deg); top:6px; left:22px; }
.table { display:grid; grid-template-columns:repeat(2,1fr); border-radius:7px; overflow:hidden; gap:1px; background:#d8e3de; font-size:12px; }
.table > * { padding:3px 12px; text-align:center; color:var(--demo-fg); background:white; }
.table span { color:white; background:var(--demo-fg); }
.file-pair { display:grid; gap:6px; }
.file-pair span { background:white; border-radius:6px; padding:5px 9px; font:13px/1.45 var(--font-ui); }
.terminal { display:grid; background:#293d54; color:white; width:166px; padding:10px 16px; border-radius:10px; gap:4px; font-size:14px; }
.terminal span { font-size:8px; color:#b0c8dd; }
.terminal b { color:#bce4c5; }
.bars { display:flex; align-items:end; gap:10px; border-bottom:2px solid var(--demo-fg); padding:0 10px; }
.bars i { width:26px; height:70px; background:var(--demo-fg); border-radius:5px 5px 0 0; }
.bars i:last-child { height:25px; }
.open { padding:19px; display:flex; align-items:flex-start; text-align:left; flex-grow:1; flex-direction:column; gap:8px; color:var(--ink); }
.open::after { content:''; position:absolute; inset:0; }
.open:focus-visible { outline:none; }
.open strong { font-size:17px; }
.open span { font-size:14px; color:var(--muted); }
.open b { display:flex; align-items:center; gap:7px; color:var(--green); margin-top:auto; padding-top:5px; font-size:14px; }
@media (min-width:1000px){.examples { grid-template-columns:repeat(3,minmax(0,1fr)); }}
</style>
