/**
 * Kalshi desk pane proof, through Desktop's own harness (apps/desktop/e2e/core/harness.ts) on an isolated
 * HERMES_HOME with the kalshi backend plugin installed in its deployed shape. Not a hand-made Electron launcher,
 * never the live install tree, never a live profile, nothing sent to Kalshi.
 *
 * Run it with run-kalshi-desk.sh, which sets:
 *   HERMES_DESKTOP_ROOT  apps/desktop of a NON-live hermes-agent checkout with dist/ built (required)
 *   HERMES_E2E_PYTHON    the gateway interpreter (the live Desktop's pm environment, an interpreter only)
 *   KALSHI_PROOF_WT      the Force_2.1 checkout whose kalshi package is under test
 *   KALSHI_PROOF_DIR     receipts folder
 *
 * What it proves (t_e20f8100 slices a + b): the desk draws Sabé's mockup on the host's theme at the dock and at
 * full width (the zone sash dragged past the two-column breakpoint); a real market row selects into the contract
 * card; with every paper setting NULL the Paper desk shows the red NULL line AND the desk's own settings door;
 * "Turn on paper trading" writes the named settings through Hermes's config writer into the sandbox's config.yaml
 * (ledger under the profile home, cash, max contracts, the fee rate from the schedule) and the book comes up on,
 * after fees; one paper buy at the live ask plus two cents books at the ask it hits with its fee; Close sells it
 * at the live bid and realizes the P&L; Opening limits and the locked Real ticket draw.
 */
import { execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { _electron, test, expect, type ElectronApplication, type Page } from '@playwright/test'

const BUNDLE_BLOB = 'b67c1a345cbe8e6adb1d9abc31566b98057b886d'
const PLUGIN_ID = 'kalshi_desk'
const DESKTOP = process.env.HERMES_DESKTOP_ROOT || ''
const WT = process.env.KALSHI_PROOF_WT || path.resolve(__dirname, '..', '..', '..', '..', '..')
const MEDIA = path.join(WT, 'Tools', 'hermes-force-media')
const BUNDLE = path.join(MEDIA, 'kalshi', 'desktop', 'plugin.js')
const PROOF = process.env.KALSHI_PROOF_DIR || path.join('S:/ForceProof/no-wi/t_e20f8100', process.env.KALSHI_LEG || 'head')
const HELPER_PYTHON = process.env.HERMES_E2E_PYTHON || ''
const RESEARCH = 'No older bars.'
const NULL_LINE = 'kalshi.paper_cash_usd is NULL. Paper desk is off.'

process.env.HERMES_DESKTOP_E2E_HIDDEN = process.env.HERMES_DESKTOP_E2E_HIDDEN || '1'

function liveTree(): string {
  const local = process.env.LOCALAPPDATA || path.join(process.env.USERPROFILE || '', 'AppData', 'Local')
  return path.resolve(local, 'hermes', 'hermes-agent').toLowerCase()
}

async function loadHarness() {
  const href = pathToFileURL(path.join(DESKTOP, 'e2e/core/harness.ts')).href
  return import(href)
}

function bundleBlob(): string {
  // the blob of the file under test; equal to HEAD's once it is committed unchanged
  return execFileSync('git', ['-C', WT, 'hash-object', BUNDLE], { encoding: 'utf8' }).trim()
}

function runPy(script: string, args: string[]): string {
  const result = spawnSync(HELPER_PYTHON, ['-B', script, ...args], { encoding: 'utf8' })
  if (result.status !== 0) {
    throw new Error(`${path.basename(script)} failed status=${result.status} stderr=${result.stderr} stdout=${result.stdout}`)
  }
  return (result.stdout || '').trim()
}

function quoteLogs(hermesHome: string): string {
  const logs = path.join(hermesHome, 'logs')
  const names = ['desktop.log', 'gateway.log', 'gateway-stdio.log']
  const chunks: string[] = []
  for (const name of names) {
    const file = path.join(logs, name)
    if (!fs.existsSync(file)) {
      chunks.push(`--- ${name}: missing ---`)
      continue
    }
    const lines = fs.readFileSync(file, 'utf8').split(/\r?\n/)
    const hit = lines.filter(line =>
      /update_paused|update in progress|no update marker|Desktop boot failed|kalshi|HermesPlugin|Plugin not found/i.test(line))
    chunks.push(`--- ${name} (${lines.length} lines, ${hit.length} quoted) ---`)
    chunks.push((hit.length ? hit : lines.slice(-30)).join('\n'))
  }
  return chunks.join('\n')
}

function kalshiBlock(configYaml: string): string {
  const lines = configYaml.split(/\r?\n/)
  const start = lines.findIndex(line => /^kalshi:\s*$/.test(line))
  if (start < 0) return ''
  const block = [lines[start]]
  for (const line of lines.slice(start + 1)) {
    if (/^\S/.test(line)) break
    block.push(line)
  }
  return block.join('\n')
}

// The live KXBTC15M window near its close can have no offer on either side (yes 0¢ / no 100¢); the desk then
// says "no ask" and keeps the fill button off. The proof waits for a tradable side, switching the ticket to NO
// when YES has none and re-reading the desk every 20 s for up to 7 minutes (a new window opens every 15).
async function tradableLimit(page: Page, ticket: ReturnType<Page['locator']>, tabs: ReturnType<Page['locator']>, proof: Record<string, unknown>): Promise<number> {
  const limitInput = ticket.locator('input').nth(1)
  const side = ticket.locator('select')
  const research = tabs.getByRole('button', { name: 'Research', exact: true })
  const paper = tabs.getByRole('button', { name: 'Paper desk', exact: true })
  const started = Date.now()
  let tries = 0
  while (Date.now() - started < 7 * 60_000) {
    for (const wanted of ['yes', 'no']) {
      await side.selectOption(wanted)
      await page.waitForTimeout(150)
      const value = Number(await limitInput.inputValue())
      if (value >= 1 && value <= 99) {
        proof.tradable = { side: wanted, ask: value, tries, waitedMs: Date.now() - started }
        return value
      }
    }
    await expect(page.locator('.kalshi-no-ask')).toBeVisible()
    await expect(ticket.getByRole('button', { name: 'Add paper fill' })).toBeDisabled()
    if (tries === 0) await shot(page, 'b-dock-04b-no-ask.png')
    tries += 1
    await page.waitForTimeout(20_000)
    await research.click()
    await page.getByRole('button', { name: 'Refresh read' }).click()
    await page.waitForTimeout(1_500)
    await paper.click()
    await expect(ticket).toBeVisible({ timeout: 30_000 })
  }
  throw new Error('no side of the live window had an ask for 7 minutes')
}

async function shot(page: Page, name: string) {
  // The window is launched with Playwright's video recorder on, which keeps a hidden Electron window painting;
  // without it a capture hangs after "fonts loaded". A missed shot is said, and must not fail the assertions.
  await page.screenshot({ path: path.join(PROOF, name), timeout: 20_000 })
    .catch((err) => console.log(`shot ${name} skipped`, err instanceof Error ? err.message : String(err)))
}

test('kalshi desk: tabs switch, and the GM turns paper trading on from the desk itself', async () => {
  expect(DESKTOP, 'HERMES_DESKTOP_ROOT is required (a non-live hermes-agent apps/desktop with dist/)').not.toBe('')
  expect(path.resolve(DESKTOP).toLowerCase().startsWith(liveTree()), 'never from the live install tree').toBe(false)
  expect(HELPER_PYTHON, 'HERMES_E2E_PYTHON is required').not.toBe('')
  const blob = bundleBlob()
  expect(blob, 'Kalshi bundle moved: rebuild with node build.mjs and pin the new blob').toBe(BUNDLE_BLOB)
  expect(fs.existsSync(BUNDLE), BUNDLE).toBe(true)
  fs.mkdirSync(PROOF, { recursive: true })

  const harness = await loadHarness()
  const providerMod = await import(pathToFileURL(path.join(DESKTOP, 'e2e/core/provider.ts')).href)
  const sandbox = harness.createCoreSandbox('kalshi-desk')
  const provider = await providerMod.startScriptedProvider()
  const proof: Record<string, unknown> = {
    head: execFileSync('git', ['-C', WT, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    bundleBlob: blob,
    startedAt: new Date().toISOString(),
    steps: [] as string[],
  }
  const steps = proof.steps as string[]
  const videoDir = path.join(PROOF, 'video')
  let app: ElectronApplication | null = null
  try {
    fs.rmSync(videoDir, { recursive: true, force: true })
    // the backend plugin in its deployed shape, under the sandbox home only
    runPy(path.join(__dirname, 'install-plugin.py'), [MEDIA, 'kalshi', path.join(sandbox.hermesHome, 'plugins', PLUGIN_ID)])
    const pluginDir = path.join(sandbox.hermesHome, 'desktop-plugins', PLUGIN_ID)
    fs.mkdirSync(pluginDir, { recursive: true })
    fs.copyFileSync(BUNDLE, path.join(pluginDir, 'plugin.js'))
    harness.writeProviderHome(
      sandbox.hermesHome,
      provider.url,
      `nous:\n  guest: false\nonboarding:\n  run: false\nplugins:\n  enabled:\n    - ${PLUGIN_ID}\n`,
    )
    process.env.USERPROFILE = sandbox.home
    // the harness's own launch (its env, binary, args and cwd) plus Playwright's video recorder, which keeps the
    // hidden window painting so the screenshots below return; the video is a receipt too
    const electronBinary = await import(pathToFileURL(path.join(DESKTOP, 'e2e/electron-binary.ts')).href)
    const env = harness.coreAppEnv(sandbox, {
      HERMES_DESKTOP_PYTHON: HELPER_PYTHON,
      HERMES_DESKTOP_ISOLATED_BACKEND: '1',
    })
    app = await _electron.launch({
      executablePath: electronBinary.resolveElectronBinary([DESKTOP, harness.REPO_ROOT]),
      args: [DESKTOP, '--disable-gpu', '--no-sandbox'],
      env,
      cwd: DESKTOP,
      recordVideo: { dir: videoDir, size: { width: 1600, height: 1000 } },
    })
    const page: Page = await app.firstWindow()
    const consoleLines: string[] = []
    page.on('console', (msg) => {
      const text = msg.text()
      if (/kalshi|plugin|HermesPlugin|update_paused|error/i.test(text)) {
        consoleLines.push(`${msg.type()} ${text.slice(0, 400)}`)
        console.log(`[desktop console] ${msg.type()} ${text.slice(0, 400)}`)
      }
    })
    page.on('pageerror', (err) => console.log(`[pageerror] ${err.message}`))
    await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })
    const noThanks = page.getByRole('button', { name: 'No thanks' })
    if (await noThanks.count()) await noThanks.click()
    await page.evaluate((id) => {
      const key = 'hermes.desktop.pluginDecisions.v2'
      const prior = JSON.parse(localStorage.getItem(key) || '{}')
      localStorage.setItem(key, JSON.stringify({ ...prior, [id]: true }))
    }, PLUGIN_ID)
    await page.reload({ waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('button', { name: 'Backend ready' })).toBeVisible({ timeout: 180_000 })
    if (await noThanks.count()) await noThanks.click()
    const rail = page.getByRole('button', { name: 'Show right sidebar' })
    if (await rail.count()) await rail.click()
    if (await page.getByText('Reading the desk…').count()) await shot(page, 'b-dock-00-reading.png')
    steps.push('desktop up, plugin enabled, right sidebar open')

    // 1. the first snapshot arrives (the boot state says "Reading the desk…" until then), then the tabs switch
    const tabs = page.locator('.fdesk-tabs')
    const tab = (name: string) => tabs.getByRole('button', { name, exact: true })
    const markets = tab('Markets')
    const research = tab('Research')
    const paper = tab('Paper desk')
    const opening = tab('Opening limits')
    const realTicket = tab('Real ticket')
    const kpi = (label: string) => page.locator(`[data-kpi="${label}"] .v`)
    await expect(markets).toBeVisible({ timeout: 30_000 })
    await expect(markets).toHaveAttribute('aria-current', 'page')
    await expect(page.getByText('Reading the desk…')).toHaveCount(0, { timeout: 90_000 })
    await expect(page.getByText(/could not be read/)).toHaveCount(0)
    // a real market row from Kalshi's public API, or the named reason there is none: never the boot state
    const firstRow = page.locator('.kalshi-market-rows .fdesk-row').first()
    const readFailed = page.getByText(/Public read failed/)
    await expect(firstRow.or(readFailed)).toBeVisible({ timeout: 60_000 })
    const quoteCard = page.locator('.kalshi-quote-card')
    if (await readFailed.count()) {
      proof.marketsState = await readFailed.innerText()
    } else {
      proof.marketsState = (await firstRow.getAttribute('data-ticker')) || ''
      proof.marketRows = await page.locator('.kalshi-market-rows .fdesk-row').count()
      await expect(quoteCard).toContainText(proof.marketsState as string)
      await expect(quoteCard.getByRole('button', { name: 'Paper desk' })).toBeVisible()
      // a row click selects it and the contract card follows; back to the first (open) one after
      const second = page.locator('.kalshi-market-rows .fdesk-row').nth(1)
      if (await second.count()) {
        const other = (await second.getAttribute('data-ticker')) || ''
        await second.click()
        await expect(quoteCard).toContainText(other)
        await firstRow.click()
        await expect(quoteCard).toContainText(proof.marketsState as string)
      }
    }
    await shot(page, 'b-dock-01-markets.png')
    const search = page.getByPlaceholder('Search ticker or line')
    await search.fill('zzz-no-such-line')
    await expect(page.getByText('No match. Try BTC or a time.')).toBeVisible()
    await shot(page, 'b-dock-01b-markets-no-match.png')
    await search.fill('')
    await expect(firstRow.or(readFailed)).toBeVisible()
    await research.click()
    await expect(research).toHaveAttribute('aria-current', 'page')
    const barsLine = page.locator('.kalshi-bars-line')
    await expect(barsLine).toBeVisible()
    proof.researchBars = await barsLine.innerText()
    proof.researchChart = await page.locator('.fdesk-chart').count()
    await expect(page.locator('.fdesk-not-pick')).toHaveText('Not a pick')
    await shot(page, 'b-dock-02-research.png')
    await markets.click()
    await expect(markets).toHaveAttribute('aria-current', 'page')
    steps.push(`first snapshot in; tabs switch both ways; markets: ${proof.marketsState}; ${proof.marketRows || 0} rows; ${proof.researchBars}`)

    // 2. every paper setting is NULL: the red line AND the door, with the schedule's defaults shown
    await paper.click()
    await expect(paper).toHaveAttribute('aria-current', 'page')
    await expect(page.getByText(NULL_LINE)).toBeVisible({ timeout: 60_000 })
    const turnOn = page.getByRole('button', { name: 'Turn on paper trading' })
    await expect(turnOn).toBeVisible({ timeout: 60_000 })
    const inputs = page.locator('.kalshi-paper-setup input')
    await expect(inputs).toHaveCount(3)
    const defaults = await inputs.evaluateAll((nodes) => nodes.map(node => (node as HTMLInputElement).value))
    expect(defaults).toEqual(['100', '50', '0.07'])
    await expect(page.getByText(/July 7, 2026/)).toBeVisible()
    await shot(page, 'b-dock-03-paper-door.png')
    const before = fs.readFileSync(path.join(sandbox.hermesHome, 'config.yaml'), 'utf8')
    expect(kalshiBlock(before)).toBe('')
    steps.push('paper NULL line and the settings door shown, defaults 100 / 50 / 0.07')

    // 3. the GM turns it on: the named settings land in THIS home's config.yaml through Hermes's own writer
    await turnOn.click()
    await expect(kpi('Cash left')).toHaveText('$100.00', { timeout: 60_000 })
    await expect(kpi('Equity')).toHaveText('$100.00')
    await expect(page.getByText(NULL_LINE)).toHaveCount(0)
    await expect(page.getByText(/P&L is after fees/)).toBeVisible()
    await shot(page, 'b-dock-04-paper-on.png')
    const after = fs.readFileSync(path.join(sandbox.hermesHome, 'config.yaml'), 'utf8')
    const block = kalshiBlock(after)
    proof.configKalshiBlock = block
    expect(block).toMatch(/paper_cash_usd: 100\b/)
    expect(block).toMatch(/paper_max_contracts: 50\b/)
    expect(block).toMatch(/fee_rate: 0\.07\b/)
    expect(block).toMatch(/ledger_path: .*kalshi\/paper-ledger\.json/)
    expect(block).not.toMatch(/live_orders_enabled: true|opening_live_armed: true|api_key|private_key/)
    const ledgerLine = block.split('\n').find(line => /ledger_path:/.test(line)) || ''
    const ledgerPath = ledgerLine.replace(/^\s*ledger_path:\s*/, '').replace(/^['"]|['"]$/g, '')
    expect(path.resolve(ledgerPath).toLowerCase().startsWith(path.resolve(sandbox.hermesHome).toLowerCase()), `ledger ${ledgerPath} is under the sandbox home`).toBe(true)
    proof.ledgerPath = ledgerPath
    steps.push('Turn on paper trading wrote ledger_path, paper_cash_usd, paper_max_contracts, fee_rate; the book came up on, after fees')

    // 3b. one paper buy through the app: a limit two cents above the live ask books at the ask it hits, not at
    // the limit, and pays the schedule's fee; cash left moves. Needs a live market, so it is a hard step.
    expect(proof.marketsState, 'a paper buy needs a live market in this read').toMatch(/^KXBTC15M-/)
    const ticket = page.locator('.kalshi-paper-ticket')
    await expect(ticket).toBeVisible({ timeout: 30_000 })
    const limitInput = ticket.locator('input').nth(1)
    const ask = await tradableLimit(page, ticket, tabs, proof)
    expect(ask, 'the ticket starts at a live ask').toBeGreaterThan(0)
    const limit = Math.min(99, ask + 2)
    await limitInput.fill(String(limit))
    await ticket.getByRole('button', { name: 'Add paper fill' }).click()
    const row = page.locator('.kalshi-paper-rows tr').first()
    const cells = row.locator('td')
    await expect(cells.nth(2)).toHaveText('1/1', { timeout: 60_000 })
    const entryText = await cells.nth(3).innerText()
    const booked = Number(/^(\d+)¢$/.exec(entryText.trim())?.[1])
    expect(booked, `entry cell is the booked price, got ${entryText}`).toBeGreaterThan(0)
    expect(booked, 'books at the ask it hit, never above the limit').toBeLessThanOrEqual(limit)
    await expect(cells.nth(6)).toContainText(/^filled at \d+¢ · mark is the live/)
    await expect(kpi('Cash left')).not.toHaveText('$100.00')
    await expect(kpi('Fees')).not.toHaveText('$0.00')
    proof.fill = {
      ask, limit, booked,
      row: await row.innerText(),
      cashLeft: await kpi('Cash left').innerText(), equity: await kpi('Equity').innerText(), fees: await kpi('Fees').innerText(),
    }
    await shot(page, 'b-dock-05-paper-fill.png')
    steps.push(`one paper buy: limit ${limit}¢, booked at ${booked}¢; cash left ${proof.fill.cashLeft}, fees ${proof.fill.fees}`)

    // 3c. Close: the one Sell the desk offers sells the held contract at the live bid, pays the fee and realizes
    await row.getByRole('button', { name: /^Close / }).click()
    await expect(cells.nth(6)).toContainText(/^closed at the \d+¢ bid/, { timeout: 60_000 })
    await expect(kpi('Realized')).not.toHaveText('$0.00')
    await expect(row.getByRole('button', { name: /^Close / })).toHaveCount(0)
    proof.close = { row: await row.innerText(), realized: await kpi('Realized').innerText(), cashLeft: await kpi('Cash left').innerText(), fees: await kpi('Fees').innerText() }
    await shot(page, 'b-dock-06-paper-closed.png')
    await page.locator('.fdesk-gates').scrollIntoViewIfNeeded()
    await expect(page.getByText('What stays off')).toBeVisible()
    await shot(page, 'b-dock-06b-paper-gates.png')
    steps.push(`closed at the bid: realized ${proof.close.realized}, cash left ${proof.close.cashLeft}, fees ${proof.close.fees}`)

    // 4. the other two views at the dock
    await opening.click()
    await expect(page.getByText('Opening limits · you set this · an agent cannot')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Save rule' })).toBeVisible()
    await expect(page.locator('.fdesk-facts.stack').getByText(/^is NULL\. Paper only\./)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Off · opening_live_armed is NULL' }).first()).toBeDisabled()
    await shot(page, 'b-dock-07-opening.png')
    // Arm live opens the locked confirm inside the pane; Place stays disabled; Close puts it away
    await page.getByRole('button', { name: 'Arm live' }).click()
    const arm = page.getByTestId('kalshi-arm-confirm')
    await expect(arm).toBeVisible()
    await arm.scrollIntoViewIfNeeded()
    await expect(arm.getByRole('button', { name: 'Off · opening_live_armed is NULL' })).toBeDisabled()
    await shot(page, 'b-dock-07b-arm-confirm.png')
    await arm.getByRole('button', { name: 'Close' }).click()
    await expect(arm).toHaveCount(0)
    // a rule saved with its bound: the window on screen opened long before 8 s ago, so the next read logs it
    // as skipped late, and the named-setting rows say the rule is on
    const grid = page.locator('.fdesk-rule-grid')
    await grid.locator('input').nth(0).fill('35')
    await grid.locator('input').nth(1).fill('1')
    await grid.locator('input').nth(2).fill('2')
    await grid.locator('input').nth(3).fill('5')
    await grid.locator('input').nth(4).fill('8')
    await page.locator('.fdesk-switch button').click()
    await page.getByRole('button', { name: 'Save rule' }).click()
    await expect(page.getByText('Saved. Nothing was sent.')).toBeVisible({ timeout: 30_000 })
    await expect(page.locator('.fdesk-facts.stack').getByText(/^is on\. Side yes/)).toBeVisible({ timeout: 30_000 })
    const openingLog = page.locator('.kalshi-opening-log')
    await expect(openingLog).toBeVisible({ timeout: 60_000 })
    proof.openingLog = await openingLog.innerText()
    expect(proof.openingLog).toMatch(/skipped/i)
    await openingLog.scrollIntoViewIfNeeded()
    await shot(page, 'b-dock-07c-opening-log.png')
    await page.locator('.fdesk-rule-grid').scrollIntoViewIfNeeded()
    await realTicket.click()
    await expect(page.getByText('Real ticket · locked')).toBeVisible()
    const placeLocked = page.getByRole('button', { name: 'Off · live_orders_enabled is NULL' })
    await expect(placeLocked).toBeVisible()
    await expect(placeLocked).toBeDisabled()
    await shot(page, 'b-dock-08-ticket.png')
    const dockBox = await page.locator('.kalshi-desk').first().boundingBox()
    proof.dockWidth = dockBox?.width
    steps.push(`opening limits and the locked real ticket drawn at the dock (${Math.round(dockBox?.width || 0)} px)`)

    // 5. full width: the window grows and the zone sash is dragged left until the pane passes the two-column
    // breakpoint, then every view again
    await app.evaluate(({ BrowserWindow }: any) => {
      const win = BrowserWindow.getAllWindows()[0]
      if (win) {
        win.setMinimumSize(1, 1)
        win.setBounds({ x: 0, y: 0, width: 1800, height: 1000 })
      }
    })
    await page.waitForTimeout(600)
    proof.innerWidthAfterResize = await page.evaluate(() => window.innerWidth)
    if ((proof.innerWidthAfterResize as number) < 1700) {
      // a hidden window may keep its old surface; ask the renderer directly
      await page.setViewportSize({ width: 1800, height: 1000 }).catch(() => undefined)
      await page.waitForTimeout(400)
      proof.innerWidthAfterViewport = await page.evaluate(() => window.innerWidth)
    }
    const paneBox = await page.locator('.kalshi-desk').first().boundingBox()
    expect(paneBox).not.toBeNull()
    const sashes = page.locator('[role="separator"][data-sash-overlap="trailing"]')
    const sashCount = await sashes.count()
    let sash: { x: number; y: number; width: number; height: number } | null = null
    let distance = Number.POSITIVE_INFINITY
    for (let index = 0; index < sashCount; index++) {
      const box = await sashes.nth(index).boundingBox()
      if (!box || box.height < 100) continue
      const gap = Math.abs(box.x - (paneBox as any).x)
      if (gap < distance) {
        distance = gap
        sash = box
      }
    }
    expect(sash, `a vertical sash at the pane's left edge (${sashCount} sashes seen)`).not.toBeNull()
    expect(distance, 'the sash sits on the pane seam').toBeLessThan(40)
    // drag the seam left until the pane passes the breakpoint with room to spare, or the mouse runs out of window
    const grabX = (sash as any).x + (sash as any).width / 2
    const grabY = (sash as any).y + Math.min(200, (sash as any).height / 2)
    const paneWidth = async () => (await page.locator('.kalshi-desk').first().boundingBox())?.width || 0
    await page.mouse.move(grabX, grabY)
    await page.mouse.down()
    let x = grabX
    for (let step = 0; step < 60 && x > 240; step++) {
      x -= 24
      await page.mouse.move(x, grabY)
      if (step % 4 === 3 && (await paneWidth()) >= 900) break
    }
    await page.mouse.up()
    await page.waitForTimeout(400)
    const wideBox = await page.locator('.kalshi-desk').first().boundingBox()
    proof.wideWidth = wideBox?.width
    proof.dragStoppedAtX = x
    expect(wideBox?.width || 0, 'the pane widened past the 640 px two-column breakpoint').toBeGreaterThanOrEqual(640)
    await shot(page, 'b-wide-08-ticket.png')
    await paper.click()
    await expect(kpi('Realized')).toBeVisible()
    const ticketWide = page.locator('.kalshi-paper-ticket')
    const askWide = await tradableLimit(page, ticketWide, tabs, proof)
    expect(askWide, 'the ticket re-seeds from a live ask after a fill').toBeGreaterThan(0)
    await ticketWide.locator('input').nth(1).fill(String(Math.min(99, askWide + 2)))
    await ticketWide.getByRole('button', { name: 'Add paper fill' }).click()
    const rowWide = page.locator('.kalshi-paper-rows tr').nth(1)
    await expect(rowWide.locator('td').nth(2)).toHaveText('1/1', { timeout: 60_000 })
    await expect(rowWide.getByRole('button', { name: /^Close / })).toBeVisible()
    await shot(page, 'b-wide-06-paper.png')
    await rowWide.getByRole('button', { name: /^Close / }).click()
    await expect(rowWide.locator('td').nth(6)).toContainText(/^closed at the/, { timeout: 60_000 })
    proof.wideClose = { row: await rowWide.innerText(), realized: await kpi('Realized').innerText() }
    await shot(page, 'b-wide-06b-paper-closed.png')
    await markets.click()
    await expect(quoteCard).toBeVisible()
    await shot(page, 'b-wide-01-markets.png')
    await research.click()
    await expect(barsLine).toBeVisible()
    await shot(page, 'b-wide-02-research.png')
    await opening.click()
    await expect(page.getByRole('button', { name: 'Save rule' })).toBeVisible()
    await shot(page, 'b-wide-07-opening.png')
    await page.getByRole('button', { name: 'Arm live' }).click()
    await expect(page.getByTestId('kalshi-arm-confirm')).toBeVisible()
    await page.getByTestId('kalshi-arm-confirm').scrollIntoViewIfNeeded()
    await shot(page, 'b-wide-07b-arm-confirm.png')
    await page.getByTestId('kalshi-arm-confirm').getByRole('button', { name: 'Close' }).click()
    await paper.click()
    const pane = page.locator('.kalshi-desk').first()
    proof.paneBox = await pane.boundingBox()
    await pane.screenshot({ path: path.join(PROOF, 'b-wide-pane-clip.png'), timeout: 20_000 })
      .catch((err) => console.log('pane clip skipped', err instanceof Error ? err.message : String(err)))
    steps.push(`full width: pane ${Math.round(wideBox?.width || 0)} px after the sash drag; every view shot again`)

    proof.consoleLines = consoleLines
    proof.result = 'PASS'
  } catch (error) {
    proof.result = 'FAIL'
    proof.error = error instanceof Error ? error.message : String(error)
    throw error
  } finally {
    try {
      fs.writeFileSync(path.join(PROOF, 'harness-logs.txt'), quoteLogs(sandbox.hermesHome))
    } catch (err) {
      console.log('logs not quoted', err instanceof Error ? err.message : String(err))
    }
    await app?.close().catch(() => undefined)
    // the recorder names its file only after the window closes
    proof.video = fs.existsSync(videoDir) ? fs.readdirSync(videoDir).map(name => path.join('video', name)) : []
    proof.finishedAt = new Date().toISOString()
    fs.writeFileSync(path.join(PROOF, 'proof.json'), JSON.stringify(proof, null, 2))
    await provider.close().catch(() => undefined)
    sandbox.cleanup()
  }
})
