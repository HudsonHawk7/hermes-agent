/**
 * The Kalshi desk on a phone, through the web dashboard. The real `hermes dashboard` server from this checkout runs
 * on an isolated HERMES_HOME (seed-phone-home.py) bound to 127.0.0.1 with its password gate on, and Chromium opens it
 * at 390 x 844 with touch. The test signs in with its own random password, reaches the desk through the dashboard's
 * own navigation (Open navigation, then the Plugins group, then "Kalshi desk"), and works it by tap.
 *
 * Run it with run-kalshi-phone.sh, which checks and sets:
 *   KALSHI_PHONE_PYTHON         an interpreter with this checkout's dependencies (never the live install's tree)
 *   KALSHI_WEB_DIST             a built dashboard SPA (web/ `npm run build` output), served as HERMES_WEB_DIST
 *   KALSHI_STANDIN_BASE         the Kalshi stand-in's base, http://127.0.0.1:<port>/trade-api/v2
 *   KALSHI_STANDIN_SPOT_REST    the stand-in's spot price, http://127.0.0.1:<port>/...
 *   KALSHI_STANDIN_SPOT_STREAM  the stand-in's spot stream, ws://127.0.0.1:<port>/...
 *   KALSHI_PHONE_SANDBOX        the sandbox root (a fresh home is made inside it per run)
 *   KALSHI_PHONE_PROOF_DIR      where the pictures, the server log and the measured poll rate go
 * The stand-in is not part of this branch: the desk reads only the three kalshi.* addresses above, so any server that
 * answers the public Kalshi and Coinbase shapes on 127.0.0.1 serves. Every browser request off 127.0.0.1 is aborted
 * and fails the test; the desk's own reads go to the stand-in. Nothing is sent to Kalshi.
 *
 * What it proves: the desk shows on the phone layout with prices; a paper buy and a paper close work by tap; every
 * desk control is a 44 px target and every control on the page has an accessible name; no desk text is under 14 px in
 * a real browser (container queries included, which jsdom skips); a hover note shows on tap; Move up reorders and the
 * order survives a reload; /live is read once a second while the page is visible and not at all while it is hidden;
 * no answer carries a private key or the test's password; no console warning or error. A picture per step.
 */
import { execFileSync, spawn, spawnSync, type ChildProcess } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { chromium, expect, test, type Browser, type BrowserContext, type CDPSession, type Page } from '@playwright/test'

// The committed bundles under test; `git hash-object` of each, refreshed whenever build.mjs output changes.
const DASHBOARD_BUNDLE_BLOB = 'eec8bb24f796d9e10430e48cc00af0e90313dd2d'
const DASHBOARD_STYLE_BLOB = 'ed91e45a8918261d550f9f731cfd52053e06e201'

const WT = process.env.KALSHI_PHONE_WT || path.resolve(__dirname, '..', '..', '..', '..')
const PLUGIN = path.join(WT, 'plugins', 'kalshi_desk')
const PY = required('KALSHI_PHONE_PYTHON')
const WEB_DIST = required('KALSHI_WEB_DIST')
const SANDBOX_ROOT = required('KALSHI_PHONE_SANDBOX')
const PROOF = required('KALSHI_PHONE_PROOF_DIR')
const API = '/api/plugins/kalshi_desk'
const PHONE = { width: 390, height: 844 }
const TOUCH_PX = 44
const TEXT_PX = 14
const PEM_PRIVATE = /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/
const READY = /HERMES_DASHBOARD_READY port=(\d+)/
const STRIP_SUFFIXES = ['_API_KEY', '_TOKEN', '_BASE_URL', '_SECRET', '_ACCESS_KEY', '_KEY_ID', '_KEY', '_PASSWORD', '_PASSWORD_HASH']
const STRIP_PREFIXES = ['HERMES_', 'KALSHI_', 'OPENAI', 'ANTHROPIC', 'OPENROUTER', 'AWS_', 'AZURE_', 'GOOGLE_', 'GEMINI',
  'PYTEST_', 'NOUS_', 'XAI_', 'LLM_', 'CUSTOM_', 'TERMINAL_', 'DASH_']
