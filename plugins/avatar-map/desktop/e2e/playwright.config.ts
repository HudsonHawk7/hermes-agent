import { defineConfig } from '@playwright/test'

/** One real Desktop + her model. No retries: a retry would hide a miss. */
export default defineConfig({
  testDir: '.',
  testMatch: 'call-live-demo.spec.ts',
  timeout: 40 * 60_000,
  expect: { timeout: 60_000 },
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
})
