import { defineConfig } from '@playwright/test'

// One worker. A second hidden Desktop on Windows steals the single-instance lock.
export default defineConfig({
  testDir: '.',
  testMatch: 'kalshi-desk.spec.ts',
  timeout: 15 * 60_000,
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    screenshot: 'only-on-failure',
    trace: 'off',
  },
})
