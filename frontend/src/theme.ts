import { ref } from 'vue'

try {
  if (localStorage.getItem('skillpath.theme') === 'dark') document.documentElement.dataset.theme = 'dark'
} catch { /* Theme changes still work in this tab when storage is blocked. */ }
export const dark = ref(document.documentElement.dataset.theme === 'dark')
export function theme() {
  dark.value = !dark.value
  const value = dark.value ? 'dark' : 'light'
  document.documentElement.dataset.theme = value
  try { localStorage.setItem('skillpath.theme', value) } catch { /* Tab only. */ }
}
