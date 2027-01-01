import { randomUUID } from 'node:crypto'
import { expect, test, type Locator, type Page } from '@playwright/test'
import type { Activity } from '../src/study'

export const home = (page: Page) => page.getByRole('main').getByRole('region', { name: '学习首页', exact: true })
export const currentStudy = (page: Page) => page.getByRole('main').getByRole('region', { name: '当前学习', exact: true })
export const mainNav = (page: Page) => page.getByRole('navigation', { name: '主导航', exact: true })

export async function navigate(page: Page, name: string, action: 'click' | 'tap' = 'click') {
  const drawer = (page.viewportSize()?.width ?? 1024) < 768
  const activate = (target: Locator) => target[action]()
  if (drawer) await activate(page.getByRole('button', { name: '打开导航', exact: true }))
  const nav = mainNav(page)
  await activate(nav.getByRole('link', { name, exact: true }))
  if (drawer) await expect(nav).toHaveCount(0)
}

export async function openRecords(page: Page) {
  await navigate(page, '学习档案')
  await expect(page).toHaveURL('/profile')
  const archive = page.getByRole('navigation', { name: '学习档案入口', exact: true })
  await archive.getByRole('link', { name: '学习记录', exact: true }).click()
  await expect(page).toHaveURL('/records')
}

export const menu = (page: Page) => page.getByLabel('学习与账号菜单', { exact: true }).filter({ visible: true })
export const openMenu = (page: Page) => page.locator('details.personal[open]').filter({ has: menu(page) })

export async function visit(page: Page, name: string) {
  await menu(page).click()
  await openMenu(page).getByRole('link', { name, exact: true }).click()
  await expect(openMenu(page)).toHaveCount(0)
}

export async function signOut(page: Page) {
  await menu(page).click()
  await openMenu(page).getByRole('button', { name: '退出登录', exact: true }).click()
}

const origin = 'http://127.0.0.1:5175'
const recommendations = origin + '/api/v1/recommendations'
type Fragments = { items: Activity[]; gaps: string[] }

export async function webFragments(page: Page, minutes: number): Promise<Fragments> {
  const panel = home(page).getByRole('complementary', { name: '碎片学习', exact: true })
  const button = (name: string) => panel.getByRole('button', { name, exact: true })
  const preset = [5, 15, 30].includes(minutes)
  if (!preset) {
    await button('自定义').click()
    await panel.getByRole('spinbutton', { name: '自定义分钟', exact: true }).fill(String(minutes))
  }
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === recommendations && r.request().method() === 'POST'),
    button(preset ? minutes + ' 分钟' : '查看推荐').click(),
  ])
  expect(response.status()).toBe(200)
  const request = response.request()
  expect(request.headers()['x-csrf-token']).toBeTruthy()
  expect(request.headers()['idempotency-key']).toBeTruthy()
  expect(request.postDataJSON()).toMatchObject({ scene: 'fragment', device: 'computer', available_min: minutes })
  await expect(page.getByRole('button', { name: /手机/ })).toHaveCount(0)
  return (await response.json()).data
}

export function restrictedFragments(page: Page, minutes: number): Promise<Fragments> {
  return test.step('接口回归 · 同一登录会话直接查询 phone 设备限制', async () => {
    const session = await page.request.get(origin + '/api/v1/auth/session', { maxRedirects: 0 })
    expect(session.status()).toBe(200)
    const { csrf_token } = (await session.json()).data
    const response = await page.request.post(recommendations, {
      headers: { Origin: origin, 'X-CSRF-Token': csrf_token, 'Idempotency-Key': randomUUID() },
      data: { scene: 'fragment', device: 'phone', available_min: minutes },
      maxRedirects: 0,
    })
    expect(response.status()).toBe(200)
    return (await response.json()).data
  })
}

// These scenarios only have device-independent steps or reviews within the time limit.
export async function sharedFragments(page: Page, minutes: number) {
  const limited = await restrictedFragments(page, minutes)
  const web = await webFragments(page, minutes)
  expect(limited.items).toEqual(web.items)
  if (!limited.items.length) expect(limited.gaps.length).toBeGreaterThan(0)
  return web
}
