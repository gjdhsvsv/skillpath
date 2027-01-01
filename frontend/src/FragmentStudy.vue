<script setup lang="ts">
import { Clock3, Monitor, Smartphone } from '@lucide/vue'
import { lessonPath } from './lesson'
import { cardKey, useFragments } from './fragmentStudy'
import { useAccount } from './store'

const account = useAccount()
const { selected, minutes, custom, issue, loading, saving, results, showAll, shown, memos, notes,
  pendingMemo, recorded, expired, refresh, device, duration, enter, memo, save } = useFragments()
</script>

<template>
  <section class="fragments" aria-label="碎片学习">
    <div class="time-head">
      <h2><Clock3 :size="19" aria-hidden="true"/>碎片学习</h2>
      <span>按手边设备和时间找一小段。只看不会计时或排课。</span>
    </div>
    <div class="pickers">
      <div class="pills" role="group" aria-label="现在的设备">
        <button type="button" :disabled="saving" :aria-pressed="selected === 'phone'" @click="device('phone')">
          <Smartphone :size="15" aria-hidden="true"/>不便上机
        </button>
        <button type="button" :disabled="saving" :aria-pressed="selected === 'computer'" @click="device('computer')">
          <Monitor :size="15" aria-hidden="true"/>电脑
        </button>
      </div>
      <div class="pills" role="group" aria-label="可用时间">
        <button v-for="n in [5,15,30]" :key="n" type="button" :aria-pressed="!custom && minutes === n"
          :disabled="saving" @click="duration(n)">{{ n }} 分钟</button>
        <label class="custom"><input aria-label="自定义分钟" placeholder="自定义" type="number" min="1" max="1440"
          :value="custom" :disabled="saving" @input="enter(($event.target as HTMLInputElement).value)" /> 分钟</label>
      </div>
    </div>
    <p v-if="issue" role="alert" class="issue">{{ issue }}
      <button v-if="minutes && selected" type="button" class="quiet" @click="refresh()">重试</button>
    </p>
    <p v-else-if="loading" role="status">正在核对适合的内容…</p>
    <p v-else-if="!selected && minutes" role="status">再选一下现在的设备。</p>
    <p v-else-if="selected && !minutes" role="status">现在有多少时间？</p>
    <template v-else-if="results">
      <p v-if="!shown.length" class="hint" role="status">{{ results.gaps[0] }}</p>
      <p v-else class="hint" role="status">任选一项即可，每项不超过 {{ minutes }} 分钟。</p>
      <article v-for="row in shown" :key="cardKey(row)"
        :data-fragment="row.scope_kind" :data-topic="row.topic_id">
        <div class="meta">
          <span>{{ row.estimated_min }} 分钟 · {{ row.scope_kind === 'example' ? '短读' : row.scope_kind === 'step' ? '小段' : row.estimate_source === 'user' ? '自报剩余' : '章节' }}</span>
          <strong>{{ row.title }}</strong>
          <small>{{ row.goal_title }}{{ row.current_step ? ' · 上次位置' : '' }}</small>
        </div>
        <p>{{ row.reason }}</p>
        <details v-if="row.scope_kind !== 'task'">
          <summary>{{ row.scope_kind === 'example' ? '查看字段对照' : '展开小段练习' }}</summary>
          <div class="example">
            <p>{{ row.example }}</p>
            <p>{{ row.stop_at }}</p>
            <template v-if="row.estimate_tag && account.session?.learning_mode?.features.includes('record_only')">
              <button v-if="!expired.has(row.estimate_tag) && !recorded.has(row.estimate_tag)" type="button"
                class="secondary" :disabled="saving" @click="save(row)">按估时记录这 {{ row.estimated_min }} 分钟</button>
              <p v-if="notes[row.estimate_tag] || recorded.has(row.estimate_tag)" role="status">
                {{ notes[row.estimate_tag] || '本次已按估时记录。' }}
              </p>
              <button v-if="expired.has(row.estimate_tag)" type="button" class="quiet" @click="refresh()">重新找一段</button>
            </template>
          </div>
        </details>
        <div v-else class="full">
          <p v-if="row.material">{{ row.material.resource_title }} · {{ row.material.title }}</p>
          <RouterLink :to="{ path: lessonPath(row.goal_id), query: { step: row.node_id } }">
            {{ row.current_step ? '从上次位置继续' : '转到这一步学习' }}
          </RouterLink>
        </div>
        <template v-if="row.has_memo">
          <button type="button" class="quiet" :disabled="!!pendingMemo" @click="memo(row)">
            {{ memos[cardKey(row)] ? '收起备忘' : '看这一步的备忘' }}
          </button>
          <p v-if="memos[cardKey(row)]" class="memo">{{ memos[cardKey(row)] }}</p>
        </template>
      </article>
      <button v-if="results.items.length > 3" class="quiet" type="button" @click="showAll = !showAll">
        {{ showAll ? '收起其他选择' : '查看其他选择' }}
      </button>
    </template>
  </section>
</template>

<style scoped>
.fragments { display:grid; gap:12px; min-width:0; margin:0 0 22px; padding:clamp(16px,2vw,23px);
  border:1px solid var(--line); border-radius:14px; background:var(--surface); font-size:var(--text-aux); }
.time-head,h2,.pickers,.pills,.pills button,.custom,.meta,.full { display:flex; flex-wrap:wrap; align-items:center; gap:8px }
h2 { font-size:18px; }
h2 svg,summary,a,.quiet,.meta span { color:var(--green); }
.time-head span,.custom,.hint,p,small { color:var(--muted); }
.pickers,.time-head { column-gap:22px; }
.pills button,.custom { min-height:39px; padding:7px 14px; border:1px solid var(--border); background:var(--surface); color:var(--ink); border-radius:22px; }
.pills button[aria-pressed="true"] { background:var(--green); color:var(--surface); border-color:var(--green); }
.custom { padding:6px 10px; border-radius:9px; }
.custom input { font:inherit; width:78px; color:var(--ink); background:transparent; padding:0 3px; border:none; }
article { display:grid; gap:5px; padding:14px 0 2px; border-top:1px solid var(--line); min-width:0; }
.meta span,summary,.quiet,a { font-weight:600; }
.meta small { font-size:13px; }
.meta span { background:var(--soft); border-radius:6px; padding:3px 9px; }
.full { justify-content:space-between; }
summary,.quiet,a { cursor:pointer; padding:6px 0; width:fit-content; }
.example,.memo { display:grid; gap:7px; padding:14px; border-radius:10px; background:var(--soft); white-space:pre-line; overflow-wrap:anywhere; }
.example p:first-child,.memo { color:var(--ink); }
.secondary { justify-self:start; }
@media(max-width:520px) { .pills button { padding:6px 10px; } .meta small { flex-basis:100%; } }
</style>
