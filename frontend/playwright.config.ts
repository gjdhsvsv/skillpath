import { defineConfig } from '@playwright/test'

const acceptance = process.env.SP_BROWSER_TEST === '1'
if ((process.env.SP_BROWSER_TEST !== undefined && !acceptance) ||
    acceptance !== Boolean(process.env.SP_BROWSER_USERS)) {
  throw new Error('浏览器验收环境不完整，请从 backend/tests/browser_run.py 启动。')
}

export default defineConfig({
  testDir: acceptance ? './acceptance' : './e2e',
  ...(acceptance ? { outputDir: './.phase2qa/acceptance', preserveOutput: 'never' as const } : {}),
  workers: 1,
  use: {
    baseURL: acceptance ? 'http://127.0.0.1:5175' : 'http://127.0.0.1:5173',
    channel: 'chrome',
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
})
