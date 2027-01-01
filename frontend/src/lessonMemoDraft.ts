// Keep an unsent edit only in this tab. A different login cannot open it.
// Neither the session token nor a plaintext fallback is written to storage.
export interface MemoDraft {
  note_id: string | null
  version: number
  text: string
  request: string
}

const codec = new TextEncoder()
const ttl = 8 * 60 * 60 * 1000
const encode = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes))
const decode = (value: string) => Uint8Array.from(atob(value), c => c.charCodeAt(0))

export function memoCache<T = MemoDraft>(account: string, goal: string, node: string, token: string) {
  const name = ['skillpath.memo.v1', account, goal, node].join(':')
  let generation = 0
  let key: Promise<CryptoKey> | undefined

  async function derive() {
    const source = await crypto.subtle.importKey('raw', codec.encode(token), 'HKDF', false, ['deriveKey'])
    return crypto.subtle.deriveKey(
      { name: 'HKDF', hash: 'SHA-256', salt: codec.encode('skillpath.memo.v1'), info: codec.encode(name) },
      source, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'],
    )
  }

  function clear() {
    generation++
    try { sessionStorage.removeItem(name) } catch { /* Storage can be disabled. */ }
  }

  async function save(draft: T) {
    const id = ++generation
    try {
      const iv = crypto.getRandomValues(new Uint8Array(12))
      const expires = Date.now() + ttl
      const cipher = await crypto.subtle.encrypt(
        { name: 'AES-GCM', iv, additionalData: codec.encode(name + ':' + expires) },
        await (key ??= derive()), codec.encode(JSON.stringify(draft)),
      )
      if (generation !== id) return
      sessionStorage.setItem(name, JSON.stringify({ expires, iv: encode(iv), data: encode(new Uint8Array(cipher)) }))
      return true
    } catch {
      if (generation !== id) return
      clear()
      return false
    }
  }

  async function read(): Promise<T | undefined> {
    const id = generation
    try {
      const value = sessionStorage.getItem(name)
      if (!value) return
      const { expires, iv, data } = JSON.parse(value)
      if (!Number.isFinite(expires) || expires <= Date.now()) {
        clear()
        return
      }
      const bytes = await crypto.subtle.decrypt(
        { name: 'AES-GCM', iv: decode(iv), additionalData: codec.encode(name + ':' + expires) },
        await (key ??= derive()), decode(data),
      )
      if (id === generation) return JSON.parse(new TextDecoder().decode(bytes))
    } catch {
      if (id === generation) clear()
    }
  }

  // A disposed editor must not publish an in-flight encrypted copy over a newer page.
  function cancelPending() { generation++ }
  return { save, clear, read, cancelPending }
}
