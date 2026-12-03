/**
 * Real-host RED for t_13c62249. GM 12/1 06:30: on a call with a companion whose chat was served on a SECONDARY
 * route while another bot was the window's primary, her clips did not play and nothing he said reached her.
 *
 * This runs the real Desktop (apps/desktop, Playwright) on an isolated HERMES_HOME with two fixture profiles:
 * the root profile is the primary ("another bot"), and `profiles/<companion>` is a companion on the same
 * multiplexed gateway (a secondary route). The model is Desktop's own scripted provider; no GPU, never a live
 * profile. The avatar-map package under FORCE_MEDIA_ROOT is installed into the companion profile only, so the
 * same spec is the RED leg against a develop checkout and the GREEN leg against this tree.
 *
 * Proof, with the companion's chat focused and the primary another bot:
 *   1. a typed turn lands in the companion's gateway (inbound logged) and state.db, not the primary's;
 *   2. the composer offers Call for THIS chat, and the call pane's /state and /clips reach the companion's
 *      plugin API (her ops.db gets the player row; the clips on screen are her fixture library);
 *   3. Review ▸ Approve posts /segments/approve to the companion's plugin API (her manifest flips to ready);
 *   4. the spoken-turn door (host.voice.start + host.voice.submitLine, the same path as the composer mic after
 *      STT) lands in the companion's gateway and state.db, not the primary's.
 * The GM's own Desktop is never touched: that is asserted, not assumed (see liveStateSnapshot).
 */
import { _electron, expect, test, type ElectronApplication, type Page } from '@playwright/test'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { pathToFileURL } from 'node:url'

// The helpers and fixtures beside this spec come from THIS tree; only the avatar-map package under test comes
// from FORCE_MEDIA_ROOT, so the RED leg installs the develop pane into the very same harness. Playwright loads
// this file as CommonJS, so the folder is handed in by the runner rather than read from import.meta.
const SPEC_DIR = path.resolve(process.env.CALL_OWNER_SPEC_DIR || process.cwd())
const MEDIA = process.env.FORCE_MEDIA_ROOT || path.resolve(SPEC_DIR, '..', '..', '..')
const DESKTOP = process.env.HERMES_DESKTOP_ROOT || ''
const REPO = DESKTOP ? path.resolve(DESKTOP, '..', '..') : ''
const PYTHON = process.env.HERMES_DESKTOP_PYTHON || ''
const LEG = process.env.CALL_OWNER_LEG || 'head'
const OUT = process.env.CALL_OWNER_OUT || `S:/ForceProof/no-wi/t_13c62249/${LEG}`
// The whole run as a video (Playwright's recorder on the Electron window), next to the numbered screenshots.
const VIDEO_DIR = path.join(OUT, 'video')
const KEEP = process.env.HERMES_E2E_CORE_KEEP === '1'

// Fixture names: data, not real bots. The primary is the home profile ("default"); the companion is a profile
// whose config sets companion.slug, which is the only thing that makes a companion.
const COMPANION = 'companion-fixture'
const SLUG = 'fixture-companion'
const PRIMARY = 'default'
const PLUGIN = 'avatar-map'
const VOICE_PLUGIN = 'e2e-voice-line'
const LOOK = 'call'
const SCENE = 'kitchen-morning'
const PENDING_ID = 'pending-move-01'
const PENDING_WORDS = 'wave again'
const TYPED_MARKER = 'U1-typedbaseline'
const SPOKEN_MARKER = 'U2-spokenline'
const INBOUND = 'inbound message:'
const NL = '\n'

const liveLocalAppData = process.env.LOCALAPPDATA || ''
const liveAppData = process.env.APPDATA || ''
const LIVE_HOME = liveLocalAppData ? path.join(liveLocalAppData, 'hermes') : ''

function runPy(script: string, args: string[], extraEnv: Record<string, string> = {}) {
  const result = spawnSync(PYTHON, ['-B', script, ...args], {
    encoding: 'utf8',
    env: { ...process.env, ...extraEnv },
  })
  if (result.status !== 0) {
    throw new Error(`${path.basename(script)} failed status=${result.status} stderr=${result.stderr} stdout=${result.stdout}`)
  }
  return (result.stdout || '').trim()
}

async function loadFrom(file: string) {
  return import(pathToFileURL(path.join(DESKTOP, file)).href)
}

/** The product's own config keys that keep a fresh sandbox off first-run, maintenance and background models. */
function quietKeys(): string {
  return [
    'onboarding:', '  run: false',
    'nous:', '  guest: false',
    'telemetry:', '  shared_metrics:', '    enabled: false', '    send: false', '    offer_version: 2',
    'memory:', '  memory_enabled: false', '  user_profile_enabled: false',
    '_config_version: 51',
    '',
  ].join(NL)
}

function rootExtra(): string {
  return ['gateway:', '  multiplex_profiles: true', ''].join(NL) + quietKeys()
}

function companionExtra(libraryDir: string): string {
  return [
    'companion:', `  slug: ${SLUG}`,
    'plugins:', '  enabled:', `    - ${PLUGIN}`,
    'avatar_map:', `  library_dir: ${JSON.stringify(libraryDir)}`, '  fps: 10', '  size: [96, 160]',
    '  private_sets: false', '  anchor_match_min: 0.92',
    '',
  ].join(NL) + quietKeys()
}

/** A copy of the committed fixture library plus one pending clip, so Review has something to approve. */
function prepareLibrary(root: string): string {
  const libraryDir = path.join(root, 'library')
  fs.cpSync(path.join(MEDIA, 'tests', 'fixtures', 'avatar-map', LOOK), path.join(libraryDir, LOOK), { recursive: true })
  const manifestPath = path.join(libraryDir, LOOK, SCENE, 'manifest.json')
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'))
  manifest.segments.push({
    id: PENDING_ID, name: 'Pending move', kind: 'closer', anchorIn: 'A0', anchorOut: 'A0',
    file: 'segments/spark-wave-01.mp4', durationMs: 2600, loopable: false, audio: 'muted',
    tags: { emotion: 'playful', energy: 'medium', camera: 'waist-up', keywords: ['pending'], words: PENDING_WORDS },
    source: { method: 'fixture' }, anchorMatch: 1.0, state: 'pending',
  })
  fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2))
  return libraryDir
}

function readManifest(libraryDir: string) {
  return JSON.parse(fs.readFileSync(path.join(libraryDir, LOOK, SCENE, 'manifest.json'), 'utf8'))
}

