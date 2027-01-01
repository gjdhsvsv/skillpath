import { computed, onScopeDispose, shallowRef } from 'vue'
import { useAccount } from './store'

// Empty results are meaningful on the homepage. An unfinished or failed read
// must never be treated as proof that this learner has nothing saved.
export function useHomeSection<T>(request: () => Promise<T>) {
  const account = useAccount()
  const owner = account.session
  const result = shallowRef<{ data: T } | { failed: true }>()
  let revision = 0
  const current = () => !!owner && account.session === owner
  onScopeDispose(() => { revision++ })

  async function load() {
    if (!current()) return
    const ticket = ++revision
    result.value = undefined
    try {
      const data = await request()
      if (ticket === revision && current()) result.value = { data }
    } catch {
      if (ticket === revision && current()) result.value = { failed: true }
    }
  }

  return {
    load,
    data: computed(() => current() && result.value && 'data' in result.value ? result.value.data : undefined),
    failed: computed(() => current() && !!result.value && 'failed' in result.value),
  }
}
