<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  available: number; scheduled?: number; limit?: number; compact?: boolean; preview?: boolean; label?: string
}>()
const cap = computed(() => props.limit ?? Math.floor(props.available * 4 / 5))
const remaining = computed(() => cap.value - (props.scheduled ?? 0))

function duration(minutes: number) {
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return [hours ? hours + ' 小时' : '', rest || !hours ? rest + ' 分钟' : ''].filter(Boolean).join(' ')
}
</script>

<template>
  <section class="time-meter" :class="{ 'inline-meter': compact }" aria-label="本周时间预算">
    <template v-if="compact">
      <span>{{ available }} 分钟可用</span>
      <dl>
        <div><dt>默认上限</dt><dd>{{ cap }} 分钟</dd></div>
        <div v-if="scheduled === undefined"><dt>预留缓冲</dt><dd>{{ available - cap }} 分钟</dd></div>
        <template v-else>
          <div><dt>{{ preview ? '预览已排' : '已安排' }}</dt><dd>{{ scheduled }} 分钟</dd></div>
          <div :class="{ excess: remaining < 0 }">
            <dt>{{ remaining < 0 ? '超出上限' : '剩余' }}</dt>
            <dd>{{ Math.abs(remaining) }} 分钟</dd>
          </div>
        </template>
      </dl>
    </template>
    <template v-else>
      <h2>{{ label ?? '本周可用时间' }}</h2>
      <div class="meter-total">
        <strong>{{ duration(available) }}</strong>
        <span v-if="available >= 60">{{ available }} 分钟可用</span>
      </div>
      <slot />
      <dl>
        <div><dt>建议安排</dt><dd>{{ duration(cap) }}</dd></div>
        <div><dt>留作缓冲</dt><dd>{{ duration(available - cap) }}</dd></div>
      </dl>
      <div class="meter-bar" aria-hidden="true">
        <i :style="{ width: (available ? cap * 100 / available : 0) + '%' }"></i>
      </div>
    </template>
  </section>
</template>
