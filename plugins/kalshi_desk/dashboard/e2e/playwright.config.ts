import path from 'node:path'
import { defineConfig } from '@playwright/test'

// One worker: the spec starts one dashboard server and walks one phone session through it in order.
// Output goes to the proof folder: the dashboard serves .png files from a plugin's dashboard/ folder to anyone
// (hermes_cli/web_routers/dashboard_ui.py _PLUGIN_ASSET_CONTENT_TYPES), so no picture is kept under it.
const PROOF = process.env.KALSHI_PHONE_PROOF_DIR
if (!PROOF) throw new Error('KALSHI_PHONE_PROOF_DIR is required (run-kalshi-phone.sh sets it)')

export default defineConfig({
  testDir: '.',
  testMatch: 'kalshi-phone.spec.ts',
  outputDir: path.join(PROOF, 'test-results'),
  timeout: 10 * 60_000,
  retries: 0,
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    screenshot: 'only-on-failure',
    trace: 'off',
  },
})
