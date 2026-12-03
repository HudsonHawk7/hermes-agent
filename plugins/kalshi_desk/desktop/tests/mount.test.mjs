// Loads the shipped plugin.js against Desktop React's real exports and drives it through the DOM: every widget, the
// /kalshi page on the pane's own store, and the timers through fake intervals. A stub that supplies `h` would hide the
// mount failure: React 19 has no `h`. Tests named P<n> answer that finding of the pane review (REVIEW-pane-1.md);
// A to I name the parts of milestone 2.
import test, { afterEach } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { clockLabel, shortClock, untilCloseWords } from '../src/format.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const BUNDLE = join(HERE, '..', 'plugin.js')
const SOURCE = join(HERE, '..', 'src', 'plugin.mjs')
// Parent 36ddf568 Tools/hermes-force-media/kalshi/desktop/plugin.js.
// This is the file Desktop rejected, not a hand-built { id, setup } object.
// git blob bda24078d234f2bda7942e193e85882547b75a0a.
const REJECTED_BUNDLE = join(HERE, 'fixtures', 'plugin-36ddf568.js')
const REJECTED_SHA256 = '61696e33e66b1d0963f71e3339b46f81981e60be2b4426428324377782696250'

// P22: a test fails on any console.error or console.warn (React's warnings go there) and on any rejection nobody
// read. ALLOWED names a message a test means to cause; it is empty.
const ALLOWED = []
const NOISE = []
for (const level of ['error', 'warn']) {
  console[level] = (...args) => {
    NOISE.push(`console.${level}: ${args.map(arg => (arg && arg.stack) || String(arg)).join(' ')}`)
  }
}
process.on('unhandledRejection', reason => {
  NOISE.push(`unhandled rejection: ${(reason && reason.stack) || String(reason)}`)
})
afterEach(() => {
  const heard = NOISE.splice(0).filter(line => !ALLOWED.some(pattern => pattern.test(line)))
  assert.deepEqual(heard, [], 'the test logged an error or a React warning, or left a rejection unread')
})

function desktopReactDir() {
  const root = process.env.LOCALAPPDATA
  assert.ok(root, 'LOCALAPPDATA is unset; the pane must load against Desktop React, not a stub')
  const pkgPath = join(root, 'hermes', 'hermes-agent', 'apps', 'desktop', 'node_modules', 'react', 'package.json')
  assert.equal(existsSync(pkgPath), true, `Desktop React is not at ${pkgPath}`)
  const meta = JSON.parse(readFileSync(pkgPath, 'utf8'))
  assert.equal(String(meta.version).startsWith('19.'), true, `Desktop React ${meta.version} is not 19`)
  return dirname(pkgPath)
}

const REACT_DIR = desktopReactDir()
const REACT_URL = pathToFileURL(join(REACT_DIR, 'index.js')).href
const JSX_URL = pathToFileURL(join(REACT_DIR, 'jsx-runtime.js')).href
const REACT_DOM_URL = pathToFileURL(join(REACT_DIR, '..', 'react-dom', 'client.js')).href
const JSDOM_URL = pathToFileURL(join(REACT_DIR, '..', 'jsdom', 'lib', 'api.js')).href

const { JSDOM } = await import(JSDOM_URL)

// The DOM exists BEFORE react-dom loads. Loaded first, react-dom decides the page has no DOM, treats `input`
// events as unsupported and routes onChange through its keyup/selectionchange polyfill, so a dispatched input
// event never reaches a pane's onChange and a typed value looks taken when only the native DOM changed.
const dom = new JSDOM('<!DOCTYPE html><html><body><div id="root"></div></body></html>', { url: 'http://localhost/' })
globalThis.window = dom.window
globalThis.document = dom.window.document
globalThis.HTMLElement = dom.window.HTMLElement
globalThis.Element = dom.window.Element
globalThis.Node = dom.window.Node
globalThis.DocumentFragment = dom.window.DocumentFragment
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window)
globalThis.MutationObserver = dom.window.MutationObserver
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const React = await import(REACT_URL)
const { createRoot } = await import(REACT_DOM_URL)

const CT = 'America/Chicago'

// ---- fixtures ----------------------------------------------------------------------------------------------------

function ticket() {
  return {
    api_key_id: 'NULL',
    private_key: 'NULL',
    api_key_setting: 'kalshi.api_key_id',
    private_key_setting: 'kalshi.private_key',
  }
}

function shotWith(rule) {
  return {
    snapshot_time: '2026-11-29T08:18:00+00:00',
    snapshot_label: '2:18 AM CT',
    timezone: CT,
    lag: 'Public prices can lag the book by a few seconds. No key.',
    poll_seconds: null,
    poll_setting: 'kalshi.poll_seconds',
    selected: null,
    settled: [],
    bars: [],
    read: 'a written read. not a pick.',
    paper: startingBook(),
    mode: 'paper',
    modes: { paper: { available: true, reason: null }, live: { available: false, owner_desk: 'Front Office', here: 'owner-a', reason: LIVE_ELSEWHERE } },
    opening: {
      rule,
      log: [],
      day: null,
    },
    ticket: ticket(),
  }
}

const ON_RULE = {
  on: true,
  series: 'KXBTC15M',
  side: 'yes',
  max_price_cents: 55,
  contracts: 2,
  max_markets_per_day: 3,
  daily_dollar_cap: 10,
  place_within_seconds: 5,
  live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
  sends: false,
}

const OFF_WITH_BOUND = {
  on: false,
  setting: 'kalshi.opening_limits_enabled',
  state: 'off',
  message: 'kalshi.opening_limits_enabled is off. The next open is skipped.',
  place_within_seconds: 5,
  live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
  sends: false,
}

// I: paper with every setting NULL runs on its starting values; there is no off state and no ledger until a fill.
function startingBook() {
  return {
    ...onBook(),
    in_use: { cash_usd: '100.00', max_contracts: 50, fee_rate: '0.07', starting: ['kalshi.paper_cash_usd', 'kalshi.paper_max_contracts', 'kalshi.fee_rate'] },
    ledger_path_set: false,
  }
}

function onBook() {
  return {
    on: true, setting: 'kalshi.paper_cash_usd', cash_cents: 10000, book: 'kalshi-paper',
    in_use: { cash_usd: '100.00', max_contracts: 50, fee_rate: '0.07', starting: [] },
    fee_setting: 'kalshi.fee_rate', fee_rate: '0.07', fee_error: null, before_fees: false,
    summary: { cash_cents: 10000, cash_left_cents: 10000, reserved_cents: 0, equity_cents: 10000, realized_cents: 0, open_cents: 0, fees_cents: 0, before_fees: false },
    placements: [], opening_skips: [], days: {},
  }
}

function setupDoor(writable = true) {
  return {
    writable,
    defaults: { cash_usd: 100, max_contracts: 50, fee_rate: 0.07 },
    settings: ['kalshi.ledger_path', 'kalshi.paper_cash_usd', 'kalshi.paper_max_contracts', 'kalshi.fee_rate'],
    fee_source: 'Kalshi fee schedule PDF, last updated and effective July 7, 2026',
  }
}

// Markets live in the next quarter hour, so the desk (which reads the real clock) sees them open; their plain-word
// close is the desk's own short clock for that moment, unit-tested with fixed times in format.test.mjs.
const QUARTER = 15 * 60000
const CLOSE_MS = Math.floor(Date.now() / QUARTER) * QUARTER + 2 * QUARTER
const OPEN_MS = CLOSE_MS - QUARTER
const iso = ms => new Date(ms).toISOString()
const atClose = () => shortClock(CLOSE_MS, CT, Date.now())
const SERIES = [{ ticker: 'KXBTC15M', label: 'BTC 15 min' }, { ticker: 'KXETH15M', label: 'ETH 15 min' }]

function btcMarket(ticker, line, extra = {}) {
  return {
    ticker, title: 'BTC price up in next 15 mins?', status: 'active', result: '', line, strike_type: 'greater',
    open_time: iso(OPEN_MS), close_time: iso(CLOSE_MS), volume_fp: '1200.00', ...extra,
  }
}

const OPEN_TICKER = 'KXBTC15M-OPEN'
const openWords = () => `BTC above $61,200.50 at ${atClose()} (15 min)`

function openMarket() {
  return btcMarket(OPEN_TICKER, 61200.5, { yes_bid_cents: 23, yes_ask_cents: 24, no_bid_cents: 76, no_ask_cents: 77 })
}

const M1 = 'KXBTC15M-M1'
const M2 = 'KXBTC15M-M2'
const m1Words = () => `BTC above $93,250 at ${atClose()} (15 min)`
const m2Words = () => `BTC above $93,400 at ${atClose()} (15 min)`
const SERVER_MS = Date.UTC(2026, 11, 3, 15, 30, 41)
const FRESH_FEED = { running: true, kalshi: { ok: true, age_ms: 560 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } }

// A /live answer; `extra` overrides any field.
// What a desk that is not the owner's says about Live (desk.live_elsewhere), as /snapshot sends it.
const LIVE_ELSEWHERE = "Live trading is on Front Office's desk. You are on owner-a's."

function liveOf(extra = {}) {
  return {
    seq: 1,
    owner: 'owner-a',
    server_ms: SERVER_MS,
    feed: FRESH_FEED,
    spot: { price: 93300.5 },
    spot_tail: [],
    markets: {
      [M1]: { yes_bid_dollars: '0.6100', yes_ask_dollars: '0.6200', no_bid_dollars: '0.3800', no_ask_dollars: '0.3900' },
      [M2]: { yes_bid_dollars: '0.3900', yes_ask_dollars: '0.4000', no_bid_dollars: '0.6000', no_ask_dollars: '0.6100' },
    },
    book: null,
    ...extra,
  }
}

// A /portfolio answer in the one shape (README-widgets.md, "The portfolio shape"): an empty $100 paper book unless
// `extra` says otherwise; `extra.summary` overrides single summary fields.
function portfolioOf(extra = {}) {
  const summary = {
    value_cents: 10000, cash_cents: 10000, positions_value_cents: 0, reserved_cents: 0, change_today_cents: null,
    change_today_pct: null, change_today_since: null, day_start_value_cents: null, unrealized_cents: 0, unrealized_pct: null,
    realized_cents: 0, fees_paid_cents: 0, starting_cash_cents: 10000, before_fees: false, ...(extra.summary || {}),
  }
  return { mode: 'paper', source: 'paper', as_of_ms: SERVER_MS, positions: [], orders: [], history: [], notes: [], ...extra, summary }
}

// The backend's REST door for a mounted desk. `routes` maps a path (with or without a query) to an answer, or to a
// function of the path and options; /snapshot answers `shot`; the live reads and /portfolio have quiet defaults; any
// other path fails the test.
function deskRest(shot, routes = {}) {
  return (path, opts) => {
    for (const [prefix, answer] of Object.entries(routes)) {
      if (path === prefix || path.startsWith(`${prefix}?`)) return typeof answer === 'function' ? answer(path, opts) : answer
    }
    if (path === '/snapshot') return typeof shot === 'function' ? shot() : shot
    if (path === '/portfolio') return portfolioOf()
    if (path.startsWith('/live')) return liveOf()
    if (path.startsWith('/markets/list')) return { open: [], settled: [] }
    if (path.startsWith('/market/history')) return { bars: [], rows: [] }
    throw new Error(`unexpected host REST path ${path}`)
  }
}

// One bot's desk with two strikes of one window, M1 nearest the spot. `world` holds what each read answers now; a
// function there is called with the path, so it can throw.
function marketDesk({ placements = [], settled = [] } = {}) {
  const shot = shotWith(ON_RULE)
  shot.owner = 'owner-a'
  shot.poll_default_seconds = 15
  shot.paper = { ...onBook(), placements }
  const world = {
    live: liveOf(),
    list: {
      open: [
        btcMarket(M1, 93250, { yes_bid_dollars: '0.6200', yes_ask_dollars: '0.6300', no_bid_dollars: '0.3700', no_ask_dollars: '0.3800' }),
        btcMarket(M2, 93400, { yes_bid_dollars: '0.3900', yes_ask_dollars: '0.4000', no_bid_dollars: '0.6000', no_ask_dollars: '0.6100' }),
      ],
      settled,
      series: SERIES,
      selected_series: 'KXBTC15M',
    },
    history: { bars: [], rows: [] },
    close: { placement: { status: 'closed' } },
    portfolio: portfolioOf(),
  }
  const now = (value, path, opts) => (typeof value === 'function' ? value(path, opts) : value)
  const answer = deskRest(shot, {
    '/live': path => now(world.live, path),
    '/markets/list': path => now(world.list, path),
    '/market/history': path => now(world.history, path),
    '/paper/close': path => now(world.close, path),
    '/portfolio': path => now(world.portfolio, path),
  })
  return { shot, world, answer }
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

// ---- the harness ---------------------------------------------------------------------------------------------------

async function loadBundle(bundlePath = BUNDLE) {
  const folder = mkdtempSync(join(tmpdir(), 'kalshi-mount-'))
  const sdk = join(folder, 'sdk.mjs')
  // The host's areas by their real names (apps/desktop/src/sdk/areas.ts, app/routes.ts). A test that sets
  // __kalshiVisibilityListeners flips the pane between shown and hidden the way the host does; host.navigate is
  // recorded in __kalshiNavigated; each visibility unsubscribe counts in __kalshiUnsubscribed.
  writeFileSync(sdk, [
    'export const PANES_AREA = "panes"',
    'export const ROUTES_AREA = "routes"',
    'export const SIDEBAR_NAV_AREA = "sidebar.nav"',
    'export const host = {',
    '  paneVisibility() {',
    '    return {',
    '      get() { return globalThis.__kalshiVisible === true },',
    '      subscribe(fn) {',
    '        if (globalThis.__kalshiVisibilityListeners) globalThis.__kalshiVisibilityListeners.push(fn)',
    '        return () => { globalThis.__kalshiUnsubscribed = (globalThis.__kalshiUnsubscribed || 0) + 1 }',
    '      },',
    '    }',
    '  },',
    '  navigate(path) { if (globalThis.__kalshiNavigated) globalThis.__kalshiNavigated.push(path) },',
    '}',
    '',
  ].join('\n'))
  const rewritten = readFileSync(bundlePath, 'utf8')
    .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
    .replace("'react/jsx-runtime'", `'${JSX_URL}'`)
    .replace(/from 'react'/g, `from '${REACT_URL}'`)
  const file = join(folder, 'plugin.mjs')
  writeFileSync(file, rewritten)
  const plugin = (await import(pathToFileURL(file).href)).default
  return { plugin, cleanup: () => rmSync(folder, { recursive: true, force: true }) }
}

const tick = () => new Promise(resolve => setTimeout(resolve, 0))

async function settle(rounds = 8) {
  for (let round = 0; round < rounds; round += 1) await tick()
}

async function within(fn) {
  await React.act(async () => {
    await fn()
    await settle()
  })
}

async function render(element) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await within(() => { root.render(element) })
  return {
    node: host,
    async unmount() {
      await React.act(async () => { root.unmount() })
      host.remove()
    },
  }
}

const paneOf = contributions => contributions.find(item => item.area === 'panes')

async function mount(plugin, shot) {
  const contributions = []
  const ctx = {
    registerMany: (items) => { contributions.push(...items); return () => {} },
    onDispose: () => {},
    rest: async (path, opts) => deskRest(shot)(path, opts),
  }
  const previous = globalThis.fetch
  globalThis.__kalshiVisible = false
  globalThis.fetch = async () => {
    throw new Error('relative fetch must not run inside the packaged Desktop')
  }
  try {
    const handle = plugin.register(ctx)
    globalThis.__kalshiVisible = true
    await handle.refresh()
  } finally {
    globalThis.__kalshiVisible = false
    globalThis.fetch = previous
  }
  assert.deepEqual(contributions.map(item => item.area), ['panes', 'routes', 'sidebar.nav'])
  return render(paneOf(contributions).render())
}

// Registers the plugin with a hidden pane (so no timer is armed), shows it, reads the snapshot once and draws the
// pane. `answer(path, opts)` is the backend; every call is logged.
async function mountWithRest(plugin, answer, extra = {}) {
  const calls = []
  const contributions = []
  const ctx = {
    registerMany: (items) => { contributions.push(...items); return () => {} },
    onDispose: () => {},
    rest: async (path, opts) => {
      calls.push({ path, method: (opts && opts.method) || 'GET', body: opts && opts.body })
      return answer(path, opts)
    },
    ...extra,
  }
  globalThis.__kalshiVisible = false
  const handle = plugin.register(ctx)
  globalThis.__kalshiVisible = true
  await handle.refresh()
  const view = await render(paneOf(contributions).render())
  return {
    calls,
    handle,
    async unmount() {
      await view.unmount()
      globalThis.__kalshiVisible = false
    },
  }
}

function widgetTitles(root = document) {
  return [...root.querySelectorAll('.kd-canvas [data-widget] .kd-w-head h2')].map(node => node.textContent)
}

function dockTitles(root = document) {
  return [...root.querySelectorAll('.kd-dock [data-widget] .kd-w-head h2')].map(node => node.textContent)
}

async function addWidget(title) {
  if (widgetTitles().includes(title)) return
  const plus = button('+ Widget')
  assert.ok(plus, 'missing + Widget')
  await within(() => { plus.click() })
  const add = document.querySelector(`button[aria-label="Add ${title}"]`)
  assert.ok(add, `missing widget ${title} under + Widget`)
  await within(() => { add.click() })
  assert.ok(widgetTitles().includes(title), `${title} did not come onto the canvas`)
}

async function closeWidget(title) {
  const close = document.querySelector(`button[aria-label="Close ${title} widget"]`)
  assert.ok(close, `missing the close button of ${title}`)
  await within(() => { close.click() })
  assert.equal(widgetTitles().includes(title), false, `${title} is still on the canvas`)
}

function button(text, root = document) {
  return [...root.querySelectorAll('button')].find(item => item.textContent === text)
}

async function press(node) {
  assert.ok(node, 'nothing to press')
  await within(() => { node.click() })
}

