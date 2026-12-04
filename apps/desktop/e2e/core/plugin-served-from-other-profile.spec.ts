import * as fs from 'node:fs'
import * as path from 'node:path'

import { _electron, expect, test } from '@playwright/test'

import { resolveElectronBinary } from '../electron-binary'

import { coreAppEnv, createCoreSandbox, DESKTOP_ROOT, REPO_ROOT, writeProviderHome } from './harness'
import { startScriptedProvider } from './provider'

// AC6 of t_f133e95a, in the real Desktop: the Kalshi desk on a chat whose profile does NOT enable the
// plugin must read a market from the profile that does and say whose it is. The 2026-12-01 defect was
// exactly this pane on solara's chat ("No open market in this read." + a 404 in desktop.log).
//
// Opt-in, because it reads the public Kalshi API (no key, but the network) and the plugin is a user
// plugin, not part of this checkout. Run it with:
//
//   HERMES_E2E_KALSHI=1 pnpm exec playwright test --config e2e/core/playwright.config.ts \
//     e2e/core/plugin-served-from-other-profile.spec.ts
//
// HERMES_E2E_KALSHI_PLUGIN points at the home holding the plugin (default: %LOCALAPPDATA%/hermes).
// Only inference is faked; markets, the snapshot and the strip are the real ones.
const PLUGIN_ID = 'kalshi_desk'
const PLUGIN_HOME = process.env.HERMES_E2E_KALSHI_PLUGIN ?? path.join(process.env.LOCALAPPDATA ?? '', 'hermes')

test.skip(process.env.HERMES_E2E_KALSHI !== '1', 'opt-in: reads the public Kalshi API')

test('a plugin pane on a chat whose profile lacks the plugin reads from the profile that has it, and says so', async () => {
  test.setTimeout(420_000)

  const halves = [
    { dir: path.join(PLUGIN_HOME, 'plugins', PLUGIN_ID), file: 'plugin.yaml' },
    { dir: path.join(PLUGIN_HOME, 'desktop-plugins', PLUGIN_ID), file: 'plugin.js' }
  ]

  for (const half of halves) {
    if (!fs.existsSync(path.join(half.dir, half.file))) {
      test.skip(true, `${half.dir} is not a ${PLUGIN_ID} half (set HERMES_E2E_KALSHI_PLUGIN)`)
    }
  }

  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('plugin-served')

  // The launch/default profile has the backend; the chat's profile (sabe) does not.
  writeProviderHome(sandbox.hermesHome, provider.url, `plugins:\n  enabled:\n    - ${PLUGIN_ID}\n`)
  writeProviderHome(path.join(sandbox.hermesHome, 'profiles', 'sabe'), provider.url)

  for (const half of [path.join('plugins', PLUGIN_ID), path.join('desktop-plugins', PLUGIN_ID)]) {
    fs.cpSync(path.join(PLUGIN_HOME, half), path.join(sandbox.hermesHome, half), { recursive: true })
  }

  const app = await _electron.launch({
    executablePath: resolveElectronBinary([DESKTOP_ROOT, REPO_ROOT]),
    args: [DESKTOP_ROOT, '--disable-gpu', '--no-sandbox'],
    env: coreAppEnv(sandbox, {
      APPDATA: path.join(sandbox.home, 'AppData', 'Roaming'),
      HERMES_DISABLE_LAZY_INSTALLS: '1',
      HERMES_INSTALL_STATE_DIR: path.join(sandbox.root, 'install-state'),
      LOCALAPPDATA: path.join(sandbox.home, 'AppData', 'Local'),
      USERPROFILE: sandbox.home
    }),
    cwd: DESKTOP_ROOT,
    recordVideo: { dir: test.info().outputPath('video'), size: { width: 1280, height: 860 } }
  })

  try {
    const page = await app.firstWindow()
    const pageErrors: string[] = []

    page.on('pageerror', error => pageErrors.push(String(error)))
    await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })

    // The desktop half is on (the reconcile turns it on once any profile has the backend);
    // say yes to it, the way the intro asks, and load the layout that places it.
    await page.evaluate(id => {
      const key = 'hermes.desktop.pluginDecisions.v2'
      localStorage.setItem(key, JSON.stringify({ ...JSON.parse(localStorage.getItem(key) || '{}'), [id]: true }))
    }, PLUGIN_ID)
    await page.reload({ waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })

    const noThanks = page.getByRole('button', { name: 'No thanks' })

    if (await noThanks.count()) {
      await noThanks.click()
    }

    // A chat whose profile does not serve the plugin.
    await page
      .getByRole('button', { name: 'Bots', exact: true })
      .or(page.getByRole('tab', { name: 'Bots', exact: true }))
      .first()
      .click()
    const row = page.locator('[data-slot="bots-roster"] [data-roster-key="local::sabe"]')

    await expect(row, 'the sabe profile is in the roster').toBeVisible({ timeout: 60_000 })
    await row.click()
    await expect(page.getByRole('tab', { exact: true, name: 'Sabe', selected: true })).toBeVisible({ timeout: 60_000 })

    // A fresh sandbox starts with the right sidebar closed; the desk lives there.
    const showSidebar = page.getByRole('button', { name: 'Show right sidebar' })

    if (await showSidebar.count()) {
      await showSidebar.click()
    }

    // The host strip says which profile answered for this chat.
    const banner = page.getByTestId(`plugin-served-banner-${PLUGIN_ID}`)

    await expect(banner, 'the pane says who serves it').toBeVisible({ timeout: 90_000 })
    await expect(banner).toHaveText(/Served from default/)

    // And the desk itself carries a real market, not the 2026-12-01 "no open market" 404 face.
    const market = page.locator('.kalshi-market-rows [data-ticker]').first()

    await expect(market, 'the desk shows a market').toBeVisible({ timeout: 120_000 })
    await expect(page.getByText(`Markets · KXBTC15M ·`, { exact: false }).first()).toBeVisible()
    await expect(page.getByText('No open market in this read.', { exact: true })).toHaveCount(0)

    // `HERMES_E2E_KALSHI_OUT` puts a copy outside Playwright's `test-results`, which the
    // next run wipes — the card's proof has to outlive the suite that produced it.
    const shot = test.info().outputPath('ac6-kalshi-served-from-default.png')

    await page.screenshot({ path: shot, timeout: 20_000 })

    const keep = process.env.HERMES_E2E_KALSHI_OUT

    if (keep) {
      fs.mkdirSync(keep, { recursive: true })
      fs.copyFileSync(shot, path.join(keep, 'ac6-kalshi-served-from-default.png'))
    }

    expect(pageErrors).toEqual([])
  } finally {
    await app.close().catch(() => undefined)
    await provider.close()
    sandbox.cleanup()
  }
})
