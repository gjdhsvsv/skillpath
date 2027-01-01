import { watch, type WatchSource } from 'vue'

// Tabs on this origin share a login cookie. Signal only that some input is
// outstanding, without broadcasting an account, step, session or any text.
const name = 'skillpath.unsaved-practice'
function locks() {
  try { return typeof window !== 'undefined' ? window.navigator?.locks : undefined }
  catch { return undefined }
}

export function watchPracticeTabs(dirty: WatchSource<boolean>) {
  watch(dirty, (editing, _, cleanup) => {
    const manager = locks()
    if (!editing || !manager) return
    const held = new Promise<void>(release => cleanup(release))
    void manager.request(name, { mode:'shared' }, () => held).catch(() => {})
  }, { flush:'sync' })
}

export function checkPracticeTabs() {
  // Let same-tab guards save/discard and release their lock first. A denied
  // API must never prevent a sign-out, including from a shared computer.
  return locks()?.request(name, { ifAvailable:true }, lock => !!lock).catch(() => true)
}