async function typeInto(input, value) {
  await within(() => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
}

async function fire(node, event) {
  await within(() => { node.dispatchEvent(event) })
}

const text = (selector, root = document) => {
  const node = root.querySelector(selector)
  return node ? node.textContent : null
}

// Every stylesheet the mounted desk drew, as one string.
const CANVAS_TEXT = () => [...document.querySelectorAll('.kd style')].map(node => node.textContent).join('\n')

function factValue(label) {
  const row = [...document.querySelectorAll('.fdesk-facts.stack div')].find(node => node.querySelector('span') && node.querySelector('span').textContent === label)
  return row ? row.querySelector('b').textContent : null
}

function kpi(label) {
  const tile = [...document.querySelectorAll('[data-kpi]')].find(node => node.dataset.kpi === label)
  return tile ? [tile.querySelector('.v').textContent, tile.querySelector('.s') ? tile.querySelector('.s').textContent : null] : null
}

function rowCells(index = 0) {
  const row = document.querySelectorAll('.kd-book-panel tbody tr')[index]
  return row ? [...row.querySelectorAll('td')].map(cell => cell.textContent) : null
}

const ticketInputs = () => [...document.querySelectorAll('.kalshi-paper-ticket input')].map(item => item.value)
const limitMode = () => text('.kd-limit-mode')
const money = () => [...document.querySelectorAll('.kd-money [data-money]')].map(item => item.textContent)
const tabCounts = () => [...document.querySelectorAll('.kd-book-tabs [data-tab]')].map(item => [item.dataset.tab, item.querySelector('.kd-count').textContent, item.getAttribute('aria-selected')])

// ---- the bundle against the host ---------------------------------------------------------------------------------

test('Desktop React 19 exports no h', () => {
  assert.equal('h' in React, false)
  assert.equal(typeof React.useState, 'function')
  assert.equal(typeof React.createElement, 'function')
})

test('the shipped bundle does not import h from react', () => {
  const bundle = readFileSync(BUNDLE, 'utf8')
  const source = readFileSync(SOURCE, 'utf8')
  for (const body of [bundle, source]) {
    assert.doesNotMatch(body, /import\s*\{[^}]*\bh\b[^}]*\}\s*from\s*'react'/)
  }
  assert.match(bundle, /from 'react\/jsx-runtime'/)
  assert.doesNotMatch(bundle, /\? Opening\(\{/)
  assert.match(bundle, /h\(Opening,/)
})

test('P22: the guard hears a React warning, so a test that causes one fails', async () => {
  const { jsx } = await import(JSX_URL)
  const view = await render(jsx('ul', { children: ['a', 'b'].map(word => jsx('li', { children: word })) }))
  await view.unmount()
  const heard = NOISE.splice(0)
  assert.equal(heard.length, 1, 'exactly the one warning this test caused')
  assert.match(heard[0], /unique "key" prop/)
  assert.deepEqual(ALLOWED, [], 'no message is let through')
})

// Same predicate the Desktop host uses before it will load a pane.
// hermes-agent apps/desktop/src/contrib/runtime-loader.ts and contrib/plugins.ts:
//   if (!plugin?.id || typeof plugin.register !== 'function')
//     throw new Error(`${origin} has no valid default HermesPlugin export`)
function hostHermesPluginError(plugin, origin) {
  if (!plugin?.id || typeof plugin.register !== 'function') {
    return `${origin} has no valid default HermesPlugin export`
  }
  return null
}

function assertHostHermesPlugin(plugin, origin) {
  const message = hostHermesPluginError(plugin, origin)
  if (message) throw new Error(message)
  return plugin
}

test('the host rejects parent 36ddf568 plugin.js, the file Desktop logged', async () => {
  const bytes = readFileSync(REJECTED_BUNDLE)
  assert.equal(createHash('sha256').update(bytes).digest('hex'), REJECTED_SHA256)
  const body = bytes.toString('utf8')
  assert.match(body, /setup\(ctx\)/)
  assert.doesNotMatch(body, /register\(ctx\)/)
  const loaded = await loadBundle(REJECTED_BUNDLE)
  try {
    assert.equal(loaded.plugin.id, 'kalshi_desk')
    assert.equal(typeof loaded.plugin.setup, 'function')
    assert.equal(loaded.plugin.register, undefined)
    assert.deepEqual(Object.keys(loaded.plugin).sort(), ['id', 'setup'])
    assert.equal(
      hostHermesPluginError(loaded.plugin, 'kalshi_desk'),
      'kalshi_desk has no valid default HermesPlugin export',
    )
    assert.throws(
      () => assertHostHermesPlugin(loaded.plugin, 'kalshi_desk'),
      (error) => error.message === 'kalshi_desk has no valid default HermesPlugin export',
    )
  } finally {
    loaded.cleanup()
  }
})

test('the shipped bundle passes the host HermesPlugin check', async () => {
  const loaded = await loadBundle()
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    assert.equal(plugin.id, 'kalshi_desk')
    assert.equal(typeof plugin.name, 'string')
    assert.ok(plugin.name.length > 0)
    assert.equal(typeof plugin.description, 'string')
    assert.ok(plugin.description.length > 0)
    assert.doesNotMatch(plugin.description, /No live send|locked real ticket/, '10: the description says what the desk is now')
    assert.match(plugin.description, /order book/)
    assert.match(plugin.description, /sends live orders within its caps once armed/)
    assert.equal(typeof plugin.register, 'function')
    assert.equal(plugin.setup, undefined)
  } finally {
    loaded.cleanup()
  }
})

test('A: the plugin registers the pane, the /kalshi page, and a "Kalshi desk" row in the sidebar that opens it', async () => {
  const loaded = await loadBundle()
  const contributions = []
  globalThis.__kalshiVisible = false
  try {
    loaded.plugin.register({
      registerMany: (items) => { contributions.push(...items); return () => {} },
      onDispose: () => {},
      rest: async (path) => { throw new Error(`a hidden desk reads nothing, not ${path}`) },
    })
    assert.deepEqual(contributions.map(item => [item.id, item.area, item.title ?? null, typeof item.render]), [
      ['desk', 'panes', 'Kalshi desk', 'function'],
      ['page', 'routes', 'Kalshi desk', 'function'],
      ['desk-nav', 'sidebar.nav', null, 'undefined'],
    ])
    assert.deepEqual(contributions[1].data, { path: '/kalshi' })
    assert.deepEqual(contributions[2].data, { path: '/kalshi', label: 'Kalshi desk', codicon: 'graph-line' })
  } finally {
    loaded.cleanup()
  }
})

test('a host with no REST door is said on the pane, in the host\'s own words', async () => {
  // it used to reject the refresh promise, which nobody read (the GM's 12/1 404 was the same silence);
  // now the pane says it above every widget and keeps saying it until a read succeeds
  const loaded = await loadBundle()
  globalThis.__kalshiVisible = false
  let view
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    const contributions = []
    const handle = plugin.register({
      registerMany: (items) => { contributions.push(...items); return () => {} },
      onDispose: () => {},
    })
    globalThis.__kalshiVisible = true
    await handle.refresh()
    view = await render(paneOf(contributions).render())
    assert.equal(text('.kd-read-error'), 'The desk could not be read: kalshi desk has no host REST door (ctx.rest); a relative fetch does not reach the gateway')
  } finally {
    if (view) await view.unmount()
    globalThis.__kalshiVisible = false
    loaded.cleanup()
  }
})

test('snapshot and rule save go through ctx.rest, not a relative fetch', async () => {
  const bundle = readFileSync(BUNDLE, 'utf8')
  assert.equal(bundle.includes("fetch('/api/plugins/kalshi_desk/snapshot')"), false)
  assert.equal(bundle.includes("fetch('/api/plugins/kalshi_desk/opening/rule')"), false)
  assert.match(bundle, /ctx\.rest\(/)
  const loaded = await loadBundle()
  const calls = []
  const ctx = {
    registerMany: () => () => {},
    onDispose: () => {},
    rest: async (path, opts) => {
      calls.push({ path, method: (opts && opts.method) || 'GET', body: opts && opts.body })
      if (path === '/opening/rule') return { saved: true }
      return deskRest(shotWith(ON_RULE))(path, opts)
    },
  }
  const previous = globalThis.fetch
  let fetched = 0
  globalThis.fetch = async () => {
    fetched += 1
    throw new Error('relative fetch must not run inside the packaged Desktop')
  }
  globalThis.__kalshiVisible = false
  let view
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    const handle = plugin.register(ctx)
    globalThis.__kalshiVisible = true
    await handle.refresh()
    assert.equal(fetched, 0)
    assert.deepEqual(calls.map(call => call.path), ['/snapshot', '/portfolio'], 'the portfolio is read after each snapshot')
    assert.equal(calls[0].method, 'GET')
    assert.equal(calls[1].method, 'GET')
    const contributions = []
    globalThis.__kalshiVisible = false
    const second = plugin.register({ ...ctx, registerMany: (items) => { contributions.push(...items); return () => {} } })
    globalThis.__kalshiVisible = true
    await second.refresh()
    view = await render(paneOf(contributions).render())
    await addWidget('Opening limits')
    await press(button('Save rule'))
    const saved = calls.find(call => call.path === '/opening/rule')
    assert.ok(saved, 'rule save did not go through ctx.rest')
    assert.equal(saved.method, 'POST')
    assert.equal(saved.body.series, 'KXBTC15M')
    assert.equal(fetched, 0)
  } finally {
    if (view) await view.unmount()
    globalThis.__kalshiVisible = false
    globalThis.fetch = previous
    loaded.cleanup()
  }
})

// ---- Opening limits ---------------------------------------------------------------------------------------------

test('an on rule with no message is not drawn as NULL and off', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(ON_RULE))
    await addWidget('Opening limits')
    const body = document.body.textContent
    assert.doesNotMatch(body, /is NULL\. Opening limits are off\./)
    assert.equal(factValue('kalshi.opening_limits_enabled').slice(0, 15), 'is on. Side yes')
    assert.equal(factValue('kalshi.opening_place_within_seconds').slice(0, 5), 'is 5.')
    assert.doesNotMatch(body, /design shot|in the shot/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('an off rule still shows a set place-within bound', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(OFF_WITH_BOUND))
    await addWidget('Opening limits')
    assert.equal(factValue('kalshi.opening_limits_enabled').slice(0, 6), 'is off')
    assert.equal(factValue('kalshi.opening_place_within_seconds').slice(0, 5), 'is 5.')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a null place-within bound stays named NULL', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith({
      on: false,
      message: 'kalshi.opening_limits_enabled is NULL. Opening limits are off.',
      place_within_seconds: null,
      live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
    }))
    await addWidget('Opening limits')
    assert.equal(factValue('kalshi.opening_limits_enabled'), 'is NULL. Opening limits are off.')
    assert.equal(factValue('kalshi.opening_place_within_seconds'), 'is NULL. Do not place.')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- I: one mode, paper on its starting values -------------------------------------------------------------------

