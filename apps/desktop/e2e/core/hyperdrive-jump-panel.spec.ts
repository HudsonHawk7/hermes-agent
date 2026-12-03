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

const slot = (sha: null | string, subject: null | string, prepared: boolean, ran = false) => ({
  checks_ok: prepared,
  last_ran_sha: ran ? sha : null,
  prepared,
  prepared_at: prepared ? '2026-12-02T09:00:00Z' : null,
  sha,
  subject
})

const status = (over: Record<string, unknown>) => ({
  active: 'A',
  busy: false,
  history: [],
  last_failure: null,
  restart_pending: false,
  schema: 1,
  slots: { A: slot('aaa1111222233', 'running subject', true, true), B: slot(null, null, false) },
  step: null,
  upstream: { behind_count: 2, sha: 'ccc3333444455', subject: 'newer subject' },
  ...over
})

const FAKE_LAUNCHER = [
  '@echo off',
  String.raw`set "FAKE=%~dp0..\fake-jump"`,
  String.raw`if "%1 %2"=="jump status" (echo %* >> "%FAKE%\status-argv.txt" & type "%FAKE%\status.json" & exit /b 0)`,
  'if "%1 %2"=="jump prepare" (',
  String.raw`  echo %* > "%FAKE%\prepare-argv.txt"`,
  String.raw`  copy /y "%FAKE%\status-busy.json" "%FAKE%\status.json" >nul`,
  '  ping -n 7 127.0.0.1 >nul',
  String.raw`  copy /y "%FAKE%\status-ready.json" "%FAKE%\status.json" >nul`,
  '  exit /b 0',
  ')',
  String.raw`if "%1 %2"=="jump switch" (`,
  String.raw`  echo %* > "%FAKE%\switch-argv.txt"`,
  String.raw`  if exist "%FAKE%\accept.flag" (echo ACCEPTED& exit /b 0)`,
  '  echo REFUSED: cards are running 1>&2',
  '  exit /b 2',
  ')',
  'exit /b 1',
  ''
].join('\r\n')

test('Hermes updates panel: Get update ready, progress, then a refused and an accepted switch', async () => {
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
      status({
        slots: { A: slot('aaa1111222233', 'running subject', true, true), B: slot('ccc3333444455', 'newer subject', true) }
      })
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
    // A slotted install must not offer the in-place updater beside Hermes updates.
    await expect(page.getByText('Updates go through Hermes updates below.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Update now' })).toHaveCount(0)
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

    // The first status read (panel open) asked for a fetch; the polls after it did not.
    const statusArgv = fs
      .readFileSync(path.join(fake, 'status-argv.txt'), 'utf8')
      .trim()
      .split(/\r?\n/)
      .map(l => l.trim())

    expect(statusArgv[0]).toBe('jump status --json --fetch')
    expect(statusArgv.slice(1).every(l => l === 'jump status --json')).toBe(true)

    // The door ran the published launcher in place (no staged copy) with the contract argv.
    expect(fs.existsSync(path.join(sandbox.hermesHome, 'slots', '.jump', 'hermes-jump.cmd')), 'no helper copy').toBe(false)
    expect(fs.readFileSync(path.join(fake, 'prepare-argv.txt'), 'utf8').trim()).toBe('jump prepare --apply')

    // Prepare finishes; the poll sees the ready spare and enables Switch now.
    await expect(panel.getByRole('button', { name: 'Switch now' })).toBeEnabled({ timeout: 30_000 })
    await expect(panel.getByTestId('jump-spare')).toContainText('newer subject')
    await expect(panel.getByRole('button', { name: 'Get update ready' })).toBeDisabled()

    await page.screenshot({ path: test.info().outputPath('hermes-updates-panel.png') })

    // A refused switch: the CLI says REFUSED and exits 2. The reason is shown verbatim and Desktop stays open.
    // process.pid of Electron's main process (the launched wrapper's pid can differ).
    const electronPid = await app.evaluate(() => process.pid)
    const switchNow = panel.getByRole('button', { name: 'Switch now' })

    await switchNow.click()
    await page.getByRole('button', { name: 'Close and switch' }).click()
    await expect(panel.getByRole('alert')).toHaveText('Not started: cards are running')
    expect(await app.evaluate(() => process.pid), 'Desktop stayed open after a refusal').toBe(electronPid)

    // An accepted switch: ACCEPTED on stdout, then Desktop quits. The CLI is told which pid to wait for.
    fs.writeFileSync(path.join(fake, 'accept.flag'), '')

    const closed = new Promise<void>(resolve => app.once('close', () => resolve()))

    await switchNow.click()
    await page.getByRole('button', { name: 'Close and switch' }).click()
    await closed

    expect(fs.readFileSync(path.join(fake, 'switch-argv.txt'), 'utf8').trim()).toBe(
      `jump switch --apply --relaunch-desktop --desktop-pid ${electronPid}`
    )
  } finally {
    await app.close().catch(() => undefined)
    await provider.close()
    sandbox.cleanup()
  }
})
