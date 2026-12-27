<script setup lang="ts">
import { computed } from 'vue'
import { Clock3 } from '@lucide/vue'

const props = defineProps<{ available: number; scheduled?: number }>()
const cap = computed(() => Math.floor(props.available * 4 / 5))
const used = computed(() => props.scheduled ?? cap.value)
</script>

<template>
  <section class="time-meter" aria-label="本周时间预算">
    <h3><Clock3 :size="18" />本周时间</h3>
    <div class="meter-total">
      <strong>{{ available }}</strong> 分钟可用
    </div>
    <div class="meter-bar" aria-hidden="true">
      <i :class="{ over: used > cap }" :style="{ width: Math.min(100, used * 100 / (available || 1)) + '%' }"></i>
      <span></span>
    </div>
    <dl>
      <div><dt>安排上限 · 80%</dt><dd>{{ cap }} 分钟</dd></div>
      <div v-if="scheduled === undefined"><dt>预留缓冲</dt><dd>{{ available - cap }} 分钟</dd></div>
      <template v-else>
        <div><dt>已安排</dt><dd>{{ scheduled }} 分钟</dd></div>
        <div :class="{ excess: scheduled > cap }">
          <dt>{{ scheduled > cap ? '超出上限' : '剩余可安排' }}</dt>
          <dd>{{ Math.abs(cap - scheduled) }} 分钟</dd>
        </div>
      </template>
    </dl>
  </section>
</template>
