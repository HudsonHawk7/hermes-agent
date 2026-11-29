/**
 * Kalshi desk pane proof (Probe). Boots the REAL apps/desktop/dist through the
 * COMMITTED e2e fixtures (apps/desktop/e2e/fixtures.ts: createSandbox +
 * launchDesktop + waitForAppReady), seeds a kalshi_desk bundle into the
 * sandbox's desktop-plugins folder and drives the pane's own tabs.
 *
 * Provenance: this is the spec that produced the Force_2.1 PR 288 receipts
 * (run 13, `1 passed (6.0m)`) at Force_2.1 head 53557121. It used to sit
 * untracked inside the live install; it now lives here. Only the two path
 * defaults changed for the commit: the bundle comes from KALSHI_PLUGIN
 * (required, no box-specific default) and the evidence dir defaults to a temp
 * folder instead of a fixed S:\ proof path.
 *
 * The bundle under test is Force_2.1 Tools/hermes-force-media/kalshi/desktop/plugin.js
 * from whatever checkout you are proving. Nothing about the plugin id, the tab
 * labels or the empty-state text beyond what the desk itself renders.
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { expect, test, type Page } from '@playwright/test'

import { buildAppEnv, closeDesktopApp, createSandbox, launchDesktop, waitForAppReady, type Sandbox } from './fixtures'
import { writeEnvFile, writeMockProviderConfig } from '../../../tests-js/scripts/mock-provider-config'
import { startMockServer } from '../../../tests-js/scripts/mock-server'

const NL = String.fromCharCode(10)

const PLUGIN = process.env.KALSHI_PLUGIN || ''
const OUT = process.env.KALSHI_PROOF_DIR || path.join(os.tmpdir(), 'kalshi-desk-proof')

function lines(text: string): string[] {
  return text.split(/\r?\n/)
}

/** Keep the boot evidence on disk before the sandbox is cleaned up. */
async function preserveBootEvidence(page: Page, sandbox: Sandbox): Promise<void> {
  fs.mkdirSync(OUT, { recursive: true })

  const pluginRoot = path.join(sandbox.hermesHome, 'desktop-plugins')
  let rootContents = '(no desktop-plugins dir)'

  try {
    rootContents = fs.readdirSync(pluginRoot).join(', ') || '(empty)'
  } catch {
    /* keep the marker */
  }

  const logDir = path.join(sandbox.hermesHome, 'logs')
  const logFiles = (fs.existsSync(logDir) ? fs.readdirSync(logDir) : [])
    .map(name => ({ name, file: path.join(logDir, name) }))
    .filter(entry => {
      try {
        return fs.statSync(entry.file).isFile()
      } catch {
        return false
      }
    })

  const picked = logFiles.map(({ name, file }) => {
    const text = fs.readFileSync(file, 'utf8')
    const hit = lines(text).filter(line => /kalshi|HermesPlugin|plugin/i.test(line))

    return `--- ${name} (${hit.length} plugin lines of ${lines(text).length})${NL}${hit.slice(-40).join(NL)}`
  })

  fs.writeFileSync(
    path.join(OUT, 'kalshi-boot-diag.txt'),
    [
      `plugin: ${PLUGIN}`,
      `plugin dir: ${pluginRoot}`,
      `plugin root contents: ${rootContents}`,
      `log dir files: ${logFiles.map(entry => entry.name).join(', ') || '(none)'}`,
      ...picked,
    ].join(NL)
  )

  for (const name of ['desktop.log', 'gateway.log', 'gateway-stdio.log']) {
    const file = path.join(logDir, name)

    if (fs.existsSync(file)) {
      fs.copyFileSync(file, path.join(OUT, `kalshi-${name}`))
    }
  }

  await page.screenshot({ path: path.join(OUT, 'kalshi-last-frame.png') }).catch(() => undefined)
}