const INTERACTIVE = new Set(['button', 'link', 'textbox', 'searchbox', 'combobox', 'listbox', 'checkbox', 'radio', 'switch',
  'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'spinbutton', 'slider'])

function required(name: string): string {
  const value = process.env[name]
  if (!value) throw new Error(`${name} is required (run-kalshi-phone.sh sets it)`)
  return value
}

const USER = 'kalshi-phone-e2e'
const PASSWORD = crypto.randomBytes(24).toString('base64url')
const sandbox = path.join(SANDBOX_ROOT, `phone-${new Date().toISOString().replace(/[:.]/g, '-')}`)
const fakeHome = path.join(sandbox, 'home')
const hermesHome = path.join(fakeHome, '.hermes')

let server: ChildProcess | null = null
let base = ''
let browser: Browser
let context: BrowserContext
let page: Page
let cdp: CDPSession
const noise: string[] = []
const offsite: string[] = []
const answers: { url: string, text: string }[] = []
const liveAt: number[] = []
let shotNo = 0

function childEnv(extra: Record<string, string> = {}): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {}
  for (const [key, value] of Object.entries(process.env)) {
    if (STRIP_SUFFIXES.some(suffix => key.toUpperCase().endsWith(suffix)) || STRIP_PREFIXES.some(prefix => key.toUpperCase().startsWith(prefix))) continue
    if (/^(https?|all)_proxy$/i.test(key)) continue
    env[key] = value
  }
  return {
    ...env,
    HOME: fakeHome,
    USERPROFILE: fakeHome,
    HERMES_HOME: hermesHome,
    HERMES_WEB_DIST: WEB_DIST,
    HERMES_DISABLE_LAZY_INSTALLS: '1',
    PYTHONPATH: WT,
    NO_PROXY: '127.0.0.1,localhost',
    no_proxy: '127.0.0.1,localhost',
    NO_COLOR: '1',
    ...extra,
  }
}

function seedHome() {
  const result = spawnSync(PY, ['-B', path.join(__dirname, 'seed-phone-home.py'), hermesHome], {
    cwd: WT,
    encoding: 'utf8',
    windowsHide: true,
    env: childEnv({
      KALSHI_PHONE_SANDBOX: sandbox,
      KALSHI_PHONE_USER: USER,
      KALSHI_PHONE_PASSWORD: PASSWORD,
      KALSHI_STANDIN_BASE: required('KALSHI_STANDIN_BASE'),
      KALSHI_STANDIN_SPOT_REST: required('KALSHI_STANDIN_SPOT_REST'),
      KALSHI_STANDIN_SPOT_STREAM: required('KALSHI_STANDIN_SPOT_STREAM'),
    }),
  })
  if (result.status !== 0) throw new Error(`seed-phone-home.py failed (${result.status}): ${result.stderr}`)
}

function startDashboard(): Promise<number> {
  const log = fs.createWriteStream(path.join(PROOF, 'dashboard.log'), { flags: 'a' })
  const child = spawn(PY, ['-B', '-m', 'hermes_cli.main', 'dashboard', '--no-open', '--skip-build', '--host', '127.0.0.1', '--port', '0'], {
    cwd: WT,
    env: childEnv(),
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  server = child
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('the dashboard did not report its port in 120 s; see dashboard.log')), 120_000)
    let pending = ''
    child.stdout!.on('data', chunk => {
      log.write(chunk)
      pending += String(chunk)
      const found = READY.exec(pending)
      if (found) {
        clearTimeout(timer)
        resolve(Number(found[1]))
      }
    })
    child.stderr!.on('data', chunk => log.write(chunk))
    child.on('exit', code => {
      clearTimeout(timer)
      reject(new Error(`the dashboard exited (${code}) before it was ready; see dashboard.log`))
    })
  })
}

// By pid, the tree this spec started and nothing else.
function stopDashboard() {
  if (!server || server.pid == null || server.exitCode != null) return
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(server.pid), '/T', '/F'], { windowsHide: true })
  else server.kill('SIGTERM')
}

async function shot(name: string, fullPage = false) {
  shotNo += 1
  await page.screenshot({ path: path.join(PROOF, `${String(shotNo).padStart(2, '0')}-${name}.png`), fullPage })
}

function quiet(step: string) {
  expect(noise.splice(0), `${step}: no console warning or error`).toEqual([])
  expect(offsite.splice(0), `${step}: no request off 127.0.0.1`).toEqual([])
}

async function canvasTitles(): Promise<string[]> {
  return page.locator('.kd-canvas [data-widget] .kd-w-head h2').allTextContents()
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async () => {
  fs.mkdirSync(PROOF, { recursive: true })
  fs.mkdirSync(sandbox, { recursive: true })
  seedHome()
  const port = await startDashboard()
  base = `http://127.0.0.1:${port}`
  browser = await chromium.launch()
  context = await browser.newContext({ viewport: PHONE, screen: PHONE, deviceScaleFactor: 3, isMobile: true, hasTouch: true })
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.hostname === '127.0.0.1') return route.continue()
    offsite.push(url.href)
    return route.abort()
  })
  page = await context.newPage()
  cdp = await context.newCDPSession(page)
  page.on('console', message => {
    if (message.type() === 'error' || message.type() === 'warning') noise.push(`console.${message.type()}: ${message.text()}`)
  })
  page.on('pageerror', error => noise.push(`page error: ${error.message}`))
  page.on('request', request => {
    if (new URL(request.url()).pathname === `${API}/live`) liveAt.push(Date.now())
  })
  page.on('response', async response => {
    const url = new URL(response.url())
    if (url.hostname !== '127.0.0.1') return
    if (url.pathname.startsWith('/api/') && response.status() >= 400 && response.status() !== 401) noise.push(`${response.status()} ${url.pathname}`)
    const type = response.headers()['content-type'] || ''
    if (/json|html/.test(type)) answers.push({ url: url.pathname, text: await response.text().catch(() => '') })
  })
})

