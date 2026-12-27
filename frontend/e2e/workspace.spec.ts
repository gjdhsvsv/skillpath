import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, name: 'learner' | 'planner') {
  const file = join(homedir(), '.skillpath', 'skillpath-demo-v01', name)
  await page.getByLabel('用户名').fill(name)
  await page.locator('#password').fill(readFileSync(file, 'utf8').trim())
  await page.locator('#password').press('Enter')
  await expect(page.getByRole('heading', { name: '我的工作台' })).toBeVisible()
}

test('空账号可从键盘登录，下载四组工作簿，退出后后退仍需登录', async ({ page }) => {
  await page.goto('/workspace')
  await expect(page).toHaveURL(/\/login$/)
  await page.getByLabel('用户名').fill('learner')
  await page.locator('#password').fill('wrong')
  await page.getByRole('button', { name: '显示密码' }).click()
  await expect(page.locator('#password')).toHaveAttribute('type', 'text')
  await page.getByRole('button', { name: '隐藏密码' }).click()
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('用户名或密码不正确')
  await login(page, 'learner')
  await expect(page.getByText('还没有学习目标')).toBeVisible()
  await page.reload()
  await expect(page.getByText('还没有学习目标')).toBeVisible()
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0])
  await page.getByRole('link', { name: '查看练习素材' }).click()
  const links = page.locator('a[download]')
  await expect(links).toHaveCount(4)
  for (const link of await links.all()) {
    const [file] = await Promise.all([page.waitForEvent('download'), link.click()])
    expect(file.suggestedFilename()).toMatch(/\.zip$/)
    expect(readFileSync(await file.path()).subarray(0, 4).toString('hex')).toBe('504b0304')
  }
  await expect(page.locator('body')).not.toContainText('235')
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(page).toHaveURL(/\/login$/)
  await page.goBack()
  await expect(page.getByLabel('用户名')).toBeVisible()
  await expect(page.locator('.account')).toHaveCount(0)
})

test('独立浏览器上下文各自持有会话，窄屏与刷新不串号', async ({ browser, page }) => {
  const narrow = await browser.newPage({ viewport: { width: 390, height: 844 } })
  try {
    await page.goto('/')
    await narrow.goto('http://127.0.0.1:5173/')
    await login(page, 'learner')
    await login(narrow, 'planner')
    await narrow.reload()
    await expect(narrow.getByText('读取表格')).toBeVisible()
    await expect(narrow.getByText('30 分钟')).toHaveCount(1)
    await expect(narrow.getByText('已完成 1 / 3')).toHaveCount(2)
    await expect(narrow.getByText('2 个目标共用')).toHaveCount(1)
    expect(await narrow.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
    await page.reload()
    await expect(page.getByText('还没有学习目标')).toBeVisible()
    await expect(page.getByText('读取表格')).toHaveCount(0)
    await narrow.getByRole('button', { name: '退出登录' }).click()
    await expect(narrow.getByLabel('用户名')).toBeVisible()
    await login(narrow, 'learner')
    await expect(narrow.getByText('读取表格')).toHaveCount(0)
    await expect(narrow.getByText('还没有学习目标')).toBeVisible()
    await narrow.getByRole('button', { name: '退出登录' }).click()
    await expect(narrow.getByLabel('用户名')).toBeVisible()
    await page.reload()
    await expect(page.getByText('还没有学习目标')).toBeVisible()
    await page.getByRole('button', { name: '退出登录' }).click()
    await expect(page.getByLabel('用户名')).toBeVisible()
  } finally {
    await narrow.close()
  }
})

test('同一浏览器退出与换号时，其余标签页不残留旧工作台', async ({ context, page }) => {
  await page.goto('/')
  await login(page, 'planner')
  const second = await context.newPage()
  await second.goto('/workspace')
  await expect(second.getByText('读取表格')).toBeVisible()
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(second.getByLabel('用户名')).toBeVisible()
  await login(page, 'learner')
  await expect(second.getByText('还没有学习目标')).toBeVisible()
  await expect(second.getByText('读取表格')).toHaveCount(0)
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(second.getByLabel('用户名')).toBeVisible()
})
