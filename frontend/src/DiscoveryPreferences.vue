<script setup lang="ts">
import { Settings2 } from '@lucide/vue'
import type { Options } from './learning'

const props = defineProps<{ value: Options; busy: boolean; temporary?: boolean }>()
const emit = defineEmits<{ update: [value: Options]; global: [] }>()
const media = { tutorial:'教程', reference:'参考资料', video:'视频', document:'文档', book:'教材', course:'课程', project:'项目' }
function set(patch: Partial<Options>) {
  const p = { ...props.value, ...patch }
  if (p.language !== 'any') p.preferred_language = null
  p.media_types = p.media_types?.filter(v => !p.excluded_media_types.includes(v))
  emit('update', p)
}
function language(e: Event) {
  const choice = (e.target as HTMLSelectElement).value
  set({ language: choice === 'zh-CN' || choice === 'en' ? choice : 'any',
    preferred_language: choice === 'prefer-zh' ? 'zh-CN' : choice === 'prefer-en' ? 'en' : null })
}
function duration(e: Event) {
  const input = e.target as HTMLInputElement
  if (!input.reportValidity()) { input.value = String(props.value.session_min ?? ''); return }
  set({ session_min: input.value ? Number(input.value) : null })
}
function exclude(code: string) {
  const old = props.value.excluded_media_types
  set({ excluded_media_types: old.includes(code) ? old.filter(c => c !== code) : [...old, code] })
}
</script>

<template>
  <details class="preferences">
    <summary><Settings2 :size="16"/> 本次选材偏好
      <span>{{ value.language === 'zh-CN' ? '仅中文' : value.language === 'en' ? '仅英文' :
        value.preferred_language === 'zh-CN' ? '优先中文' : value.preferred_language === 'en' ? '优先英文' : '语言不限' }}
        · {{ value.free_only ? '仅免费' : '费用不限' }}{{ value.session_min ? ' · ' + value.session_min + ' 分钟' : '' }}</span>
    </summary>
    <div class="pref-grid">
      <label>资料语言
        <select :value="value.language !== 'any' ? value.language : value.preferred_language === 'zh-CN' ? 'prefer-zh' :
          value.preferred_language === 'en' ? 'prefer-en' : 'any'" @change="language">
          <option value="any">语言不限</option><option value="prefer-zh">优先中文</option>
          <option value="prefer-en">优先英文</option><option value="zh-CN">仅中文</option><option value="en">仅英文</option>
        </select>
      </label>
      <label>每次可用分钟
        <input type="number" min="1" max="1440" :value="value.session_min ?? ''" placeholder="不限" @change="duration" />
      </label>
      <label>优先形式
        <select :value="value.media_types?.[0] ?? ''" @change="set({ media_types: ($event.target as HTMLSelectElement).value ? [($event.target as HTMLSelectElement).value] : [] })">
          <option value="">形式不限</option>
          <option v-for="(name,key) in media" :key="key" :value="key" :disabled="value.excluded_media_types.includes(key)">{{ name }}</option>
        </select>
      </label>
      <label class="pref-check"><input type="checkbox" :checked="value.free_only" @change="set({ free_only: !value.free_only })"/>仅免费材料</label>
    </div>
    <div class="pref-exclude">
      这次排除
      <label v-for="(name,key) in media" :key="key" class="pref-check">
        <input type="checkbox" :checked="value.excluded_media_types.includes(key)" @change="exclude(key)"/>{{ name }}
      </label>
    </div>
    <p v-if="temporary">这里只比较路线。选择预览后才带入本次设置，不更改学习档案。</p>
    <p v-else>默认只用于本次探索。严格语言限制与排除项不会写入全局偏好。</p>
    <button v-if="!temporary" type="button" class="quiet" :disabled="busy" @click="emit('global')">另存为全局偏好</button>
  </details>
</template>

<style scoped>
.preferences { padding:14px 16px; border:1px solid var(--line); border-radius:10px; color:var(--muted); font-size:var(--text-aux); background:var(--surface); }
summary,.pref-check,.pref-exclude { display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
summary { cursor:pointer; color:var(--green); font-weight:600; }
summary span { font-weight:400; font-size:13px; color:var(--muted); }
summary::after { content:'⌄'; margin-left:auto; }
details[open] summary::after { content:'⌃'; }
.pref-grid { margin:18px 0; display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,155px),1fr)); gap:14px; }
.pref-grid label:not(.pref-check) { display:grid; gap:5px; }
.pref-exclude { gap:8px 14px; margin-bottom:12px; }
input[type=checkbox] { width:16px; height:16px; accent-color:var(--green); }
input[type=number],select { width:100%; border:1px solid var(--border); background:var(--subtle); color:var(--ink); padding:10px; border-radius:6px; }
.quiet { color:var(--green); padding:6px 0; min-height:32px; }
</style>