test.afterAll(async () => {
  await browser?.close()
  stopDashboard()
})

test('the desk on a phone through the dashboard', async () => {
  await test.step('the bundles under test are the committed ones', () => {
    const blob = (file: string) => execFileSync('git', ['-C', WT, 'hash-object', file], { encoding: 'utf8', windowsHide: true }).trim()
    expect(blob(path.join(PLUGIN, 'dashboard', 'dist', 'index.js'))).toBe(DASHBOARD_BUNDLE_BLOB)
    expect(blob(path.join(PLUGIN, 'dashboard', 'dist', 'style.css'))).toBe(DASHBOARD_STYLE_BLOB)
  })

  await test.step('sign in the way the phone does', async () => {
    await page.goto(`${base}/`)
    await expect(page.locator('input[name="username"]')).toBeVisible()
    await shot('sign-in')
    await page.locator('input[name="username"]').fill(USER)
    await page.locator('input[name="password"]').fill(PASSWORD)
    await page.getByRole('button', { name: 'Sign in' }).tap()
    await expect(page.getByRole('button', { name: 'Open navigation' })).toBeVisible({ timeout: 30_000 })
    await shot('signed-in')
    quiet('sign in')
  })

  await test.step('reach the desk through the dashboard navigation', async () => {
    await page.getByRole('button', { name: 'Open navigation' }).tap()
    const plugins = page.getByRole('group', { name: 'Plugins' })
    await expect(plugins).toBeVisible()
    await shot('navigation')
    await plugins.getByRole('link', { name: 'Kalshi desk' }).tap()
    await expect(page).toHaveURL(/\/kalshi$/)
    await expect(page.locator('.kd-dash[data-layout="phone"]')).toBeVisible({ timeout: 30_000 })
    quiet('navigation')
  })

  await test.step('the desk shows one column with prices and no drag grid', async () => {
    await expect(page.locator('.kd-tk-side .v')).toHaveText([/^\d+¢$/, /^\d+¢$/], { timeout: 30_000 })
    await expect(page.locator('.kd-tk-market')).not.toHaveText('')
    await expect(page.locator('.kd-live')).toBeVisible()
    expect(await page.locator('.kd-resize, .kd-grip, [draggable="true"]').count()).toBe(0)
    const columns = await page.locator('.kd-canvas').evaluate(node => getComputedStyle(node).gridTemplateColumns.trim().split(/\s+/).length)
    expect(columns).toBe(1)
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(wide, 'nothing pushes the page sideways').toBeLessThanOrEqual(0)
    await shot('desk')
    await shot('desk-whole', true)
    quiet('desk')
  })

  await test.step('a paper buy by tap', async () => {
    const posted = page.waitForResponse(response => new URL(response.url()).pathname === `${API}/paper` && response.request().method() === 'POST')
    await page.getByRole('button', { name: 'Add paper fill' }).tap()
    expect((await posted).status()).toBe(200)
    await expect(page.locator('.kd-write-done')).toHaveText(/^Paper buy filled: 1 (YES|NO) on .+ at \d+¢, the order book's ask\. Nothing was sent to Kalshi\.$/)
    await expect(page.locator('.kd-ticket button[aria-label^="Close "]')).toHaveCount(1)
    await shot('paper-buy')
    quiet('paper buy')
  })

  await test.step('a paper close by tap', async () => {
    const close = page.locator('.kd-ticket button[aria-label^="Close "]')
    const label = await close.getAttribute('aria-label')
    const posted = page.waitForResponse(response => new URL(response.url()).pathname === `${API}/paper/close`)
    await close.tap()
    expect((await posted).status()).toBe(200)
    await expect(page.locator(`button[aria-label="${label}"]`)).toHaveCount(0)
    await shot('paper-close')
    quiet('paper close')
  })

  await test.step('every widget the registry holds on the canvas', async () => {
    await page.getByRole('button', { name: 'Reset layout' }).tap()
    for (;;) {
      await page.getByRole('button', { name: '+ Widget' }).tap()
      const add = page.locator('.kd-menu button[aria-label^="Add "]').first()
      if (await add.count() === 0) {
        await page.getByRole('button', { name: '+ Widget' }).tap()
        break
      }
      await add.tap()
    }
    await shot('every-widget', true)
    quiet('every widget')
  })

  await test.step('every desk control is a 44 px target; every control on the page has a name', async () => {
    const small = await page.locator('.kd-dash').evaluate((root, min) => {
      const found: string[] = []
      for (const node of root.querySelectorAll('button, input, select, summary, a[href], [role="button"]')) {
        const box = node.getBoundingClientRect()
        if (box.width === 0 && box.height === 0) continue
        const button = node.tagName === 'BUTTON' || node.getAttribute('role') === 'button'
        if (box.height < min || (button && box.width < min)) found.push(`${node.tagName.toLowerCase()} "${(node.getAttribute('aria-label') || node.textContent || '').trim().slice(0, 40)}" ${Math.round(box.width)}x${Math.round(box.height)}`)
      }
      return found
    }, TOUCH_PX)
    expect(small).toEqual([])
    const { nodes } = await cdp.send('Accessibility.getFullAXTree')
    const nameless = nodes
      .filter(node => !node.ignored && INTERACTIVE.has(String(node.role?.value)) && !String(node.name?.value ?? '').trim())
      .map(node => `${node.role?.value} #${node.backendDOMNodeId}`)
    expect(nameless).toEqual([])
    quiet('controls')
  })

  await test.step('no desk text under 14 px in a real browser', async () => {
    const tiny = await page.locator('.kd-dash').evaluate((root, min) => {
      const found: string[] = []
      for (const node of root.querySelectorAll('*')) {
        if (node.tagName === 'STYLE') continue
        const own = [...node.childNodes].some(child => child.nodeType === 3 && (child.textContent || '').trim())
        if (!own && node.tagName.toLowerCase() !== 'text') continue
        const box = node.getBoundingClientRect()
        if (box.width === 0 && box.height === 0) continue
        const size = parseFloat(getComputedStyle(node).fontSize)
        if (size < min) found.push(`${node.tagName.toLowerCase()}.${String(node.getAttribute('class') || '').replace(/\s+/g, '.')} "${(node.textContent || '').trim().slice(0, 30)}" ${size}px`)
      }
      return found
    }, TEXT_PX)
    expect(tiny).toEqual([])
  })

  await test.step('a hover note shows on tap', async () => {
    const owner = page.locator('.kd-owner')
    const note = await owner.getAttribute('title')
    await owner.tap()
    await expect(page.locator('.kd-tip p')).toHaveText(note || '')
    await shot('tap-note')
    await page.getByRole('button', { name: 'Hide' }).tap()
    await expect(page.locator('.kd-tip')).toHaveCount(0)
    quiet('tap note')
  })

  await test.step('Move up reorders by tap and the order survives a reload', async () => {
    const before = await canvasTitles()
    await page.getByRole('button', { name: `Move ${before[1]} up` }).tap()
    const moved = [before[1], before[0], ...before.slice(2)]
    expect(await canvasTitles()).toEqual(moved)
    await shot('moved')
    await page.reload()
    await expect(page.locator('.kd-dash[data-layout="phone"]')).toBeVisible({ timeout: 30_000 })
    expect(await canvasTitles()).toEqual(moved)
    quiet('move')
  })

  await test.step('/live once a second while visible', async () => {
    await page.waitForTimeout(3_000)
    const from = Date.now()
    await page.waitForTimeout(10_000)
    const reads = liveAt.filter(at => at >= from && at < from + 10_000).length
    fs.writeFileSync(path.join(PROOF, 'poll-rate.txt'), `visible: ${reads} GET ${API}/live in 10 s\n`)
    test.info().annotations.push({ type: 'poll rate', description: `visible: ${reads} /live in 10 s` })
    expect(reads).toBeGreaterThanOrEqual(9)
    expect(reads).toBeLessThanOrEqual(11)
    quiet('poll visible')
  })

  await test.step('no /live read while the page is hidden', async () => {
    const other = await context.newPage()
    await other.goto('about:blank')
    await other.bringToFront()
    expect(await page.evaluate(() => document.visibilityState), 'this Chromium hides a tab behind another').toBe('hidden')
    await page.waitForTimeout(2_000)
    const from = Date.now()
    await page.waitForTimeout(10_000)
    const reads = liveAt.filter(at => at >= from).length
    fs.appendFileSync(path.join(PROOF, 'poll-rate.txt'), `hidden: ${reads} GET ${API}/live in 10 s\n`)
    test.info().annotations.push({ type: 'poll rate', description: `hidden: ${reads} /live in 10 s` })
    expect(reads).toBe(0)
    await page.bringToFront()
    await other.close()
    quiet('poll hidden')
  })

  await test.step('no answer carries a private key or the password', () => {
    expect(answers.length).toBeGreaterThan(20)
    const leaks = answers.filter(({ text }) => PEM_PRIVATE.test(text) || text.includes(PASSWORD)).map(({ url }) => url)
    expect(leaks).toEqual([])
  })
})