// t_e20f8100 slice a, then ruling I: every paper setting NULL used to read "Paper desk is off" behind a "Turn on
// paper trading" gate. Paper now runs on its starting values; the ticket says which, with a Change.
test('I: with every paper setting NULL the ticket trades on the starting values, says them on one line, and Change saves new ones', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor()
    view = await mountWithRest(loaded.plugin, deskRest(shot, { '/paper/setup': { written: shot.paper_setup.settings, sent: false } }))
    const ticketBox = document.querySelector('.kd-dock [data-widget="ticket"]')
    assert.equal(text('.kd-inuse > span', ticketBox), 'Paper: $100.00 cash · 50 contracts max a fill · fee rate 0.07 (starting values)')
    assert.equal(text('.kd-ticket > p.fdesk-fine', ticketBox), 'No open market to trade in this read.', 'the ticket is there from the first read, waiting only on a market')
    assert.doesNotMatch(document.body.textContent, /Paper desk is off|Turn on paper trading|paper off|is off\b.*Paper/i)
    assert.equal(button('Turn on paper trading'), undefined)
    const change = button('Change', ticketBox)
    assert.equal(change.getAttribute('aria-expanded'), 'false')
    assert.equal(ticketBox.querySelector('.kalshi-paper-setup'), null, 'the form is shut until Change')
    await press(change)
    assert.equal(button('Cancel', ticketBox).getAttribute('aria-expanded'), 'true')
    assert.match(ticketBox.textContent, /July 7, 2026/)
    const inputs = [...ticketBox.querySelectorAll('.kalshi-paper-setup input')]
    assert.deepEqual(inputs.map(item => item.value), ['100', '50', '0.07'], 'the form opens on the values in use')
    await typeInto(inputs[0], '25')
    await press(button('Save paper values', ticketBox))
    const setup = view.calls.find(call => call.path === '/paper/setup')
    assert.ok(setup, 'the setup did not go through ctx.rest')
    assert.equal(setup.method, 'POST')
    assert.deepEqual(setup.body, { cash_usd: 25, max_contracts: 50, fee_rate: 0.07 })
    assert.equal(view.calls.filter(call => call.path === '/snapshot').length, 2, 'the desk re-reads itself after the save')
    assert.equal(ticketBox.querySelector('.kalshi-paper-setup'), null, 'a save closes the form')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('I: a set value is said without "starting"; one NULL value names itself as the starting one', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor()
    shot.paper = { ...onBook(), cash_cents: 2500, in_use: { cash_usd: '25.00', max_contracts: 10, fee_rate: '0.07', starting: ['kalshi.fee_rate'] } }
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    assert.equal(text('.kd-dock .kd-inuse > span'), 'Paper: $25.00 cash · 10 contracts max a fill · fee rate 0.07 (kalshi.fee_rate at the starting value)')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// Real-host run 5 (12/2): the door opened before the first snapshot answered mounted with empty fields and kept them.
test('a door opened before the snapshot answers takes the proposed values when they arrive, unless the GM typed', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const bare = shotWith(ON_RULE)
    delete bare.snapshot_time
    delete bare.paper
    const ready = shotWith(ON_RULE)
    ready.paper_setup = setupDoor()
    let answered = false
    view = await mountWithRest(loaded.plugin, deskRest(() => (answered ? { ...ready } : { ...bare })))
    assert.match(document.body.textContent, /Reading the desk/)
    assert.doesNotMatch(document.body.textContent, /undefined is NULL/, 'UI driver finding 3: the boot state must not name a NULL setting it never read')
    assert.equal(button('Change'), undefined, 'nothing to change before the desk is read')
    answered = true
    await within(() => view.handle.refresh())
    await press(button('Change'))
    const inputs = () => [...document.querySelectorAll('.kalshi-paper-setup input')]
    assert.deepEqual(inputs().map(item => item.value), ['100', '50', '0.07'])
    await typeInto(inputs()[0], '25')
    assert.equal(inputs()[0].value, '25')
    await within(() => view.handle.refresh())
    assert.equal(inputs()[0].value, '25', 'a later snapshot does not overwrite what the GM typed')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// UI driver finding 3 (12/2) and the GM's 12/1 404: a failed read is said above every widget and the next good
// read clears it.
test('a failed snapshot read is said on the pane and the next good read clears it', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const good = shotWith(ON_RULE)
    good.paper_setup = setupDoor()
    let fail = true
    view = await mountWithRest(loaded.plugin, deskRest(() => {
      if (fail) throw new Error('404: {"detail":"Plugin not found"}')
      return good
    }))
    assert.equal(text('.kd-read-error'), 'The desk could not be read: Plugin not found')
    assert.match(document.body.textContent, /Reading the desk/)
    assert.doesNotMatch(document.body.textContent, /undefined is NULL/)
    fail = false
    await within(() => view.handle.refresh())
    assert.equal(document.querySelector('.kd-read-error'), null)
    assert.ok(button('Change'), 'Change shows once the desk was read')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a host that cannot write settings says so and offers no Change; paper still trades on the values in use', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor(false)
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    assert.equal(button('Change'), undefined)
    assert.equal(text('.kd-dock .kd-inuse .fdesk-fine'), 'This Hermes cannot write settings from the desk.')
    assert.equal(text('.kd-dock .kd-inuse > span'), 'Paper: $100.00 cash · 50 contracts max a fill · fee rate 0.07 (starting values)')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a refused setup is said in words on the pane, not swallowed', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor()
    view = await mountWithRest(loaded.plugin, deskRest(shot, {
      '/paper/setup': () => { throw new Error('409: {"detail":"kalshi.paper_max_contracts was not written: managed by the fleet"}') },
    }))
    await press(button('Change'))
    await press(button('Save paper values'))
    assert.match(document.body.textContent, /kalshi\.paper_max_contracts was not written: managed by the fleet/)
    assert.ok(button('Save paper values'), 'the form stays open for another try')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- B: the paper ticket ------------------------------------------------------------------------------------------

test('B: the ticket names the market in words, starts at the ask, and its three money lines follow side, count and limit', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.owner = 'owner-a'
    shot.paper = onBook()
    shot.selected = openMarket()
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    assert.equal(text('.kd-dock .kd-w-note'), 'Book: owner-a', 'the ticket header names whose book it writes to')
    assert.equal(text('.kd-tk-market'), openWords())
    assert.equal(text('.kd-tk-ticker'), OPEN_TICKER)
    const sides = () => [...document.querySelectorAll('.kd-tk-side')].map(item => [item.textContent, item.getAttribute('aria-pressed')])
    assert.deepEqual(sides(), [['Buy YES24¢', 'true'], ['Buy NO77¢', 'false']])
    assert.deepEqual(ticketInputs(), ['1', '24'], 'count 1, limit at the YES ask')
    assert.equal(limitMode(), 'Limit follows the YES ask.')
    assert.deepEqual(money(), ['Cost $0.24', 'Fee $0.02', 'If you are right you get $1.00 (profit $0.74)'])
    await press(document.querySelector('.kd-tk-side.no'))
    assert.deepEqual(sides(), [['Buy YES24¢', 'false'], ['Buy NO77¢', 'true']])
    assert.deepEqual(ticketInputs(), ['1', '77'], 'the NO side starts at the NO ask')
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[0], '2')
    assert.deepEqual(money(), ['Cost $1.54', 'Fee $0.03', 'If you are right you get $2.00 (profit $0.43)'], '0.07 x 2 x 0.77 x 0.23 = 2.48 cents, up to 3')
    await within(() => view.handle.refresh())
    assert.deepEqual(ticketInputs(), ['2', '77'], 'the typed count is the store\'s, not only the DOM\'s')
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[1], '70')
    assert.equal(limitMode(), 'Limit set by hand. Reset to ask')
    assert.deepEqual(money(), ['Cost $1.40', 'Fee $0.03', 'If you are right you get $2.00 (profit $0.57)'])
    await press(button('Reset to ask'))
    assert.deepEqual(ticketInputs(), ['2', '77'])
    assert.equal(limitMode(), 'Limit follows the NO ask.')
    assert.equal(document.querySelectorAll('.kd-ticket .fdesk-btn.primary').length, 1, 'Add paper fill is the one primary button')
    assert.equal(view.calls.some(call => call.method !== 'GET'), false, 'nothing was sent')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('B: Add paper fill posts one exact buy limit, says it is busy while it runs, then confirms; a refusal is one red sentence', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.selected = openMarket()
    const post = { gate: null, refuse: false }
    view = await mountWithRest(loaded.plugin, deskRest(shot, {
      '/paper': () => {
        if (post.refuse) throw new Error(`Error invoking remote method 'hermes:api': Error: 409: ${JSON.stringify({ detail: 'At most 1 contract a paper fill, the max set under Change; this order is for 2, so nothing was booked.' })}`)
        return post.gate ? post.gate.promise : { placement: { id: 'paper-1' } }
      },
    }))
    await press(document.querySelector('.kd-tk-side.no'))
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[0], '2')
    post.gate = deferred()
    await press(button('Add paper fill'))
    const add = document.querySelector('.kd-add')
    assert.equal(add.textContent, 'Adding paper fill…')
    assert.equal(add.disabled, true, 'a second press cannot send a second fill')
    await within(() => { post.gate.resolve({ placement: { id: 'paper-1' } }) })
    const posted = view.calls.filter(call => call.path === '/paper')
    assert.equal(posted.length, 1)
    assert.equal(posted[0].method, 'POST')
    assert.deepEqual(posted[0].body, {
      ticker: OPEN_TICKER, side: 'no', action: 'buy', limit_cents: 77, contracts: 2,
      market_open: iso(OPEN_MS), market_close: iso(CLOSE_MS), title: 'BTC price up in next 15 mins?',
    })
    assert.equal(view.calls.filter(call => call.path === '/snapshot').length, 2, 'the desk re-reads itself after the fill')
    assert.equal(view.calls.filter(call => call.path === '/portfolio').length, 2, 'and its portfolio')
    assert.equal(text('.kd-write-done'), `Paper limit resting: 2 NO on ${openWords()} at 77¢; the book's ask is above it. Nothing was sent to Kalshi.`, 'a placement with no fill rests')
    assert.equal(document.querySelector('.kd-add').textContent, 'Add paper fill')
    post.refuse = true
    await press(button('Add paper fill'))
    assert.deepEqual([...document.querySelectorAll('.kd-ticket .kd-write-error')].map(item => item.textContent), ['At most 1 contract a paper fill, the max set under Change; this order is for 2, so nothing was booked.'], 'the refusal as Electron carries it: the backend sentence alone')
    assert.equal(document.querySelector('.kd-write-done'), null)
    post.refuse = false
    post.gate = { promise: Promise.resolve({ placement: { id: 'paper-2', status: 'filled', fills: [{ price_cents: 76, contracts: 2 }] } }) }
    await press(button('Add paper fill'))
    assert.equal(text('.kd-write-done'), `Paper buy filled: 2 NO on ${openWords()} at 76¢, the order book's ask. Nothing was sent to Kalshi.`, 'D: a fill says it took the book\'s ask')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('G: a 99.5¢ ask is said in one sentence and the ticket offers no limit to buy it', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.selected = btcMarket(OPEN_TICKER, 61200.5, { yes_ask_dollars: '0.9950', yes_bid_dollars: '0.9900', no_ask_dollars: '0.0100', no_bid_dollars: '0.0050' })
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    assert.equal(text('.kalshi-no-ask'), 'The ask is 99.5¢. Paper trades in whole cents up to 99¢, so this side cannot be bought on paper right now.')
    assert.deepEqual(ticketInputs(), ['1', ''])
    assert.equal(document.querySelector('.kd-add').disabled, true)
    assert.match(text('[data-fact="break-even"] [data-side="yes"]'), /^YES: the ask is 99\.5¢, above the 99¢ paper can buy\.$/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('with no open market the paper ticket says so instead of offering a fill', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    assert.equal(text('[data-widget="ticket"] .kd-ticket > p.fdesk-fine'), 'No open market to trade in this read.')
    assert.equal(button('Add paper fill'), undefined)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('B: a click on a market row puts that market and its live ask on the ticket', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-tk-market'), m1Words(), 'the list opens on the strike nearest the spot')
    assert.deepEqual(ticketInputs(), ['1', '62'], 'the live ask, not the list\'s older one')
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.equal(text('.kd-tk-market'), m2Words())
    assert.equal(text('.kd-tk-ticker'), M2)
    assert.deepEqual([...document.querySelectorAll('.kd-tk-side .v')].map(item => item.textContent), ['40¢', '61¢'])
    assert.deepEqual(ticketInputs(), ['1', '40'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

const HELD_M1 = {
  id: 'paper-7', ticker: M1, side: 'yes', action: 'buy', limit_cents: 62, contracts: 2, filled: 2, cost_cents: 124, fee_cents: 4,
  before_fees: false, outcome: 'filled', status: 'filled', mark_cents: 60, unrealized_cents: -4,
  fills: [{ at: iso(OPEN_MS - 60000), contracts: 2, price_cents: 62, fee_centicents: 330 }],
}

test('B: the ticket\'s position summary marks this market\'s rows at the live bid, and its Close posts that row', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk({ placements: [HELD_M1] })
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-ticket .kd-position-side[data-side="yes"]'), 'YES · 2 contracts · average 62¢ · open P&L −$0.02 at the 61¢ listed bid')
    assert.equal(document.querySelector('.kd-ticket .kd-position-side[data-side="no"]'), null)
    const close = document.querySelector(`.kd-ticket button[aria-label="Close YES 2 on ${m1Words()}"]`)
    assert.ok(close, 'the held row offers Close, named with its market')
    assert.equal(close.textContent, 'Close')
    await press(close)
    const posted = view.calls.filter(call => call.path === '/paper/close')
    assert.deepEqual(posted.map(call => [call.method, call.body]), [['POST', { id: 'paper-7' }]])
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.equal(text('.kd-position-none'), `No paper position on ${m2Words()}.`)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- C: the Portfolio -----------------------------------------------------------------------------------------------

// One held position as /portfolio sends it; `extra` overrides any field.
function positionOf(ticker, extra = {}) {
  return {
    key: `${ticker}:${extra.side || 'yes'}`, ticker, side: 'yes', contracts: 2, cost_cents: 124, test_data: false,
    opened_at: iso(OPEN_MS - 60000), title: null, average_cents: 62, mark_cents: 60, mark_source: 'list', value_cents: 120,
    unrealized_cents: -4, unrealized_pct: -3.23, day_start_mark_cents: null, change_cents: null, rows: ['paper-7'], ...extra,
  }
}

// One resting order as /portfolio sends it.
function orderOf(ticker, extra = {}) {
  return {
    id: 'paper-9', ticker, title: null, action: 'buy', side: 'no', filled: 0, contracts: 2, limit_cents: 30, current_cents: 39,
    current_kind: 'ask', current_source: 'list', cash_held_cents: 60, fees_cents: 0, placed_at: iso(OPEN_MS),
    expires: { kind: 'market_close', at: iso(CLOSE_MS) }, note: null, edits: 0, test_data: false, ...extra,
  }
}

// One history line as /portfolio sends it.
function eventOf(ticker, kind, extra = {}) {
  const order = extra.order_id || 'paper-7'
  return {
    id: `${order}:${kind}:0`, order_id: order, at: iso(OPEN_MS - 60000), kind, action: 'buy', side: 'yes', ticker, title: null,
    contracts: 2, price_cents: 62, fee_cents: 4, fee_centicents: 330, pnl_cents: null, result: null, reason: null,
    test_data: false, ...extra,
  }
}

const FAR = 'KXBTC15M-26NOV290330-30'

test('C: the Portfolio says value, change today, unrealized, positions, cash and realized with a sign and a word each, and names a NULL fee rate', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = { ...onBook(), fee_rate: null, before_fees: true }
    const portfolio = portfolioOf({
      summary: {
        value_cents: 9996, cash_cents: 9783, positions_value_cents: 48, reserved_cents: 165, change_today_cents: -4,
        change_today_pct: -0.04, change_today_since: '2026-11-29T08:10:00+00:00', day_start_value_cents: 10000,
        unrealized_cents: -2, unrealized_pct: -4, realized_cents: -40, fees_paid_cents: 0, before_fees: true,
      },
      positions: [positionOf(FAR, { contracts: 1, cost_cents: 50, average_cents: 50, mark_cents: 48, value_cents: 48, unrealized_cents: -2, unrealized_pct: -4, opened_at: '2026-11-29T08:15:00+00:00', day_start_mark_cents: 50, change_cents: -2, rows: ['paper-1'] })],
      orders: [orderOf(FAR, { id: 'paper-1', side: 'yes', filled: 1, contracts: 4, limit_cents: 55, current_cents: 57, cash_held_cents: 165, placed_at: '2026-11-29T08:15:00+00:00', expires: { kind: 'market_close', at: '2026-11-29T08:30:00+00:00' } })],
      history: [eventOf(FAR, 'fill', { order_id: 'paper-1', at: '2026-11-29T08:15:00+00:00', contracts: 1, price_cents: 50, fee_cents: null, fee_centicents: null })],
    })
    view = await mountWithRest(loaded.plugin, deskRest(shot, { '/portfolio': portfolio }))
    assert.equal(text('[data-widget="portfolio"] .kd-pf-label'), 'Paper portfolio', 'the mode label')
    assert.deepEqual(kpi('Portfolio value'), ['$99.96', 'cash $97.83 + positions $0.48 + $1.65 held for resting buys'])
    assert.deepEqual(kpi('Change today'), ['−$0.04', 'down 0.04% since you started today at 2:10 AM'])
    assert.deepEqual(kpi('Unrealized return'), ['−$0.02', 'down 4.00% on what the held contracts cost'])
    assert.deepEqual(kpi('Positions'), ['$0.48', '1 position at the bid'])
    assert.deepEqual(kpi('Cash'), ['$97.83', '$1.65 more held for resting buys'])
    assert.deepEqual(kpi('Realized'), ['−$0.40', 'fees paid $0.00, before fees'])
    assert.equal(document.querySelector('[data-kpi="Change today"] .v').classList.contains('down'), true)
    assert.match(document.body.textContent, /kalshi\.fee_rate is NULL\. P&L is before fees\./)
    assert.deepEqual(tabCounts(), [['positions', '1', 'true'], ['orders', '1', 'false'], ['history', '1', 'false'], ['fees', '1', 'false']])
    assert.deepEqual(rowCells(), [FAR, 'YES', '1', '50¢', '48¢ listed bid at the last read', '$0.48', '−$0.02 (down 4.00%)', '▼ −2¢', 'SellClose'],
      'a market the desk cannot name is its ticker, once')
    assert.ok(document.querySelector(`.kd-portfolio button[aria-label="Close YES 1 on ${FAR}"]`), 'a held position offers Close')
    assert.ok(document.querySelector(`.kd-portfolio button[aria-label="Sell YES 1 on ${FAR}"]`), 'and Sell')
    await press(document.querySelector('.kd-book-tabs [data-tab="orders"]'))
    assert.deepEqual([...document.querySelectorAll('.kd-book-panel th')].map(item => item.textContent), ['Order', 'Filled', 'Contracts', 'Limit', 'Current', 'Cash', 'Fees', 'Placed', 'Expiration', ''])
    assert.deepEqual(rowCells(), ['Buy YES', '1', '', '', '57¢ ask, listed', '$1.65', '$0.00', 'Nov 29, 2:15:00 AM', 'until the market closes at 2:30 AM on Nov 29', '✕'])
    assert.equal(document.querySelector(`input[aria-label="Contracts for Buy YES 4 at 55¢ on ${FAR}"]`).value, '4')
    assert.equal(document.querySelector(`input[aria-label="Limit in cents for Buy YES 4 at 55¢ on ${FAR}"]`).value, '55')
    assert.equal(button('Turn on paper trading'), undefined)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// JocastaNu slice b: Close must post the row id to /paper/close, re-read the desk, and say a refusal on the row.
test('C: Close posts each of the position\'s row ids through ctx.rest, re-reads the desk, and a refusal is said on the row', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    let refuse = true
    view = await mountWithRest(loaded.plugin, deskRest(shot, {
      '/portfolio': portfolioOf({ positions: [positionOf(FAR, { rows: ['paper-7'] })] }),
      '/paper/close': () => {
        if (refuse) throw new Error('409: {"detail": "the yes bid shows 1; this position holds 2, and Close sells all of it"}')
        return { placement: { id: 'paper-7', status: 'closed' } }
      },
    }))
    const close = () => document.querySelector(`.kd-portfolio button[aria-label="Close YES 2 on ${FAR}"]`)
    await press(close())
    const posted = view.calls.find(call => call.path === '/paper/close')
    assert.ok(posted, 'Close went through ctx.rest')
    assert.equal(posted.method, 'POST')
    assert.deepEqual(posted.body, { id: 'paper-7' })
    assert.equal(text('.kd-portfolio .kd-row-error'), 'the yes bid shows 1; this position holds 2, and Close sells all of it')
    refuse = false
    const reads = view.calls.filter(call => call.path === '/snapshot').length
    await press(close())
    assert.equal(view.calls.filter(call => call.path === '/snapshot').length, reads + 1, 'the desk re-reads itself after a Close')
    assert.equal(document.querySelector('.kd-row-error'), null, 'the refusal clears once Close goes through')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: History lists every fill, sale and settlement newest first with fee and P&L, filters by words; Fees has its own tab', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    const portfolio = portfolioOf({
      summary: { value_cents: 10048, cash_cents: 10048, realized_cents: 48, fees_paid_cents: 2 },
      history: [
        eventOf('T', 'settle', { order_id: 'paper-1', at: '2026-11-29T08:30:00+00:00', contracts: 1, price_cents: 100, fee_cents: null, fee_centicents: null, pnl_cents: 48, result: 'yes' }),
        eventOf('T', 'fill', { order_id: 'paper-1', at: '2026-11-29T08:15:07+00:00', contracts: 1, price_cents: 50, fee_cents: 2, fee_centicents: 175 }),
      ],
    })
    view = await mountWithRest(loaded.plugin, deskRest(shot, { '/portfolio': portfolio }))
    assert.deepEqual(kpi('Realized'), ['+$0.48', 'fees paid $0.02, after fees'])
    assert.equal(document.querySelector('[data-kpi="Realized"] .v').classList.contains('up'), true)
    assert.equal(text('.kd-book-empty'), 'No paper position held. Pick a market and press Add paper fill.')
    await press(document.querySelector('.kd-book-tabs [data-tab="history"]'))
    assert.deepEqual(tabCounts().map(item => item[2]), ['false', 'false', 'true', 'false'])
    assert.deepEqual([...document.querySelectorAll('.kd-book-panel th')].map(item => item.textContent), ['Time', 'Market', 'What', 'Contracts', 'Price', 'Fee', 'P&L', 'Why'])
    assert.deepEqual(rowCells(0), ['Nov 29, 2:30:00 AM', 'T', 'Settled YES', '1', '100¢', '—', '+$0.48', ''])
    assert.deepEqual(rowCells(1), ['Nov 29, 2:15:07 AM', 'T', 'Bought YES', '1', '50¢', '$0.02', '—', ''])
    const filter = document.querySelector('input[aria-label="Filter history"]')
    await typeInto(filter, 'settled')
    assert.equal(document.querySelectorAll('.kd-book-panel tbody tr').length, 1)
    assert.equal(rowCells(0)[2], 'Settled YES')
    await typeInto(filter, 'zzz')
    assert.equal(text('.kd-book-empty'), 'No history line matches “zzz”.')
    await typeInto(filter, '')
    assert.match(document.body.textContent, /P&L is after fees/)
    assert.doesNotMatch(document.body.textContent, /before fees/)
    await press(document.querySelector('.kd-book-tabs [data-tab="fees"]'))
    assert.equal(document.querySelector('input[aria-label="Filter history"]'), null, 'the text filter belongs to History')
    assert.deepEqual(rowCells(), ['Nov 29, 2:15:07 AM', 'T', 'Buy YES', '1', '50¢', '1.75¢', '1.75¢'])
    assert.equal(text('[data-totals="fees"]'), 'Fees paid $0.02')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// The GM's live book (12/2) holds two rows booked before the desk charged fees. With the rate set, the book is after
// fees, and those rows say they are not, on the row and in one line.
test('rows booked before the desk charged fees say so on the row and in one line, and the book stays after fees', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = { ...onBook(), before_fees_rows: 1 }
    const portfolio = portfolioOf({
      history: [eventOf('KXBTC15M-26DEC021515-15', 'fill', { side: 'no', at: '2026-12-02T20:12:59+00:00', contracts: 10, price_cents: 98, fee_cents: null, fee_centicents: null })],
    })
    view = await mountWithRest(loaded.plugin, deskRest(shot, { '/portfolio': portfolio }))
    assert.match(document.body.textContent, /after fees/)
    assert.doesNotMatch(document.body.textContent, /kalshi\.fee_rate is NULL/, 'the rate is set: no NULL line for an old row')
    assert.match(document.body.textContent, /1 row was booked before the desk charged fees, so no fee was taken on its fills\./)
    await press(document.querySelector('.kd-book-tabs [data-tab="history"]'))
    assert.deepEqual(rowCells().slice(2, 6), ['Bought NO', '10', '98¢', 'booked before fees'])
    await press(document.querySelector('.kd-book-tabs [data-tab="fees"]'))
    assert.deepEqual(rowCells().slice(5), ['—', 'booked before fees'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// JocastaNu should-fix 3 (12/2): settle_due's errors and waiting list rode in paper_activity and nothing drew them.
test('what the desk did about settlement is said in the Portfolio, errors in red', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.paper_activity = { settled: [], waiting: ['KXBTC15M-26DEC021100-00'], errors: [{ ticker: 'KXBTC15M-26DEC021045-45', error: 'public read failed: timed out' }] }
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    const book = document.querySelector('.kd-portfolio')
    assert.match(book.textContent, /Waiting on a result for KXBTC15M-26DEC021100-00\./)
    const red = [...book.querySelectorAll('.kalshi-null')].filter(item => !item.closest('.kd-about')).map(item => item.textContent)
    assert.deepEqual(red, ['Could not read KXBTC15M-26DEC021045-45 to settle it: public read failed: timed out'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a corrupt stored fee rate is said once, in the Portfolio; the ticket and the review name only the setting', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.paper.fee_error = "kalshi.fee_rate is set but not a number: 'seven percent'"
    shot.paper_error = shot.paper.fee_error
    shot.selected = openMarket()
    view = await mountWithRest(loaded.plugin, deskRest(shot))
    const body = document.body.textContent
    assert.match(body, /kalshi\.fee_rate is set but not a number: 'seven percent' No paper fill is booked until it is fixed\./)
    assert.equal((body.match(/seven percent/g) || []).length, 1, 'said once, not three times')
    assert.doesNotMatch(body, /P&L is after fees/)
    assert.doesNotMatch(body, /fee_rate is NULL/, 'a rate that cannot be read is not called NULL')
    assert.equal(money()[1], 'Fee not counted: kalshi.fee_rate cannot be read')
    assert.match(text('.kd-ticket'), /No paper fill is booked until kalshi\.fee_rate is fixed; the Portfolio says what is wrong with it\./)
    assert.equal(document.querySelector('.kd-add').disabled, true)
    assert.equal(text('[data-fact="break-even"] [data-side="yes"]'), 'YES at 24¢ needs to win 24% of the time to break even before the fee, which is not counted until kalshi.fee_rate is fixed.')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// M1 held (2 YES at 62¢, row paper-7), M2 held (2 YES at 40¢, row paper-8) and a NO buy resting on M2.
function heldDesk() {
  const desk = marketDesk({ placements: [HELD_M1] })
  desk.world.portfolio = portfolioOf({
    summary: { value_cents: 9996, cash_cents: 9736, positions_value_cents: 200, reserved_cents: 60, change_today_cents: -4, change_today_pct: -0.04, change_today_since: iso(OPEN_MS - 120000), day_start_value_cents: 10000, unrealized_cents: -4, unrealized_pct: -1.96 },
    positions: [
      positionOf(M1, { day_start_mark_cents: 58, change_cents: 2 }),
      positionOf(M2, { cost_cents: 80, average_cents: 40, mark_cents: 40, value_cents: 80, unrealized_cents: 0, unrealized_pct: 0, rows: ['paper-8'], opened_at: iso(OPEN_MS - 120000) }),
    ],
    orders: [orderOf(M2)],
    history: [eventOf(M1, 'fill'), eventOf(M2, 'fill', { order_id: 'paper-8', price_cents: 40, at: iso(OPEN_MS - 120000) })],
  })
  return desk
}

test('C: the Portfolio\'s tabs switch by click and arrow key, and "This market only" keeps the selected market\'s rows', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.deepEqual(tabCounts(), [['positions', '2', 'true'], ['orders', '1', 'false'], ['history', '2', 'false'], ['fees', '2', 'false']])
    assert.deepEqual([...document.querySelectorAll('.kd-book-panel tbody .kd-mwords')].map(item => item.textContent), [m1Words(), m2Words()])
    assert.deepEqual([...document.querySelectorAll('.kd-book-panel tbody .kd-mticker')].map(item => item.textContent), [M1, M2])
    await fire(document.querySelector('.kd-book-tabs [data-tab="positions"]'), new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    assert.deepEqual(tabCounts().map(item => item[2]), ['false', 'true', 'false', 'false'], 'the arrow key moves to Orders')
    assert.equal(document.activeElement.dataset.tab, 'orders')
    assert.equal(document.querySelector('[role="tabpanel"]').getAttribute('aria-labelledby'), document.activeElement.id)
    assert.equal(text('.kd-order-head .kd-mwords'), m2Words(), 'orders are grouped under their market')
    assert.equal(rowCells()[0], 'Buy NO')
    const only = document.querySelector('.kd-only')
    assert.equal(only.getAttribute('aria-pressed'), 'false')
    await press(only)
    assert.equal(only.getAttribute('aria-pressed'), 'true')
    assert.deepEqual(tabCounts().map(item => item[1]), ['1', '0', '1', '1'], 'M1 only: its one position, no resting order')
    assert.equal(text('.kd-book-empty'), `Nothing on ${m1Words()} in this tab.`)
    await press(document.querySelector('.kd-book-tabs [data-tab="positions"]'))
    assert.deepEqual(document.querySelectorAll('.kd-book-panel tbody tr').length, 1)
    assert.equal(rowCells()[0], `${m1Words()}${M1}`)
    assert.deepEqual(rowCells().slice(4, 8), ['61¢ listed bid', '$1.22', '−$0.02 (down 1.61%)', '▲ +3¢'], 'marked at the live bid, its change against the day\'s first mark')
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.deepEqual(tabCounts().map(item => item[1]), ['1', '1', '1', '1'], 'the filter follows the selected market')
    await press(only)
    assert.deepEqual(tabCounts().map(item => item[1]), ['2', '1', '2', '2'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: the summary moves with /live between portfolio reads: value, change today and unrealized follow the bid', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const since = `since you started today at ${clockLabel(iso(OPEN_MS - 120000), CT)}`
    assert.deepEqual(kpi('Portfolio value'), ['$99.96', 'cash $97.36 + positions $2.00 + $0.60 held for resting buys'], 'M1 at the 61¢ live bid, M2 at its 39¢ one')
    assert.deepEqual(kpi('Change today'), ['−$0.04', `down 0.04% ${since}`])
    assert.equal(document.querySelector('[data-kpi="Change today"] .v').classList.contains('down'), true)
    assert.deepEqual(kpi('Unrealized return'), ['−$0.04', 'down 1.96% on what the held contracts cost'])
    assert.deepEqual(kpi('Positions'), ['$2.00', '2 positions at the bid'])
    assert.deepEqual(kpi('Cash'), ['$97.36', '$0.60 more held for resting buys'])
    desk.world.live = liveOf({
      seq: 2,
      markets: {
        [M1]: { yes_bid_dollars: '0.6600', yes_ask_dollars: '0.6700', no_bid_dollars: '0.3300', no_ask_dollars: '0.3400', quote_source: 'book' },
        [M2]: { yes_bid_dollars: '0.4300', yes_ask_dollars: '0.4400', no_bid_dollars: '0.5600', no_ask_dollars: '0.5700', quote_source: 'book' },
      },
    })
    await within(() => view.handle.liveTick())
    assert.deepEqual(kpi('Portfolio value'), ['$100.14', 'cash $97.36 + positions $2.18 + $0.60 held for resting buys'])
    assert.deepEqual(kpi('Change today'), ['+$0.14', `up 0.14% ${since}`])
    assert.equal(document.querySelector('[data-kpi="Change today"] .v').classList.contains('up'), true)
    assert.deepEqual(kpi('Unrealized return'), ['+$0.14', 'up 6.86% on what the held contracts cost'])
    assert.equal(rowCells(0)[4], '66¢ book bid')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: a position\'s Sell opens the ticket in sell mode with the held count and the book bid; Place paper sell posts one sell limit', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  const posted = []
  let view
  try {
    view = await mountWithRest(loaded.plugin, deskRest(desk.shot, {
      '/live': () => desk.world.live,
      '/markets/list': () => desk.world.list,
      '/portfolio': () => desk.world.portfolio,
      '/paper': (path, opts) => {
        posted.push(opts.body)
        return { placement: { id: 'paper-20', action: 'sell', status: 'sold', fills: [{ at: iso(OPEN_MS), contracts: 2, price_cents: 61 }] } }
      },
    }))
    await within(() => view.handle.loadMarkets())
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    await press(document.querySelector(`.kd-portfolio button[aria-label="Sell YES 2 on ${m1Words()}"]`))
    assert.equal(text('.kd-tk-market'), m1Words(), 'Sell opens the position\'s market')
    assert.equal(document.querySelector('.kd-ticket [role="radio"][aria-checked="true"]').textContent, 'Sell')
    assert.deepEqual(ticketInputs(), ['2', '61'], 'every held contract, at the bid rounded down')
    assert.equal(limitMode(), 'Limit follows the YES bid.')
    assert.deepEqual([...document.querySelectorAll('.kd-tk-side .l')].map(item => item.textContent), ['Sell YES', 'Sell NO'])
    assert.deepEqual([...document.querySelectorAll('.kd-tk-side .v')].map(item => item.textContent), ['61¢', '38¢'], 'each side\'s bid')
    assert.deepEqual(money(), ['Proceeds $1.22', 'Fee $0.04', 'If it fills you get $1.18 after the fee (P&L −$0.06 against the 62¢ a contract they cost)'])
    assert.equal(text('.kd-sell-room'), 'You hold 2 YES here.')
    assert.equal(text('.kd-pf-said'), `The ticket is set to sell 2 YES on ${m1Words()}, the limit following the book's bid.`)
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[0], '3')
    assert.equal(text('.kd-oversold'), 'A sell can be at most 2 YES here; paper never sells more than it holds.')
    assert.equal(document.querySelector('.kd-add').disabled, true)
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[0], '2')
    await press(button('Place paper sell'))
    assert.deepEqual(posted, [{ ticker: M1, side: 'yes', action: 'sell', limit_cents: 61, contracts: 2, market_open: iso(OPEN_MS), market_close: iso(CLOSE_MS), title: 'BTC price up in next 15 mins?' }])
    assert.equal(text('.kd-write-done'), `Paper sell filled: 2 YES on ${m1Words()} at 61¢, the order book's bid. Nothing was sent to Kalshi.`)
    await press(document.querySelector('.kd-ticket [role="radio"]'))
    assert.equal(document.querySelector('.kd-ticket [role="radio"][aria-checked="true"]').textContent, 'Buy', 'Buy goes back to buying')
    assert.deepEqual(money().map(line => line.split(' ')[0]), ['Cost', 'Fee', 'If'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('the ticket\'s Sell is off with its reason where nothing is held, and paper never sells short', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(document.querySelector('.kd-ticket [role="radiogroup"]').getAttribute('aria-label'), 'Buy or sell')
    await press(document.querySelector('.kd-tk-side.no'))
    const sell = [...document.querySelectorAll('.kd-ticket [role="radio"]')].find(item => item.textContent === 'Sell')
    assert.equal(sell.disabled, true, 'nothing NO is held on M1')
    const reason = document.getElementById(sell.getAttribute('aria-describedby'))
    assert.equal(reason.textContent, `Sell is off: no NO contracts are held on ${m1Words()}, and paper never sells short.`)
    await press(document.querySelector('.kd-tk-side.yes'))
    const again = [...document.querySelectorAll('.kd-ticket [role="radio"]')].find(item => item.textContent === 'Sell')
    assert.equal(again.disabled, false, 'YES is held here')
    assert.equal(again.getAttribute('aria-describedby'), null)
    await press(again)
    assert.equal(again.getAttribute('aria-checked'), 'true')
    assert.deepEqual(ticketInputs(), ['2', '61'])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: Orders: Contracts and Limit edit in place (Save when changed, Enter saves, Escape reverts), ✕ cancels one, Cancel all asks first', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  desk.world.portfolio.orders = [orderOf(M2), orderOf(M2, { id: 'paper-10', action: 'sell', side: 'yes', contracts: 1, limit_cents: 70, current_cents: 39, current_kind: 'bid', cash_held_cents: 0, note: 'The YES bid reached 70¢ but the top level holds 0.5; this sell fills whole when one bid level holds all 1.' })]
  const writes = []
  let refuse = null
  let view
  try {
    view = await mountWithRest(loaded.plugin, deskRest(desk.shot, {
      '/live': () => desk.world.live,
      '/markets/list': () => desk.world.list,
      '/portfolio': () => desk.world.portfolio,
      '/paper/edit': (path, opts) => {
        writes.push([path, opts.body])
        if (refuse) throw new Error(`409: {"detail":"${refuse}"}`)
        const orders = desk.world.portfolio.orders
        desk.world.portfolio.orders = orders.map(order => (order.id === opts.body.id
          ? { ...order, contracts: opts.body.contracts ?? order.contracts, limit_cents: opts.body.limit_cents ?? order.limit_cents, edits: (order.edits || 0) + 1 }
          : order))
        return { placement: { id: opts.body.id } }
      },
      '/paper/cancel': (path, opts) => {
        writes.push([path, opts.body])
        const gone = desk.world.portfolio.orders.filter(order => order.id === opts.body.id || order.ticker === opts.body.ticker)
        desk.world.portfolio.orders = desk.world.portfolio.orders.filter(order => !gone.includes(order))
        return { cancelled: gone.map(order => order.id) }
      },
    }))
    await within(() => view.handle.loadMarkets())
    await press(document.querySelector('.kd-book-tabs [data-tab="orders"]'))
    const what = (contracts, limit) => `Buy NO ${contracts} at ${limit}¢ on ${m2Words()}`
    const field = (label, now) => document.querySelector(`input[aria-label="${label} for ${now}"]`)
    const save = now => document.querySelector(`button[aria-label="Save ${now}"]`)
    const first = what(2, 30)
    assert.equal(field('Contracts', first).value, '2')
    assert.equal(field('Limit in cents', first).value, '30')
    assert.equal(save(first), null, 'no Save until something changed')
    assert.equal(rowCells(0)[8], untilCloseWords(iso(CLOSE_MS), CT, Date.now()))
    assert.match(rowCells(0)[8], /^until the market closes at \d{1,2}:\d\d (AM|PM)$/)
    assert.equal(rowCells(1)[0].startsWith('Sell YES'), true)
    assert.match(text('[data-order="paper-10"] .kd-order-note'), /fills whole when one bid level holds all 1/, 'a sell waiting on the top size says so on its row')
    await typeInto(field('Contracts', first), '5')
    assert.equal(save(first).textContent, 'Save', 'Save appears once a field changed')
    await fire(field('Contracts', first), new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    assert.equal(field('Contracts', first).value, '2', 'Escape puts it back')
    assert.equal(save(first), null)
    await typeInto(field('Limit in cents', first), '33')
    const reads = view.calls.filter(call => call.path === '/portfolio').length
    await fire(field('Limit in cents', first), new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    assert.deepEqual(writes.at(-1), ['/paper/edit', { id: 'paper-9', limit_cents: 33 }], 'Enter saves only what changed')
    assert.equal(view.calls.filter(call => call.path === '/portfolio').length, reads + 1, 'the portfolio is read again after the edit')
    const second = what(2, 33)
    assert.equal(field('Limit in cents', second).value, '33', 'the row shows the saved order')
    assert.equal(save(second), null)
    await typeInto(field('Contracts', second), '3')
    refuse = 'Paper cash free is $0.10; this order would hold $0.99, so nothing changed.'
    await press(save(second))
    assert.deepEqual(writes.at(-1), ['/paper/edit', { id: 'paper-9', contracts: 3 }])
    assert.equal(text('[data-order="paper-9"] .kd-row-error'), refuse, 'a refusal is said on the row, and the edit stays')
    assert.equal(field('Contracts', second).value, '3')
    refuse = null
    await press(document.querySelector(`button[aria-label="Cancel ${second}"]`))
    assert.deepEqual(writes.at(-1), ['/paper/cancel', { id: 'paper-9' }], '✕ cancels at once on paper')
    assert.equal(document.querySelector('[data-order="paper-9"]'), null, 'the cancelled order leaves the tab')
    assert.equal(document.querySelector('.kd-book-tabs [data-tab="orders"] .kd-count').textContent, '1')
    desk.world.portfolio.orders = [orderOf(M2), ...desk.world.portfolio.orders]
    await within(() => view.handle.refresh())
    const all = document.querySelector(`button[aria-label="Cancel all for ${m2Words()}"]`)
    assert.equal(all.textContent, 'Cancel all')
    await press(all)
    assert.equal(text('.kd-confirm span'), `Cancel all 2 resting orders on ${m2Words()}?`)
    assert.equal(writes.filter(item => item[1].ticker).length, 0, 'nothing is cancelled before the yes')
    await press(button('Keep them'))
    assert.equal(document.querySelector('.kd-confirm'), null)
    await press(document.querySelector(`button[aria-label="Cancel all for ${m2Words()}"]`))
    await press(button('Yes, cancel all'))
    assert.deepEqual(writes.at(-1), ['/paper/cancel', { ticker: M2 }])
    assert.equal(document.querySelector('.kd-confirm'), null)
    assert.match(text('.kd-book-empty'), /^No resting order\./, 'every order on the market is gone')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: the same Portfolio widget draws a Kalshi account: "Kalshi account", read only, no paper lines', async () => {
  const loaded = await loadBundle()
  const desk = heldDesk()
  desk.world.portfolio = { ...desk.world.portfolio, mode: 'live', source: 'live', orders: [orderOf(M2, { expires: { kind: 'gtc', at: null } })] }
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-pf-label'), 'Kalshi account')
    assert.equal(document.querySelector('.kd-portfolio').dataset.source, 'live')
    assert.match(text('.kd-pf-mode'), /read only on this desk: orders are changed on Kalshi$/)
    assert.deepEqual(rowCells(0).slice(0, 2), [`${m1Words()}${M1}`, 'YES'])
    assert.equal(document.querySelectorAll('.kd-portfolio .kd-pf-acts button').length, 0, 'no Sell or Close on an account this desk cannot trade')
    assert.equal(document.querySelector('.kd-portfolio .kd-about'), null)
    assert.doesNotMatch(text('.kd-portfolio'), /Fees: Kalshi's taker schedule|paper cash/)
    await press(document.querySelector('.kd-book-tabs [data-tab="orders"]'))
    assert.equal(document.querySelectorAll('.kd-portfolio input').length, 0, 'no edit fields')
    assert.equal(document.querySelector('.kd-portfolio button[aria-label^="Cancel"]'), null, 'no cancel')
    assert.deepEqual(rowCells(0).slice(0, 4), ['Buy NO', '0', '2', '30¢'])
    assert.equal(rowCells(0)[8], 'Good \'til canceled')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- the watchlist, pins and the search across Kalshi -------------------------------------------------------------

const FED = 'KXFED-26DEC-T4.00'
const FED_ROW = {
  ticker: FED, event_ticker: 'KXFED-26DEC', title: 'Fed funds above 4.00%?', yes_sub_title: 'Above 4.00%', event_title: 'Fed rate in December',
  status: 'active', open_time: iso(OPEN_MS), close_time: iso(CLOSE_MS + 86400000), yes_ask_dollars: '0.4200', no_ask_dollars: '0.5900',
  yes_bid_dollars: '0.4100', no_bid_dollars: '0.5800', quote_source: 'list',
}

// A watchlist kept the way the backend keeps it: newest pin first; `refuse` turns the next write away in words.
function pinDesk() {
  const desk = heldDesk()
  const pins = { tickers: [], refuse: null, posted: [] }
  const answer = deskRest(() => ({ ...desk.shot, watchlist: { tickers: pins.tickers, max: 30, setting: 'kalshi.watchlist', error: null } }), {
    '/live': () => desk.world.live,
    '/markets/list': () => desk.world.list,
    '/portfolio': () => desk.world.portfolio,
    '/watchlist': (path, opts) => {
      pins.posted.push(opts.body)
      if (pins.refuse) throw new Error(`409: {"detail":"${pins.refuse}"}`)
      pins.tickers = opts.body.pinned ? [opts.body.ticker, ...pins.tickers.filter(item => item !== opts.body.ticker)] : pins.tickers.filter(item => item !== opts.body.ticker)
      return { tickers: pins.tickers, max: 30, setting: 'kalshi.watchlist', error: null }
    },
    '/markets/search': path => desk.world.search(path),
  })
  return { ...desk, pins, answer }
}

const railRows = section => [...document.querySelectorAll(`.kd-rail-list[aria-label="${section}"] .kd-rail-row`)].map(row => [...row.querySelectorAll('.kd-rail-open > span')].map(item => item.textContent))

test('pins: ☆ on the Market card and on a market row pins it, ★ in the rail unpins it, a refusal is said; the rail lists positions and pins', async () => {
  const loaded = await loadBundle()
  const desk = pinDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.deepEqual(widgetTitles(), ['Market', 'Order book', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'])
    assert.deepEqual(railRows('Positions'), [[m1Words(), 'YES · 2 held · 61¢ bid', '▲ +3¢ today'], [m2Words(), 'YES · 2 held · 39¢ bid', 'no change today known yet']])
    assert.equal(document.querySelector('[data-widget="watchlist"] .kd-rail-move.up').textContent, '▲ +3¢ today', 'green up, and said with its arrow and sign')
    assert.equal(text('.kd-rail-empty'), 'No pinned market. Press ☆ on a market to pin it here.')
    const card = () => document.querySelector('.kd-mhead .kd-pin')
    assert.equal(card().getAttribute('aria-label'), `Add ${m1Words()} to the watchlist`)
    assert.equal(card().textContent, '☆')
    await press(card())
    assert.deepEqual(desk.pins.posted.at(-1), { ticker: M1, pinned: true })
    assert.equal(card().getAttribute('aria-label'), `Remove ${m1Words()} from the watchlist`)
    assert.equal(card().textContent, '★')
    assert.equal(card().getAttribute('aria-pressed'), 'true')
    await press(document.querySelector(`.kd-strike-wrap .kd-pin[data-pin="${M2}"]`))
    assert.deepEqual(desk.pins.posted.at(-1), { ticker: M2, pinned: true })
    assert.deepEqual(railRows('Watchlist').map(row => row[0]), [m2Words(), m1Words()], 'newest pin first')
    assert.deepEqual(railRows('Watchlist')[0].slice(1), ['Yes bid 39¢ · listed quote', 'no change vs a day ago known yet'])
    desk.pins.refuse = 'The watchlist holds at most 30 markets; remove one before pinning X.'
    await press(document.querySelector(`.kd-rail-list[aria-label="Watchlist"] button[aria-label="Remove ${m2Words()} from the watchlist"]`))
    assert.equal(text('[data-widget="watchlist"] .kd-pin-error'), desk.pins.refuse)
    desk.pins.refuse = null
    await press(document.querySelector(`.kd-rail-list[aria-label="Watchlist"] button[aria-label="Remove ${m2Words()} from the watchlist"]`))
    assert.deepEqual(desk.pins.posted.at(-1), { ticker: M2, pinned: false })
    assert.deepEqual(railRows('Watchlist').map(row => row[0]), [m1Words()])
    assert.equal(document.querySelector(`.kd-strike-wrap .kd-pin[data-pin="${M2}"]`).textContent, '☆', 'the row\'s star follows')
    await press(document.querySelector(`.kd-rail-list[aria-label="Positions"] .kd-rail-row[data-ticker="${M2}"] .kd-rail-open`))
    assert.equal(text('.kd-tk-market'), m2Words(), 'a rail row opens its market')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('pins: a pin from another series is named and priced from /live with its move against a day ago, opens on the desk and stays; a settled pin shows its result and Remove', async () => {
  const loaded = await loadBundle()
  const desk = pinDesk()
  const SETTLED = 'KXFED-26NOV-T4.25'
  desk.pins.tickers = [FED, SETTLED]
  desk.world.live = liveOf({
    markets: {
      ...liveOf().markets,
      [FED]: { ...FED_ROW, previous_yes_bid_dollars: '0.3800' },
      [SETTLED]: { ticker: SETTLED, title: 'Fed funds above 4.25%?', yes_sub_title: 'Above 4.25%', status: 'finalized', result: 'no' },
    },
  })
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.deepEqual(railRows('Watchlist'), [['Above 4.00%', 'Yes bid 41¢ · listed quote', '▲ +3¢ vs a day ago'], ['Above 4.25%', 'Settled NO']])
    const remove = document.querySelector('.kd-rail-remove')
    assert.equal(remove.textContent, 'Remove')
    assert.equal(remove.getAttribute('aria-label'), 'Remove Above 4.25% from the watchlist')
    await press(remove)
    assert.deepEqual(desk.pins.posted.at(-1), { ticker: SETTLED, pinned: false })
    assert.deepEqual(railRows('Watchlist').map(row => row[0]), ['Above 4.00%'])
    await press(document.querySelector(`.kd-rail-row[data-ticker="${FED}"] .kd-rail-open`))
    assert.equal(text('.kd-mtitle'), 'Above 4.00%', 'the Market card is on the pinned market')
    assert.equal(text('.kd-tk-market'), 'Above 4.00%', 'and the ticket')
    assert.ok(view.calls.some(call => call.path.startsWith(`/live?ticker=${encodeURIComponent(FED)}`)), '/live is asked for it')
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-mtitle'), 'Above 4.00%', 'the list\'s 30 s re-read does not move the desk off a market from outside it')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

const waitSearch = () => within(() => new Promise(resolve => setTimeout(resolve, 450)))

test('search: "Search all of Kalshi" asks 400 ms after the typing stops, lists each market with its close and prices, opens and pins one; empty, short and refused searches are said', async () => {
  const loaded = await loadBundle()
  const desk = pinDesk()
  const searched = []
  desk.world.search = path => {
    searched.push(path)
    const q = decodeURIComponent(path.split('q=')[1])
    if (q === 'busy') throw new Error('503: {"detail":"Kalshi is turning reads away right now (429); search again in a minute."}')
    if (q === 'zzz') return { query: q, results: [], total: 0, shown: 0, events_indexed: 412, index_age_s: 3, notes: [] }
    return {
      query: q,
      results: [FED_ROW, { ...FED_ROW, ticker: 'KXFED-26DEC-T4.25', yes_sub_title: 'Above 4.25%', yes_ask_dollars: '0.1200', no_ask_dollars: '0.8900' }],
      total: 2, shown: 2, events_indexed: 412, index_age_s: 3, notes: ['Kalshi lists more than 2000 open events; the desk searches the first 2000.'],
    }
  }
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const box = document.querySelector('input[aria-label="Search all of Kalshi"]')
    assert.ok(box, 'the search box is named')
    await typeInto(box, 'f')
    assert.equal(text('.kd-search-say'), 'Type at least 2 characters to search Kalshi.')
    await typeInto(box, 'fe')
    await typeInto(box, 'fed')
    await typeInto(box, 'fed rate')
    assert.equal(text('.kd-search-say'), 'Searching Kalshi…')
    assert.deepEqual(searched, [], 'nothing is asked while the owner types')
    await waitSearch()
    assert.deepEqual(searched, [`/markets/search?q=${encodeURIComponent('fed rate')}`], 'one read, for the words typed last')
    assert.equal(text('.kd-search-say'), '2 open markets match, soonest close first.')
    const rows = [...document.querySelectorAll('.kd-found')]
    assert.deepEqual(rows.map(row => row.querySelector('.title').textContent), ['Fed rate in December: Above 4.00%', 'Fed rate in December: Above 4.25%'], 'each market of the event is its own row')
    assert.deepEqual(rows.map(row => row.querySelector('.kd-found-px').textContent), ['Yes 42¢ · No 59¢', 'Yes 12¢ · No 89¢'])
    assert.match(rows[0].querySelector('.meta').textContent, new RegExp(`^${FED} · closes `))
    assert.equal(text('.kd-search-note'), 'Kalshi lists more than 2000 open events; the desk searches the first 2000.')
    await press(rows[1].querySelector('.kd-pin'))
    assert.deepEqual(desk.pins.posted.at(-1), { ticker: 'KXFED-26DEC-T4.25', pinned: true })
    assert.equal(rows[1].querySelector('.kd-pin').getAttribute('aria-label'), 'Remove Fed rate in December: Above 4.25% from the watchlist')
    await press(rows[0].querySelector('.kd-found-open'))
    assert.equal(text('.kd-search-opened'), 'Fed rate in December: Above 4.00% is open on the desk.')
    assert.equal(text('.kd-mtitle'), 'Above 4.00%')
    assert.equal(text('.kd-tk-market'), 'Above 4.00%', 'the ticket follows')
    assert.ok(view.calls.some(call => call.path.startsWith(`/live?ticker=${encodeURIComponent(FED)}`)), 'and /live reads it')
    await typeInto(box, 'zzz')
    await waitSearch()
    assert.equal(text('.kd-search-say'), 'No open Kalshi market matches “zzz”.')
    await typeInto(box, 'busy')
    await waitSearch()
    assert.equal(text('.kd-search-error'), 'Kalshi is turning reads away right now (429); search again in a minute.')
    assert.equal(document.querySelector('.kd-search-error').getAttribute('role'), 'alert')
    await typeInto(box, '')
    assert.equal(document.querySelector('.kd-search-say'), null, 'an empty box says nothing')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})


// ---- D: market review ---------------------------------------------------------------------------------------------

test('D: the review says the time left, the spot against the line, each side\'s break-even after the fee, and the last five results', async () => {
  const loaded = await loadBundle()
  const settled = ['yes', 'no', 'no', 'yes', 'yes', 'no'].map((result, index) => btcMarket(`KXBTC15M-S${index}`, 93000, {
    status: 'settled', result, open_time: iso(OPEN_MS - (index + 2) * QUARTER), close_time: iso(CLOSE_MS - (index + 2) * QUARTER),
  }))
  const desk = marketDesk({ settled })
  desk.world.list.open[0].line = 93259.3
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-review-name'), `BTC above $93,259.30 at ${atClose()} (15 min)`)
    assert.match(text('[data-fact="time"] dd'), new RegExp(`^\\d{1,2}:\\d\\d until the ${atClose()} close$`))
    assert.equal(text('[data-fact="spot"] dd'), '$41.20 above the line')
    const even = () => [...document.querySelectorAll('[data-fact="break-even"] [data-side]')].map(item => item.textContent)
    assert.deepEqual(even(), [
      'YES at 62¢ needs to win 64% of the time to break even after the 2¢ fee on 1 contract.',
      'NO at 39¢ needs to win 41% of the time to break even after the 2¢ fee on 1 contract.',
    ])
    await typeInto(document.querySelectorAll('.kalshi-paper-ticket input')[0], '10')
    assert.equal(even()[0], 'YES at 62¢ needs to win 63.7% of the time to break even after the 17¢ fee on 10 contracts.', 'the ticket\'s count is the review\'s')
    assert.deepEqual([...document.querySelectorAll('.kd-last5-list li')].map(item => item.textContent),
      settled.slice(0, 5).map(row => `${row.result.toUpperCase()} ${shortClock(row.close_time, CT, Date.now())}`), 'five, newest first')
    assert.match(document.querySelector('.kd-review').textContent, /Not a pick\./)
    assert.doesNotMatch(document.querySelector('.kd-review').textContent, /likely|chance|predict|should buy/i, 'nothing predictive')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- A: the full page on the pane's store --------------------------------------------------------------------------

// The pane's timers through fake intervals: each record is a timer the test fires by hand (P25).
function fakeIntervals() {
  const realSet = globalThis.setInterval
  const realClear = globalThis.clearInterval
  const timers = []
  globalThis.setInterval = (fn, ms) => {
    timers.push({ fn, ms, cleared: false })
    return timers.length
  }
  globalThis.clearInterval = (id) => {
    if (timers[id - 1]) timers[id - 1].cleared = true
  }
  return {
    timers,
    armed: () => timers.filter(item => !item.cleared),
    restore() {
      globalThis.setInterval = realSet
      globalThis.clearInterval = realClear
    },
  }
}

test('A: the /kalshi page draws the pane\'s own store, reads while the pane is hidden, and stops when it closes; Open full desk goes there', async () => {
  const loaded = await loadBundle()
  const clock = fakeIntervals()
  const desk = marketDesk()
  const calls = []
  const contributions = []
  const disposers = []
  let pane
  let page
  globalThis.__kalshiVisible = false
  globalThis.__kalshiNavigated = []
  try {
    loaded.plugin.register({
      registerMany: (items) => { contributions.push(...items); return () => {} },
      onDispose: (fn) => { disposers.push(fn) },
      rest: async (path, opts) => {
        calls.push(path)
        return desk.answer(path, opts)
      },
    })
    pane = await render(paneOf(contributions).render())
    assert.deepEqual(calls, [], 'the pane is hidden and no page is open: nothing is read')
    page = await render(contributions.find(item => item.area === 'routes').render())
    assert.deepEqual(calls.slice(0, 3), ['/snapshot', '/live', '/markets/list'], 'opening the page reads at once')
    assert.deepEqual(clock.armed().map(item => item.ms).sort((a, b) => a - b), [1000, 1000, 15000, 30000], 'the desk\'s three timers and the Contest widget\'s 1 s timer')
    const paneDesk = pane.node.querySelector('.kd-pane')
    const pageDesk = page.node.querySelector('.kd-page')
    assert.ok(paneDesk && pageDesk)
    assert.equal(text('.kd-tk-market', paneDesk), m1Words())
    assert.equal(text('.kd-tk-market', pageDesk), m1Words())
    await press(pageDesk.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.equal(text('.kd-tk-market', paneDesk), m2Words(), 'a pick on the page is the pane\'s pick: one store')
    assert.equal(pageDesk.querySelector('.kd-open-page'), null, 'the page does not offer to open itself')
    await press(paneDesk.querySelector('.kd-open-page'))
    assert.deepEqual(globalThis.__kalshiNavigated, ['/kalshi'])
    const before = calls.length
    await page.unmount()
    page = null
    assert.deepEqual(clock.armed(), [], 'the page closed and the pane is hidden: every timer is cleared')
    for (const timer of clock.timers) timer.fn()
    await settle()
    assert.equal(calls.length, before, 'a tick after the close reads nothing')
  } finally {
    if (page) await page.unmount()
    if (pane) await pane.unmount()
    for (const dispose of disposers) dispose()
    clock.restore()
    globalThis.__kalshiVisible = false
    delete globalThis.__kalshiNavigated
    loaded.cleanup()
  }
})

test('P25: shown, the pane arms three timers and reads at once; hidden, it clears them and a fired tick reads nothing; an owner change re-reads at once; unloading unsubscribes', async () => {
  const loaded = await loadBundle()
  const clock = fakeIntervals()
  const listeners = []
  const disposers = []
  const calls = []
  const portfolioReads = []
  let owner = 'owner-a'
  globalThis.__kalshiVisibilityListeners = listeners
  globalThis.__kalshiVisible = false
  globalThis.__kalshiUnsubscribed = 0
  const ctx = {
    registerMany: () => () => {},
    onDispose: (fn) => { disposers.push(fn) },
    rest: async (path) => {
      // the portfolio follows every snapshot read; it is counted apart so the order checks stay about the timers
      if (path === '/portfolio') {
        portfolioReads.push(calls.length)
        return portfolioOf()
      }
      calls.push(path)
      if (path === '/snapshot') return { ...shotWith(ON_RULE), owner, poll_default_seconds: 60 }
      if (path.startsWith('/live')) return liveOf({ seq: calls.length, owner })
      if (path.startsWith('/markets/list')) return { open: [], settled: [] }
      throw new Error(`unexpected host REST path ${path}`)
    },
  }
  const show = (visible) => {
    globalThis.__kalshiVisible = visible
    for (const fn of listeners) fn(visible)
  }
  const liveTimer = () => clock.armed().find(item => item.ms === 1000)
  try {
    loaded.plugin.register(ctx)
    assert.deepEqual(calls, [], 'a hidden pane reads nothing')
    assert.deepEqual(clock.timers, [])
    show(true)
    await settle()
    assert.deepEqual(calls, ['/snapshot', '/live', '/markets/list'], 'shown: the snapshot, /live and the list at once')
    assert.deepEqual(clock.armed().map(item => item.ms).sort((a, b) => a - b), [1000, 30000, 60000])
    liveTimer().fn()
    await settle()
    assert.equal(calls.at(-1), '/live?since_seq=2', 'the 1 s tick reads /live on its sequence')
    const ticks = clock.armed().map(item => item.fn)
    show(false)
    assert.deepEqual(clock.armed(), [], 'hidden: all three timers are cleared')
    const hidden = calls.length
    for (const fn of ticks) fn()
    await settle()
    assert.equal(calls.length, hidden, 'a tick that fires after the hide reads nothing')
    show(true)
    await settle()
    assert.deepEqual(calls.slice(hidden), ['/snapshot', '/live?since_seq=4', '/markets/list'], 'shown again: read at once, not a second later')
    assert.equal(portfolioReads.length, 2, 'each snapshot read is followed by one portfolio read, and a hidden pane reads neither')
    assert.equal(clock.armed().length, 3)
    owner = 'owner-b'
    const switched = calls.length
    liveTimer().fn()
    await settle()
    assert.deepEqual(calls.slice(switched, switched + 3), [`/live?since_seq=${hidden + 2}`, '/snapshot', '/markets/list'],
      'a /live answer for another owner re-reads the snapshot and the list at once, not on the 60 s timer')
    for (const dispose of disposers) dispose()
    assert.equal(globalThis.__kalshiUnsubscribed, 1, 'unloading lets go of the host\'s visibility atom')
    assert.deepEqual(clock.armed(), [])
    const unloaded = calls.length
    show(true)
    for (const timer of clock.timers) timer.fn()
    await settle()
    assert.equal(calls.length, unloaded, 'an unloaded desk reads nothing, shown or not')
  } finally {
    clock.restore()
    globalThis.__kalshiVisible = false
    delete globalThis.__kalshiVisibilityListeners
    delete globalThis.__kalshiUnsubscribed
    loaded.cleanup()
  }
})

// ---- F: the backend contract ----------------------------------------------------------------------------------------

test('F: a new backend boot drops the spot tail and asks again without since_seq', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  const T0 = Date.now() - 30 * 60000
  const answers = [
    liveOf({ boot: 'boot-1', seq: 40, spot_tail: [[T0, 93200], [T0 + 600000, 93210]] }),
    liveOf({ boot: 'boot-2', seq: 2, spot_tail: [[T0 + 900000, 93300]] }),
    liveOf({ boot: 'boot-2', seq: 3, spot_tail: [[T0 + 1080000, 93290], [T0 + 1200000, 93300.5]] }),
  ]
  desk.world.live = () => answers.shift()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const chart = () => document.querySelector('.kd-market svg[role="img"]').getAttribute('aria-label')
    assert.equal(chart(), 'Spot, last 10 minutes, against to beat $93,250.00')
    await within(() => view.handle.liveTick())
    assert.equal(chart(), 'Spot, last 2 minutes, against to beat $93,250.00', 'only the new process\'s tail is drawn')
    const live = view.calls.filter(call => call.path.startsWith('/live')).map(call => (/since_seq=(\d+)/.exec(call.path) || [])[1] || null)
    assert.deepEqual(live, [null, '40', null])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('F: a book the feed holds back as old is not drawn: its note is', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  desk.world.live = liveOf({ book: null, feed: { ...FRESH_FEED, book: { ok: false, note: `the book for ${M1} is 12 s old; not shown` } } })
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-book-note'), `The book for ${M1} is 12 s old; not shown.`)
    assert.equal(document.querySelectorAll('.kd-lev').length, 0)
    assert.equal(text('.kd-book-market .kd-mwords'), m1Words())
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('F / H: a market /live was asked for and has nothing for shows "no fresh quote" in the list, the head, the ticket and the review, never its old price', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  const fresh = liveOf()
  desk.world.live = { ...fresh, markets: { [M2]: fresh.markets[M2] } }
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const row = document.querySelector(`.kd-strike[data-ticker="${M1}"]`)
    assert.equal(text('.kd-nofresh', row), 'no fresh quote')
    assert.doesNotMatch(row.textContent, /63¢|38¢/, 'the list\'s old prices are not shown')
    assert.equal(text('.kd-qbtn.yes .v'), 'no fresh quote')
    assert.equal(text('.kd-qbtn.yes .s'), 'the live feed has no quote for this market')
    assert.equal(document.querySelector('.kd-srcline'), null, 'nothing to name a source for')
    assert.deepEqual([...document.querySelectorAll('.kd-tk-side .v')].map(item => item.textContent), ['no fresh quote', 'no fresh quote'])
    assert.equal(text('.kalshi-no-ask'), `No fresh quote for ${m1Words()} right now, so the limit cannot follow the ask. Type a limit to rest one.`)
    assert.deepEqual(ticketInputs(), ['1', ''])
    assert.equal(text('[data-fact="break-even"] [data-side="yes"]'), 'YES: no fresh quote, so no price to break even against.')
    assert.doesNotMatch(document.querySelector('.kd-strike[data-ticker="' + M2 + '"]').textContent, /no fresh quote/, 'the market /live did quote is live')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

const HELD_M1_FOR_CLOSE = {
  id: 'paper-8', ticker: M1, side: 'yes', action: 'buy', limit_cents: 62, contracts: 2, filled: 2, cost_cents: 124, fee_cents: 4,
  before_fees: false, outcome: 'filled', status: 'filled', mark_cents: 60, unrealized_cents: -4, opened_at: iso(OPEN_MS - 60000),
  fills: [{ at: iso(OPEN_MS - 60000), contracts: 2, price_cents: 62, fee_centicents: 330 }],
}

test('H: a stale quote is shown dimmed with its age, a stale book turns buy and Close off with the reason under each, and the source says where the price came from', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk({ placements: [HELD_M1_FOR_CLOSE] })
  desk.world.portfolio = portfolioOf({ positions: [positionOf(M1, { rows: ['paper-8'] })] })
  const fresh = liveOf()
  const staleBook = { ticker: M1, ts_ms: SERVER_MS - 5000, stale: true, age_ms: 5000, yes_bids: [[61, '0.6100', 100]], no_bids: [[38, '0.3800', 50]] }
  desk.world.live = {
    ...fresh,
    markets: { ...fresh.markets, [M1]: { ...fresh.markets[M1], stale: true, age_ms: 4000, quote_ts_ms: SERVER_MS - 4000, quote_source: 'list' } },
    book: staleBook,
    books: { [M1]: staleBook },
  }
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.ok(view.calls.some(call => call.path.startsWith(`/live?ticker=${M1}`) && call.path.includes(`books=${M1}`)), 'E: the pane asks for the selected market\'s book')
    const yes = document.querySelector('.kd-qbtn.yes')
    assert.equal(text('.v', yes), '62¢', 'the old price is shown, not blanked')
    assert.equal(yes.querySelector('.v').classList.contains('kd-stale-v'), true, 'dimmed')
    assert.equal(text('.kd-old', yes), ' · 4 s old')
    assert.equal(document.querySelector(`.kd-strike[data-ticker="${M1}"] [aria-label^="Yes ask"]`).getAttribute('aria-label'), 'Yes ask 62¢, 4 s old')
    assert.equal(text('.kd-srcline'), 'Kalshi\'s listed quote (can trail the book by seconds)')
    const wait = 'The order book for this market is 5 s old; buying and closing wait for a fresh one.'
    assert.equal(document.querySelector('.kd-add').disabled, true)
    assert.equal(text('.kd-ticket .kd-wait'), wait)
    const close = document.querySelector(`.kd-ticket button[aria-label="Close YES 2 on ${m1Words()}"]`)
    assert.equal(close.disabled, true)
    assert.equal(text('.kd-close .kd-wait', close.parentNode.parentNode), wait)
    assert.equal(document.querySelector('[data-widget="portfolio"] .kd-close button').disabled, true, 'the Portfolio\'s Close waits too')
    assert.match(text('.kd-book-old'), /^This book is 5\.\d s old: the feed has not read a newer one\. Showing the last one\.$/)
    assert.equal(document.querySelector('.kd-ladder').classList.contains('kd-stale-v'), true)

    const bookRow = { ...fresh.markets[M1], quote_source: 'book', quote_ts_ms: SERVER_MS - 300 }
    desk.world.live = {
      ...fresh,
      seq: 2,
      feed: { ...FRESH_FEED, kalshi: { ...FRESH_FEED.kalshi, list_lag: { yes_ask_gap_c: 3, no_ask_gap_c: 0 } } },
      markets: { ...fresh.markets, [M1]: bookRow },
      book: { ticker: M1, ts_ms: SERVER_MS - 300, yes_bids: [[61, '0.6100', 100]], no_bids: [[38, '0.3800', 50]] },
      books: {},
    }
    await within(() => view.handle.liveTick())
    assert.match(text('.kd-srcline'), /^From the order book, 0\.\d s old$/)
    assert.equal(document.querySelector('.kd-qbtn.yes .kd-old'), null)
    assert.equal(document.querySelector('.kd-add').disabled, false, 'a fresh book lets the buy through')
    assert.equal(document.querySelector('.kd-ticket .kd-wait'), null)
    assert.equal(text('.kd-lag'), 'Kalshi\'s listed quote is 3¢ behind this book.')
    desk.world.live = { ...desk.world.live, seq: 3, feed: { ...FRESH_FEED, kalshi: { ...FRESH_FEED.kalshi, list_lag: { yes_ask_gap_c: 1, no_ask_gap_c: -1 } } } }
    await within(() => view.handle.liveTick())
    assert.equal(document.querySelector('.kd-lag'), null, 'under 2¢ the lag is not said')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('6 and 13: with the book stale the card, the ladder, the Portfolio and the rail show the last book price, dimmed, with its age; 2: an empty side is said in words', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk({ placements: [HELD_M1_FOR_CLOSE] })
  desk.world.portfolio = portfolioOf({ positions: [positionOf(M1, { rows: ['paper-8'] })] })
  const fresh = liveOf()
  const staleBook = { ticker: M1, ts_ms: SERVER_MS - 4000, stale: true, age_ms: 4000, yes_bids: [[52, '0.5200', 10]], no_bids: [[47, '0.4700', 12]] }
  const bookRow = {
    yes_bid_dollars: '0.5200', yes_ask_dollars: '0.5300', no_bid_dollars: '0.4700', no_ask_dollars: '0.4800', quote_source: 'book',
    quote_ts_ms: SERVER_MS - 4000, stale: true, age_ms: 4000,
    listed: { yes_bid_dollars: '0.5100', yes_ask_dollars: '0.5200', no_bid_dollars: '0.4800', no_ask_dollars: '0.4900', ts_ms: SERVER_MS - 200 },
  }
  desk.world.live = { ...fresh, markets: { ...fresh.markets, [M1]: bookRow }, book: staleBook, books: { [M1]: staleBook } }
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const yes = document.querySelector('.kd-qbtn.yes')
    assert.equal(text('.v', yes), '53¢', 'the last ask of the book, never the listed 52¢')
    assert.equal(yes.querySelector('.v').classList.contains('kd-stale-v'), true)
    assert.equal(text('.kd-old', yes), ' · 4 s old')
    assert.match(text('.kd-srcline'), /^From the order book, 4\.\d s old$/)
    assert.equal(document.querySelector('.kd-ladder').classList.contains('kd-stale-v'), true)
    const mark = document.querySelector('[data-widget="portfolio"] tbody tr td.kd-stale-v')
    assert.equal(mark && mark.textContent, '52¢ book bid · 4 s old', 'the Portfolio marks to the same row, with its age')
    const rail = document.querySelector(`.kd-rail-list[aria-label="Positions"] .kd-rail-row[data-ticker="${M1}"]`)
    assert.equal(text('.kd-rail-meta', rail), 'YES · 2 held · 52¢ bid')
    assert.equal(rail.querySelector('.kd-rail-meta').classList.contains('kd-stale-v'), true)
    assert.equal(text('.kd-rail-old', rail), '4 s old')

    const emptyAsk = { ...bookRow, yes_ask_dollars: null, no_bid_dollars: null, stale: false, age_ms: null, quote_ts_ms: SERVER_MS - 300 }
    const oneSided = { ticker: M1, ts_ms: SERVER_MS - 300, yes_bids: [[52, '0.5200', 10]], no_bids: [] }
    desk.world.live = { ...fresh, seq: 2, markets: { ...fresh.markets, [M1]: emptyAsk }, book: oneSided, books: { [M1]: oneSided } }
    await within(() => view.handle.liveTick())
    assert.equal(text('.kd-qbtn.yes .v'), 'no ask', 'an empty side of the book is said in words, not a dash')
    assert.equal(text('.kd-qbtn.yes .s'), 'bid 52¢ · no ask')
    assert.equal(text('.kd-qbtn.no .s'), 'no bid · ask 48¢')
    assert.doesNotMatch(text('.kalshi-quote-card'), /—/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('3: a Portfolio row opens its market on the desk, by its named button or a click anywhere on the row', async () => {
  const loaded = await loadBundle()
  const resting = { id: 'paper-9', ticker: M2, side: 'no', action: 'buy', limit_cents: 30, contracts: 2, filled: 0, reserved_cents: 60, status: 'open', fills: [], opened_at: iso(OPEN_MS) }
  const desk = marketDesk({ placements: [HELD_M1_FOR_CLOSE, resting] })
  desk.world.portfolio = portfolioOf({
    positions: [positionOf(M1, { rows: ['paper-8'] })],
    orders: [orderOf(M2)],
    history: [eventOf(M1, 'fill', { order_id: 'paper-8' })],
  })
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-tk-market'), m1Words())
    await press(document.querySelector('.kd-book-tabs [data-tab="orders"]'))
    const open = document.querySelector(`.kd-book-panel button[aria-label="Open ${M2}"]`)
    assert.ok(open, 'the row\'s market is a button named Open <ticker>')
    await press(open)
    assert.equal(text('.kd-tk-market'), m2Words(), 'the ticket is on that market now')
    assert.equal(document.querySelector(`.kd-strike[data-ticker="${M2}"]`).getAttribute('aria-pressed'), 'true', 'the same as picking it in the Market list')
    await press(document.querySelector('.kd-book-tabs [data-tab="history"]'))
    const row = document.querySelector('.kd-book-panel tbody tr')
    assert.equal(row.classList.contains('kd-open-row'), true)
    await fire(row.querySelector('td'), new window.MouseEvent('click', { bubbles: true }))
    assert.equal(text('.kd-tk-market'), m1Words(), 'a click on the row\'s time cell opens it too')
    await press(document.querySelector('.kd-book-tabs [data-tab="positions"]'))
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    await press(document.querySelector('[data-widget="portfolio"] .kd-close button'))
    assert.equal(text('.kd-tk-market'), m2Words(), 'Close on a row closes; it does not also open the row')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- P24: the market widget through the UI -------------------------------------------------------------------------

test('5: a market picked by hand stays on the card, the ticket and the chart while Kalshi sends a partial list, and the list says it is partial', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.equal(text('.kd-mtitle'), m2Words())
    const full = desk.world.list
    desk.world.list = { ...full, open: [full.open[0]], partial: true, error: 'Kalshi is slow: the list stopped reading at its 8 s budget; showing what loaded.' }
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-mtitle'), m2Words(), 'the card stays on his pick')
    assert.match(text('.kd-mtick'), new RegExp(`^${M2} · `))
    assert.equal(text('.kd-list-say'), 'Open markets, a partial list: Kalshi did not list them all in time. The market you picked is not in it and stays picked until Kalshi says it closed. Click one to chart and trade it.')
    const lives = view.calls.filter(call => call.path.startsWith('/live?'))
    assert.ok(lives.at(-1).path.startsWith(`/live?ticker=${M2}`), 'the live read stays on his pick')
    desk.world.list = full
    await within(() => view.handle.loadMarkets())
    assert.equal(text('.kd-list-say'), 'Open markets. Click one to chart and trade it.')
    assert.equal(text('.kd-mtitle'), m2Words())
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('P24: market rows pick the market, ranges read its one-minute bars with the fills marked, and series, search and Show all work', async () => {
  const loaded = await loadBundle()
  const desk = marketDesk()
  const nowSeconds = Math.floor(Date.now() / 1000)
  desk.world.history = {
    bars: [5, 4, 3, 2, 1].map((back, index) => ({ end_period_ts: nowSeconds - back * 60, yes_close_cents: 60 + index })),
    rows: [{ side: 'yes', fills: [{ at: iso(Date.now() - 150000), contracts: 2, price_cents: 62 }] }],
  }
  desk.world.live = liveOf({ markets: { ...liveOf().markets, [M2]: { ...liveOf().markets[M2], yes_bid_dollars: '0.0000' } } })
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(() => view.handle.loadMarkets())
    const rows = () => [...document.querySelectorAll('.kalshi-market-rows .kd-strike')].map(item => [item.dataset.ticker, item.getAttribute('aria-pressed')])
    assert.deepEqual(rows(), [[M1, 'true'], [M2, 'false']])
    assert.equal(text('.kd-list-say'), 'Open markets. Click one to chart and trade it.')
    assert.deepEqual([...document.querySelectorAll(`.kd-strike[data-ticker="${M1}"] [aria-label]`)].map(item => item.getAttribute('aria-label')), ['Yes ask 62¢', 'No ask 39¢'])
    assert.equal(text(`.kd-strike[data-ticker="${M1}"] .title`), m1Words())
    await press(document.querySelector(`.kd-strike[data-ticker="${M2}"]`))
    assert.deepEqual(rows(), [[M1, 'false'], [M2, 'true']])
    assert.equal(text('.kd-mtitle'), m2Words())
    assert.match(text('.kd-mtick'), new RegExp(`^${M2} · `))
    assert.equal(text('.kd-qbtn.yes .s'), 'no bid · ask 40¢', 'P12 and 2: a missing bid is said in words, never a dash and never "bid no bid"')
    assert.doesNotMatch(document.body.textContent, /ask no ask|bid no bid/)
    await press(button('15m'))
    assert.ok(view.calls.some(call => call.path === `/market/history?ticker=${M2}&minutes=15`), 'the bars of the picked market, for the range picked')
    assert.equal(document.querySelector('.kd-market svg[role="img"]').getAttribute('aria-label'), 'Yes price, one-minute bars, 15 minutes, with 1 paper fill marked')
    assert.equal(text('.kd-mark-key'), '◆ your paper fill on this chart: YES 2 at 62¢')
    assert.equal(document.querySelectorAll('.kd-fill-mark').length, 1)
    desk.world.history = { bars: [], rows: [] }
    await press(button('5m'))
    assert.ok(view.calls.some(call => call.path === `/market/history?ticker=${M2}&minutes=5`))
    assert.equal(text('.kd-chart-empty'), 'No one-minute bars for this market in the last 5 minutes.')
    desk.world.history = () => { throw new Error('502: {"detail":"Kalshi answered 502"}') }
    await press(button('1H'))
    assert.match(document.querySelector('.kd-chartbox').textContent, /Bars read failed: Kalshi answered 502/)
    await press(button('LIVE'))
    const search = document.querySelector('input[aria-label="Search markets"]')
    await typeInto(search, 'zzz')
    assert.match(document.querySelector('.kd-market').textContent, /No match\. Try a strike, a time or a ticker\./)
    await typeInto(search, '93,400')
    assert.deepEqual(rows().map(item => item[0]), [M2], 'search reads the plain words')
    await typeInto(search, '')
    desk.world.list = { ...desk.world.list, open: Array.from({ length: 14 }, (_, index) => btcMarket(`KXBTC15M-W${index}`, 93000 + index * 50)) }
    await within(() => view.handle.loadMarkets())
    assert.equal(rows().length, 12)
    assert.equal(text('.kd-more .fdesk-fine'), 'The 12 strikes nearest the spot, of 14.')
    await press(button('Show all 14'))
    assert.equal(rows().length, 14)
    assert.ok(button('Show the 12 nearest the spot'))
    await press(button('ETH 15 min'))
    assert.ok(view.calls.some(call => call.path === '/markets/list?series=KXETH15M'), 'a series button reads that series')
    desk.world.list = () => { throw new Error('503: {"detail":"Kalshi markets did not answer"}') }
    await within(() => view.handle.loadMarkets())
    assert.match(document.querySelector('.kd-market').textContent, /The markets list could not be read: Kalshi markets did not answer/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- the canvas (card t_0e3ec225) ----------------------------------------------------------------------------------

// The host's ctx.storage: window.localStorage under hermes.plugin.<plugin id>.<key>, values as JSON.
const LAYOUT_STORAGE_KEY = 'hermes.plugin.kalshi_desk.layout.v1'

function hostStorage() {
  const full = key => `hermes.plugin.kalshi_desk.${key}`
  return {
    get: (key, fallback) => {
      const raw = window.localStorage.getItem(full(key))
      return raw == null ? fallback : JSON.parse(raw)
    },
    set: (key, value) => { window.localStorage.setItem(full(key), JSON.stringify(value)) },
  }
}

const GRIP = title => `button[aria-label="Move ${title}. Drag it, or use the arrow keys."]`

// The widgets the desk ships with their spans and docks, as canvas.test.mjs's DESK list has them.
const SPANS = [['market', '6', false], ['orderbook', '3', false], ['review', '3', false], ['watchlist', '3', false], ['portfolio', '9', false], ['contest', '12', false], ['ticket', '4', true]]
const DEFAULT_TITLES = ['Market', 'Order book', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest']
const DEFAULT_ORDER = ['market', 'orderbook', 'review', 'watchlist', 'portfolio', 'contest']
// every canvas widget of the bundle in load order: what a layout this build writes knows (layout.mjs `known`)
const ALL_KNOWN = ['market', 'orderbook', 'review', 'watchlist', 'portfolio', 'research', 'opening', 'realticket', 'contest', 'account']

test('the canvas opens on Market, Order book, Market review, the positions rail, Portfolio and Contest with the ticket docked; + Widget offers the other four; every control has a name', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, { ...shotWith(ON_RULE), owner: 'owner-a' })
    assert.deepEqual(widgetTitles(), DEFAULT_TITLES)
    assert.deepEqual(dockTitles(), ['Paper ticket'])
    assert.equal(document.querySelector('.kd-dock').tagName, 'ASIDE')
    assert.equal(document.querySelector('.kd-dock').getAttribute('aria-label'), 'Docked widgets')
    assert.equal(document.querySelectorAll('.kd-dock .kd-w-head button').length, 0, 'the docked ticket cannot be moved, expanded or closed')
    assert.equal(text('.kd-dock .kd-w-note'), 'Book: owner-a')
    assert.equal(text('.kd-nokeep'), 'This Hermes gives the pane no storage, so the layout resets when the pane reloads.')
    const spans = () => [...document.querySelectorAll('[data-widget]')].map(item => [item.dataset.widget, item.style.getPropertyValue('--kd-span'), Boolean(item.closest('.kd-dock'))])
    assert.deepEqual(spans(), SPANS)
    await press(button('+ Widget'))
    assert.equal(button('+ Widget').getAttribute('aria-expanded'), 'true')
    assert.deepEqual([...document.querySelectorAll('.kd-menu button')].map(item => [item.textContent, item.getAttribute('aria-label')]), [
      ['+ Research', 'Add Research'],
      ['+ Opening limits', 'Add Opening limits'],
      ['+ Real ticket', 'Add Real ticket'],
      ['+ Account', 'Add Account'],
    ])
    await fire(document.querySelector('.kd-menu'), new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    assert.equal(document.querySelector('.kd-menu'), null, 'Escape closes the menu')
    assert.equal(document.activeElement.textContent, '+ Widget', 'and gives focus back to + Widget')
    const unnamed = [...document.querySelectorAll('.kd button')].filter(item => !(item.getAttribute('aria-label') || item.textContent.trim()))
    assert.deepEqual(unnamed.map(item => item.outerHTML), [])
    assert.deepEqual([...document.querySelectorAll('.kd-w-head button[aria-label^="Close"]')].map(item => item.getAttribute('aria-label')), [
      'Close Market widget', 'Close Order book widget', 'Close Market review widget', 'Close Positions and watchlist widget', 'Close Portfolio widget', 'Close Contest widget',
    ])
    await addWidget('Research')
    await addWidget('Opening limits')
    await addWidget('Real ticket')
    assert.deepEqual(spans(), [...SPANS.slice(0, 6), ['research', '12', false], ['opening', '12', false], ['realticket', '6', false], SPANS[6]],
      'the real registry carries the spans and docks the layout tests use')
    assert.equal(document.querySelector('[data-widget="paperdesk"]'), null, 'E: the old paper desk is gone')
    assert.equal(document.querySelector('[data-widget="paperbook"]'), null, 'the Paper book is now the Portfolio')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('drag, arrow keys and expand save the layout through ctx.storage, each move is said and keeps focus, a reload keeps it, Reset restores it', async () => {
  window.localStorage.clear()
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    const said = () => text('.kd-sr')
    assert.equal(document.querySelector('.kd-sr').getAttribute('aria-live'), 'polite')
    assert.deepEqual(widgetTitles(), DEFAULT_TITLES)
    assert.equal(document.querySelector('.kd-nokeep'), null, 'a host with storage keeps the layout, so the pane does not warn')
    await closeWidget('Order book')
    assert.equal(said(), 'Order book closed. + Widget brings it back.')
    assert.equal(document.activeElement.textContent, '+ Widget', 'P20: focus goes to + Widget, not to the page')
    await addWidget('Research')
    assert.deepEqual(widgetTitles(), ['Market', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest', 'Research'])
    assert.equal(said(), 'Research added at position 6 of 6')
    assert.equal(document.activeElement.getAttribute('aria-label'), 'Move Research. Drag it, or use the arrow keys.', 'the added widget\'s grip takes focus')
    await fire(document.querySelector(GRIP('Research')), new window.Event('dragstart', { bubbles: true }))
    const market = document.querySelector('[data-widget="market"]')
    await fire(market, new window.Event('dragover', { bubbles: true, cancelable: true }))
    assert.equal(market.classList.contains('drop'), true, 'the widget under the drag shows where it lands')
    await fire(market, new window.Event('drop', { bubbles: true, cancelable: true }))
    assert.deepEqual(widgetTitles(), ['Research', 'Market', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'])
    assert.equal(said(), 'Research moved to position 1 of 6')
    await fire(document.querySelector(GRIP('Research')), new window.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }))
    assert.equal(said(), 'Research is already at position 1 of 6', '4: a move past the edge says so instead of claiming a move')
    await fire(document.querySelector(GRIP('Research')), new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    assert.deepEqual(widgetTitles(), ['Market', 'Research', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'])
    assert.equal(said(), 'Research moved to position 2 of 6')
    assert.equal(document.activeElement.getAttribute('aria-label'), 'Move Research. Drag it, or use the arrow keys.', 'the grip keeps focus for the next key')
    const expand = () => document.querySelector('[data-widget="portfolio"] .kd-expand')
    assert.equal(expand().getAttribute('aria-label'), 'Expand Portfolio')
    await press(expand())
    assert.equal(said(), 'Portfolio expanded')
    assert.equal(expand().getAttribute('aria-label'), 'Expand Portfolio', 'P18: one label; aria-pressed carries the state')
    assert.equal(expand().getAttribute('aria-pressed'), 'true')
    await press(expand())
    assert.equal(said(), 'Portfolio back to its size')
    assert.equal(expand().getAttribute('aria-pressed'), 'false')
    await press(expand())
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), { v: 1, order: ['market', 'research', 'review', 'watchlist', 'portfolio', 'contest'], expanded: 'portfolio', known: ALL_KNOWN })
    await view.unmount()
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    assert.deepEqual(widgetTitles(), ['Market', 'Research', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'], 'the reloaded pane reads the saved order')
    assert.equal(document.querySelector('[data-widget="portfolio"]').classList.contains('expanded'), true)
    assert.equal(expand().getAttribute('aria-pressed'), 'true')
    await press(button('Reset layout'))
    assert.equal(said(), 'Layout reset to the default')
    assert.deepEqual(widgetTitles(), DEFAULT_TITLES)
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), { v: 1, order: DEFAULT_ORDER, expanded: null, known: ALL_KNOWN })
    // 4: a press on a layout that is already the default still answers, aloud and in the bar, every time
    assert.equal(text('.kd-bar .kd-said'), 'Layout reset to the default')
    const spoken = document.querySelector('.kd-sr > span')
    await press(button('Reset layout'))
    assert.equal(said(), 'Layout is already the default')
    assert.equal(text('.kd-bar .kd-said'), 'Layout is already the default')
    const again = document.querySelector('.kd-sr > span')
    assert.notEqual(again, spoken, 'a new node in the live region, so it is announced')
    await press(button('Reset layout'))
    assert.equal(said(), 'Layout is already the default')
    assert.notEqual(document.querySelector('.kd-sr > span'), again, 'the same words twice are announced twice')
    assert.equal(document.querySelector('.kd-bar .kd-said').getAttribute('aria-hidden'), 'true', 'the bar copy is not read twice')
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

test('a layout saved with the old Paper book opens with the Portfolio in its place, expanded as it was, its size kept, and the positions rail beside it', async () => {
  window.localStorage.clear()
  window.localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify({ v: 1, order: ['market', 'research', 'review', 'paperbook'], expanded: 'paperbook', sizes: { paperbook: { w: 8, h: 4 } } }))
  const loaded = await loadBundle()
  let view
  try {
    view = await mountWithRest(loaded.plugin, deskRest(shotWith(ON_RULE)), { storage: hostStorage() })
    assert.deepEqual(widgetTitles(), ['Market', 'Research', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'])
    const portfolio = document.querySelector('[data-widget="portfolio"]')
    assert.equal(portfolio.classList.contains('expanded'), true)
    assert.equal(portfolio.dataset.size, '8x4')
    assert.equal(document.querySelector('[data-widget="paperbook"]'), null)
    assert.equal(text('.kd-pf-label'), 'Paper portfolio')
    await press(document.querySelector('[data-widget="portfolio"] .kd-expand'))
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), { v: 1, order: ['market', 'research', 'review', 'watchlist', 'portfolio', 'contest'], expanded: null, known: ['market', 'research', 'review', 'watchlist', 'portfolio', 'orderbook', 'opening', 'realticket', 'contest', 'account'], sizes: { portfolio: { w: 8, h: 4 } } },
      'the next save writes the new ids')
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

test('P26: a saved layout that is not JSON opens the default canvas; a storage that refuses writes keeps the move and says the layout will not keep', async () => {
  window.localStorage.clear()
  window.localStorage.setItem(LAYOUT_STORAGE_KEY, '{not json')
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    assert.deepEqual(widgetTitles(), DEFAULT_TITLES)
    await view.unmount()
    const refusing = { get: (_key, fallback) => fallback, set: () => { throw new Error('QuotaExceededError') } }
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: refusing })
    assert.equal(document.querySelector('.kd-nokeep'), null)
    await closeWidget('Order book')
    assert.deepEqual(widgetTitles(), ['Market', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest'], 'the close applies though the write failed')
    assert.equal(text('.kd-nokeep'), 'This Hermes gives the pane no storage, so the layout resets when the pane reloads.')
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

test('a layout saved before the Contest widget existed opens with Contest added at the end, the closed widget still closed, and Contest closed stays closed', async () => {
  window.localStorage.clear()
  window.localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify({ v: 1, order: ['paperbook', 'market', 'review'], expanded: null }))
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    assert.deepEqual(widgetTitles(), ['Positions and watchlist', 'Portfolio', 'Market', 'Market review', 'Contest'], 'the Paper book is the Portfolio with the rail before it; Order book was closed and stays closed')
    await closeWidget('Contest')
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), {
      v: 1, order: ['watchlist', 'portfolio', 'market', 'review'], expanded: null,
      known: ['watchlist', 'portfolio', 'market', 'review', 'orderbook', 'research', 'opening', 'realticket', 'contest', 'account'],
    })
    await view.unmount()
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    assert.deepEqual(widgetTitles(), ['Positions and watchlist', 'Portfolio', 'Market', 'Market review'], 'a Contest the person closed is not reopened')
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

// ---- the order book and the LIVE chip -------------------------------------------------------------------------------

const BOOK_TICKER = 'KXBTC15M-BOOK'

function liveWith({ seq, quote = {}, book, feed } = {}) {
  return liveOf({
    seq,
    feed: feed || FRESH_FEED,
    markets: { [BOOK_TICKER]: { yes_bid_dollars: '0.6200', yes_ask_dollars: '0.6300', no_bid_dollars: '0.3700', no_ask_dollars: '0.3800', ...quote } },
    book: { ticker: BOOK_TICKER, ...book },
  })
}

function bookDesk() {
  const shot = shotWith(ON_RULE)
  shot.owner = 'owner-a'
  shot.paper = onBook()
  const market = btcMarket(BOOK_TICKER, 93250, {
    yes_bid_dollars: '0.6200', yes_ask_dollars: '0.6300', no_bid_dollars: '0.3700', no_ask_dollars: '0.3800',
    yes_bid_cents: 62, yes_ask_cents: 63, no_bid_cents: 37, no_ask_cents: 38,
  })
  shot.selected = market
  const world = {
    live: liveWith({ seq: 1, book: { yes_bids: [[62, '0.6200', 100], [61, '0.6150', 50.5], [60, '0.6000', 10]], no_bids: [[37, '0.3700', 40], [36, '0.3650', 20]] } }),
  }
  const answer = deskRest(shot, {
    '/live': () => world.live,
    '/markets/list': { open: [market], settled: [], series: SERIES, selected_series: 'KXBTC15M' },
  })
  return { shot, world, answer }
}

const levels = group => [...document.querySelectorAll(`.kd-${group} .kd-lev`)].map(item => item.getAttribute('aria-label'))

test('the book draws asks from the other side\'s bids to the tenth of a cent, and a click on a level sets the ticket limit by hand and says so', async () => {
  const loaded = await loadBundle()
  const desk = bookDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    await within(async () => {
      await view.handle.loadMarkets()
      await view.handle.liveTick()
    })
    assert.equal(text('.kd-book-market .kd-mwords'), `BTC above $93,250 at ${atClose()} (15 min)`, 'P17: the book names its market')
    assert.equal(text('.kd-book-market .kd-mticker'), BOOK_TICKER)
    assert.deepEqual(levels('asks'), [
      '63¢ ask, 40 shares. Set the ticket limit to 63¢',
      '63.5¢ ask, 20 shares. Set the ticket limit to 64¢',
    ])
    assert.deepEqual(levels('bids'), [
      '62¢ bid, 100 shares. Set the ticket limit to 62¢',
      '61.5¢ bid, 50.5 shares. Set the ticket limit to 61¢',
      '60¢ bid, 10 shares. Set the ticket limit to 60¢',
    ])
    assert.deepEqual([...document.querySelectorAll('.kd-spread span')].map(item => item.textContent), ['1¢ spread', '62¢ bid · 63¢ ask'])
    assert.deepEqual(ticketInputs(), ['1', '63'], 'the limit starts at the YES ask')
    assert.equal(limitMode(), 'Limit follows the YES ask.')
    assert.equal(text('.kd-book-set'), '')
    await press(document.querySelector('.kd-asks .kd-lev:nth-child(2)'))
    assert.deepEqual(ticketInputs(), ['1', '64'])
    assert.equal(limitMode(), 'Limit set by hand. Reset to ask')
    assert.equal(text('.kd-book-set'), 'Limit set to 64¢ on the paper ticket, YES side.', 'P17: the click says what it did')
    desk.world.live = liveWith({
      seq: 2,
      quote: { yes_ask_dollars: '0.6600', no_ask_dollars: '0.3800' },
      book: { yes_bids: [[62, '0.6200', 120], [61, '0.6150', 50.5]], no_bids: [[34, '0.3400', 40]] },
    })
    await within(() => view.handle.liveTick())
    assert.deepEqual(ticketInputs(), ['1', '64'], 'a limit set by hand does not follow the next quote')
    const bestBid = document.querySelector('.kd-bids .kd-lev')
    assert.equal(bestBid.getAttribute('aria-label'), '62¢ bid, 120 shares. Set the ticket limit to 62¢')
    assert.equal(bestBid.querySelectorAll('span')[2].className, 'kd-num kd-fx-up-0', 'the size that grew flashes green')
    assert.equal(bestBid.querySelectorAll('span')[1].className, 'kd-num', 'the price did not move, so it does not flash')
    await press(button('Reset to ask'))
    assert.deepEqual(ticketInputs(), ['1', '66'], 'Reset to ask takes the live ask again')
    assert.equal(limitMode(), 'Limit follows the YES ask.')
    assert.equal(text('.kd-book-set'), '', 'the confirmation goes once the limit follows the ask again')
    await press(document.querySelector('.kd-side button[aria-pressed="false"]'))
    assert.equal(document.querySelector('.kd-tk-side.no').getAttribute('aria-pressed'), 'true', 'the book\'s side is the ticket\'s side')
    assert.deepEqual(ticketInputs(), ['1', '38'])
    assert.equal(document.querySelector('.kd-asks').getAttribute('aria-label'), 'NO asks, best first')
    assert.deepEqual(levels('asks'), ['38¢ ask, 120 shares. Set the ticket limit to 38¢', '38.5¢ ask, 50.5 shares. Set the ticket limit to 39¢'])
    assert.equal(view.calls.some(call => call.method !== 'GET'), false, 'nothing on the book sends anything')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('E / H: the LIVE chip shows the server clock and each lane\'s age, amber per lane, and one banner line when a lane is behind', async () => {
  const loaded = await loadBundle()
  const desk = bookDesk()
  let view
  try {
    view = await mountWithRest(loaded.plugin, desk.answer)
    const chip = () => document.querySelector('.kd-live')
    const lanes = () => [...chip().querySelectorAll('.kd-lane')].map(item => [item.dataset.lane, item.textContent.replace(/^ · /, ''), item.classList.contains('amber')])
    assert.equal(chip().dataset.live, 'waiting')
    assert.equal(chip().textContent, 'Connecting')
    await within(() => view.handle.liveTick())
    assert.equal(chip().dataset.live, 'fresh')
    assert.equal(chip().querySelector('b').textContent, 'Live')
    assert.equal(chip().querySelector('.kd-clock').textContent, '9:30:41 AM CT')
    const seen = lanes()
    assert.deepEqual(seen.map(([name]) => name), ['book', 'kalshi', 'spot'])
    assert.match(seen.map(([, words]) => words).join(' · '), /^book 0\.\d s · list 0\.\d s · spot 0\.\d s$/, 'E: "book 0.3 s · list 0.9 s · spot 0.1 s"')
    assert.deepEqual(seen.map(([, , amber]) => amber), [false, false, false])
    assert.equal(document.querySelector('.kd-amber'), null)
    desk.world.live = liveWith({
      seq: 2,
      book: { yes_bids: [[62, '0.6200', 100]], no_bids: [[37, '0.3700', 40]] },
      feed: { running: true, kalshi: { ok: false, age_ms: 0, every_ms: 5000, stale_ms: 4000, cause: 'Kalshi answered 429; slowed to every 5 s', note: 'Kalshi answered 429; slowed to every 5 s; quotes are 4 s old; showing the ones last read' }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } },
    })
    await within(() => view.handle.liveTick())
    assert.equal(chip().dataset.live, 'stale')
    assert.equal(chip().querySelector('b').textContent, 'Delayed')
    assert.doesNotMatch(chip().textContent, /Live/)
    assert.deepEqual(lanes().map(([name, , amber]) => [name, amber]), [['book', false], ['kalshi', true], ['spot', false]], 'only the lane behind is amber')
    assert.equal(chip().querySelector('[data-lane="kalshi"]').getAttribute('title'), 'Kalshi answered 429; slowed to every 5 s; quotes are 4 s old; showing the ones last read')
    assert.deepEqual([...document.querySelectorAll('.kd-head .kd-amber:not(.kd-note)')].map(item => item.textContent), ['Prices are 4 s behind: Kalshi is turning reads away (429). Showing the last ones.'], 'H3: one line, the worst lane')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('I / F / J: the top bar has one Paper | Live choice named by its words, Live off with its visible reason; no off chip; TEST DATA when reading a stand-in; the window controls are kept clear', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = { ...shotWith(ON_RULE), owner: 'owner-a', endpoints: { public_base: 'http://127.0.0.1:8765/trade-api/v2', spot_rest: 'http://127.0.0.1:8765/spot', spot_stream: 'ws://127.0.0.1:8765/feed', test_data: true }, notes: ['kalshi.public_base_url is saved as http://127.0.0.1:9999/x, but the desk reads from http://127.0.0.1:8765/trade-api/v2 until the gateway restarts.'] }
    const placed = { id: 'paper-td', ticker: M1, side: 'yes', action: 'buy', status: 'filled', contracts: 1, filled: 1, cost_cents: 62, fee_cents: 2, test_data: true, mark_source: 'book', mark_cents: 61, unrealized_cents: -1, fills: [{ at: iso(OPEN_MS), contracts: 1, price_cents: 62, fee_centicents: 175 }] }
    shot.paper = { ...onBook(), placements: [placed] }
    view = await mountWithRest(loaded.plugin, deskRest(shot, {
      '/live': () => liveOf({ endpoints: shot.endpoints }),
      '/portfolio': portfolioOf({ positions: [positionOf(M1, { contracts: 1, cost_cents: 62, test_data: true, rows: ['paper-td'] })] }),
    }))
    const group = document.querySelector('.kd-modes')
    assert.equal(group.getAttribute('role'), 'radiogroup')
    assert.equal(group.getAttribute('aria-label'), 'Trading mode')
    const radios = [...group.querySelectorAll('[role="radio"]')]
    assert.deepEqual(radios.map(item => [item.textContent, item.getAttribute('aria-checked'), item.disabled]), [['Paper', 'true', false], ['Live', 'false', true]], 'the name is the word alone')
    const why = document.getElementById(radios[1].getAttribute('aria-describedby'))
    assert.equal(why.textContent, "Live trading is on Front Office's desk. You are on owner-a's.", '15: which desk Live is on, and which one this is')
    assert.equal(button('Connect account'), undefined, 'a desk with no Kalshi environment offers no account to connect')
    assert.equal(why.classList.contains('kd-sr'), false, 'the reason is on screen, not hidden')
    assert.equal(radios[0].getAttribute('aria-describedby'), null)
    await press(radios[0])
    assert.equal(document.querySelector('.kd-mode-error'), null)
    assert.equal(document.querySelectorAll('[role="radio"][aria-checked="true"]').length, 1)
    assert.equal(text('.kd-testdata'), 'TEST DATA (not the market)')
    assert.equal(text('.kd-note'), shot.notes[0], 'J: a saved address waiting on a restart is said')
    assert.doesNotMatch(document.body.textContent, /Paper off|Live orders off|live_orders_enabled|Turn on paper trading|Paper desk is off/)
    assert.equal(document.querySelector('[data-widget="portfolio"] [data-test-data="true"]').textContent, 'test data', 'J: a row written on test data says so')
    assert.match(CANVAS_TEXT(), /\.kd-page \.kd-top\{padding-left:max\(12px,var\(--titlebar-content-inset,0rem\)\);padding-right:calc\(var\(--titlebar-tools-right,0\.75rem\) \+ var\(--titlebar-tools-width,0px\) \+ 0\.75rem\)\}/, 'F: the page bar keeps out from under the window buttons')
    assert.equal(view.calls.some(call => call.path === '/mode'), false, 'pressing the mode already on sends nothing')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('2 / I: the Opening limits switch is named "Paper rule" with its state in aria-checked; the automatic live arm says it is not installed, the Real ticket says the top bar\'s reason, and neither has a control', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(OFF_WITH_BOUND))
    await addWidget('Opening limits')
    await addWidget('Real ticket')
    const toggle = document.querySelector('[data-widget="opening"] [role="switch"]')
    assert.equal(document.getElementById(toggle.getAttribute('aria-labelledby')).textContent, 'Paper rule')
    assert.equal(toggle.getAttribute('aria-checked'), 'false')
    await press(toggle)
    assert.equal(toggle.getAttribute('aria-checked'), 'true')
    assert.equal(toggle.textContent, 'On')
    const opening = document.querySelector('[data-widget="opening"]')
    assert.equal(text('.kd-live-missing', opening), 'Live trading is not installed in this build.')
    assert.equal(button('Arm live'), undefined)
    const real = document.querySelector('[data-widget="realticket"] .kd-w-body')
    assert.equal(text('.kd-live-missing', real), LIVE_ELSEWHERE, 'the same words as the disabled Live in the top bar')
    assert.deepEqual([...real.querySelectorAll('button, input, select, a')].map(item => item.outerHTML), [], 'nothing on the Real ticket can be pressed')
    assert.doesNotMatch(document.body.textContent, /Off · |live_orders_enabled/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('K: a widget resizes by dragging its corner or by the arrow keys on it, clamped, said, saved with the layout, and Reset clears it', async () => {
  window.localStorage.clear()
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    const said = () => text('.kd-sr')
    const frame = () => document.querySelector('[data-widget="market"]')
    const handle = () => frame().querySelector('button.kd-resize')
    assert.equal(handle().getAttribute('aria-label'), 'Resize Market')
    assert.deepEqual([...document.querySelectorAll('.kd-canvas button.kd-resize')].map(item => item.getAttribute('aria-label')), ['Resize Market', 'Resize Order book', 'Resize Market review', 'Resize Positions and watchlist', 'Resize Portfolio', 'Resize Contest'])
    assert.equal(document.querySelector('.kd-dock .kd-resize'), null, 'the docked ticket has no handle')
    assert.equal(frame().dataset.size, '6xauto')
    // jsdom lays nothing out: the grid is 1288 px (12 columns of 100 px, 8 px gaps) and Market fills 6 columns, 2 rows
    Object.defineProperty(document.querySelector('.kd-canvas'), 'clientWidth', { configurable: true, value: 1288 })
    Object.defineProperty(frame(), 'offsetWidth', { configurable: true, value: 640 })
    Object.defineProperty(frame(), 'offsetHeight', { configurable: true, value: 248 })
    const pointer = (type, x, y) => new window.MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 })
    await fire(handle(), pointer('pointerdown', 700, 300))
    await fire(handle(), pointer('pointermove', 484, 436))
    assert.equal(frame().dataset.size, '4x3', 'the drag shows the size it would take')
    assert.equal(frame().classList.contains('resizing'), true)
    assert.equal(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), null, 'nothing is saved mid-drag')
    await fire(handle(), pointer('pointerup', 484, 436))
    assert.equal(frame().dataset.size, '4x3')
    assert.equal(frame().style.getPropertyValue('--kd-span'), '4')
    assert.equal(frame().style.getPropertyValue('--kd-h'), '376px')
    assert.equal(frame().classList.contains('sized'), true)
    assert.equal(said(), 'Market is now 4 wide, 3 tall')
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)).sizes, { market: { w: 4, h: 3 } })
    handle().focus()
    await fire(handle(), new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    assert.equal(said(), 'Market is now 5 wide, 3 tall')
    await fire(handle(), new window.KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }))
    assert.equal(said(), 'Market is now 5 wide, 2 tall')
    await fire(handle(), new window.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    assert.equal(said(), 'Market is now 5 wide, 3 tall')
    for (let step = 0; step < 6; step += 1) await fire(handle(), new window.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }))
    assert.equal(said(), 'Market is now 3 wide, 3 tall; that is as far as it goes', 'Market declares a 3-column minimum, and a press past it says so')
    assert.equal(document.activeElement, handle(), 'the handle keeps focus for the next key')
    await view.unmount()
    view = await mountWithRest(loaded.plugin, deskRest(shot), { storage: hostStorage() })
    assert.equal(frame().dataset.size, '3x3', 'a reload keeps the size')
    await press(button('Reset layout'))
    assert.equal(frame().dataset.size, '6xauto')
    assert.equal(frame().classList.contains('sized'), false)
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)), { v: 1, order: DEFAULT_ORDER, expanded: null, known: ALL_KNOWN })
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

test('the Contest widget resizes with its handle and stops at its 6-column minimum', async () => {
  window.localStorage.clear()
  const loaded = await loadBundle()
  let view
  try {
    view = await mountWithRest(loaded.plugin, deskRest(shotWith(ON_RULE)), { storage: hostStorage() })
    const frame = () => document.querySelector('[data-widget="contest"]')
    const handle = () => frame().querySelector('button.kd-resize')
    assert.equal(handle().getAttribute('aria-label'), 'Resize Contest')
    assert.equal(frame().dataset.size, '12xauto')
    handle().focus()
    for (let step = 0; step < 8; step += 1) await fire(handle(), new window.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }))
    assert.equal(text('.kd-sr'), 'Contest is now 6 wide, as tall as its content; that is as far as it goes')
    assert.equal(frame().dataset.size, '6xauto')
    assert.deepEqual(JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY)).sizes, { contest: { w: 6, h: null } })
  } finally {
    if (view) await view.unmount()
    window.localStorage.clear()
    loaded.cleanup()
  }
})

test('the bundle loads against Desktop React, and adding and closing widgets keeps the hook count', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(ON_RULE))
    await addWidget('Opening limits')
    await addWidget('Research')
    await addWidget('Real ticket')
    await closeWidget('Opening limits')
    await closeWidget('Market')
    await addWidget('Opening limits')
    await addWidget('Market')
    assert.deepEqual(widgetTitles(), ['Order book', 'Market review', 'Positions and watchlist', 'Portfolio', 'Contest', 'Research', 'Real ticket', 'Opening limits', 'Market'])
    assert.deepEqual(dockTitles(), ['Paper ticket'])
    assert.match(document.body.textContent, /Opening limits/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// ---- one mode (Part C) and the Account widget (Part D) ------------------------------------------------------------

const CONNECT_FIRST = 'Connect your Kalshi account first.'
const NO_SEND_SCREEN = 'This build cannot send a real order: it has no Send screen.'
const PUBLIC_PEM = '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAtest0public0key0only0for0the0mount0test000=\n-----END PUBLIC KEY-----\n'
const FINGERPRINT = 'SHA256:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ'

function liveModes(live) {
  return { paper: { available: true, reason: null }, live: { environment: 'production', order_cap_usd: null, daily_cap_usd: null, send_reason: NO_SEND_SCREEN, ...live } }
}

function accountOf(state, extra = {}) {
  const made = state !== 'none'
  return {
    environment: 'production', state, problem: null, public_key_pem: made ? PUBLIC_PEM : null, fingerprint: made ? FINGERPRINT : null,
    key_type: made ? 'ed25519' : null, created_ts: made ? '2026-12-03T17:00:00+00:00' : null, api_key_id_saved: state === 'connected',
    scopes: null, can_trade: null, scopes_text: state === 'connected' ? 'Kalshi did not say what this key may do.' : null,
    tested_ts: null, test_ok: null, test_message: null, ...extra,
  }
}

function statusOf(account, extra = {}) {
  return {
    mode: 'paper', environment: 'production', armed: false, armed_reason: 'The desk is in Paper mode. Paper sends nothing.',
    send_ready: false, send_reason: NO_SEND_SCREEN, order_cap_cents: null, daily_cap_cents: null, account, ...extra,
  }
}

// The owner's desk: `world.shot` is what /snapshot answers now, `world.status` what /live/status answers, and every
// POST is answered by `world.post(path, body)` (which may throw a backend refusal) after it is logged.
function ownerDesk({ live, status, post }) {
  const world = { shot: { ...shotWith(ON_RULE), owner: 'owner-a', modes: liveModes(live) }, status, post }
  const answer = deskRest(() => world.shot, {
    '/live/status': () => (typeof world.status === 'function' ? world.status() : world.status),
    '/mode': (_path, opts) => world.post('/mode', opts.body),
    '/live/key/generate': (_path, opts) => world.post('/live/key/generate', opts.body),
    '/live/key/id': (_path, opts) => world.post('/live/key/id', opts.body),
    '/live/key/test': (_path, opts) => world.post('/live/key/test', opts.body),
    '/live/key/clear': (_path, opts) => world.post('/live/key/clear', opts.body),
    '/live/arm': (_path, opts) => world.post('/live/arm', opts.body),
    '/settings': (_path, opts) => world.post('/settings', opts.body),
  })
  return { world, answer }
}

const radios = () => [...document.querySelectorAll('[aria-label="Trading mode"] [role="radio"]')].map(item => [item.textContent, item.getAttribute('aria-checked'), item.disabled])
const checkedRadios = () => document.querySelectorAll('[aria-label="Trading mode"] [role="radio"][aria-checked="true"]').length
const posts = view => view.calls.filter(call => call.method === 'POST').map(call => [call.path, call.body])
const accountBody = () => document.querySelector('[data-widget="account"] .kd-w-body')

test('C: one Paper | Live control with exactly one choice checked in every state; Live refused in its words until a key is connected; Paper always reachable', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const { world, answer } = ownerDesk({
      live: { available: false, reason: CONNECT_FIRST },
      status: statusOf(accountOf('none')),
      post: () => { throw new Error('unexpected write') },
    })
    view = await mountWithRest(loaded.plugin, answer)
    // 1. Paper, Live not available: its reason on screen, and a way to the Account widget
    assert.deepEqual(radios(), [['Paper', 'true', false], ['Live', 'false', true]])
    assert.equal(checkedRadios(), 1)
    const live = () => [...document.querySelectorAll('[aria-label="Trading mode"] [role="radio"]')][1]
    assert.equal(document.getElementById(live().getAttribute('aria-describedby')).textContent, CONNECT_FIRST)
    assert.equal(document.querySelector('[data-mode-terms]'), null, 'no terms for a Live that cannot be chosen')
    assert.equal(widgetTitles().includes('Account'), false)
    await press(button('Connect account'))
    assert.equal(widgetTitles().includes('Account'), true, 'Connect account opens the Account widget')
    assert.equal(posts(view).length, 0, 'opening the widget writes nothing')
    // 2. a key is connected: Live can be chosen, and the terms it arms with are said first
    world.shot = { ...world.shot, modes: liveModes({ available: true, reason: null }) }
    world.post = (path, body) => {
      assert.equal(path, '/mode')
      world.shot = { ...world.shot, mode: body.mode }
      return statusOf(accountOf('connected'), { mode: body.mode })
    }
    await within(() => view.handle.refresh())
    assert.deepEqual(radios(), [['Paper', 'true', false], ['Live', 'false', false]])
    assert.equal(checkedRadios(), 1)
    assert.equal(text('[data-mode-terms]'), 'Live trades your Kalshi production account; no caps are set yet, so it only reads your account until you set them.')
    assert.equal(button('Connect account'), undefined)
    await press(live())
    assert.deepEqual(posts(view), [['/mode', { mode: 'live', environment: 'production', order_cap_usd: null, daily_cap_usd: null }]], 'Live sends back exactly what the desk showed')
    // 3. Live is the mode: still one choice checked, and Paper stays pressable
    assert.deepEqual(radios(), [['Paper', 'false', false], ['Live', 'true', false]])
    assert.equal(checkedRadios(), 1)
    assert.match(text('.kd-status'), /Live: your Kalshi account is read here\. This build cannot send a real order: it has no Send screen\.$/, 'the server\'s sentence, not one of the bar\'s own')
    await press([...document.querySelectorAll('[aria-label="Trading mode"] [role="radio"]')][0])
    assert.deepEqual(posts(view).at(-1), ['/mode', { mode: 'paper' }])
    assert.deepEqual(radios(), [['Paper', 'true', false], ['Live', 'false', false]])
    assert.equal(checkedRadios(), 1)
    // 4. the backend refuses Live: its sentence, and the desk stays on Paper with one choice checked
    world.post = () => { throw new Error('409: {"detail":"Connect your Kalshi account first. The desk stays on Paper."}') }
    await press(live())
    assert.equal(text('.kd-mode-error'), 'Connect your Kalshi account first. The desk stays on Paper.')
    assert.deepEqual(radios(), [['Paper', 'true', false], ['Live', 'false', false]])
    assert.equal(checkedRadios(), 1)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('C: with caps set the terms name both caps, and Reset layout in Live keeps the Account widget', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const { world, answer } = ownerDesk({
      live: { available: true, reason: null, environment: 'demo', order_cap_usd: '5.00', daily_cap_usd: '20.00' },
      status: statusOf(accountOf('connected'), { mode: 'live', environment: 'demo' }),
      post: () => { throw new Error('unexpected write') },
    })
    view = await mountWithRest(loaded.plugin, answer)
    assert.equal(text('[data-mode-terms]'), 'Live trades your Kalshi demo account, up to $5.00 an order and $20.00 a day.')
    world.shot = { ...world.shot, mode: 'live' }
    await within(() => view.handle.refresh())
    assert.equal(document.querySelector('[data-mode-terms]'), null, 'the terms are said before the click, not after')
    await press(button('Reset layout'))
    assert.equal(widgetTitles().includes('Account'), true)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('Paper in Live: each paper-fed widget header says Paper in words in Live and nothing in Paper; the Portfolio, the rail, the ticket and the top bar\'s cash show the same paper numbers in both', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const { world, answer } = ownerDesk({
      live: { available: true, reason: null },
      status: statusOf(accountOf('connected')),
      post: () => { throw new Error('unexpected write') },
    })
    world.shot = { ...world.shot, selected: openMarket(), paper: { ...onBook(), summary: { ...onBook().summary, cash_left_cents: 9876 } } }
    const held = portfolioOf({ summary: { value_cents: 9996, cash_cents: 9876 }, positions: [positionOf(FAR, { rows: ['paper-7'] })] })
    // /portfolio says the desk's mode beside `source: paper`, as plugin_api.py does
    view = await mountWithRest(loaded.plugin, (path, opts) => (path === '/portfolio' ? { ...held, mode: world.shot.mode } : answer(path, opts)))
    await addWidget('Opening limits')
    const notes = () => Object.fromEntries([...document.querySelectorAll('[data-widget]')]
      .map(item => [item.dataset.widget, text(':scope > .kd-w-head .kd-w-note', item)]))
    const paperNumbers = () => ({
      cash: text('.kd-cash'),
      portfolio: [...document.querySelectorAll('[data-widget="portfolio"] .fdesk-kpi')].map(item => item.textContent),
      held: [...document.querySelectorAll('[data-widget="portfolio"] tbody tr')].map(row => row.textContent),
      label: text('[data-widget="portfolio"] .kd-pf-label'),
      rail: text('[data-widget="watchlist"] .kd-w-body'),
      add: text('.kd-ticket .fdesk-btn.primary'),
      ticket: [text('.kd-tk-market'), ...money()],
    })
    const inPaper = notes()
    const numbersInPaper = paperNumbers()
    assert.deepEqual([inPaper.portfolio, inPaper.watchlist, inPaper.opening, inPaper.contest, inPaper.ticket], [null, null, null, null, 'Book: owner-a'])
    assert.equal(numbersInPaper.cash, 'Paper cash$98.76')
    assert.equal(numbersInPaper.add, 'Add paper fill')
    assert.equal(numbersInPaper.label, 'Paper portfolio')
    assert.ok(numbersInPaper.held.length === 1 && numbersInPaper.held[0].includes(FAR), 'the paper position is on screen')
    world.shot = { ...world.shot, mode: 'live' }
    world.status = statusOf(accountOf('connected'), { mode: 'live' })
    await within(() => view.handle.refresh())
    assert.deepEqual(radios(), [['Paper', 'false', false], ['Live', 'true', false]], 'the desk is in Live')
    const inLive = notes()
    assert.deepEqual([inLive.portfolio, inLive.watchlist, inLive.opening, inLive.contest, inLive.ticket], ['Paper', 'Paper', 'Paper', 'Paper', 'Paper · Book: owner-a'])
    for (const id of Object.keys(inLive)) {
      if (!['portfolio', 'watchlist', 'opening', 'contest', 'ticket'].includes(id)) assert.equal(inLive[id], inPaper[id], `${id} is not paper-fed; its header does not change`)
    }
    assert.deepEqual(paperNumbers(), numbersInPaper, 'Live changes no paper number and the ticket still adds a PAPER fill')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: Account, not connected: three numbered steps; the desk makes the key, shows only the public key, copies it, and the Kalshi link is a plain new-tab link', async () => {
  const loaded = await loadBundle()
  let view
  const copied = []
  const realClipboard = Object.getOwnPropertyDescriptor(globalThis.navigator, 'clipboard')
  Object.defineProperty(globalThis.navigator, 'clipboard', { configurable: true, value: { writeText: async value => { copied.push(value) } } })
  try {
    const { world, answer } = ownerDesk({
      live: { available: false, reason: CONNECT_FIRST },
      status: statusOf(accountOf('none')),
      post: (path, body) => {
        if (path === '/live/key/generate') {
          world.status = statusOf(accountOf('key_made'))
          return { public_key_pem: PUBLIC_PEM, fingerprint: FINGERPRINT, key_type: 'ed25519', created_ts: '2026-12-03T17:00:00+00:00' }
        }
        throw new Error(`unexpected ${path} ${JSON.stringify(body)}`)
      },
    })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    const body = accountBody()
    assert.deepEqual([...body.querySelectorAll('.kd-acct-step')].map(step => [step.dataset.step, step.querySelector('h4').textContent]), [
      ['1', 'Create a key on this computer'],
      ['2', 'Register the public key on Kalshi'],
      ['3', 'Paste the Key ID Kalshi shows you'],
    ])
    assert.equal(body.querySelector('.kd-acct-steps').tagName, 'OL')
    assert.deepEqual([...body.querySelectorAll('.kd-acct-envs [role="radio"]')].map(item => [item.textContent, item.getAttribute('aria-checked')]), [['Production', 'true'], ['Demo', 'false']])
    assert.equal(body.querySelector('textarea'), null, 'no public key before one is made')
    assert.equal(body.querySelector('input'), null, 'no Key ID box before a key is made')
    assert.equal(text('.kd-acct-paste', body), 'Kalshi → Profile Settings → API Keys → Create New API Key → paste into the public key field. Tick read only if you only want to see your account here.')
    const link = body.querySelector('a.kd-acct-link')
    assert.deepEqual([link.textContent, link.getAttribute('href'), link.getAttribute('target'), link.getAttribute('rel')],
      ["Open Kalshi's API keys page", 'https://kalshi.com/account/profile', '_blank', 'noopener'])
    await press(button('Create a key on this computer', body))
    assert.deepEqual(posts(view), [['/live/key/generate', { environment: 'production', replace: false }]])
    const pem = body.querySelector('textarea.kd-acct-pem')
    assert.equal(pem.readOnly, true)
    assert.equal(pem.value, PUBLIC_PEM)
    assert.equal(document.querySelector(`label[for="${pem.id}"]`).textContent, 'Public key')
    assert.match(body.textContent, new RegExp(`Fingerprint ${FINGERPRINT}`))
    assert.doesNotMatch(document.body.textContent, /PRIVATE KEY|private key/i, 'the desk never shows or asks for a private key')
    await press(button('Copy public key', body))
    assert.deepEqual(copied, [PUBLIC_PEM])
    assert.equal(text('[role="status"]', body.querySelector('[data-step="2"]')), 'Public key copied.')
    const keyId = body.querySelector('input.kd-acct-input')
    assert.equal(document.querySelector(`label[for="${keyId.id}"]`).textContent, 'Key ID')
    assert.equal(button('Save and test', body).disabled, true, 'nothing to save until a Key ID is typed')
  } finally {
    if (realClipboard) Object.defineProperty(globalThis.navigator, 'clipboard', realClipboard)
    else delete globalThis.navigator.clipboard
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: where the browser will not copy, the public key is selected and the desk says how to copy it', async () => {
  const loaded = await loadBundle()
  let view
  const realClipboard = Object.getOwnPropertyDescriptor(globalThis.navigator, 'clipboard')
  Object.defineProperty(globalThis.navigator, 'clipboard', { configurable: true, value: { writeText: async () => { throw new Error('NotAllowedError') } } })
  try {
    const { answer } = ownerDesk({ live: { available: false, reason: CONNECT_FIRST }, status: statusOf(accountOf('key_made')), post: () => { throw new Error('unexpected write') } })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    const body = accountBody()
    await press(button('Copy public key', body))
    const pem = body.querySelector('textarea.kd-acct-pem')
    assert.equal(document.activeElement, pem)
    assert.deepEqual([pem.selectionStart, pem.selectionEnd], [0, PUBLIC_PEM.length], 'the whole key is selected')
    assert.equal(text('[role="status"]', body.querySelector('[data-step="2"]')), 'This browser did not let the desk copy. The public key is selected: copy it with Ctrl+C, or press and hold, then Copy.')
    Object.defineProperty(globalThis.navigator, 'clipboard', { configurable: true, value: undefined })
    await press(button('Copy public key', body))
    assert.equal(document.activeElement, pem, 'a browser with no clipboard gets the same fallback')
  } finally {
    if (realClipboard) Object.defineProperty(globalThis.navigator, 'clipboard', realClipboard)
    else delete globalThis.navigator.clipboard
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: Save and test stores the Key ID, tests once, and the connected view says the environment, fingerprint, scopes in words and the last test; Disconnect asks first', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const { world, answer } = ownerDesk({
      live: { available: false, reason: CONNECT_FIRST },
      status: statusOf(accountOf('key_made')),
      post: (path, body) => {
        if (path === '/live/key/id') {
          world.status = statusOf(accountOf('connected'))
          return { account: accountOf('connected') }
        }
        if (path === '/live/key/test') {
          const tested = accountOf('connected', { scopes: ['read', 'write'], can_trade: true, scopes_text: 'Can read and trade.', tested_ts: '2026-12-03T18:05:00+00:00', test_ok: true, test_message: 'Connected. Cash $187.92.' })
          world.status = statusOf(tested)
          return { ok: true, message: 'Connected. Cash $187.92.', account: tested }
        }
        if (path === '/live/key/clear') {
          world.status = statusOf(accountOf('none'))
          return { account: accountOf('none') }
        }
        throw new Error(`unexpected ${path} ${JSON.stringify(body)}`)
      },
    })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    let body = accountBody()
    await typeInto(body.querySelector('input.kd-acct-input'), '  a952bcbe-ec3b-4b5b-b8f9-11dae589608c ')
    await press(button('Save and test', body))
    assert.deepEqual(posts(view), [
      ['/live/key/id', { environment: 'production', api_key_id: 'a952bcbe-ec3b-4b5b-b8f9-11dae589608c' }],
      ['/live/key/test', { environment: 'production' }],
    ])
    body = accountBody()
    assert.equal(body.querySelector('.kd-acct').dataset.account, 'connected')
    assert.equal(text('[data-test-result]', body), 'Connected. Cash $187.92.')
    assert.equal(body.querySelector('[data-test-result]').dataset.testResult, 'ok')
    const facts = [...body.querySelectorAll('.fdesk-facts div')].map(row => [row.querySelector('span').textContent, row.querySelector('b').textContent])
    assert.deepEqual(facts.slice(0, 3), [['Kalshi', 'Production'], ['Fingerprint', FINGERPRINT], ['This key', 'Can read and trade.']])
    assert.match(facts[3][1], /^Dec 3, 12:05 PM CST · Connected\. Cash \$187\.92\.$/)
    assert.doesNotMatch(body.textContent, /a952bcbe/, 'the Key ID is never drawn back')
    assert.equal(text('[data-caps="paper"]', body), 'No caps are set. Choose Live in the top bar to set them.')
    assert.equal(body.querySelector('#kd-acct-order-cap'), null, 'no caps boxes in Paper mode')
    await press(button('Test again', body))
    assert.deepEqual(posts(view).at(-1), ['/live/key/test', { environment: 'production' }])
    await press(button('Disconnect', body))
    assert.equal(text('.kd-acct-confirm p', body), 'Disconnect your Kalshi Production key? Live orders stop and this computer forgets the key. Delete it on Kalshi too.')
    assert.equal(posts(view).length, 3, 'asking writes nothing')
    await press(button('Keep it connected', body))
    assert.equal(button('Yes, disconnect', body), undefined)
    await press(button('Disconnect', body))
    await press(button('Yes, disconnect', body))
    assert.deepEqual(posts(view).at(-1), ['/live/key/clear', { environment: 'production' }])
    assert.equal(accountBody().querySelector('.kd-acct').dataset.account, 'none')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: a failed test and a refused write each say one sentence; in Live the caps are saved from the widget and the Send line says why it is off', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const readOnly = accountOf('connected', { scopes: ['read'], can_trade: false, scopes_text: 'Can read your account. Cannot place orders.' })
    const { world, answer } = ownerDesk({
      live: { available: true, reason: null },
      status: statusOf(readOnly, { mode: 'live', armed_reason: 'This key is read-only.' }),
      post: (path, body) => {
        if (path === '/live/key/test') return { ok: false, message: 'Kalshi production did not answer within 10 seconds. Nothing changed; test again.', account: readOnly }
        if (path === '/live/arm') {
          world.status = statusOf(readOnly, { mode: 'live', order_cap_cents: 500, daily_cap_cents: 2000, armed_reason: 'This key is read-only.' })
          return world.status
        }
        throw new Error(`unexpected ${path} ${JSON.stringify(body)}`)
      },
    })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    let body = accountBody()
    assert.equal(text('[data-scopes]', body), 'Can read your account. Cannot place orders.')
    assert.equal(text('[data-armed]', body), 'Not armed: This key is read-only.')
    assert.equal(text('[data-send]', body), NO_SEND_SCREEN)
    await press(button('Test again', body))
    assert.equal(text('[data-test-result]', body), 'Kalshi production did not answer within 10 seconds. Nothing changed; test again.')
    assert.equal(body.querySelector('[data-test-result]').dataset.testResult, 'failed')
    assert.equal(text('.kd-acct-caps .fdesk-fine', body), 'Caps are the most Live may spend: one order, and all orders in a day (Central time), each counting the worst-case fee.')
    await typeInto(body.querySelector('#kd-acct-order-cap'), '5')
    await typeInto(body.querySelector('#kd-acct-daily-cap'), '20.00')
    await press(button('Save caps', body))
    assert.deepEqual(posts(view).at(-1), ['/live/arm', { order_cap_usd: '5', daily_cap_usd: '20.00', environment: 'production' }])
    world.post = () => { throw new Error('503: {"detail":"The Kalshi key cannot be read: the OS keychain did not answer"}') }
    await press(button('Test again', body))
    body = accountBody()
    assert.equal(text('[role="alert"]', body), 'The Kalshi key cannot be read: the OS keychain did not answer')
    assert.equal(body.querySelectorAll('[role="alert"]').length, 1, 'one sentence')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('A1: armed, the Account says the caps and the server\'s no-Send sentence, never that a send is ready; the top bar and the Real ticket draw the same sentence', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const { world, answer } = ownerDesk({
      live: { available: true, reason: null, order_cap_usd: '5.00', daily_cap_usd: '8.00' },
      status: statusOf(accountOf('connected'), { mode: 'live', armed: true, armed_reason: null, order_cap_cents: 500, daily_cap_cents: 800 }),
      post: () => { throw new Error('unexpected write') },
    })
    world.shot = { ...world.shot, mode: 'live' }
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    await addWidget('Real ticket')
    const body = accountBody()
    assert.equal(text('[data-armed]', body), 'Armed: caps $5.00 per order, $8.00 per day.')
    assert.equal(text('[data-send]', body), NO_SEND_SCREEN)
    assert.equal(body.querySelector('[data-send]').dataset.send, 'off')
    assert.doesNotMatch(document.body.textContent, /Send is ready|cannot place it|no screen in this build/)
    assert.match(text('.kd-status'), /This build cannot send a real order: it has no Send screen\.$/)
    const real = document.querySelector('[data-widget="realticket"] .kd-w-body')
    assert.equal(text('.kd-live-missing', real), NO_SEND_SCREEN)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('A2: caps changed outside the desk: the server\'s sentence sits beside the one switch, the Live click reads only, and Account says why it is not armed', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const CAPS_OUTSIDE = 'The caps changed outside the desk. Save them in Account to arm.'
    const { world, answer } = ownerDesk({
      live: { available: true, reason: null, order_cap_usd: '5000.00', daily_cap_usd: '10000.00', caps_note: CAPS_OUTSIDE },
      status: statusOf(accountOf('connected'), { order_cap_cents: 500000, daily_cap_cents: 1000000 }),
      post: (path, body) => {
        assert.equal(path, '/mode')
        world.shot = { ...world.shot, mode: body.mode }
        world.status = statusOf(accountOf('connected'), { mode: 'live', armed_reason: CAPS_OUTSIDE, caps_note: CAPS_OUTSIDE, order_cap_cents: 500000, daily_cap_cents: 1000000 })
        return world.status
      },
    })
    view = await mountWithRest(loaded.plugin, answer)
    assert.equal(text('[data-mode-caps]'), CAPS_OUTSIDE)
    assert.equal(document.querySelectorAll('[aria-label="Trading mode"] [role="radio"]').length, 2, 'still one Paper | Live switch, no new toggle')
    await press([...document.querySelectorAll('[aria-label="Trading mode"] [role="radio"]')][1])
    assert.deepEqual(posts(view), [['/mode', { mode: 'live', environment: 'production', order_cap_usd: '5000.00', daily_cap_usd: '10000.00' }]])
    assert.equal(text('[data-mode-caps]'), CAPS_OUTSIDE, 'still beside the switch in Live')
    assert.equal(text('[data-armed]', accountBody()), `Not armed: ${CAPS_OUTSIDE}`)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: on a bot desk the Account widget says the owner-only sentence and offers nothing to press', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const answer = deskRest({ ...shotWith(ON_RULE), owner: 'somebot' }, {
      '/live/status': () => { throw new Error('403: {"detail":"Live trading and the Kalshi key belong to the owner\'s own desk (the default profile). This desk is served for another profile, so it gets neither."}') },
    })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    const body = accountBody()
    assert.equal(text('[role="alert"]', body), "Live trading and the Kalshi key belong to the owner's own desk (the default profile). This desk is served for another profile, so it gets neither.")
    assert.deepEqual([...body.querySelectorAll('button, input, textarea, a')].map(item => item.outerHTML), [])
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('D: the Account widget uses only what a phone browser has (no host or Electron API), tap-sized controls, and nothing wider than a phone', () => {
  const source = readFileSync(join(HERE, '..', 'src', 'widgets', 'account.mjs'), 'utf8')
  assert.doesNotMatch(source, /electron|ipcRenderer|window\.hermes|require\(|host\.|@hermes\/plugin-sdk|shell\.openExternal|window\.confirm|window\.open/)
  assert.match(source, /navigator\.clipboard\.writeText/)
  assert.match(source, /box\.select\(\)/)
  const css = readFileSync(join(HERE, '..', 'src', 'canvas-css.mjs'), 'utf8')
  assert.match(css, /\.kd \.kd-acct-btn,\.kd-acct-env,\.kd-acct-link\{min-height:44px;min-width:44px;/)
  assert.match(css, /\.kd-acct-input\{min-height:44px;/)
  assert.match(css, /\.kd-acct-row,\.kd-acct-envs,\.kd-acct-confirm\{display:flex;flex-wrap:wrap;/)
  assert.match(css, /\.kd-acct-pem\{display:block;width:100%;box-sizing:border-box;/)
  for (const rule of css.split('\n').filter(line => line.startsWith('.kd-acct') || line.startsWith('.kd .kd-acct'))) {
    for (const [, px] of rule.matchAll(/(?:^|[;{])(?:width|min-width|flex-basis):(\d+)px/g)) assert.ok(Number(px) <= 360, `${rule} is wider than a 360 px phone`)
    for (const [, size] of rule.matchAll(/font(?:-size)?:(\d+(?:\.\d+)?)px/g)) assert.ok(Number(size) >= 13, `${rule} has text under 13 px`)
  }
})

test('D: a key the desk did not make is named in one sentence, with Disconnect and a confirmed replace to get out of it', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const pasted = 'The saved Kalshi key was pasted in by an earlier build. This desk uses only a key it made itself: Disconnect it, then create a new one here.'
    const { world, answer } = ownerDesk({
      live: { available: false, reason: CONNECT_FIRST },
      status: statusOf({ ...accountOf('none'), state: 'damaged', problem: pasted }),
      post: path => {
        world.status = statusOf(accountOf('none'))
        return { account: accountOf('none'), path }
      },
    })
    view = await mountWithRest(loaded.plugin, answer)
    await addWidget('Account')
    const body = accountBody()
    assert.equal(text('[data-account-problem]', body), pasted)
    assert.equal(body.querySelector('textarea'), null, 'no public key is drawn for a key the desk did not make')
    await press(button('Create a new key', body))
    assert.equal(text('.kd-acct-confirm p', body), 'A new key replaces this one. Kalshi will need the new public key.')
    await press(button('Keep this key', body))
    assert.equal(posts(view).length, 0)
    await press(button('Disconnect', body))
    assert.deepEqual(posts(view), [['/live/key/clear', { environment: 'production' }]])
    assert.equal(accountBody().querySelector('.kd-acct').dataset.account, 'none')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})
