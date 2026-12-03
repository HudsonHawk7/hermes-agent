import { defineConfig } from '@playwright/test'

/** One real Desktop on an isolated home, the model scripted, no GPU. No retries: a retry would hide a miss. */
export default defineConfig({
  testDir: '.',
  testMatch: 'call-follows-owner.spec.ts',
  timeout: 15 * 60_000,
  expect: { timeout: 60_000 },
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  outputDir: process.env.CALL_OWNER_OUT ? `${process.env.CALL_OWNER_OUT}/playwright` : 'test-results',
  use: {
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
})
