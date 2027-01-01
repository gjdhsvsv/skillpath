<script setup lang="ts">
import { ref, watch } from 'vue'

const total = defineModel<number | null>({ required: true })
const props = defineProps<{ label: string; max?: number }>()
const minutes = ref<number | ''>(total.value === null ? '' : Math.floor(total.value / 60))
const seconds = ref<number | ''>((total.value ?? 0) % 60)

watch(total, value => {
  if (value !== null) {
    minutes.value = Math.floor(value / 60)
    seconds.value = value % 60
  }
})

function edit(event: Event, mins: boolean) {
  const field = event.target as HTMLInputElement
  const part = mins ? minutes : seconds
  part.value = field.value === '' || !field.validity.valid ? '' : field.valueAsNumber
  total.value = minutes.value === '' || seconds.value === '' ? null : minutes.value * 60 + seconds.value
}
</script>

<template>
  <div class="time-input">
    <label>{{ label }}分钟
      <input type="number" inputmode="numeric" :value="minutes" required min="0" max="1440" @input="edit($event, true)" />
    </label>
    <label>{{ label }}秒数
      <input type="number" inputmode="numeric" :value="seconds" required min="0" max="59" @input="edit($event, false)" />
    </label>
    <span v-if="total !== null && total > (props.max ?? 86400)" class="study-alert">请核对时长</span>
  </div>
</template>