/** One second of 16 kHz mono silence: the fake microphone plays it once, then stays silent, so the recorder
 *  opens for real and never has anything to transcribe. */
function writeSilentWav(file: string): string {
  const sampleRate = 16_000
  const samples = sampleRate
  const data = Buffer.alloc(samples * 2)
  const header = Buffer.alloc(44)
  header.write('RIFF', 0)
  header.writeUInt32LE(36 + data.length, 4)
  header.write('WAVE', 8)
  header.write('fmt ', 12)
  header.writeUInt32LE(16, 16)
  header.writeUInt16LE(1, 20)
  header.writeUInt16LE(1, 22)
  header.writeUInt32LE(sampleRate, 24)
  header.writeUInt32LE(sampleRate * 2, 28)
  header.writeUInt16LE(2, 32)
  header.writeUInt16LE(16, 34)
  header.write('data', 36)
  header.writeUInt32LE(data.length, 40)
  fs.writeFileSync(file, Buffer.concat([header, data]))
  return file
}

function readText(file: string): string {
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : ''
}

function countInbound(file: string): number {
  return readText(file).split(/\r?\n/).filter(line => line.includes(INBOUND)).length
}

function playerRow(opsDb: string): null | Record<string, unknown> {
  if (!fs.existsSync(opsDb)) return null
  let db: DatabaseSync | null = null
  try {
    db = new DatabaseSync(opsDb, { readOnly: true })
    const row = db.prepare("SELECT payload FROM state WHERE key = 'player'").get() as undefined | { payload: string }
    return row ? JSON.parse(row.payload) : null
  } catch {
    return null
  } finally {
    db?.close()
  }
}

function sessionCount(stateDb: string): number {
  if (!fs.existsSync(stateDb)) return 0
  let db: DatabaseSync | null = null
  try {
    db = new DatabaseSync(stateDb, { readOnly: true })
    const row = db.prepare('SELECT count(*) AS n FROM sessions').get() as { n: number }
    return Number(row?.n ?? 0)
  } catch {
    return -1
  } finally {
    db?.close()
  }
}

function userRows(stateDb: string, needle: string): number {
  if (!fs.existsSync(stateDb)) return 0
  let db: DatabaseSync | null = null
  try {
    db = new DatabaseSync(stateDb, { readOnly: true })
    const row = db.prepare("SELECT count(*) AS n FROM messages WHERE role = 'user' AND content LIKE ?").get(`%${needle}%`) as { n: number }
    return Number(row?.n ?? 0)
  } catch {
    return 0
  } finally {
    db?.close()
  }
}

function sizeOf(file: string): number {
  try {
    return fs.statSync(file).size
  } catch {
    return 0
  }
}

/** Her canonical "Bot Chat" row (the registry row the roster minted), newest first. */
function botChatRow(stateDb: string): null | { id: string; message_count: number } {
  if (!fs.existsSync(stateDb)) return null
  let db: DatabaseSync | null = null
  try {
    db = new DatabaseSync(stateDb, { readOnly: true })
    const row = db.prepare("SELECT id, message_count FROM sessions WHERE title = 'Bot Chat' ORDER BY rowid DESC LIMIT 1").get() as undefined | { id: string; message_count: number }
    return row ? { id: String(row.id), message_count: Number(row.message_count ?? 0) } : null
  } catch {
    return null
  } finally {
    db?.close()
  }
}

/** Turns the gateway finished answering on this profile (one "Sending response" per inbound). */
function countSent(file: string): number {
  return readText(file).split(/\r?\n/).filter(line => line.includes('Sending response')).length
}

/** The Desktop's own route-resolution lines for one profile: `[gateway-route ...] conn:<conn>::<profile> via=<kind>
 *  primary=<conn>/<profile>`. A bot open leaves the window's active key on the launch profile (the GM's stayed on
 *  his primary), so the companion's route shows up here, not on an `active key=` line. */
function routeLines(desktopLog: string, profile: string): string[] {
  return readText(desktopLog).split(/\r?\n/).filter(line => line.includes('[gateway-route') && line.includes(`::${profile} via=`))
}

function lockPid(home: string): null | number {
  try {
    const pid = Number(JSON.parse(fs.readFileSync(path.join(home, 'gateway.lock'), 'utf8'))?.pid)
    return Number.isInteger(pid) && pid > 0 ? pid : null
  } catch {
    return null
  }
}

// ─── The GM's own Desktop is never touched: snapshot before, compare after ────────────────────────────────

interface LiveSnapshot {
  desktopLogLines: number
  mtimes: Record<string, null | number>
  sessionHighWater: Record<string, number>
  gatewayPid: null | number
}

function liveStateFiles(): string[] {
  if (!LIVE_HOME) return []
  const files = [
    path.join(liveAppData, 'Hermes', 'active-profile.json'),
    path.join(LIVE_HOME, 'ui-preferences.json'),
    path.join(LIVE_HOME, 'config.yaml'),
  ]
  const profiles = path.join(LIVE_HOME, 'profiles')
  if (fs.existsSync(profiles)) {
    for (const name of fs.readdirSync(profiles)) {
      files.push(path.join(profiles, name, 'config.yaml'))
    }
  }
  return files
}

function liveStateDbs(): string[] {
  if (!LIVE_HOME) return []
  const dbs = [path.join(LIVE_HOME, 'state.db')]
  const profiles = path.join(LIVE_HOME, 'profiles')
  if (fs.existsSync(profiles)) {
    for (const name of fs.readdirSync(profiles)) {
      dbs.push(path.join(profiles, name, 'state.db'))
    }
  }
  return dbs.filter(file => fs.existsSync(file))
}

function sessionHighWater(db: string): number {
  let handle: DatabaseSync | null = null
  try {
    handle = new DatabaseSync(db, { readOnly: true })
    const row = handle.prepare('SELECT COALESCE(max(rowid), 0) AS n FROM sessions').get() as { n: number }
    return Number(row?.n ?? 0)
  } catch {
    return -1
  } finally {
    handle?.close()
  }
}