test('kalshi desk loads as a HermesPlugin and its pane takes a box', async () => {
  test.setTimeout(18 * 60_000)

  // Fail loud with remediation: there is no default bundle on purpose.
  expect(
    PLUGIN,
    'set KALSHI_PLUGIN to the Force_2.1 checkout path of Tools/hermes-force-media/kalshi/desktop/plugin.js'
  ).not.toBe('')
  expect(fs.existsSync(PLUGIN), `plugin bundle missing: ${PLUGIN}`).toBe(true)

  const mock = await startMockServer()
  const sandbox = createSandbox('kalshi-desk')

  writeMockProviderConfig(sandbox.hermesHome, mock.url)
  writeEnvFile(sandbox.hermesHome, 'e2e-mock-key', mock.url)

  // The disk door the runtime loader watches: <HERMES_HOME>/desktop-plugins/<id>/plugin.js
  const pluginDir = path.join(sandbox.hermesHome, 'desktop-plugins', 'kalshi_desk')

  fs.mkdirSync(pluginDir, { recursive: true })
  fs.copyFileSync(PLUGIN, path.join(pluginDir, 'plugin.js'))

  const { app, page } = await launchDesktop(buildAppEnv(sandbox))
  const fixture = { app, page, mock, mockUrl: mock.url, sandbox }
  const consoleLines: string[] = []
  const rendererPluginRequests: string[] = []

  page.on('console', message => consoleLines.push(`${message.type()}: ${message.text()}`))
  // A relative fetch('/api/plugins/...') from the renderer shows up here.
  // ctx.rest goes over the host door, so this list must stay empty.
  page.on('request', request => {
    if (request.url().includes('/api/plugins/kalshi_desk')) {
      rendererPluginRequests.push(`${request.method()} ${request.url()}`)
    }
  })

  const notes: string[] = []

  try {
    // The sandbox backend can miss the renderer's 15 s connect window and park
    // the shell on "Hermes couldn't start". Reload and retry up to 3 times.
    let ready = false

    for (let attempt = 1; attempt <= 3 && !ready; attempt += 1) {
      try {
        await waitForAppReady(fixture, 200_000)
        ready = true
        notes.push(`app ready on attempt ${attempt}`)
      } catch (error) {
        const body = await page.innerText('body').catch(() => '')
        notes.push(`attempt ${attempt} not ready: ${/couldn't start|Timed out connecting/i.test(body) ? 'connect error' : 'predicate'}`)

        if (attempt === 3) {
          throw error
        }

        await page.reload().catch(() => undefined)
        await page.waitForTimeout(10_000)
      }
    }

    fs.mkdirSync(OUT, { recursive: true })

    // The desk docks to the right rail, which boots collapsed in this sandbox.
    // Reveal it the way a user does: the titlebar's right-sidebar toggle.
    const showRail = page.getByRole('button', { name: /Show right sidebar/i }).first()

    if (await showRail.isVisible().catch(() => false)) {
      await showRail.click().catch(() => undefined)
      notes.push('clicked Show right sidebar')
    } else {
      notes.push('Show right sidebar toggle not visible')
    }

    await page.waitForTimeout(1_500)

    // The desk registers itself as a right-docked pane; no tab strip entry is
    // created for registered panes, so the pane's own nav is the anchor.
    const markets = page.getByRole('button', { name: 'Markets', exact: true })
    const research = page.getByRole('button', { name: 'Research', exact: true })

    await expect(markets, 'kalshi desk pane never rendered (plugin did not register)').toBeVisible({ timeout: 120_000 })
    await page.screenshot({ path: path.join(OUT, 'kalshi-pane-open.png') })

    const emptyMarkets = page.getByText('No open market in this read.')
    await expect(emptyMarkets).toBeVisible({ timeout: 30_000 })

    const paneBox = await markets.boundingBox()
    const navLabels = await page
      .locator('[data-pane-host], aside')
      .evaluateAll(nodes => nodes.map(node => (node as HTMLElement).innerText.replace(/\s+/g, ' ').slice(0, 120)))

    expect(paneBox && paneBox.width > 0 && paneBox.height > 0, 'pane nav has no box').toBeTruthy()
    notes.push(`pane nav box: ${paneBox ? `${Math.round(paneBox.width)}x${Math.round(paneBox.height)}` : 'none'}`)
    notes.push(`host labels: ${JSON.stringify(navLabels)}`)

    // Happy path: Markets -> Research -> Markets.
    await research.click()
    await expect(research).toHaveAttribute('aria-current', 'page', { timeout: 20_000 })
    await expect(page.getByText('No older bars.')).toBeVisible({ timeout: 20_000 })
    notes.push('Research: nav + empty state OK')
    await page.screenshot({ path: path.join(OUT, 'kalshi-pane-research.png') })

    await markets.click()
    await expect(markets).toHaveAttribute('aria-current', 'page', { timeout: 20_000 })
    await expect(research).not.toHaveAttribute('aria-current', 'page')
    await expect(emptyMarkets).toBeVisible()
    notes.push('Markets: nav back + empty state OK')

    const kalshiConsoleErrors = consoleLines.filter(line => /kalshi|plugin/i.test(line))

    notes.push(`console lines mentioning kalshi/plugin: ${kalshiConsoleErrors.length}`)
    notes.push(...kalshiConsoleErrors.slice(0, 10))

    const desktopLog = path.join(sandbox.hermesHome, 'logs', 'desktop.log')
    const logText = fs.existsSync(desktopLog) ? fs.readFileSync(desktopLog, 'utf8') : ''
    const loadFailure = lines(logText).filter(line => /has no valid default HermesPlugin export|failed to load/i.test(line))

    const receipt = [
      `plugin: ${PLUGIN}`,
      `sandbox: ${sandbox.root}`,
      'pane registered and rendered: yes',
      `pane nav box: ${paneBox ? `${Math.round(paneBox.width)}x${Math.round(paneBox.height)}` : 'none'}`,
      'tab switch Markets -> Research -> Markets: yes',
      `renderer /api/plugins/kalshi_desk requests: ${rendererPluginRequests.length ? rendererPluginRequests.join('; ') : '0 (host door)'}`,
      `desktop.log plugin load failures: ${loadFailure.length ? loadFailure.join(' | ') : '0'}`,
      `desktop.log lines: ${lines(logText).length}`,
    ].join(NL)

    fs.writeFileSync(path.join(OUT, 'kalshi-pane-harness.txt'), receipt)
    fs.writeFileSync(path.join(OUT, 'kalshi-notes.txt'), notes.join(NL))
    // eslint-disable-next-line no-console
    console.log(`[kalshi-proof]${NL}${receipt}`)

    expect(loadFailure, 'desktop.log names a plugin load failure').toHaveLength(0)
    expect(rendererPluginRequests, 'renderer fetched the plugin route directly').toHaveLength(0)
  } finally {
    await preserveBootEvidence(page, sandbox).catch(error => {
      fs.mkdirSync(OUT, { recursive: true })
      fs.writeFileSync(path.join(OUT, 'kalshi-preserve-error.txt'), String(error))
    })
    await closeDesktopApp(app, { hermesHome: sandbox.hermesHome, userDataDir: sandbox.userDataDir }).catch(() => undefined)
    await mock.close().catch(() => undefined)
    sandbox.cleanup()
  }
})
