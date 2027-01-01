<script setup lang="ts">
import { computed } from 'vue'
import { Bookmark, Check, CheckCheck } from '@lucide/vue'
import { levels, topicCaption, type Topic } from './progress'

const props = defineProps<{ previous: Topic[]; current: Topic; next: Topic[]; facts: boolean }>()
defineEmits<{ select: [id: string] }>()
const rows = computed(() => [
  { side: 'before', topics: props.previous },
  { side: 'current', topics: [props.current] },
  { side: 'after', topics: props.next },
])
</script>

<template>
  <div class="topic-chain" aria-label="前置与后续关系">
    <div v-for="row in rows" :key="row.side" class="tier" :class="[row.side, {
      empty: !row.topics.length, many: row.topics.length > 3,
    }]">
      <strong v-if="row.side === 'before'">必要<span>前置</span></strong>
      <strong v-else-if="row.side === 'after'"><span>后续</span>知识</strong>
      <strong v-else>正在查看</strong>
      <div v-if="row.topics.length" class="branches" :style="{ '--count': row.topics.length }">
        <div v-for="topic in row.topics" :key="topic.id" class="branch">
          <button class="node" :data-level="facts ? undefined : topic.level" :aria-label="topic.name"
            :aria-describedby="topicCaption(topic, facts) ? 'state-' + topic.id : undefined" @click="$emit('select', topic.id)">
            <i aria-hidden="true">
              <Bookmark v-if="facts" :size="15" :fill="topic.marked ? 'currentColor' : 'none'" />
              <Check v-else-if="topic.level === 'understood'" :size="17" />
              <CheckCheck v-else-if="topic.level === 'applied'" :size="18" />
            </i>
            <span>{{ topic.name }}
              <small v-if="topicCaption(topic, facts)" :id="'state-' + topic.id">{{ topicCaption(topic, facts) }}</small>
            </span>
          </button>
        </div>
      </div>
      <p v-else>当前范围内暂无{{ row.side === 'before' ? '必要前置' : '后续知识' }}</p>
    </div>
  </div>
  <div v-if="!facts" class="legend" aria-label="知识状态图例">
    <span v-for="(label, key) in levels" :key="key" :data-level="key">
      <i aria-hidden="true">
        <Check v-if="key === 'understood'" :size="17" />
        <CheckCheck v-else-if="key === 'applied'" :size="18" />
      </i>{{ label }}
    </span>
  </div>
</template>

<style scoped>
.topic-chain { container-type: inline-size; --wire: var(--field); margin-top: 22px; }
.tier { position: relative; color: var(--muted); }
.tier > strong { display: block; font-size: var(--text-label); line-height: 2; margin-bottom: 6px; }
.tier + .tier { margin-top: 38px; }
.tier > p { text-align: center; background: var(--subtle); padding: 14px; border-radius: var(--radius); }
.branches { display: grid; grid-template-columns: repeat(var(--count), minmax(0, 1fr)); }
.branch { position: relative; display: flex; justify-content: center; padding: 0 6px; }
.node {
  width: min(100%, 240px); min-width: 0; min-height: 76px; display: flex; align-items: center;
  gap: 13px; padding: 10px 14px; text-align: start; font-weight: 600; font-size: var(--text-card);
  border: 1px solid var(--tone); border-radius: 5px; background: var(--tint); color: var(--ink);
}
.node:hover { box-shadow: 0 0 0 2px var(--tone); }
.node > span { min-width: 0; overflow-wrap: anywhere; }
.node small { display: block; color: var(--tone); font-weight: 400; font-size: var(--text-label); }
.current .node { border-width: 2px; }
.node:not([data-level]) { --tone: var(--green); --tint: var(--surface); }
.current .node:not([data-level]) { --tint: var(--soft); }
.node:not([data-level]) i { border: none; color: var(--tone); background: transparent; }
[data-level] { --tone: var(--green); --tint: var(--soft); }
[data-level=unknown] { --tone: var(--muted); --tint: var(--paper); }
[data-level=struggling] { --tone: var(--amber); --tint: var(--amber-soft); }
[data-level=learning] { --tone: #335f7a; --tint: #eaf1f5; }
:root[data-theme=dark] [data-level=learning] { --tone: #a3cce4; --tint: #253b44; }
i {
  display: inline-grid; place-items: center; width: 26px; height: 26px; flex: none;
  border-radius: 50%; border: 1.5px solid var(--tone); color: var(--surface); background: var(--tone);
}
[data-level=unknown] i { background: var(--surface); border-color: var(--field); }
[data-level=learning] i { background: linear-gradient(90deg, var(--tone) 50%, transparent 50%); }
[data-level=struggling] i { background: transparent; color: var(--tone); font: 700 var(--text-card)/1 var(--font-ui); }
[data-level=struggling] i::after { content: '!'; }
.legend {
  display: flex; flex-wrap: wrap; gap: 12px; justify-content: space-between;
  border-top: 1px solid var(--line); padding-top: 28px; margin-top: 30px; color: var(--muted);
}
.legend span { display: inline-flex; align-items: center; gap: 7px; font-size: var(--text-label); }

/* Each branch meets the middle stem halfway between the two rows. */
.tier:not(.current, .empty) .branches { position: relative; }
.tier:not(.current, .empty) .branches::before,
.tier:not(.current, .empty) .branch::before {
  content: ''; position: absolute; left: calc(50% - 1px); width: 2px; height: 34px; background: var(--wire);
}
.before .branches::before { top: calc(100% + 32px); }
.after .branches::before { bottom: calc(100% + 34px); }
.before .branch::before { top: 100%; }
.after .branch::before { bottom: calc(100% + 4px); height: 32px; }
.tier:not(.current) .branch:not(:only-child)::after {
  content: ''; position: absolute; left: 0; right: 0; height: 2px; background: var(--wire);
}
.before .branch::after { top: calc(100% + 32px); }
.after .branch::after { bottom: calc(100% + 34px); }
.tier:not(.current) .branch:first-child::after { left: 50%; }
.tier:not(.current) .branch:last-child::after { right: 50%; }
.before:not(.empty) .branches::after, .after .node::after {
  content: ''; position: absolute; left: calc(50% - 5px); width: 8px; height: 8px;
  border: solid var(--wire); border-width: 0 2px 2px 0; transform: rotate(45deg);
}
.before .branches::after { top: calc(100% + 56px); }
.after .node::after { bottom: calc(100% + 5px); }
.many .branches { grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 10px; }
.many .branch::before, .many .branch::after, .many .node::after { display: none; }
.many.before .branches::before { top: 100%; height: 64px; }
.many.after .branches::before { bottom: calc(100% + 4px); height: 66px; }
.many.after .branches::after {
  content: ''; position: absolute; left: calc(50% - 5px); bottom: calc(100% + 5px);
  width: 8px; height: 8px; border: solid var(--wire); border-width: 0 2px 2px 0; transform: rotate(45deg);
}
@container (max-width: 470px) {
  .tier .branches { grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .branch { padding: 0; }
  .node { width: 100%; min-height: 60px; }
  .tier + .tier { margin-top: 20px; }
  .tier .branch::before, .tier .branch::after, .tier .node::after { display: none; }
  .tier:not(.current) .branches::before, .tier.before .branches::after, .tier.after .branches::after { display: none; }
  .before:not(.empty) + .current::before, .after:not(.empty)::before {
    content: '↓'; position: absolute; top: -15px; left: calc(50% - 10px);
    color: var(--green); font-size: var(--text-card); line-height: 1;
  }
}
</style>