/** Session rows added since `since` whose cwd, source or display name points at the sandbox. Counts only. */
function sandboxSessionsSince(db: string, since: number, markers: string[]): number {
  if (since < 0) return 0
  let handle: DatabaseSync | null = null
  try {
    handle = new DatabaseSync(db, { readOnly: true })
    const rows = handle
      .prepare("SELECT COALESCE(cwd, '') AS cwd, COALESCE(source, '') AS source, COALESCE(display_name, '') AS display_name FROM sessions WHERE rowid > ?")
      .all(since) as Array<{ cwd: string; source: string; display_name: string }>
    const lowered = markers.map(marker => marker.toLowerCase())
    return rows.filter(row => {
      const text = `${row.cwd}\n${row.source}\n${row.display_name}`.toLowerCase()
      return lowered.some(marker => marker && text.includes(marker))
    }).length
  } catch {
    return 0
  } finally {
    handle?.close()
  }
}

function liveStateSnapshot(): LiveSnapshot {
  const log = LIVE_HOME ? path.join(LIVE_HOME, 'logs', 'desktop.log') : ''
  const mtimes: Record<string, null | number> = {}
  for (const file of liveStateFiles()) {
    mtimes[file] = fs.existsSync(file) ? fs.statSync(file).mtimeMs : null
  }
  const sessionHighWaterByDb: Record<string, number> = {}
  for (const db of liveStateDbs()) {
    sessionHighWaterByDb[db] = sessionHighWater(db)
  }
  return {
    desktopLogLines: log ? readText(log).split(/\r?\n/).length : 0,
    mtimes,
    sessionHighWater: sessionHighWaterByDb,
    gatewayPid: LIVE_HOME ? lockPid(LIVE_HOME) : null,
  }
}

function assertLiveUntouched(before: LiveSnapshot, markers: string[]): Record<string, unknown> {
  const after = liveStateSnapshot()
  const findings: string[] = []
  const log = LIVE_HOME ? path.join(LIVE_HOME, 'logs', 'desktop.log') : ''
  const newLines = log ? readText(log).split(/\r?\n/).slice(before.desktopLogLines) : []
  const leaked = newLines.filter(line => markers.some(marker => marker && line.toLowerCase().includes(marker.toLowerCase())))
  if (leaked.length) findings.push(`${leaked.length} line(s) in the live desktop.log name this sandbox`)
  // A live state file that changed during the run is HIS only when his own Desktop logged a GM-side event in the
  // same window (a relaunch/boot, a roster or route change) and nothing names this sandbox; a change with no such
  // event is a finding.
  const gmEvents = newLines.filter(line => /second-instance|\[boot\]|\[bot-roster|\[gateway-route|relaunch|\[connections\]/i.test(line))
  const attributedToGm: string[] = []
  for (const [file, was] of Object.entries(before.mtimes)) {
    if (was === after.mtimes[file]) continue
    if (gmEvents.length > 0 && leaked.length === 0) {
      attributedToGm.push(`${file} (his: ${gmEvents.length} GM-side desktop.log event(s) in the window, e.g. ${gmEvents[0].slice(0, 120)})`)
    } else {
      findings.push(`live state file changed with no GM-side event to explain it: ${file}`)
    }
  }
  for (const [db, since] of Object.entries(before.sessionHighWater)) {
    const n = sandboxSessionsSince(db, since, markers)
    if (n > 0) findings.push(`${n} session row(s) in ${db} point at this sandbox`)
  }
  if (before.gatewayPid !== after.gatewayPid) findings.push(`live gateway.lock pid changed ${before.gatewayPid} -> ${after.gatewayPid}`)
  expect(findings, `the GM's live Desktop must be untouched: ${findings.join('; ')}`).toEqual([])
  return { liveDesktopLogNewLines: newLines.length, liveGatewayPid: after.gatewayPid, liveStateFilesChecked: Object.keys(before.mtimes).length, liveSessionDbsChecked: Object.keys(before.sessionHighWater).length, liveChangesAttributedToGm: attributedToGm }
}

// ─── Screen helpers ───────────────────────────────────────────────────────────────────────────────────────

async function openBots(page: Page) {
  const tab = page.getByRole('button', { name: 'Bots', exact: true }).or(page.getByRole('tab', { name: 'Bots', exact: true })).first()
  await tab.click()
  await expect(page.locator('[data-roster-key]').first()).toBeVisible({ timeout: 60_000 })
}

async function rosterTexts(page: Page): Promise<string[]> {
  return page.locator('[data-roster-key]').evaluateAll(nodes => nodes.map(node => (node as HTMLElement).innerText.replace(/\s+/g, ' ').trim()))
}

async function bodyText(page: Page): Promise<string> {
  return page.locator('body').innerText().catch(() => '')
}

async function testIds(page: Page, prefix: string): Promise<string[]> {
  return page.locator(`[data-testid^="${prefix}"]`).evaluateAll(nodes => nodes.map(node => node.getAttribute('data-testid') || ''))
}

/** Front one dock pane the way a person does. Pane tabs carry `data-tree-tab=<pluginId>:<id>` (strip and rail
 *  alike); a zone with its strip hidden renders no tabs until the zone menu's "Show tabs"; a narrow window keeps
 *  collapsible panes in an edge overlay (`data-narrow-overlay-tab`) revealed by hovering that edge. Returns what
 *  it saw, for the failure message. */
async function showDockPane(page: Page, paneId: string, title: RegExp): Promise<string[]> {
  const seen: string[] = []
  const front = async () => {
    for (const tab of [
      page.locator(`[data-tree-tab="${paneId}"]`).first(),
      page.locator(`[data-narrow-overlay-tab="${paneId}"]`).first(),
      page.getByRole('tab', { name: title }).first(),
    ]) {
      if (await tab.isVisible().catch(() => false)) {
        await tab.click()
        return true
      }
    }
    return false
  }
  if (await front()) return seen
  // `placement: 'right'` is the collapsible right sidebar, closed by default: the titlebar's toggle opens the side
  // with every pane it holds (the tree keeps the zone mounted while the side is hidden).
  const showSide = page.getByRole('button', { name: /show right sidebar/i }).first()
  if (await showSide.isVisible().catch(() => false)) {
    await showSide.click()
    seen.push('clicked:Show right sidebar')
    await page.locator(`[data-tree-tab="${paneId}"]`).first().waitFor({ state: 'visible', timeout: 5_000 }).catch(() => undefined)
  }
  if (await front()) return seen
  // Narrow window: collapsible panes live in an edge overlay (mounted hidden until the edge is hovered).
  const size = page.viewportSize() ?? (await page.evaluate(() => ({ width: window.innerWidth, height: window.innerHeight })))
  await page.mouse.move(size.width - 1, Math.round(size.height / 2))
  await page.locator('[data-narrow-overlay]').first().waitFor({ state: 'visible', timeout: 3_000 }).catch(() => undefined)
  seen.push(...(await page.locator('[data-narrow-overlay]').evaluateAll(nodes => nodes.map(node => `overlay:${node.getAttribute('data-narrow-overlay')}`)).catch(() => [])))
  if (await front()) return seen
  // The zone that holds the pane's tab: right-click its body for the zone menu, take "Show tabs" if offered.
  const zone = page.locator('[data-tree-group]').filter({ has: page.locator(`[data-tree-tab="${paneId}"]`) }).last()
  if (await zone.count()) {
    const box = await zone.boundingBox().catch(() => null)
    if (box) {
      await page.mouse.click(box.x + box.width / 2, box.y + Math.min(box.height - 4, 24), { button: 'right' })
      const menu = page.getByRole('menuitem')
      await menu.first().waitFor({ state: 'visible', timeout: 5_000 }).catch(() => undefined)
      const rows = await menu.allInnerTexts().catch(() => [])
      seen.push(...rows.map(text => `menu:${text.replace(/\s+/g, ' ').trim()}`))
      const showTab = menu.filter({ hasText: new RegExp(`^Show .*${title.source}`, 'i') }).first()
      const showStrip = menu.filter({ hasText: /^Show tabs/i }).first()
      if (await showTab.isVisible().catch(() => false)) {
        await showTab.click()
      } else if (await showStrip.isVisible().catch(() => false)) {
        await showStrip.click()
      } else {
        await page.keyboard.press('Escape')
      }
    }
  }
  if (await front()) return seen
  seen.push(...(await page.getByRole('tab').allInnerTexts().catch(() => [])).map(text => `tab:${text}`))
  seen.push(...(await page.locator('[data-tree-tab]').evaluateAll(nodes => nodes.map(node => `tree-tab:${node.getAttribute('data-tree-tab')}`)).catch(() => [])))
  return seen
}

/** Why a mounted element is not visible: its ancestor chain with the layout facts that hide it. */
async function hiddenBecause(page: Page, testId: string): Promise<string> {
  return page.evaluate(id => {
    let node: Element | null = document.querySelector(`[data-testid="${id}"]`)
    if (!node) return 'not in the DOM'
    const chain: string[] = []
    while (node && chain.length < 14) {
      const cs = window.getComputedStyle(node)
      const r = node.getBoundingClientRect()
      const slot = node.getAttribute('data-slot') || ''
      const role = node.getAttribute('role') || ''
      const hidden = node.hasAttribute('hidden') ? ' hidden' : ''
      const aria = node.getAttribute('aria-hidden') === 'true' ? ' aria-hidden' : ''
      const inert = node.hasAttribute('inert') ? ' inert' : ''
      chain.push(`${node.tagName.toLowerCase()}${slot ? `[slot=${slot}]` : ''}${role ? `[role=${role}]` : ''}${hidden}${aria}${inert} d=${cs.display} v=${cs.visibility} o=${cs.opacity} ${Math.round(r.width)}x${Math.round(r.height)}@${Math.round(r.left)},${Math.round(r.top)}`)
      node = node.parentElement
    }
    return chain.join(' < ')
  }, testId)
}

/** Composer mounted and nothing fixed covering the whole viewport. The harness's waitForInteractive ends by
 *  waiting for the BrowserWindow to be visible, which a hidden e2e window never is; Playwright drives it anyway. */
async function waitForComposer(page: Page, composer: (page: Page) => ReturnType<Page['locator']>, timeout = 180_000) {
  await expect(composer(page)).toBeVisible({ timeout })
  await page.waitForFunction(
    () => {
      let node: Element | null = document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2)
      if (!node) return false
      while (node) {
        if (window.getComputedStyle(node).position === 'fixed') {
          const r = node.getBoundingClientRect()
          if (r.left <= 1 && r.top <= 1 && r.right >= window.innerWidth - 1 && r.bottom >= window.innerHeight - 1) return false
        }
        node = node.parentElement
      }
      return true
    },
    undefined,
    { timeout, polling: 250 },
  )
}

async function failIfOnboardingOverlay(page: Page) {
  const noThanks = page.getByRole('button', { name: /no thanks/i })
  if (await noThanks.isVisible().catch(() => false)) await noThanks.click()
  if ((await bodyText(page)).includes("Let's get you setup with Hermes Agent")) {
    throw new Error('onboarding overlay is on screen: the sandbox config did not count as set up')
  }
}

function waitForGateway(hermesHome: string) {
  const log = path.join(hermesHome, 'logs', 'desktop.log')
  const deadline = Date.now() + 8 * 60_000
  while (Date.now() < deadline) {
    const text = readText(log)
    if (text.includes('Hermes gateway is ready')) return
    if (text.includes('Desktop boot failed')) throw new Error(`Desktop boot failed:\n${text.split(/\r?\n/).filter(line => line.includes('boot')).slice(-10).join(NL)}`)
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 2000)
  }
  throw new Error(`gateway was not ready; desktop.log tail:\n${readText(log).split(/\r?\n/).slice(-30).join(NL)}`)
}

