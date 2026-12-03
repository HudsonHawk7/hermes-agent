/**
 * Hyperdrive Jump panel (card J2): Settings > About shows the Hermes updates panel, and Get update ready
 * drives the REAL main-process door (IPC -> staged helper copy under slots\.jump -> spawn).
 *
 * Real Electron + real `hermes serve`; only the LLM and the `hermes jump` CLI are faked. J1's CLI is not
 * built here, so `bin\hermes.cmd` in the sandbox home is a fixture that answers `jump status --json` from a
 * file and, on `jump prepare`, records its argv and walks the status file busy -> ready. This proves the
 * Desktop half (panel, door, detached hidden spawn from outside the slots), not the CLI.
 */

import * as fs from 'node:fs'
import * as path from 'node:path'

import { expect, test } from '@playwright/test'

import { composer, coreAppEnv, createCoreSandbox, launchCoreApp, writeProviderHome } from './harness'
import { startScriptedProvider } from './provider'

const slot = (sha: null | string, subject: null | string, prepared: boolean) => ({
  checks_ok: prepared,
  prepared,
  prepared_at: prepared ? '2026-12-02T09:00:00Z' : null,
  sha,
  subject
})

const status = (over: Record<string, unknown>) => ({
  active: 'A',
  busy: false,
  history: [],
  restart_pending: false,
  slots: { A: slot('aaa1111222233', 'running subject', true), B: slot(null, null, false) },
  step: null,
  upstream: { behind_count: 2, sha: 'ccc3333444455', subject: 'newer subject' },
  ...over
})

const FAKE_LAUNCHER = [
  '@echo off',
  String.raw`set "FAKE=%~dp0..\..\fake-jump"`,
  String.raw`if "%1 %2"=="jump status" (type "%FAKE%\status.json" & exit /b 0)`,
  'if "%1 %2"=="jump prepare" (',
  String.raw`  echo %* > "%FAKE%\prepare-argv.txt"`,
  String.raw`  copy /y "%FAKE%\status-busy.json" "%FAKE%\status.json" >nul`,
  '  ping -n 7 127.0.0.1 >nul',
  String.raw`  copy /y "%FAKE%\status-ready.json" "%FAKE%\status.json" >nul`,
  '  exit /b 0',
  ')',
  'exit /b 1',
  ''
].join('\r\n')

test('Hermes updates panel: status, Get update ready, progress, then Switch now becomes available', async () => {
  // A cold sandbox gateway can take most of 180 s to attach; the test needs that plus the prepare walk.
  test.setTimeout(360_000)
  test.skip(process.platform !== 'win32', 'the staged helper is a Windows .cmd launcher')

  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('jump-panel')
  writeProviderHome(sandbox.hermesHome, provider.url)

  const fake = path.join(sandbox.hermesHome, 'fake-jump')
  fs.mkdirSync(fake, { recursive: true })
  fs.mkdirSync(path.join(sandbox.hermesHome, 'bin'), { recursive: true })
  fs.mkdirSync(path.join(sandbox.hermesHome, 'slots'), { recursive: true })
  fs.writeFileSync(path.join(sandbox.hermesHome, 'slots', 'state.json'), '{}')
  fs.writeFileSync(path.join(sandbox.hermesHome, 'bin', 'hermes.cmd'), FAKE_LAUNCHER)
  fs.writeFileSync(path.join(fake, 'status.json'), JSON.stringify(status({})))
  fs.writeFileSync(path.join(fake, 'status-busy.json'), JSON.stringify(status({ busy: true, step: 'Building Desktop' })))

  fs.writeFileSync(
    path.join(fake, 'status-ready.json'),
    JSON.stringify(
      status({ slots: { A: slot('aaa1111222233', 'running subject', true), B: slot('ccc3333444455', 'newer subject', true) } })
    )
  )

  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))

  try {
    // waitForInteractive also polls BrowserWindow.isVisible(), which a hidden agent run never satisfies.
    await expect(composer(page)).toBeVisible({ timeout: 180_000 })
    await page.evaluate(() => {
      window.location.hash = '#/settings?tab=about'
    })

    const panel = page.getByTestId('hyperdrive-jump-panel')

    await expect(panel.getByTestId('jump-running')).toContainText('running subject')
    await expect(panel.getByTestId('jump-spare')).toHaveText('Empty')
    await expect(panel.getByRole('button', { name: 'Get update ready' })).toBeEnabled()
    await expect(panel.getByRole('button', { name: 'Switch now' })).toBeDisabled()
    await expect(panel.getByRole('button', { name: 'Go back' })).toBeDisabled()

    // The full-window connecting overlay covers the page until the gateway attaches; a click needs it gone.
    await expect(page.locator('div.fixed.inset-0[class*="z-(--z-connecting)"]')).toHaveCount(0, { timeout: 180_000 })

    await panel.getByRole('button', { name: 'Get update ready' }).click()

    // Progress: the CLI is running (status busy), the 2 s poll shows its step, nothing else is clickable.
    await expect(panel.getByTestId('jump-step')).toContainText('Building Desktop')
    await expect(panel.getByRole('button', { name: 'Get update ready' })).toBeDisabled()
    await expect(panel.getByRole('button', { name: 'Switch now' })).toBeDisabled()

    // The door spawned the staged helper copy with the contract argv.
    const helper = path.join(sandbox.hermesHome, 'slots', '.jump', 'hermes-jump.cmd')

    expect(fs.existsSync(helper), 'helper staged under slots/.jump, outside both slots').toBe(true)
    expect(fs.readFileSync(path.join(fake, 'prepare-argv.txt'), 'utf8').trim()).toBe('jump prepare --apply')

    // Prepare finishes; the poll sees the ready spare and enables Switch now.
    await expect(panel.getByRole('button', { name: 'Switch now' })).toBeEnabled({ timeout: 30_000 })
    await expect(panel.getByTestId('jump-spare')).toContainText('newer subject')
    await expect(panel.getByRole('button', { name: 'Get update ready' })).toBeDisabled()

    await page.screenshot({ path: test.info().outputPath('hermes-updates-panel.png') })
  } finally {
    await app.close().catch(() => undefined)
    await provider.close()
    sandbox.cleanup()
  }
})
