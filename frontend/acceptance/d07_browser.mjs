// Private pipe to browser_performance.py. This is not a Playwright Test suite.
import { createInterface } from 'node:readline'
import { performance } from 'node:perf_hooks'
import { chromium } from '@playwright/test'

const origin = 'http://127.0.0.1:5188'
const timeout = 10_000
const selectors = {
  workspace: '[aria-label="下一步"] button',
  knowledge: '[aria-label="知识点列表"] button[aria-pressed="false"]',
}

function send(report) {
  process.stdout.write(JSON.stringify(report) + '\n')
}

// Runs in the new document, so time zero is navigationStart, not a Playwright RPC.
// Use the first unselected topic: the selected topic is already expanded by the UI.
function observe({ selector, workspace }) {
  if (window !== top) return
  function frame() {
    const button = document.querySelector(selector)
    if (button instanceof HTMLButtonElement && !button.matches(':disabled') &&
        !button.closest('[inert],[aria-disabled="true"]') &&
        button.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
        (!workspace || /^(开始学习|继续学习)$/.test(button.textContent.trim()))) {
      const { x, y, width, height } = button.getBoundingClientRect()
      const center = document.elementFromPoint(x + width / 2, y + height / 2)
      if (width && height && center && button.contains(center)) {
        window.__d07Ready = performance.now()
        return
      }
    }
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
}

function stats() {
  const resources = performance.getEntriesByType('resource')
  const bundles = resources.filter(r => new URL(r.name).pathname.startsWith('/assets/') &&
    /\.(js|css)$/.test(r.name) && r.decodedBodySize > 0)
  const api = resources.filter(r => new URL(r.name).pathname.startsWith('/api/v1/'))
  return {
    navigation_epoch_ms: performance.timeOrigin,
    ready_ms: Number(window.__d07Ready.toFixed(3)),
    assets: bundles.length,
    hits: bundles.filter(r => r.transferSize === 0).length,
    asset_bytes: bundles.reduce((sum, r) => sum + r.transferSize, 0),
    api_requests: api.length,
    api_hits: api.filter(r => r.transferSize === 0).length,
    fresh_workspace: api.some(r => new URL(r.name).pathname === '/api/v1/workspace' && r.transferSize > 0),
    fresh_graph: api.some(r => new URL(r.name).pathname === '/api/v1/knowledge/graph' && r.transferSize > 0),
    nodes: document.querySelectorAll('[aria-label="知识点列表"] button').length,
  }
}

async function measure(page, target, hot) {
  const started = performance.now()
  const left = () => Math.max(1, Math.ceil(timeout - (performance.now() - started)))
  const url = origin + '/' + target
  let fault
  page.on('request', r => {
    if (new URL(r.url()).origin !== origin) fault = 'nonlocal_request'
  })
  page.on('response', r => {
    if (r.status() >= 400) fault = 'http_' + r.status()
  })
  page.on('pageerror', () => { fault = 'page_error' })
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: left() })
    if (page.url() !== url) return { status: 'unexpected_navigation' }
    await page.waitForFunction(() => window.__d07Ready !== undefined, null, { timeout: left() })
    // Verify actionability without starting a timer, changing a topic, or adding an API call.
    await page.locator(selectors[target]).first().click({ trial: true, timeout: left() })
    const result = await page.evaluate(stats)
    if (result.assets < 2 || result.hits !== (hot ? result.assets : 0)) fault ??= 'cache_mismatch'
    if (result.api_hits || result.api_requests < 2 || !result.fresh_workspace) fault ??= 'missing_fresh_api'
    if (target === 'knowledge' && (!result.fresh_graph || result.nodes !== 1000)) fault ??= 'incomplete_graph'
    if (page.url() !== url) fault ??= 'unexpected_navigation'
    return { ...result, status: fault ?? 'ok' }
  } catch (error) {
    return { status: fault ?? (error.name === 'TimeoutError' ? 'timeout' : 'navigation_failed') }
  }
}

async function main() {
  if (process.env.SP_D07_BROWSER !== '1') throw new Error()
  const viewport = process.argv.includes('--narrow') ? { width: 390, height: 844 } : { width: 1440, height: 900 }
  // Routing with page.route/context.route would disable Chromium's HTTP cache.
  // Only the loopback server can resolve. Its CSP disallows cross-origin requests.
  const browser = await chromium.launch({
    channel: 'chrome', headless: true,
    args: ['--disable-background-networking', '--disable-sync', '--no-proxy-server',
      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
  })
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity })
  let context, page, target, hot
  try {
    send({ status: 'launched', chrome: browser.version(), node: process.version, viewport })
    for await (const line of input) {
      const message = JSON.parse(line)
      if (message.op === 'close') break
      if (message.op === 'prepare') {
        hot = message.cache === 'hot'
        if (!Object.hasOwn(selectors, message.target)) throw new Error()
        if (hot) {
          if (!context || target !== message.target || page) throw new Error()
        } else {
          await context?.close()
          target = message.target
          context = await browser.newContext({ viewport, serviceWorkers: 'block', acceptDownloads: false })
          await context.addCookies([{
            name: 'skillpath_test', value: message.token, url: origin, httpOnly: true, sameSite: 'Lax',
          }])
        }
        // Fresh document for both conditions. Only the paired warm run inherits the HTTP cache.
        page = await context.newPage()
        await page.addInitScript(observe, { selector: selectors[target], workspace: target === 'workspace' })
        send({ status: 'ready' })
      } else if (message.op === 'go' && page) {
        const result = await measure(page, target, hot)
        await page.close()
        page = undefined
        if (hot) {
          await context.close()
          context = undefined
        }
        send(result)
      } else throw new Error()
    }
  } finally {
    input.close()
    await browser.close()
  }
}

// Never relay exceptions, arguments, URLs, cookies or rendered content over the report pipe.
main().catch(() => {
  send({ status: 'driver_failed' })
  process.exitCode = 1
})