test('the call pane and the spoken turn follow the focused companion chat on a secondary route while another bot is primary', async () => {
  test.setTimeout(15 * 60_000)
  expect(DESKTOP, 'HERMES_DESKTOP_ROOT (a non-live apps/desktop with dist/ built)').toBeTruthy()
  expect(PYTHON && fs.existsSync(PYTHON), `HERMES_DESKTOP_PYTHON exists (${PYTHON})`).toBe(true)
  expect(fs.existsSync(path.join(DESKTOP, 'dist', 'electron-main.mjs')), 'Desktop dist is built').toBe(true)
  const liveTree = LIVE_HOME ? path.join(LIVE_HOME, 'hermes-agent').toLowerCase() : ''
  expect(liveTree && path.resolve(DESKTOP).toLowerCase().startsWith(liveTree), 'the harness must not run from the live install tree').toBe(false)

  fs.mkdirSync(OUT, { recursive: true })
  const harness = await loadFrom('e2e/core/harness.ts')
  const providerModule = await loadFrom('e2e/core/provider.ts')
  const electronBinary = await loadFrom('e2e/electron-binary.ts')

  const liveBefore = liveStateSnapshot()
  const provider = await providerModule.startScriptedProvider()
  const sandbox = harness.createCoreSandbox('call-owner')
  const proof: Record<string, unknown> = { leg: LEG, media: MEDIA, desktop: DESKTOP, python: PYTHON, sandbox: sandbox.root, companion: COMPANION, primary: PRIMARY, slug: SLUG }
  const shots: string[] = []
  let app: ElectronApplication | null = null

  const companionHome = path.join(sandbox.hermesHome, 'profiles', COMPANION)
  // One multiplexed gateway serves both profiles, but each profile keeps its own logs: a turn for the companion
  // writes `inbound message:` to profiles/<companion>/logs/gateway.log (created on her first turn) and runs in her
  // agent.log; the primary's logs/gateway.log stays quiet. Same layout as the live install.
  const gatewayLog = path.join(sandbox.hermesHome, 'logs', 'gateway.log')
  const companionGatewayLog = path.join(companionHome, 'logs', 'gateway.log')
  const sandboxDesktopLog = path.join(sandbox.hermesHome, 'logs', 'desktop.log')
  const companionAgentLog = path.join(companionHome, 'logs', 'agent.log')
  const companionOps = path.join(companionHome, PLUGIN, 'ops.db')
  const rootOps = path.join(sandbox.hermesHome, PLUGIN, 'ops.db')
  const companionState = path.join(companionHome, 'state.db')
  const rootState = path.join(sandbox.hermesHome, 'state.db')

  async function shot(page: Page, label: string) {
    const file = path.join(OUT, `${String(shots.length + 1).padStart(2, '0')}-${label}.png`)
    await page.screenshot({ path: file }).catch(() => undefined)
    shots.push(path.basename(file))
  }

  function dump(label: string, page?: Page) {
    const tail = (file: string) => readText(file).split(/\r?\n/).slice(-40).join(NL)
    fs.writeFileSync(path.join(OUT, `${label}-gateway.log`), tail(gatewayLog))
    fs.writeFileSync(path.join(OUT, `${label}-companion-gateway.log`), tail(companionGatewayLog))
    fs.writeFileSync(path.join(OUT, `${label}-companion-agent.log`), tail(companionAgentLog))
    fs.writeFileSync(path.join(OUT, `${label}-desktop.log`), tail(sandboxDesktopLog))
    if (!page) return Promise.resolve()
    return page.screenshot({ path: path.join(OUT, `${label}.png`) }).catch(() => undefined)
      .then(() => bodyText(page)).then(text => fs.writeFileSync(path.join(OUT, `${label}-page.txt`), text))
  }

  // The composer's Call pill is the pane's word that the focused chat is hers; its absence is the develop bug, so a
  // miss is dumped with the composer's own state before the run stops.
  async function callOffered(page: Page, when: string) {
    const call = page.getByTestId('avatar-composer-call')
    const offered = await call.waitFor({ state: 'visible', timeout: 90_000 }).then(() => true).catch(() => false)
    if (!offered) {
      await shot(page, 'no-call-button')
      await dump('no-call-button', page)
      const ids = await testIds(page, 'avatar-')
      const quiet = await page.getByTestId('avatar-composer-quiet').innerText().catch(() => '')
      const off = await page.getByTestId('avatar-composer-off').innerText().catch(() => '')
      throw new Error(`the composer did not offer Call for the ${COMPANION} chat while ${PRIMARY} is the primary (${when}); avatar test ids on screen: ${ids.join(', ')}; quiet="${quiet}" off="${off}"`)
    }
    return call
  }

  try {
    // ── the two profiles on one multiplexed sandbox gateway ───────────────────────────────────────────
    harness.writeProviderHome(sandbox.hermesHome, provider.url, rootExtra())
    const libraryDir = prepareLibrary(sandbox.root)
    harness.writeProviderHome(companionHome, provider.url, companionExtra(libraryDir))
    runPy(path.join(SPEC_DIR, 'install-eval-plugin.py'), [MEDIA, path.join(companionHome, 'plugins', PLUGIN)])
    expect(fs.existsSync(path.join(companionHome, 'plugins', PLUGIN, 'desktop', 'plugin.js')), 'the companion got the pane bundle').toBe(true)
    expect(fs.existsSync(path.join(sandbox.hermesHome, 'plugins', PLUGIN)), 'the primary profile has no avatar-map package').toBe(false)
    proof.lookPicked = runPy(path.join(SPEC_DIR, 'seed-look.py'), [MEDIA, companionHome, libraryDir, LOOK])
    fs.cpSync(path.join(SPEC_DIR, 'fixtures', 'voice-line'), path.join(sandbox.hermesHome, 'desktop-plugins', VOICE_PLUGIN), { recursive: true })
    const wav = writeSilentWav(path.join(sandbox.root, 'silence.wav'))

    // ── env: everything under the sandbox, nothing of the GM's ─────────────────────────────────────────
    const appData = path.join(sandbox.root, 'appdata')
    const localAppData = path.join(sandbox.root, 'localappdata')
    fs.mkdirSync(appData, { recursive: true })
    fs.mkdirSync(localAppData, { recursive: true })
    const env = harness.coreAppEnv(sandbox, {
      HERMES_DESKTOP_PYTHON: PYTHON,
      USERPROFILE: sandbox.home,
      HOME: sandbox.home,
      APPDATA: appData,
      LOCALAPPDATA: localAppData,
      HERMES_DISABLE_LAZY_INSTALLS: '1',
      ...(process.env.PYTHONPATH ? { PYTHONPATH: process.env.PYTHONPATH } : {}),
    })
    for (const key of ['HERMES_HOME', 'HERMES_DESKTOP_USER_DATA_DIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA']) {
      expect(path.resolve(env[key]).toLowerCase().startsWith(path.resolve(sandbox.root).toLowerCase()), `${key} is under the sandbox`).toBe(true)
    }
    expect(env.HERMES_DESKTOP_APP_NAME).not.toBe('Hermes')
    expect(env.HERMES_DESKTOP_APP_NAME).toContain('HermesCoreE2E')
    expect(path.resolve(env.HERMES_DESKTOP_HERMES_ROOT).toLowerCase()).toBe(path.resolve(REPO).toLowerCase())
    const sandboxMarkers = [sandbox.root, env.HERMES_DESKTOP_APP_NAME, COMPANION, SLUG]

    // ── launch: the harness launch plus Chromium's fake microphone, so voice.start opens a real recorder ──
    fs.rmSync(VIDEO_DIR, { recursive: true, force: true })
    const launched = await _electron.launch({
      executablePath: electronBinary.resolveElectronBinary([DESKTOP, REPO]),
      args: [DESKTOP, '--disable-gpu', '--no-sandbox', '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${wav}%noloop`],
      env,
      cwd: DESKTOP,
      recordVideo: { dir: VIDEO_DIR, size: { width: 1600, height: 1000 } },
    })
    app = launched
    const page = await app.firstWindow()
    // Every gateway socket the window opens and every frame it sends: the receipt names the socket (and its
    // profile scope) that carried each turn.
    const ws = harness.recordWebSockets(page)
    const socketLabel = (id: number) => {
      const url = ws.sockets[id]?.url ?? ''
      const scoped = /[?&]profile=([^&]+)/.exec(url)
      return { id, profile: scoped ? decodeURIComponent(scoped[1]) : '', path: url.replace(/^wss?:\/\/[^/]+/, '').replace(/([?&])token=[^&]+/g, '$1token=…') }
    }
    const framesFor = (marker: string) => ws.sent
      .filter(frame => JSON.stringify(frame.params ?? '').includes(marker))
      .map(frame => ({ ...socketLabel(frame.socket), method: frame.method, session_id: (frame.params && (frame.params.session_id || frame.params.stored_session_id)) || null }))
    // The renderer's own words (the pane logs a refused pick with console.error) ride into the receipts.
    const consoleLines: string[] = []
    page.on('console', message => {
      if (message.type() === 'error' || message.type() === 'warning' || /avatar-map|voice|companion/i.test(message.text())) {
        consoleLines.push(`${message.type()}: ${message.text().slice(0, 300)}`)
      }
    })
    page.on('pageerror', error => consoleLines.push(`pageerror: ${String(error?.message || error).slice(0, 300)}`))
    proof.consoleLines = consoleLines
    waitForGateway(sandbox.hermesHome)
    await waitForComposer(page, harness.composer)
    const sandboxPid = lockPid(sandbox.hermesHome)
    expect(sandboxPid, 'the sandbox has its own gateway').not.toBeNull()
    expect(sandboxPid).not.toBe(liveBefore.gatewayPid)
    const backends = harness.backendProcesses(sandbox)
    proof.sandboxGateway = { pid: sandboxPid, backends: backends.map((proc: { pid: number; cmdline: string }) => ({ pid: proc.pid, cmdline: proc.cmdline.slice(0, 200) })) }
    for (const proc of backends) {
      expect(proc.cmdline.toLowerCase().includes(liveTree), 'the sandbox gateway does not run from the live install tree').toBe(false)
    }

    // A real already-set-up Desktop: plugin consent given, onboarding done (apps/desktop/src/store/onboarding.ts).
    await page.evaluate(({ plugin, voicePlugin }) => {
      const key = 'hermes.desktop.pluginDecisions.v2'
      const current = JSON.parse(localStorage.getItem(key) || '{}') as Record<string, boolean>
      current[plugin] = true
      current[voicePlugin] = true
      localStorage.setItem(key, JSON.stringify(current))
      localStorage.setItem('hermes-desktop-onboarded-v1', '1')
      localStorage.setItem('hermes-onboarding-skipped-v1', '1')
    }, { plugin: PLUGIN, voicePlugin: VOICE_PLUGIN })
    await page.reload({ waitUntil: 'domcontentloaded' })
    await waitForComposer(page, harness.composer)
    await failIfOnboardingOverlay(page)

    // ── 1. the companion's chat, focused, on a SECONDARY route, while the window's primary stays the other bot ──
    // Order matters, and it is the GM's order. Her Bot Chat is opened from the roster FIRST, while the host still
    // serves her as `primary-shared` (the shared socket carries `profile`, so the chat is minted in HER profile,
    // the way Solara's chat has existed for weeks). Only then is her route split: from the next session call on
    // she rides a SECOND socket to the same gateway (`via=secondary`, the #120005 topology the GM's failing call
    // ran on), and her existing chat is served by session id. A split BEFORE the open mints the chat over the
    // forced second socket, which is not profile-scoped, so it lands in the default profile: a harness topology,
    // not the GM's (seen 12/2 02:12-02:28, three runs).
    await openBots(page)
    const rows = await rosterTexts(page)
    proof.rosterRows = rows
    // Rows carry the profile in data-roster-key (`local/<profile>`); the visible label is a humanized name.
    const row = page.locator(`[data-roster-key*="${COMPANION}"]`).first()
    await expect(row, `a roster row for ${COMPANION} (rows: ${JSON.stringify(rows)})`).toBeVisible({ timeout: 60_000 })
    await row.click()
    const composer = harness.composer(page)
    await expect(composer).toBeVisible({ timeout: 60_000 })
    // Her chat is real only once its registry row is in HER state.db and the window is on it. The pane's Call
    // pill comes earlier (the owner hint is set the moment the open starts), and a line typed in that gap goes out
    // as a new chat on the ambient backend: 12/2 02:12-02:42, five runs, the typed turn landed in the primary as
    // agent:main while her Bot Chat was still being minted (its kickoff turn arrived 1.3 s after the typed one).
    const settleStart = Date.now()
    await expect.poll(() => botChatRow(companionState)?.id ?? null, { timeout: 90_000, message: 'her Bot Chat row is in her state.db' }).not.toBeNull()
    const herChat = botChatRow(companionState)!
    await expect.poll(() => harness.currentSessionId(page), { timeout: 60_000, message: 'the window is on her Bot Chat' }).toBe(herChat.id)
    // A brand-new chat may get the bot's own kickoff turn; let the gateway finish it so the typed turn is a clean turn.
    await expect.poll(() => countInbound(companionGatewayLog) === countSent(companionGatewayLog), { timeout: 60_000, message: 'no turn is running on her chat' }).toBe(true)
    const call = await callOffered(page, 'on her chat, before the route split')
    proof.ownerSettledMs = Date.now() - settleStart
    proof.herChat = { id: herChat.id, messagesBeforeTyped: botChatRow(companionState)?.message_count ?? 0 }
    await harness.splitProfileRoute(app, COMPANION)
    await shot(page, 'companion-chat')

    const before = { companionInbound: countInbound(companionGatewayLog), rootInbound: countInbound(gatewayLog), companionAgent: sizeOf(companionAgentLog) }
    provider.script(TYPED_MARKER, [{ text: [`typed reply ${TYPED_MARKER}`] }])
    await harness.send(page, `${TYPED_MARKER} hello from the typed baseline`, 'Enter', ws)
    proof.typedFrames = framesFor(TYPED_MARKER)
    proof.sockets = ws.sockets.map(socket => ({ ...socketLabel(socket.id), closed: socket.closed }))
    // The send is the first session call after the split: it re-asks the host for her route and dials the second socket.
    await expect.poll(() => routeLines(sandboxDesktopLog, COMPANION).at(-1) ?? '', { timeout: 60_000, message: `the Desktop routes ${COMPANION} as a secondary for her turn` }).toMatch(/via=secondary/)
    proof.route = routeLines(sandboxDesktopLog, COMPANION).at(-1)
    await expect.poll(() => userRows(companionState, TYPED_MARKER), { timeout: 60_000, message: 'the typed turn is stored in the companion profile' }).toBe(1)
    expect(userRows(rootState, TYPED_MARKER), 'the typed turn is not stored in the primary profile').toBe(0)
    await expect.poll(() => countInbound(companionGatewayLog), { timeout: 60_000, message: "the companion's gateway log has the inbound typed turn" }).toBeGreaterThan(before.companionInbound)
    expect(countInbound(gatewayLog), "the primary's gateway log logged no inbound turn for her chat").toBe(before.rootInbound)
    await expect.poll(() => sizeOf(companionAgentLog), { timeout: 60_000, message: "the companion's own agent log grew: her agent ran the turn" }).toBeGreaterThan(before.companionAgent)
    await expect(page.getByText(`typed reply ${TYPED_MARKER}`).first()).toBeVisible({ timeout: 60_000 })
    proof.typedTurn = { companionInbound: countInbound(companionGatewayLog), rootInbound: countInbound(gatewayLog), companionAgentGrewBy: sizeOf(companionAgentLog) - before.companionAgent }

    // ── 2. Call is offered for THIS chat and the call pane reaches HER plugin API ──────────────────────
    await expect(call, 'Call is still offered after her typed turn').toBeVisible({ timeout: 30_000 })
    await call.click()
    await page.getByTestId('avatar-call').waitFor({ timeout: 60_000 })
    await shot(page, 'call-open')
    await expect.poll(() => playerRow(companionOps)?.open, { timeout: 60_000, message: 'POST /state reached the companion plugin API (her ops.db has the player row)' }).toBe(true)
    expect(fs.existsSync(rootOps), 'the primary profile got no avatar-map state').toBe(false)
    // /clips served HER fixture library: the call page names her and her scene, her player is on a fixture rest
    // clip, and the report in HER ops.db says the same.
    const fixtureIds = new Set(readManifest(libraryDir).segments.map((segment: { id: string }) => segment.id))
    await expect(page.getByText(`Call with ${SLUG}`).first()).toBeVisible({ timeout: 30_000 })
    await expect(page.getByText('Kitchen, morning').first()).toBeVisible({ timeout: 30_000 })
    await expect.poll(async () => {
      const id = await page.getByTestId('avatar-her').getAttribute('data-playing').catch(() => null)
      return Boolean(id && fixtureIds.has(id))
    }, { timeout: 60_000, message: 'a fixture clip is playing on the call' }).toBe(true)
    const player = playerRow(companionOps)
    expect(player?.sceneSet, "her ops.db report names her scene set").toBe(SCENE)
    expect(fixtureIds.has(String(player?.playing)), 'her ops.db report names a fixture clip').toBe(true)
    proof.call = { player, rootOpsExists: fs.existsSync(rootOps) }

    // ── 3. Review ▸ Approve (in the She's here tile, right dock) posts /segments/approve to HER plugin API ──
    const tabsSeen = await showDockPane(page, `${PLUGIN}:tile`, /she's here/i)
    const reviewCheck = page.getByTestId(`avatar-review-check-${PENDING_ID}`)
    const reviewShown = await reviewCheck.waitFor({ state: 'visible', timeout: 60_000 }).then(() => true).catch(() => false)
    if (!reviewShown) {
      proof.dock = { seen: tabsSeen, tile: await hiddenBecause(page, 'avatar-tile-on-call'), review: await hiddenBecause(page, `avatar-review-check-${PENDING_ID}`) }
      await shot(page, 'dock-diagnostic')
      throw new Error(`the Review panel in the She's here tile is not on screen; dock: ${JSON.stringify(proof.dock)}`)
    }
    await reviewCheck.check({ timeout: 60_000 })
    await page.getByTestId('avatar-review-approve').click()
    // The receipt is HER manifest on disk: the route flips the row to ready and keeps his words. The Review panel
    // retires itself once nothing is pending, and the approved move shows up as a chip.
    const pendingRow = () => readManifest(libraryDir).segments.find((segment: { id: string }) => segment.id === PENDING_ID)
    await expect.poll(() => pendingRow()?.state, { timeout: 60_000, message: 'POST /segments/approve reached the companion plugin API (her manifest flips the clip to ready)' }).toBe('ready')
    const approved = pendingRow()
    expect(approved?.tags?.words, 'the approve carried his words to the companion manifest').toBe(PENDING_WORDS)
    await expect(page.getByText(new RegExp(`^${PENDING_WORDS}`)).first(), 'the approved move is offered as a chip').toBeVisible({ timeout: 30_000 })
    await shot(page, 'review-approved')
    proof.approve = { state: approved?.state, words: approved?.tags?.words }

    // ── 4. the spoken turn lands in HER gateway ───────────────────────────────────────────────────────
    provider.script(SPOKEN_MARKER, [{ text: [`spoken reply ${SPOKEN_MARKER}`] }])
    await page.evaluate(line => localStorage.setItem('hermes.e2e.voiceLine', line), `${SPOKEN_MARKER} this is the spoken line`)
    const beforeSpoken = { companionInbound: countInbound(companionGatewayLog), rootInbound: countInbound(gatewayLog), companionAgent: sizeOf(companionAgentLog) }
    // The spoken line is pressed from the chat screen (the call stays open; the composer's mic is the recorder).
    if (await page.getByTestId('avatar-call').count()) {
      await page.goBack().catch(() => undefined)
    }
    await expect(harness.composer(page)).toBeVisible({ timeout: 60_000 })
    const say = page.getByTestId('e2e-voice-line-say').first()
    await expect(say, 'the e2e voice-line button is in the composer actions').toBeVisible({ timeout: 30_000 })
    await say.click()
    const result = page.getByTestId('e2e-voice-line-result').first()
    await expect(result).toHaveAttribute('data-state', /spoken|error/, { timeout: 60_000 })
    const outcome = await result.getAttribute('data-state')
    const detail = (await result.getAttribute('title').catch(() => '')) || ''
    proof.spoken = { outcome, detail }
    if (outcome !== 'spoken') {
      await dump('voice-line', page)
      throw new Error(`host.voice.start + host.voice.submitLine did not produce a spoken turn: ${detail}`)
    }
    await expect.poll(() => userRows(companionState, SPOKEN_MARKER), { timeout: 60_000, message: 'the spoken turn is stored in the companion profile' }).toBe(1)
    expect(userRows(rootState, SPOKEN_MARKER), 'the spoken turn is not stored in the primary profile').toBe(0)
    await expect.poll(() => countInbound(companionGatewayLog), { timeout: 60_000, message: "the companion's gateway log has the inbound spoken turn" }).toBeGreaterThan(beforeSpoken.companionInbound)
    expect(countInbound(gatewayLog), "the primary's gateway log logged no inbound turn for the spoken line").toBe(beforeSpoken.rootInbound)
    await expect.poll(() => sizeOf(companionAgentLog), { timeout: 60_000, message: "the companion's own agent log grew: her agent ran the spoken turn" }).toBeGreaterThan(beforeSpoken.companionAgent)
    await expect.poll(() => provider.completions.some((entry: { marker: null | string }) => entry.marker === SPOKEN_MARKER), { timeout: 60_000 }).toBe(true)
    await shot(page, 'spoken-line')
    proof.spokenTurn = { companionInbound: countInbound(companionGatewayLog), rootInbound: countInbound(gatewayLog), companionAgentGrewBy: sizeOf(companionAgentLog) - beforeSpoken.companionAgent }

    // ── 5. on another bot's chat the pane offers the chooser (SDK parts, profile under the name), and a pick
    //       opens HER existing chat: no new chat, no newChat, the pane follows the focused owner live ────────
    // End the call first: while a call is open the tile shows the on-call strip, not the chooser. The statusbar's
    // "On a call" pill is the way back to the call page (AC 42) and sits clear of the sidebars.
    if (!(await page.getByTestId('avatar-call').count())) {
      await page.getByTestId('avatar-statusbar').first().click()
      await page.getByTestId('avatar-call').waitFor({ timeout: 30_000 })
    }
    await page.getByTestId('avatar-end').click()
    await expect(harness.composer(page)).toBeVisible({ timeout: 60_000 })
    await shot(page, 'call-ended')
    await openBots(page)
    const allRows = await rosterTexts(page)
    const primaryRow = page.locator(`[data-roster-key]:not([data-roster-key*="${COMPANION}"])`).first()
    await expect(primaryRow, `a roster row for the primary bot (rows: ${JSON.stringify(allRows)})`).toBeVisible({ timeout: 60_000 })
    await primaryRow.click()
    await expect(harness.composer(page)).toBeVisible({ timeout: 60_000 })
    await showDockPane(page, `${PLUGIN}:tile`, /she's here/i)
    const chooser = page.getByTestId('companion-chooser')
    await expect(chooser, 'the pane on the primary chat asks who it is for').toBeVisible({ timeout: 60_000 })
    await expect(chooser).toContainText('Pick who this pane is for.')
    await expect(chooser, 'the chooser says whose chat this is').toContainText(`This is ${PRIMARY}'s chat`)
    // The rows are SDK ListRows (name, profile hint under it, a Use this button); the SDK keeps its own DOM, so
    // the row is read the way a person reads it: by its words and its button.
    const useThis = chooser.getByRole('button', { name: 'Use this' })
    await expect(useThis.first(), 'the companion is offered, by companion.slug').toBeVisible({ timeout: 30_000 })
    await expect(chooser, 'the row shows her name').toContainText(SLUG)
    await expect(chooser, 'the row shows her profile under the name').toContainText(COMPANION)
    expect(await useThis.count(), 'only profiles with companion.slug are offered (the primary has none)').toBe(1)
    await shot(page, 'chooser-on-primary')
    const sessionsBeforePick = { companion: sessionCount(companionState), root: sessionCount(rootState) }
    const hash = () => page.evaluate(() => window.location.hash).catch(() => '')
    proof.pick = { hashBefore: await hash(), consoleBefore: consoleLines.length }
    await useThis.first().click()
    // A Bot Mode open waits for her gateway and her transcript (the SDK's hydration budget, retried once).
    await expect(page.locator(`[data-testid="companion-name"][data-profile="${COMPANION}"]`).first(), 'the pane follows the focused owner to her chat after the pick').toBeVisible({ timeout: 150_000 })
    proof.pick.hashAfter = await hash()
    await expect(page.getByText(`typed reply ${TYPED_MARKER}`).first(), 'the pick opened her EXISTING chat').toBeVisible({ timeout: 60_000 })
    expect(sessionCount(companionState), 'the pick created no chat in the companion profile').toBe(sessionsBeforePick.companion)
    expect(sessionCount(rootState), 'the pick created no chat in the primary profile').toBe(sessionsBeforePick.root)
    await shot(page, 'pick-opens-her-chat')
    proof.chooser = { offered: 1, pickedProfile: COMPANION, sessions: sessionsBeforePick }

    // ── 6. the GM's Desktop never saw any of it ───────────────────────────────────────────────────────
    proof.live = assertLiveUntouched(liveBefore, sandboxMarkers)
    proof.shots = shots
    proof.result = 'PASS'
  } catch (error) {
    proof.result = 'FAIL'
    proof.error = String((error as Error)?.message || error)
    const failedPage = app ? await app.firstWindow().catch(() => undefined) : undefined
    proof.hashAtFail = failedPage ? await failedPage.evaluate(() => window.location.hash).catch(() => '') : ''
    await dump('fail', failedPage).catch(() => undefined)
    throw error
  } finally {
    // The video is written when the window closes, so the proof lists it after the close.
    if (app) {
      await app.close().catch(() => undefined)
    }
    proof.video = fs.existsSync(VIDEO_DIR) ? fs.readdirSync(VIDEO_DIR).filter(name => name.endsWith('.webm')).map(name => path.join(VIDEO_DIR, name)) : []
    fs.writeFileSync(path.join(OUT, 'proof.json'), JSON.stringify(proof, null, 2))
    harness.stopSandboxGatewayDaemons(sandbox.root, sandbox.hermesHome)
    await provider.close().catch(() => undefined)
    sandbox.cleanup({ keep: KEEP })
  }
})
