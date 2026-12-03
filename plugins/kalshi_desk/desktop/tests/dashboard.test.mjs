// The desk's web dashboard page (dashboard/dist/index.js + dist/style.css), loaded the way the dashboard loads a plugin:
// a classic script that takes React and fetchJSON from window.__HERMES_PLUGIN_SDK__ and registers its page through
// window.__HERMES_PLUGINS__.register (web/src/plugins/registry.ts, usePlugins.ts). Driven in jsdom at a 390 x 844
// phone window against Desktop's React 19 (the dashboard ships the same React 19.3), with the stylesheet in <head>
// where the dashboard links it. The intervals the page arms are fake, so the poll rate is counted, not slept for.
// Any console warning or error, or a rejection nobody read, fails the test that caused it.
import test, { afterEach } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { CANVAS_CSS } from '../src/canvas-css.mjs'
import { CONTEST_CSS } from '../src/contest-css.mjs'
import { PHONE_TEXT_PX, TOUCH_PX, styleRules } from '../src/dashboard-css.mjs'
import { shortClock } from '../src/format.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const PLUGIN = join(HERE, '..', '..')
const DASHBOARD_BUNDLE = join(PLUGIN, 'dashboard', 'dist', 'index.js')
const DASHBOARD_STYLE = join(PLUGIN, 'dashboard', 'dist', 'style.css')
const DESKTOP_BUNDLE = join(PLUGIN, 'desktop', 'plugin.js')
const MANIFEST = join(PLUGIN, 'dashboard', 'manifest.json')
const APP_TSX = join(PLUGIN, '..', '..', 'web', 'src', 'App.tsx')
const PREFIX = '/api/plugins/kalshi_desk'
const PHONE = { width: 390, height: 844 }
const PEM_PRIVATE = /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/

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
  assert.deepEqual(NOISE.splice(0), [], 'the test logged an error or a React warning, or left a rejection unread')
})

function desktopReactDir() {
  const root = process.env.LOCALAPPDATA
  assert.ok(root, 'LOCALAPPDATA is unset; the page must load against Desktop React, not a stub')
  const pkgPath = join(root, 'hermes', 'hermes-agent', 'apps', 'desktop', 'node_modules', 'react', 'package.json')
  assert.equal(existsSync(pkgPath), true, `Desktop React is not at ${pkgPath}`)
  const meta = JSON.parse(readFileSync(pkgPath, 'utf8'))
  assert.equal(String(meta.version).startsWith('19.'), true, `Desktop React ${meta.version} is not 19`)
  return dirname(pkgPath)
}

const REACT_DIR = desktopReactDir()
const { JSDOM } = await import(pathToFileURL(join(REACT_DIR, '..', 'jsdom', 'lib', 'api.js')).href)

// The DOM exists before react-dom loads (see mount.test.mjs): loaded first, react-dom routes onChange through a polyfill.
const dom = new JSDOM('<!DOCTYPE html><html><head></head><body></body></html>', { url: 'http://127.0.0.1:9119/kalshi', pretendToBeVisual: true })
const { window } = dom
globalThis.window = window
globalThis.document = window.document
globalThis.HTMLElement = window.HTMLElement
globalThis.Element = window.Element
globalThis.Node = window.Node
globalThis.DocumentFragment = window.DocumentFragment
globalThis.getComputedStyle = window.getComputedStyle.bind(window)
globalThis.MutationObserver = window.MutationObserver
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const React = await import(pathToFileURL(join(REACT_DIR, 'index.js')).href)
const { createRoot } = await import(pathToFileURL(join(REACT_DIR, '..', 'react-dom', 'client.js')).href)

// ---- the phone window: its size, its media queries, its tab visibility, its intervals ------------------------------

const mediaLists = []
function setViewport(width, height) {
  Object.defineProperty(window, 'innerWidth', { value: width, configurable: true, writable: true })
  Object.defineProperty(window, 'innerHeight', { value: height, configurable: true, writable: true })
  for (const list of mediaLists) list.update()
}
window.matchMedia = query => {
  const found = /^\(max-width:\s*([\d.]+)px\)$/.exec(query)
  assert.ok(found, `the page asked an unexpected media query: ${query}`)
  const limit = Number(found[1])
  const listeners = new Set()
  const list = {
    media: query,
    matches: window.innerWidth <= limit,
    addEventListener: (type, fn) => { if (type === 'change') listeners.add(fn) },
    removeEventListener: (type, fn) => { listeners.delete(fn) },
    update() {
      const next = window.innerWidth <= limit
      if (next === list.matches) return
      list.matches = next
      for (const fn of listeners) fn({ matches: next, media: query })
    },
  }
  mediaLists.push(list)
  return list
}

let tabState = 'visible'
Object.defineProperty(window.document, 'visibilityState', { configurable: true, get: () => tabState })
async function setTab(state) {
  tabState = state
  await within(() => { window.document.dispatchEvent(new window.Event('visibilitychange')) })
}

const clock = { now: 0, nextId: 1, timers: new Map() }
window.setInterval = (fn, ms) => { const id = clock.nextId++; clock.timers.set(id, { fn, ms, at: clock.now + ms, repeat: true }); return id }
window.clearInterval = id => { clock.timers.delete(id) }
window.setTimeout = (fn, ms = 0) => { const id = clock.nextId++; clock.timers.set(id, { fn, ms, at: clock.now + ms, repeat: false }); return id }
window.clearTimeout = id => { clock.timers.delete(id) }
const intervals = () => [...clock.timers.values()].filter(timer => timer.repeat).map(timer => timer.ms).sort((a, b) => a - b)
// The page's clock (mountDashboard's now, Date.now) moves with these timers, so a read paced by elapsed time (the
// Contest's /cup/now every 2 s and /cup every 30 s) is counted as a phone would make it.
const WALL_MS = Date.now()
Date.now = () => WALL_MS + clock.now

async function advance(ms) {
  const end = clock.now + ms
  for (;;) {
    const due = [...clock.timers.entries()].filter(([, timer]) => timer.at <= end).sort((a, b) => a[1].at - b[1].at)[0]
    if (!due) break
    const [id, timer] = due
    clock.now = timer.at
    if (timer.repeat) timer.at += timer.ms
    else clock.timers.delete(id)
    await within(() => { timer.fn() })
  }
  clock.now = end
}

// The page reaches its backend through fetchJSON only; a bare fetch would skip the dashboard's auth.
const bareFetch = async url => { throw new Error(`bare fetch of ${url}: the page must use the SDK's fetchJSON`) }
window.fetch = bareFetch
globalThis.fetch = bareFetch

const style = window.document.createElement('style')
style.setAttribute('data-from', 'dashboard/dist/style.css')
style.textContent = readFileSync(DASHBOARD_STYLE, 'utf8')
window.document.head.appendChild(style)
setViewport(PHONE.width, PHONE.height)

const tick = () => new Promise(resolve => setImmediate(resolve))
async function settle(rounds = 8) {
  for (let round = 0; round < rounds; round += 1) await tick()
}
async function within(fn) {
  await React.act(async () => {
    await fn()
    await settle()
  })
}

// ---- the backend's answers -----------------------------------------------------------------------------------------

const CT = 'America/Chicago'
const QUARTER = 15 * 60000
const CLOSE_MS = Math.floor(Date.now() / QUARTER) * QUARTER + 2 * QUARTER
const OPEN_MS = CLOSE_MS - QUARTER
const iso = ms => new Date(ms).toISOString()
const atClose = () => shortClock(CLOSE_MS, CT, Date.now())
const M1 = 'KXBTC15M-M1'
const M2 = 'KXBTC15M-M2'
const m1Words = () => `BTC above $93,250 at ${atClose()} (15 min)`
const SERVER_MS = Date.UTC(2026, 11, 3, 15, 30, 41)
const ANSWERED = []

function btcMarket(ticker, line, extra = {}) {
  return {
    ticker, title: 'BTC price up in next 15 mins?', status: 'active', result: '', line, strike_type: 'greater',
    open_time: iso(OPEN_MS), close_time: iso(CLOSE_MS), volume_fp: '1200.00', ...extra,
  }
}

const HELD_M1 = {
  id: 'paper-7', ticker: M1, side: 'yes', action: 'buy', limit_cents: 62, contracts: 2, filled: 2, cost_cents: 124, fee_cents: 4,
  before_fees: false, outcome: 'filled', status: 'filled', mark_cents: 60, unrealized_cents: -4, opened_at: iso(OPEN_MS),
  fills: [{ at: iso(OPEN_MS + 60000), contracts: 2, price_cents: 62, fee_centicents: 330 }],
}

// The Kalshi Cup as its routes answer (contest.test.mjs has the full shapes): a running cup, three players, one open
// 15-minute window, one scored one.
const CUP_PRIMARY = 'alpha-double-down'
const CUP_STAMP = SERVER_MS - 20000
const CUP_WINDOW = { id: 'm15-a', family: 'm15', n: 1, opens_ms: OPEN_MS - QUARTER, closes_ms: OPEN_MS, closed: true, settled: true, void: null, scored: true }

function cupRow(id, owner, extra) {
  return {
    id, owner, says: `${id} rule.`, control: false, family: 'both', status: 'traded', rank: null, windows: 12, trades: 10, wins: 6, losses: 4,
    skips: 2, skip_reasons: { 'thin book': 2 }, net_cc: 0, net_per_contract_cc: 0, fees_cc: 900, peak_stake: 2, peak_stake_cc: 8200,
    longest_losing_run: 2, standing: 'ahead', standing_text: 'ahead but not proven yet', best_luck: false, ...extra,
  }
}

function cupWorld() {
  const rows = [
    cupRow(CUP_PRIMARY, 'alpha', { rank: 1, net_cc: 4200, net_per_contract_cc: 120 }),
    cupRow('house-trend', 'house', { rank: 2, net_cc: 1500, net_per_contract_cc: 50 }),
    cupRow('luck-coin', 'luck', { rank: 3, control: true, net_cc: -300, net_per_contract_cc: -10, standing: 'luck', standing_text: 'best luck control', best_luck: true }),
  ]
  const playing = { id: CUP_PRIMARY, state: 'holding', side: 'yes', contracts: 2, entry_price: '0.4100', why: null, gap: false, at_risk_cc: 8200, pnl_at_bid_cc: 400, bid: null, last: null, waiting_for: null, entry_ms: null, next_bet: null }
  return {
    board: {
      cup: { status: 'running', scored: 1, target: 100, in_flight: 1, starts_at: OPEN_MS - QUARTER, sha: 'abc', primary: CUP_PRIMARY, primary_group: [CUP_PRIMARY], paused: false, test_data: false, about_hours: 20 },
      runner: { state: 'running', owner_pid: 4100, heartbeat_age_s: 1, problems: [] },
      void_rate_by_hour: [], tables: { combined: rows, m15: [], hourly: [] }, ladder: [],
      verdict: { state: 'running', text: 'no strategy has 30 traded windows yet', leader: null, primary: CUP_PRIMARY }, verdicts: {},
      windows: [CUP_WINDOW], standings_as_of_window: 1, standings_ts_ms: CUP_STAMP, standings_ms: 900, standings_behind: false, standings_note: null,
    },
    now: {
      ts_ms: SERVER_MS, age_ms: 0, stale: false, epoch: 1, pid: 4100, status: 'running', paused: false, scored: 1, in_flight: 1, closed: 1, target: 100,
      standings: { ts_ms: CUP_STAMP, as_of_window: 1, ms: 900, busy: false, error: null },
      feed: { quotes: { ok: true }, book: { ok: true }, spot: { ok: true } }, problems: [],
      windows: [{ id: 'm15-b', family: 'm15', n: 2, opens_ms: OPEN_MS, closes_ms: CLOSE_MS, left_s: 400, legs: [], void: false, strategies: [playing] }],
    },
    rules: {
      frozen: true, primary: CUP_PRIMARY, primary_group: [CUP_PRIMARY],
      rules: rows.map(row => ({ id: row.id, owner: row.owner, control: row.control, family: 'both', says: row.says, rule: { id: row.id } })),
    },
    strategy: {
      id: CUP_PRIMARY, says: `${CUP_PRIMARY} rule.`, rule: { id: CUP_PRIMARY }, ladder_path: [1],
      windows: [{ window: CUP_WINDOW.id, family: 'm15', n: 1, opens_ms: CUP_WINDOW.opens_ms, closes_ms: CUP_WINDOW.closes_ms, net_cc: 5200, bet: 1, result: 'won', void: null, skip_reason: null, next_bet: 1, at_cap: false }],
    },
    window: {
      summary: {
        id: CUP_WINDOW.id, family: 'm15', n: 1, opens_ms: CUP_WINDOW.opens_ms, closes_ms: CUP_WINDOW.closes_ms, closed: true, void: null, file: null,
        legs: [{ ticker: 'KXBTC15M-CUP-T93250', role: 'm15', line: '93250.5', cap: null }],
        settles: { 'KXBTC15M-CUP-T93250': 'yes' }, nets_cc: { [CUP_PRIMARY]: 5200 },
      },
      events: [{ kind: 'window_open', window: CUP_WINDOW.id, ts_ms: CUP_WINDOW.opens_ms }],
    },
  }
}

// The owner's Kalshi account as /live/status answers it (live_desk.status): the desk makes the key, keeps only the
// public half on screen, and a test reads the balance. `state` is none, key_made or connected.
const PUBLIC_PEM = '-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAdashboard0test0public0key0only000000000000=\n-----END PUBLIC KEY-----\n'
const FINGERPRINT = 'SHA256:dashboardTestFingerprintOnly0000000000000000'
const KEY_ID = 'a952bcbe-ec3b-4b5b-b8f9-11dae589608c'

function liveStatus(state, extra = {}) {
  const made = state !== 'none'
  return {
    mode: 'paper', environment: 'production', armed: false, armed_reason: 'The desk is in Paper mode. Paper sends nothing.', send_ready: false,
    send_reason: 'This build cannot send a real order: it has no Send screen.',
    order_cap_cents: null, daily_cap_cents: null,
    account: {
      environment: 'production', state, problem: null, public_key_pem: made ? PUBLIC_PEM : null, fingerprint: made ? FINGERPRINT : null,
      key_type: made ? 'ed25519' : null, created_ts: made ? iso(OPEN_MS) : null, api_key_id_saved: state === 'connected', scopes: null,
      can_trade: null, scopes_text: state === 'connected' ? 'Kalshi did not say what this key may do.' : null, tested_ts: null, test_ok: null,
      test_message: null,
    },
    ...extra,
  }
}

function world() {
  const shot = {
    snapshot_time: '2026-11-29T08:18:00+00:00',
    snapshot_label: '2:18 AM CT',
    timezone: CT,
    owner: 'owner-a',
    poll_seconds: null,
    poll_default_seconds: 10,
    poll_setting: 'kalshi.poll_seconds',
    selected: null,
    settled: [],
    bars: [],
    read: 'a written read. not a pick.',
    mode: 'paper',
    modes: { paper: { available: true, reason: null }, live: { available: false, reason: 'Live trading is not installed in this build.' } },
    paper: {
      on: true, setting: 'kalshi.paper_cash_usd', cash_cents: 10000, book: 'kalshi-paper',
      in_use: { cash_usd: '100.00', max_contracts: 50, fee_rate: '0.07', starting: [] },
      fee_setting: 'kalshi.fee_rate', fee_rate: '0.07', fee_error: null, before_fees: false,
      summary: { cash_cents: 10000, cash_left_cents: 9872, reserved_cents: 0, equity_cents: 9996, realized_cents: 0, open_cents: -4, fees_cents: 4, before_fees: false },
      placements: [HELD_M1], opening_skips: [], days: {},
    },
    opening: { rule: { on: false, setting: 'kalshi.opening_limits_enabled', state: 'off', message: 'kalshi.opening_limits_enabled is off. The next open is skipped.', place_within_seconds: 5, live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' }, sends: false }, log: [], day: null },
    ticket: { api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' },
    watchlist: { tickers: [M2], max: 30, setting: 'kalshi.watchlist', error: null },
  }
  // the /portfolio shape (README-widgets.md): the YES 2 held on M1, a NO buy resting under the ask on M2, one fill
  const portfolio = {
    mode: 'paper', source: 'paper', as_of_ms: SERVER_MS,
    summary: {
      value_cents: 9992, cash_cents: 9812, positions_value_cents: 120, reserved_cents: 60, change_today_cents: -8, change_today_pct: -0.08,
      change_today_since: iso(OPEN_MS - 3600000), day_start_value_cents: 10000, unrealized_cents: -4, unrealized_pct: -3.23, realized_cents: 0,
      fees_paid_cents: 4, starting_cash_cents: 10000, before_fees: false,
    },
    positions: [{
      key: `${M1}:yes`, ticker: M1, side: 'yes', contracts: 2, cost_cents: 124, test_data: false, opened_at: iso(OPEN_MS), title: null,
      average_cents: 62, mark_cents: 60, mark_source: 'list', value_cents: 120, unrealized_cents: -4, unrealized_pct: -3.23,
      day_start_mark_cents: null, change_cents: null, rows: ['paper-7'],
    }],
    orders: [{
      id: 'paper-9', ticker: M2, title: null, action: 'buy', side: 'no', filled: 0, contracts: 2, limit_cents: 30, current_cents: 61,
      current_kind: 'ask', current_source: 'list', cash_held_cents: 60, fees_cents: 0, placed_at: iso(OPEN_MS),
      expires: { kind: 'market_close', at: iso(CLOSE_MS) }, note: null, edits: 0, test_data: false,
    }],
    history: [{
      id: 'paper-7:fill:0', order_id: 'paper-7', at: iso(OPEN_MS + 60000), kind: 'fill', action: 'buy', side: 'yes', ticker: M1, title: null,
      contracts: 2, price_cents: 62, fee_cents: 4, fee_centicents: 330, pnl_cents: null, result: null, reason: null, test_data: false,
    }],
    notes: [],
  }
  const search = {
    query: 'fed', total: 1, shown: 1, events_indexed: 412, index_age_s: 3, notes: [],
    results: [{
      ticker: 'KXFED-26DEC-T4.50', event_ticker: 'KXFED-26DEC', title: 'Fed rate', yes_sub_title: 'Above 4.50%', event_title: 'Fed rate in December',
      status: 'active', result: '', close_time: iso(CLOSE_MS + 86400000), yes_bid_dollars: '0.3900', yes_ask_dollars: '0.4100',
      no_bid_dollars: '0.5900', no_ask_dollars: '0.6100', quote_source: 'list',
    }],
  }
  const live = {
    seq: 1,
    owner: 'owner-a',
    server_ms: SERVER_MS,
    feed: { running: true, kalshi: { ok: true, age_ms: 560 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } },
    spot: { price: 93300.5 },
    spot_tail: [],
    markets: {
      [M1]: { yes_bid_dollars: '0.6100', yes_ask_dollars: '0.6200', no_bid_dollars: '0.3800', no_ask_dollars: '0.3900' },
      [M2]: { yes_bid_dollars: '0.3900', yes_ask_dollars: '0.4000', no_bid_dollars: '0.6000', no_ask_dollars: '0.6100' },
    },
    book: null,
  }
  const list = {
    open: [
      btcMarket(M1, 93250, { yes_bid_dollars: '0.6200', yes_ask_dollars: '0.6300', no_bid_dollars: '0.3700', no_ask_dollars: '0.3800' }),
      btcMarket(M2, 93400, { yes_bid_dollars: '0.3900', yes_ask_dollars: '0.4000', no_bid_dollars: '0.6000', no_ask_dollars: '0.6100' }),
    ],
    settled: [],
    series: [{ ticker: 'KXBTC15M', label: 'BTC 15 min' }, { ticker: 'KXETH15M', label: 'ETH 15 min' }],
    selected_series: 'KXBTC15M',
  }
  return { shot, live, list, portfolio, search, history: { bars: [], rows: [] }, cup: cupWorld(), account: liveStatus('none') }
}

// The dashboard's fetchJSON for this plugin: every call is logged; each answer goes back as a fresh copy, the way a
// JSON body would, and is kept for the secret scan at the end.
function deskHost(answers = world()) {
  const calls = []
  async function fetchJSON(url, init) {
    calls.push({ url, method: (init && init.method) || 'GET', headers: (init && init.headers) || null, body: (init && init.body) || null })
    assert.ok(url.startsWith(`${PREFIX}/`), `the page asked ${url}, outside its own routes`)
    const path = url.slice(PREFIX.length).split('?')[0]
    const method = (init && init.method) || 'GET'
    let answer
    if (method === 'GET' && path === '/snapshot') answer = answers.shot
    else if (method === 'GET' && path === '/live') answer = answers.live
    else if (method === 'GET' && path === '/markets/list') answer = answers.list
    else if (method === 'GET' && path === '/market/history') answer = answers.history
    else if (method === 'POST' && path === '/paper') answer = { placement: { id: 'paper-8', status: 'filled', fills: [{ price_cents: 62, contracts: 1 }] } }
    else if (method === 'POST' && path === '/paper/close') answer = { placement: { id: 'paper-7', status: 'closed' } }
    else if (method === 'GET' && path === '/portfolio') answer = answers.portfolio
    else if (method === 'GET' && path === '/markets/search') answer = answers.search
    else if (method === 'POST' && path === '/paper/cancel') answer = { cancelled: [JSON.parse(init.body).id], placements: [] }
    else if (method === 'POST' && path === '/paper/edit') answer = { placement: { ...answers.portfolio.orders[0], ...JSON.parse(init.body), status: 'open' } }
    else if (method === 'GET' && path === '/cup') answer = answers.cup.board
    else if (method === 'GET' && path === '/cup/now') answer = answers.cup.now
    else if (method === 'GET' && path === '/cup/rules') answer = answers.cup.rules
    else if (method === 'GET' && path === '/cup/strategy') answer = answers.cup.strategy
    else if (method === 'GET' && path === '/cup/window') answer = answers.cup.window
    else if (method === 'GET' && path === '/live/status') answer = answers.account
    else if (method === 'POST' && path === '/live/key/generate') {
      answers.account = liveStatus('key_made')
      answer = { public_key_pem: PUBLIC_PEM, fingerprint: FINGERPRINT, key_type: 'ed25519', created_ts: iso(OPEN_MS) }
    } else if (method === 'POST' && path === '/live/key/id') {
      answer = { account: answers.account.account }
    } else if (method === 'POST' && path === '/live/key/test') {
      answers.account = liveStatus('connected')
      answers.shot = { ...answers.shot, modes: { ...answers.shot.modes, live: { available: true, reason: null, environment: 'production', order_cap_usd: null, daily_cap_usd: null } } }
      answer = { ok: true, message: 'Kalshi answered: balance $12.34.', account: answers.account.account }
    } else if (method === 'POST' && path === '/watchlist') {
      const { ticker, pinned } = JSON.parse(init.body)
      const rest = answers.shot.watchlist.tickers.filter(item => item !== ticker)
      answer = { tickers: pinned ? [ticker, ...rest] : rest, written: ['kalshi.watchlist'] }
    } else throw new Error(`unexpected ${method} ${url}`)
    const text = JSON.stringify(answer)
    ANSWERED.push({ url, text })
    return JSON.parse(text)
  }
  return { calls, fetchJSON, count: path => calls.filter(call => call.url.slice(PREFIX.length).split('?')[0] === path).length }
}

// ---- the harness ---------------------------------------------------------------------------------------------------

function loadPage(host) {
  const registered = new Map()
  window.__HERMES_PLUGIN_SDK__ = { React, fetchJSON: host.fetchJSON }
  window.__HERMES_PLUGINS__ = { register: (name, component) => registered.set(name, component), registerSlot: () => {} }
  // eslint-disable-next-line no-new-func
  new Function(readFileSync(DASHBOARD_BUNDLE, 'utf8'))()
  return registered
}

async function openPage(host = deskHost()) {
  const registered = loadPage(host)
  const Page = registered.get('kalshi_desk')
  assert.equal(typeof Page, 'function', 'the bundle registered its page under the manifest name')
  const node = window.document.createElement('main')
  window.document.body.appendChild(node)
  const root = createRoot(node)
  await within(() => { root.render(React.createElement(Page)) })
  return {
    host,
    node,
    async unmount() {
      dropDeskSheets(node)
      await React.act(async () => { root.unmount() })
      node.remove()
      assert.equal(window.document.styleSheets.length, 1, 'only the dashboard stylesheet is left')
    },
  }
}

// jsdom keeps the sheet of a <style> that leaves the document only with an ancestor (an unmount, a Desk/PhoneDesk
// switch), which a browser drops; the desk's old sheets would go on styling what comes after. Called just before the
// page's subtree goes.
function dropDeskSheets(node) {
  for (const sheet of node.querySelectorAll('style')) sheet.remove()
}

function resetWindow() {
  window.localStorage.clear()
  clock.timers.clear()
  tabState = 'visible'
  setViewport(PHONE.width, PHONE.height)
}

const all = (selector, root = window.document) => [...root.querySelectorAll(selector)]
const canvasTitles = () => all('.kd-canvas [data-widget] .kd-w-head h2').map(node => node.textContent)
const phoneLayout = () => JSON.parse(window.localStorage.getItem('hermes.plugin.kalshi_desk.phone.layout.v1'))
const byLabel = label => window.document.querySelector(`button[aria-label="${label}"]`)
const buttonText = text => all('button').find(node => node.textContent === text)

// Close a widget by tap; a widget with its own <style> (the Contest) takes it out first, as dropDeskSheets does.
async function closeByTap(title) {
  const close = byLabel(`Close ${title} widget`)
  dropDeskSheets(close.closest('[data-widget]'))
  await press(close)
}

async function press(node) {
  assert.ok(node, 'nothing to press')
  await within(() => { node.click() })
}

function px(value) {
  const found = /^(-?[\d.]+)px$/.exec(value || '')
  return found ? Number(found[1]) : null
}

function describe(node) {
  const cls = typeof node.className === 'string' ? node.className : node.getAttribute('class')
  return `<${node.tagName.toLowerCase()}${cls ? ` class="${cls}"` : ''}> "${(node.textContent || '').trim().slice(0, 40)}"`
}

// The size text is drawn at: the nearest declared font-size up the tree, em resolved against the parent's, the
// browser's 16 px at the top.
function textPx(node) {
  const value = getComputedStyle(node).getPropertyValue('font-size')
  const parent = node.parentElement
  if (!value || value === 'inherit') return parent ? textPx(parent) : 16
  const pixels = px(value)
  if (pixels != null) return pixels
  const em = /^([\d.]+)em$/.exec(value)
  if (em) return Number(em[1]) * (parent ? textPx(parent) : 16)
  throw new Error(`font-size ${value} on ${describe(node)} is not px or em`)
}

// jsdom weighs a declaration by its own property name (jsdom computed-style.js handleProperty), so the desk's
// `.fdesk button{font:inherit}` is weighed as `font` and overwrites a heavier font-size rule a browser would keep.
// While the sizes are measured the desk's sheets say `font-size:inherit` instead; its own text nodes go back after.
function longhandFontInherit() {
  const swaps = []
  for (const sheet of all('.kd-dash style')) {
    const original = sheet.firstChild
    if (!original || !original.textContent.includes('font:inherit')) continue
    const longhand = window.document.createTextNode(original.textContent.replaceAll('font:inherit', 'font-size:inherit'))
    sheet.replaceChild(longhand, original)
    swaps.push([sheet, original, longhand])
  }
  assert.ok(swaps.length >= 1, 'the desk sheet with font:inherit is on the page')
  return () => {
    for (const [sheet, original, longhand] of swaps) sheet.replaceChild(original, longhand)
  }
}

function textNodes(root) {
  return all('*', root).filter(node => node.tagName !== 'STYLE' && ([...node.childNodes].some(child => child.nodeType === 3 && child.textContent.trim()) || node.tagName.toLowerCase() === 'text'))
}

function accessibleName(node) {
  const label = node.getAttribute('aria-label')
  if (label && label.trim()) return label.trim()
  if (node.tagName === 'BUTTON' || node.tagName === 'SUMMARY') return (node.textContent || '').trim()
  const wrap = node.closest('label')
  if (wrap) return (wrap.textContent || '').trim()
  if (node.id) {
    const named = window.document.querySelector(`label[for="${node.id}"]`)
    if (named) return (named.textContent || '').trim()
  }
  return ''
}

async function openEveryWidget() {
  await press(buttonText('Reset layout'))
  for (;;) {
    await press(buttonText('+ Widget'))
    const add = all('.kd-menu button[aria-label^="Add "]')[0]
    if (!add) {
      await press(buttonText('+ Widget'))
      return
    }
    await press(add)
  }
}

// Each node whose box is under TOUCH_PX tall, or a button under TOUCH_PX wide, said with its size.
function smallTargets(nodes) {
  const small = []
  for (const node of nodes) {
    const look = getComputedStyle(node)
    if (!(Math.max(px(look.getPropertyValue('min-height')) ?? 0, px(look.getPropertyValue('height')) ?? 0) >= TOUCH_PX)) small.push(`${describe(node)} min-height ${look.getPropertyValue('min-height')}`)
    if (node.tagName === 'BUTTON' && !(Math.max(px(look.getPropertyValue('min-width')) ?? 0, px(look.getPropertyValue('width')) ?? 0) >= TOUCH_PX) && look.getPropertyValue('width') !== '100%') {
      small.push(`${describe(node)} min-width ${look.getPropertyValue('min-width')}`)
    }
  }
  return small
}

// A wide table on the phone scrolls in its own box, its first column pinned (the phone branch's table rule).
function assertPhoneTable(table, box = 'fdesk-table-wrap') {
  assert.ok(table, 'the table is on the page')
  const wrap = table.parentElement
  assert.equal(wrap.classList.contains(box), true, 'the table sits in the scrolling box')
  assert.equal(getComputedStyle(wrap).getPropertyValue('overflow-x'), 'auto')
  for (const cell of [table.querySelector('th:first-child'), table.querySelector('tbody td:first-child')]) {
    assert.equal(getComputedStyle(cell).getPropertyValue('position'), 'sticky', describe(cell))
  }
}

async function typeInto(input, value) {
  await within(() => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
}

const canvasIds = () => all('.kd-canvas [data-widget]').map(node => node.dataset.widget)

// The registry as a page shows it once every widget is open: id, title, span and whether it is docked.
function registryOnScreen(root) {
  return all('[data-widget]', root)
    .map(node => ({ id: node.dataset.widget, title: node.querySelector('h2').textContent, span: node.style.getPropertyValue('--kd-span'), docked: Boolean(node.closest('.kd-dock')) }))
    .sort((a, b) => a.id.localeCompare(b.id))
}

// The Desktop bundle (desktop/plugin.js) loaded as Desktop loads it, against a stand-in SDK whose pane is hidden, so it
// arms no timer; its pane is drawn with every widget open and read back. Reads go to the same fake backend.
async function desktopRegistry() {
  const folder = mkdtempSync(join(tmpdir(), 'kalshi-dash-desktop-'))
  const disposers = []
  try {
    const sdk = join(folder, 'sdk.mjs')
    writeFileSync(sdk, [
      'export const PANES_AREA = "panes"',
      'export const ROUTES_AREA = "routes"',
      'export const SIDEBAR_NAV_AREA = "sidebar.nav"',
      'export const host = { paneVisibility: () => ({ get: () => false, subscribe: () => () => {} }) }',
      '',
    ].join('\n'))
    const file = join(folder, 'plugin.mjs')
    writeFileSync(file, readFileSync(DESKTOP_BUNDLE, 'utf8')
      .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
      .replace("'react/jsx-runtime'", `'${pathToFileURL(join(REACT_DIR, 'jsx-runtime.js')).href}'`)
      .replace(/from 'react'/g, `from '${pathToFileURL(join(REACT_DIR, 'index.js')).href}'`))
    const plugin = (await import(pathToFileURL(file).href)).default
    const host = deskHost()
    const contributions = []
    plugin.register({
      registerMany: items => { contributions.push(...items); return () => {} },
      onDispose: fn => disposers.push(fn),
      rest: (path, opts) => host.fetchJSON(`${PREFIX}${path}`, opts && { method: opts.method, body: opts.body === undefined ? undefined : JSON.stringify(opts.body) }),
    })
    const pane = contributions.find(item => item.area === 'panes')
    const node = window.document.createElement('div')
    window.document.body.appendChild(node)
    const root = createRoot(node)
    await within(() => { root.render(pane.render()) })
    try {
      await openEveryWidget()
      return registryOnScreen(node)
    } finally {
      dropDeskSheets(node)
      await React.act(async () => { root.unmount() })
      node.remove()
    }
  } finally {
    for (const fn of disposers) fn()
    rmSync(folder, { recursive: true, force: true })
  }
}

// ---- the bundle and the manifest -----------------------------------------------------------------------------------

function sections(bundle) {
  const found = new Map()
  const parts = bundle.split(/^\/\/ ---- (.+?) ----$/m)
  for (let index = 1; index < parts.length; index += 2) found.set(parts[index], parts[index + 1].replace(/\n\}\)\(\)\n$/, '\n'))
  return found
}

test('one source, two bundles: every Desktop file but plugin.mjs is in the dashboard bundle byte for byte', () => {
  const desktop = sections(readFileSync(DESKTOP_BUNDLE, 'utf8'))
  const dashboard = sections(readFileSync(DASHBOARD_BUNDLE, 'utf8'))
  const shared = [...desktop.keys()].filter(name => name !== 'plugin.mjs')
  assert.ok(shared.length >= 20 && shared.some(name => name.startsWith('widgets/')), 'the check reads the real sections')
  for (const name of shared) assert.equal(dashboard.get(name), desktop.get(name), `${name} differs between the bundles`)
  assert.deepEqual([...dashboard.keys()].filter(name => !desktop.has(name)), ['phone.mjs', 'dashboard-entry.mjs'])
  const body = readFileSync(DASHBOARD_BUNDLE, 'utf8')
  assert.doesNotMatch(body, /^\s*(import|export)\s/m, 'a classic script: no module syntax')
  assert.doesNotMatch(body, /@hermes\/plugin-sdk/, 'the Desktop SDK is not on the dashboard')
  assert.match(body, /^\(function \(\) \{$/m)
  assert.match(body, /^\}\)\(\)\n$/m)
})

test('every widget the Desktop bundle registers is in the dashboard bundle, with the same title, span and dock', async () => {
  resetWindow()
  const desktop = await desktopRegistry()
  setViewport(1280, 800)
  const view = await openPage()
  let dashboard
  try {
    await openEveryWidget()
    dashboard = registryOnScreen(view.node)
  } finally {
    await view.unmount()
  }
  assert.ok(desktop.length >= 9 && ['portfolio', 'watchlist', 'ticket'].every(id => desktop.some(item => item.id === id)), 'the check reads the real Desktop registry')
  assert.deepEqual(dashboard, desktop)
})

// The font-size rules the Portfolio branch added to canvas-css.mjs, each with the size the phone must draw it at.
const PORTFOLIO_FONT_RULES = [
  ['.kd-pin', 16], ['.kd-pin-error', 14], ['.kd-search-error', 14], ['.kd-found-open .title', 14.5], ['.kd-found-open .meta', 14],
  ['.kd-found-px', 14], ['.kd-oversold', 14], ['.kd-pf-mode', 14], ['.kd-pf-label', 15], ['.kd-order-what b', 14], ['.kd-edit', 14.5],
  ['.kd-confirm', 14], ['.kd-rail-title', 14], ['.kd-rail-name', 14], ['.kd-rail-meta', 14], ['.kd-rail-move', 14],
]

test('the 14 px floor restates every font-size rule the Portfolio added, raised to 14 px where it was smaller', () => {
  const rules = styleRules(readFileSync(DASHBOARD_STYLE, 'utf8'))
  const missing = []
  for (const [selector, size] of PORTFOLIO_FONT_RULES) {
    const found = rules.find(rule => rule.selectors.includes(`.kd-phone ${selector}`) && rule.decls['font-size'] !== undefined)
    if (!found) missing.push(`${selector}: not restated`)
    else if (found.decls['font-size'] !== `${size}px`) missing.push(`${selector}: ${found.decls['font-size']}, wanted ${size}px`)
  }
  assert.deepEqual(missing, [])
})

// The Contest branch's font-size rules (contest-css.mjs), the same way; the last sits in its narrow-container query.
const CONTEST_FONT_RULES = [
  ['.kd-cup', 14], ['.kd-cup h3', 14], ['.kd-cup .kd-cup-fine', 14], ['.kd-cup-clock', 16], ['.kd-cup-tabs button', 14],
  ['.kd-cup-table', 14], ['.kd-cup-table th', 14], ['.kd-cup-table th button', 14], ['.kd-cup-tag', 14], ['.kd-cup-name', 14], ['.kd-cup-row', 14], ['.kd-cup-short', 14], ['.kd-cup-says', 14],
  ['.kd-cup-live', 14], ['.kd-cup-facts dt', 14], ['.kd-cup-events', 14], ['.kd-cup-table tbody td[data-label]::before', 14, '@container (max-width:640px)'],
]

test('the 14 px floor restates every font-size rule the Contest added, raised to 14 px where it was smaller', () => {
  const rules = styleRules(readFileSync(DASHBOARD_STYLE, 'utf8'))
  const missing = []
  for (const [selector, size, at = null] of CONTEST_FONT_RULES) {
    const found = rules.find(rule => rule.at === at && rule.selectors.includes(`.kd-phone ${selector}`) && rule.decls['font-size'] !== undefined)
    if (!found) missing.push(`${selector}: not restated`)
    else if (found.decls['font-size'] !== `${size}px`) missing.push(`${selector}: ${found.decls['font-size']}, wanted ${size}px`)
  }
  assert.deepEqual(missing, [])
  const sizes = styleRules(CONTEST_CSS).filter(rule => rule.decls['font-size'] !== undefined).flatMap(rule => rule.selectors)
  assert.deepEqual(sizes.sort(), CONTEST_FONT_RULES.map(([selector]) => selector).sort(), 'the list is every font-size rule contest-css.mjs has')
})

// The Account widget's font-size rules (canvas-css.mjs, `.kd-acct*`), the same way.
const ACCOUNT_FONT_RULES = [
  ['.kd-acct h4', 14.5], ['.kd-acct-confirm p', 14], ['.kd .kd-acct-btn', 14], ['.kd-acct-env', 14], ['.kd-acct-link', 14], ['.kd-acct-label', 14],
  ['.kd-acct-input', 15], ['.kd-acct-pem', 14], ['.kd-acct-fp', 14], ['.kd-acct-paste', 14], ['.kd-acct-ok', 14], ['.kd-acct-said', 14],
  ['.kd-acct-send', 14],
]

test('the 14 px floor restates every font-size rule the Account added, raised to 14 px where it was smaller', () => {
  const rules = styleRules(readFileSync(DASHBOARD_STYLE, 'utf8'))
  const missing = []
  for (const [selector, size] of ACCOUNT_FONT_RULES) {
    const found = rules.find(rule => rule.at === null && rule.selectors.includes(`.kd-phone ${selector}`) && rule.decls['font-size'] !== undefined)
    if (!found) missing.push(`${selector}: not restated`)
    else if (found.decls['font-size'] !== `${size}px`) missing.push(`${selector}: ${found.decls['font-size']}, wanted ${size}px`)
  }
  assert.deepEqual(missing, [])
  const sizes = styleRules(CANVAS_CSS).filter(rule => rule.decls['font-size'] !== undefined).flatMap(rule => rule.selectors).filter(selector => selector.includes('kd-acct'))
  assert.deepEqual(sizes.sort(), ACCOUNT_FONT_RULES.map(([selector]) => selector).sort(), 'the list is every font-size rule canvas-css.mjs has for the Account')
})

test('the manifest shows the tab at /kalshi and names files and an icon the dashboard has', () => {
  const manifest = JSON.parse(readFileSync(MANIFEST, 'utf8'))
  assert.equal(manifest.name, 'kalshi_desk')
  assert.equal(manifest.label, 'Kalshi desk')
  assert.deepEqual(manifest.tab, { path: '/kalshi', position: 'end' })
  assert.equal(manifest.entry, 'dist/index.js')
  assert.equal(manifest.css, 'dist/style.css')
  assert.equal(manifest.api, 'plugin_api.py')
  for (const file of [manifest.entry, manifest.css]) assert.equal(existsSync(join(PLUGIN, 'dashboard', file)), true, file)
  const icons = /const ICON_MAP[^=]*=\s*\{([^}]*)\}/.exec(readFileSync(APP_TSX, 'utf8'))
  assert.ok(icons, 'web/src/App.tsx has its ICON_MAP')
  assert.ok(icons[1].split(/[\s,]+/).includes(manifest.icon), `${manifest.icon} is not in the dashboard's ICON_MAP: it would draw as a puzzle`)
})

test('without the dashboard SDK the bundle says so instead of drawing nothing', () => {
  delete window.__HERMES_PLUGIN_SDK__
  // eslint-disable-next-line no-new-func
  assert.throws(() => new Function(readFileSync(DASHBOARD_BUNDLE, 'utf8'))(), /kalshi desk: this dashboard gives plugins no __HERMES_PLUGIN_SDK__\.React/)
})

// ---- the phone layout ----------------------------------------------------------------------------------------------

test('at 390 x 844 the page is one column of widgets with no drag grid and no resize handle', async () => {
  resetWindow()
  const view = await openPage()
  try {
    assert.equal(window.document.querySelector('.kd-dash').dataset.layout, 'phone')
    assert.deepEqual(all('.kd-resize, .kd-grip, .kd-expand, [draggable="true"]'), [])
    assert.equal(getComputedStyle(window.document.querySelector('.kd-canvas')).getPropertyValue('grid-template-columns').replace(/\s/g, ''), 'minmax(0,1fr)')
    assert.equal(all('[data-widget]').every(node => !node.style.getPropertyValue('--kd-span')), true, 'no widget carries a grid span')
    assert.deepEqual(all('.kd-dock'), [], 'no right column: the docked ticket is the first widget')
    const order = all('.kd-stage > [data-widget], .kd-canvas > [data-widget]').map(node => node.dataset.widget)
    assert.equal(order[0], 'ticket')
    assert.ok(order.includes('market'), 'the market is on the default canvas')
    for (const frame of all('.kd-canvas > [data-widget]')) {
      const title = frame.querySelector('h2').textContent
      for (const label of [`Move ${title} up`, `Move ${title} down`, `Close ${title} widget`]) assert.ok(frame.querySelector(`button[aria-label="${label}"]`), label)
    }
    assert.equal(byLabel(`Move ${canvasTitles()[0]} up`).disabled, true, 'the first widget cannot move up')
    assert.equal(byLabel(`Move ${canvasTitles().at(-1)} down`).disabled, true, 'the last widget cannot move down')
  } finally {
    await view.unmount()
  }
})

test('Move up and Move down reorder, say so, keep focus on the moved widget, and persist apart from the wide layout', async () => {
  resetWindow()
  let view = await openPage()
  try {
    const before = canvasTitles()
    assert.ok(before.length >= 3)
    await press(byLabel(`Move ${before[1]} up`))
    assert.deepEqual(canvasTitles(), [before[1], before[0], ...before.slice(2)])
    assert.equal(window.document.querySelector('.kd-sr').textContent, `${before[1]} moved to position 1 of ${before.length}`)
    assert.equal(window.document.activeElement.getAttribute('aria-label'), `Move ${before[1]} down`, 'at the top Move up is off, so focus is on Move down')
    await press(byLabel(`Move ${before[1]} down`))
    await press(byLabel(`Move ${before[1]} down`))
    const moved = [before[0], before[2], before[1], ...before.slice(3)]
    assert.deepEqual(canvasTitles(), moved)
    assert.equal(window.document.activeElement.getAttribute('aria-label'), `Move ${before[1]} down`)
    assert.equal(phoneLayout().order.length, before.length)
    assert.equal(window.localStorage.getItem('hermes.plugin.kalshi_desk.layout.v1'), null, 'the wide layout is untouched')
    await view.unmount()
    view = await openPage()
    assert.deepEqual(canvasTitles(), moved, 'a new page, a new store: the phone order came back from storage')
  } finally {
    await view.unmount()
  }
})

test('Close and + Widget work by tap and persist; Reset layout restores the default', async () => {
  resetWindow()
  const view = await openPage()
  try {
    const before = canvasTitles()
    await press(byLabel(`Close ${before[0]} widget`))
    assert.deepEqual(canvasTitles(), before.slice(1))
    assert.equal(window.document.activeElement.textContent, '+ Widget')
    await press(buttonText('+ Widget'))
    await press(byLabel(`Add ${before[0]}`))
    assert.deepEqual(canvasTitles(), [...before.slice(1), before[0]])
    assert.equal(window.document.activeElement.getAttribute('aria-label'), `Move ${before[0]} up`, 'the added widget takes focus')
    assert.equal(phoneLayout().order.length, before.length)
    await press(buttonText('Reset layout'))
    assert.deepEqual(canvasTitles(), before)
    assert.equal(window.document.querySelector('.kd-sr').textContent, 'Layout reset to the default')
    const spoken = window.document.querySelector('.kd-sr > span')
    await press(buttonText('Reset layout'))
    assert.equal(window.document.querySelector('.kd-sr').textContent, 'Layout is already the default', '4: a press on the default still answers')
    assert.notEqual(window.document.querySelector('.kd-sr > span'), spoken, 'as a new node, so it is announced')
    assert.equal(window.document.querySelector('.kd-bar .kd-said').textContent, 'Layout is already the default')
  } finally {
    await view.unmount()
  }
})

test('the top bar wraps into two rows: the mode switch and the LIVE chip first, the rest below', async () => {
  resetWindow()
  const view = await openPage()
  try {
    const top = window.document.querySelector('.kd-top')
    assert.equal(getComputedStyle(top).getPropertyValue('flex-wrap'), 'wrap')
    const order = selector => getComputedStyle(top.querySelector(selector)).getPropertyValue('order')
    assert.equal(order(':scope > .kd-mode'), '0')
    assert.equal(order(':scope > .kd-live'), '0')
    for (const selector of [':scope > h1', ':scope > .kd-owner', ':scope > .kd-cash', ':scope > .kd-src']) assert.equal(order(selector), '2', selector)
    assert.equal(getComputedStyle(top.querySelector('.kd-spacer')).getPropertyValue('display'), 'none')
    const breaker = styleRules(readFileSync(DASHBOARD_STYLE, 'utf8')).find(rule => rule.selectors.includes('.kd-phone .kd-top::before'))
    assert.deepEqual(breaker && breaker.decls, { content: '""', order: '1', flex: '0 0 100%', height: '0' }, 'a full-width break sits between the rows')
  } finally {
    await view.unmount()
  }
})

test('every default widget renders, and so does every other widget the registry holds', async () => {
  resetWindow()
  const view = await openPage()
  try {
    const empty = all('[data-widget]').filter(frame => !(frame.querySelector('.kd-w-body').textContent || '').trim())
    assert.deepEqual(empty.map(frame => frame.dataset.widget), [])
    const defaults = all('[data-widget]').length
    await openEveryWidget()
    assert.ok(all('[data-widget]').length > defaults, 'the closed widgets came onto the canvas')
    const stillEmpty = all('[data-widget]').filter(frame => !(frame.querySelector('.kd-w-body').textContent || '').trim())
    assert.deepEqual(stillEmpty.map(frame => frame.dataset.widget), [])
  } finally {
    await view.unmount()
  }
})

test('every control has a 44 px target and an accessible name', async () => {
  resetWindow()
  const view = await openPage()
  try {
    await openEveryWidget()
    const controls = all('.kd-dash button, .kd-dash input, .kd-dash select, .kd-dash summary')
    assert.ok(controls.length >= 30, 'the check reads the real controls')
    const small = []
    const nameless = []
    for (const node of controls) {
      const look = getComputedStyle(node)
      if (!(Math.max(px(look.getPropertyValue('min-height')) ?? 0, px(look.getPropertyValue('height')) ?? 0) >= TOUCH_PX)) small.push(`${describe(node)} min-height ${look.getPropertyValue('min-height')}`)
      if (node.tagName === 'BUTTON' && !(Math.max(px(look.getPropertyValue('min-width')) ?? 0, px(look.getPropertyValue('width')) ?? 0) >= TOUCH_PX) && look.getPropertyValue('width') !== '100%') {
        small.push(`${describe(node)} min-width ${look.getPropertyValue('min-width')}`)
      }
      if (!accessibleName(node)) nameless.push(describe(node))
    }
    assert.deepEqual(small, [])
    assert.deepEqual(nameless, [])
  } finally {
    await view.unmount()
  }
})

test('no text on the phone is under 14 px, and none is drawn smaller than the desk drew it', async () => {
  resetWindow()
  const view = await openPage()
  try {
    await openEveryWidget()
    const nodes = textNodes(window.document.querySelector('.kd-dash'))
    assert.ok(nodes.length >= 100, 'the check reads the real text')
    const fields = all('.kd-dash input, .kd-dash select')
    const arrows = all('.kd-pw-tools .kd-wbtn')
    let withSheet
    let without
    let fieldSizes
    let arrowSizes
    const restore = longhandFontInherit()
    try {
      withSheet = nodes.map(textPx)
      fieldSizes = fields.map(textPx)
      arrowSizes = arrows.map(textPx)
      style.remove()
      try {
        without = nodes.map(textPx)
      } finally {
        window.document.head.appendChild(style)
      }
    } finally {
      restore()
    }
    assert.ok(without.some(size => size < PHONE_TEXT_PX), 'the desk alone has text under 14 px: the sheet is what raises it')
    const wrong = nodes.map((node, index) => [node, withSheet[index], without[index]])
      .filter(([, size, before]) => size < PHONE_TEXT_PX || size < before)
      .map(([node, size, before]) => `${describe(node)}: ${size}px (desk alone ${before}px)`)
    assert.deepEqual(wrong, [])
    // a phone browser zooms the page into a field under 16 px
    assert.ok(fields.length >= 3 && arrows.length >= 3)
    assert.deepEqual(fields.map((node, index) => [node, fieldSizes[index]]).filter(([, size]) => size !== 16).map(([node, size]) => `${describe(node)}: ${size}px`), [], 'every field is 16 px')
    assert.deepEqual([...new Set(arrowSizes)], [18], 'the move and close arrows are 18 px')
  } finally {
    await view.unmount()
  }
})

test('what the desk shows on hover is shown on tap too, and Hide puts it away', async () => {
  resetWindow()
  const view = await openPage()
  try {
    await openEveryWidget()
    const titled = all('.kd-dash [title]').filter(node => node.getAttribute('title').trim() !== (node.textContent || '').trim())
    assert.ok(titled.some(node => node.classList.contains('kd-owner')), 'the top bar\'s owner carries a hover note')
    for (const node of titled) {
      await press(node)
      assert.equal(window.document.querySelector('.kd-tip p').textContent, node.getAttribute('title'), describe(node))
    }
    await press(buttonText('Hide'))
    assert.equal(window.document.querySelector('.kd-tip'), null)
    const owner = window.document.querySelector('.kd-owner')
    owner.setAttribute('tabindex', '-1')
    await within(() => { owner.focus() })
    assert.equal(window.document.querySelector('.kd-tip p').textContent, 'Whose paper book this is', 'focus shows it as well')
  } finally {
    await view.unmount()
  }
})

// ---- the Portfolio, the rail, the search and the ticket's Buy | Sell on the phone ----------------------------------

test('the Portfolio on the phone: two summary tiles a row, tabs that scroll sideways, order tables that scroll with the first column pinned, 16 px edit fields, 44 px Cancel, Save, Sell and Close', async () => {
  resetWindow()
  const view = await openPage()
  try {
    const pf = window.document.querySelector('.kd-canvas [data-widget="portfolio"]')
    assert.ok(pf, 'the Portfolio is on the phone\'s default canvas')
    const summary = pf.querySelector('.kd-pf-summary')
    assert.equal(summary.querySelectorAll('.fdesk-kpi').length, 6)
    assert.equal(getComputedStyle(summary).getPropertyValue('grid-template-columns').replace(/\s/g, ''), 'repeat(2,minmax(0,1fr))')
    const tabs = pf.querySelector('.kd-book-tabs')
    assert.equal(getComputedStyle(tabs).getPropertyValue('overflow-x'), 'auto')
    assert.equal(getComputedStyle(tabs).getPropertyValue('flex-wrap'), 'nowrap')
    for (const tab of tabs.querySelectorAll('button')) assert.equal(getComputedStyle(tab).getPropertyValue('white-space'), 'nowrap', describe(tab))

    assertPhoneTable(pf.querySelector('table[aria-label="Positions"]'))
    const sell = pf.querySelector(`button[aria-label="Sell YES 2 on ${m1Words()}"]`)
    const close = pf.querySelector(`button[aria-label="Close YES 2 on ${m1Words()}"]`)
    assert.ok(sell && close, 'the held position offers Sell and Close')
    assert.deepEqual(smallTargets([...tabs.querySelectorAll('button'), sell, close]), [])

    await press(pf.querySelector('[data-tab="orders"]'))
    assertPhoneTable(pf.querySelector('table[aria-label^="Resting orders on"]'))
    assert.equal(getComputedStyle(pf.querySelector('.kd-order-groups')).getPropertyValue('grid-template-columns').replace(/\s/g, ''), 'minmax(0,1fr)')
    const fields = [...pf.querySelectorAll('input.kd-edit')]
    assert.deepEqual(fields.map(node => node.getAttribute('aria-label').split(' for ')[0]), ['Contracts', 'Limit in cents'])
    const restore = longhandFontInherit()
    let sizes
    try {
      sizes = fields.map(textPx)
    } finally {
      restore()
    }
    assert.deepEqual(sizes, [16, 16], 'a phone browser zooms into a field under 16 px')
    await typeInto(fields[0], '3')
    const save = pf.querySelector('.kd-save')
    const cancel = pf.querySelector('.kd-cancel')
    const cancelAll = pf.querySelector('button[aria-label^="Cancel all for "]')
    assert.ok(save && cancel && cancelAll, 'Save shows once a field changed; Cancel and Cancel all are there')
    assert.deepEqual(smallTargets([save, cancel, cancelAll, ...fields]), [])
    await press(save)
    const edit = view.host.calls.filter(call => call.method === 'POST').at(-1)
    assert.equal(edit.url, `${PREFIX}/paper/edit`)
    assert.deepEqual(edit.headers, { 'Content-Type': 'application/json' })
    assert.deepEqual(JSON.parse(edit.body), { id: 'paper-9', contracts: 3 })
    await press(pf.querySelector('.kd-cancel'))
    const cancelled = view.host.calls.filter(call => call.method === 'POST').at(-1)
    assert.equal(cancelled.url, `${PREFIX}/paper/cancel`)
    assert.deepEqual(JSON.parse(cancelled.body), { id: 'paper-9' })
  } finally {
    await view.unmount()
  }
})

test('on the phone the Positions and watchlist rail is full width with 44 px rows; Search all of Kalshi and the ticket\'s Buy | Sell are 44 px targets', async () => {
  resetWindow()
  const host = deskHost()
  const view = await openPage(host)
  try {
    const rail = window.document.querySelector('.kd-canvas > [data-widget="watchlist"]')
    assert.ok(rail, 'the rail is a canvas widget of its own on the phone')
    assert.equal(rail.style.getPropertyValue('--kd-span'), '', 'no grid span: it is as wide as the one column')
    const rows = all('.kd-rail-row', rail)
    assert.deepEqual(rows.map(row => row.dataset.ticker), [M1, M2], 'the held market, then the pinned one')
    assert.deepEqual(rows.map(row => px(getComputedStyle(row).getPropertyValue('min-height'))), [TOUCH_PX, TOUCH_PX])
    assert.deepEqual(smallTargets(all('button', rail)), [])
    await press(rail.querySelector(`button[aria-label^="Remove "][aria-label$=" from the watchlist"]`))
    const unpin = host.calls.filter(call => call.method === 'POST').at(-1)
    assert.equal(unpin.url, `${PREFIX}/watchlist`)
    assert.deepEqual(JSON.parse(unpin.body), { ticker: M2, pinned: false })

    const search = window.document.querySelector('input[aria-label="Search all of Kalshi"]')
    assert.ok(search, 'Search all of Kalshi is on the phone')
    await typeInto(search, 'fed')
    await advance(400)
    assert.equal(host.calls.filter(call => call.url.startsWith(`${PREFIX}/markets/search`)).map(call => call.url).join(), `${PREFIX}/markets/search?q=fed`)
    const found = all('.kd-found-list .kd-found button')
    assert.equal(found.length, 2, 'the row that opens the market and its watchlist star')
    assert.deepEqual(smallTargets([search, ...found]), [])

    const action = all('.kd-ticket [role="radiogroup"][aria-label="Buy or sell"] button')
    assert.deepEqual(action.map(node => node.textContent), ['Buy', 'Sell'])
    assert.deepEqual(smallTargets(action), [])
    await press(action[1])
    assert.equal(action[1].getAttribute('aria-checked'), 'true', 'Sell is on: YES 2 is held on this market')
  } finally {
    await view.unmount()
  }
})

test('the Contest on the phone: its leaderboard, stake ladder and window tables stay tables that scroll in their own box with the first column pinned; every control is a 44 px target', async () => {
  resetWindow()
  const host = deskHost()
  const view = await openPage(host)
  try {
    const frame = () => window.document.querySelector('.kd-canvas > [data-widget="contest"]')
    assert.ok(frame(), 'the Contest is on the phone\'s default canvas')
    const phoneTable = label => {
      const table = frame().querySelector(`table[aria-label="${label}"]`)
      assertPhoneTable(table, 'kd-cup-wrap')
      assert.equal(getComputedStyle(table).getPropertyValue('width'), 'max-content', `${label}: as wide as its columns, inside the box`)
      for (const row of table.querySelectorAll('tr')) assert.equal(getComputedStyle(row).getPropertyValue('display'), 'table-row', `${label}: rows, not stacked cards`)
      assert.deepEqual(smallTargets(all('button', frame())), [])
    }
    phoneTable('Contest leaderboard')
    assert.deepEqual(all('[data-player]', frame()).map(row => row.dataset.player), [CUP_PRIMARY, 'house-trend', 'luck-coin'])
    await press(frame().querySelector('button[aria-label="Open Double down"]'))
    assert.equal(host.calls.at(-1).url, `${PREFIX}/cup/strategy?id=${CUP_PRIMARY}`)
    phoneTable('Stake ladder')
    await press(frame().querySelector('table[aria-label="Stake ladder"] button.kd-cup-name'))
    assert.equal(host.calls.at(-1).url, `${PREFIX}/cup/window?id=${CUP_WINDOW.id}`)
    phoneTable('Markets in this window')
  } finally {
    await view.unmount()
  }
})

test('the Account on the phone: off until added, it reads /live/status once and never on a timer; the desk makes the key, the public-key and Key ID boxes are 16 px, every control is a 44 px target, and Copy selects the key where the browser has no clipboard', async t => {
  resetWindow()
  const host = deskHost()
  const view = await openPage(host)
  try {
    assert.equal(canvasIds().includes('account'), false, 'the Account is off by default')
    assert.equal(host.count('/live/status'), 0, 'and nothing reads the account while it is off')
    await press(buttonText('+ Widget'))
    await press(byLabel('Add Account'))
    const frame = window.document.querySelector('.kd-canvas > [data-widget="account"]')
    assert.ok(frame, 'the Account is on the canvas')
    assert.equal(host.count('/live/status'), 1, 'one read when it opens')
    let from = host.calls.length
    await advance(60_000)
    assert.equal(host.count('/live/status'), 1, 'no /live/status read in a visible minute')
    assert.equal(host.calls.length - from, 106, 'the Account adds nothing to the visible minute')
    await setTab('hidden')
    from = host.calls.length
    await advance(60_000)
    assert.equal(host.calls.length - from, 0, 'nothing in a hidden minute')
    await setTab('visible')
    assert.equal(host.count('/live/status'), 1, 'coming back on screen does not read it either')
    t.diagnostic('Account open: /live/status 1 read when it opens, 0 a visible minute, 0 a hidden minute, 1 after each of its own writes')

    await press(buttonText('Create a key on this computer'))
    const posted = host.calls.filter(call => call.method === 'POST')
    assert.deepEqual(posted.map(call => [call.url.slice(PREFIX.length), JSON.parse(call.body)]), [['/live/key/generate', { environment: 'production', replace: false }]])
    assert.equal(host.count('/live/status'), 2, 'one read after its own write')
    const pem = frame.querySelector('textarea.kd-acct-pem')
    const keyId = frame.querySelector('input.kd-acct-input')
    assert.equal(pem.value, PUBLIC_PEM)
    assert.equal(accessibleName(keyId), 'Key ID')
    const restore = longhandFontInherit()
    let sizes
    try {
      sizes = [pem, keyId].map(textPx)
    } finally {
      restore()
    }
    assert.deepEqual(sizes, [16, 16], 'a phone browser zooms the page into a field under 16 px')
    assert.deepEqual(smallTargets([...all('button', frame), ...all('a', frame), keyId]), [])

    assert.equal(globalThis.navigator.clipboard, undefined, 'this browser has no clipboard API')
    await press(buttonText('Copy public key'))
    assert.equal(window.document.activeElement, pem, 'the public key box has focus')
    assert.deepEqual([pem.selectionStart, pem.selectionEnd], [0, PUBLIC_PEM.length], 'and the whole key is selected')
    assert.equal(frame.querySelector('[data-step="2"] [role="status"]').textContent, 'This browser did not let the desk copy. The public key is selected: copy it with Ctrl+C, or press and hold, then Copy.')

    await typeInto(keyId, KEY_ID)
    await press(buttonText('Save and test'))
    assert.deepEqual(host.calls.filter(call => call.method === 'POST').slice(1).map(call => [call.url.slice(PREFIX.length), JSON.parse(call.body)]), [
      ['/live/key/id', { environment: 'production', api_key_id: KEY_ID }],
      ['/live/key/test', { environment: 'production' }],
    ])
    assert.equal(frame.querySelector('.kd-acct').dataset.account, 'connected')
    assert.equal(frame.querySelector('[data-test-result]').textContent, 'Kalshi answered: balance $12.34.')
    assert.doesNotMatch(window.document.body.textContent, PEM_PRIVATE)
  } finally {
    await view.unmount()
  }
})

test('on the phone in Live each paper-fed widget says Paper in its header, the ticket still adds a paper fill, and the paper numbers are the same as in Paper', async () => {
  const seen = {}
  for (const mode of ['paper', 'live']) {
    resetWindow()
    const answers = world()
    answers.shot = { ...answers.shot, mode, modes: { ...answers.shot.modes, live: { available: true, reason: null, environment: 'production', order_cap_usd: null, daily_cap_usd: null } } }
    answers.portfolio = { ...answers.portfolio, mode }
    const view = await openPage(deskHost(answers))
    try {
      await press(buttonText('+ Widget'))
      await press(byLabel('Add Opening limits'))
      const note = id => {
        const node = window.document.querySelector(`[data-widget="${id}"] .kd-w-head .kd-w-note`)
        return node ? node.textContent : null
      }
      seen[mode] = {
        notes: ['ticket', 'watchlist', 'portfolio', 'contest', 'opening', 'market'].map(note),
        live: window.document.querySelector('[role="radiogroup"][aria-label="Trading mode"] [aria-checked="true"]').textContent,
        cash: window.document.querySelector('.kd-cash').textContent,
        portfolio: all('[data-widget="portfolio"] .fdesk-kpi').map(node => node.textContent),
        label: window.document.querySelector('[data-widget="portfolio"] .kd-pf-label').textContent,
        rail: all('[data-widget="watchlist"] .kd-rail-row').map(node => node.textContent),
        add: buttonText('Add paper fill') ? 'Add paper fill' : null,
      }
    } finally {
      await view.unmount()
    }
  }
  assert.deepEqual(seen.paper.notes, ['Book: owner-a', null, null, null, null, null])
  assert.deepEqual(seen.live.notes, ['Paper · Book: owner-a', 'Paper', 'Paper', 'Paper', 'Paper', null], 'the market is the same market in both modes')
  assert.deepEqual([seen.paper.live, seen.live.live], ['Paper', 'Live'])
  assert.equal(seen.paper.add, 'Add paper fill')
  assert.equal(seen.paper.label, 'Paper portfolio')
  for (const key of ['cash', 'portfolio', 'label', 'rail', 'add']) assert.deepEqual(seen.live[key], seen.paper[key], `${key} is the paper book's in Live too`)
})

// ---- saved layouts: the phone's and the wide one --------------------------------------------------------------------

for (const [where, key, other, size] of [
  ['phone', 'phone.layout.v1', 'layout.v1', PHONE],
  ['wide', 'layout.v1', 'phone.layout.v1', { width: 1280, height: 800 }],
]) {
  test(`${where} layout: an old Paper book opens as the Portfolio; the rail and the Contest join once; one the user closed stays closed`, async () => {
    const saved = `hermes.plugin.kalshi_desk.${key}`
    const open = async () => {
      setViewport(size.width, size.height)
      return openPage()
    }
    resetWindow()
    window.localStorage.setItem(saved, JSON.stringify({ v: 1, order: ['market', 'paperbook'], expanded: null }))
    let view = await open()
    try {
      assert.equal(window.document.querySelector('.kd-dash').dataset.layout, where)
      assert.deepEqual(canvasIds(), ['market', 'watchlist', 'portfolio', 'contest'], 'the Paper book is the Portfolio, the rail just before it; the Contest, new since, at the end')
    } finally {
      await view.unmount()
    }
    view = await open()
    try {
      assert.deepEqual(canvasIds(), ['market', 'watchlist', 'portfolio', 'contest'], 'reopened, the Contest is there once')
    } finally {
      await view.unmount()
    }

    resetWindow()
    window.localStorage.setItem(saved, JSON.stringify({ v: 1, order: ['review', 'market'], expanded: null }))
    view = await open()
    try {
      assert.deepEqual(canvasIds(), ['review', 'market', 'watchlist', 'contest'], 'a layout from before the rail and the Contest gains both at the end; the Paper book it closed stays closed as the Portfolio')
      await press(byLabel('Close Positions and watchlist widget'))
      await closeByTap('Contest')
      assert.deepEqual(canvasIds(), ['review', 'market'])
      const kept = JSON.parse(window.localStorage.getItem(saved))
      assert.deepEqual(kept.order, ['review', 'market'])
      assert.ok(['watchlist', 'portfolio', 'contest'].every(id => kept.known.includes(id)), 'the saved layout records what it has seen')
    } finally {
      await view.unmount()
    }
    view = await open()
    try {
      assert.deepEqual(canvasIds(), ['review', 'market'], 'reopened, the closed rail and Contest stay closed')
      assert.equal(window.localStorage.getItem(`hermes.plugin.kalshi_desk.${other}`), null, 'the other layout is untouched')
    } finally {
      await view.unmount()
    }
  })
}

// ---- the backend, the feed, the writes -----------------------------------------------------------------------------

test('a paper buy and a close by tap post JSON through fetchJSON to the desk\'s own routes', async () => {
  resetWindow()
  const view = await openPage()
  try {
    assert.equal(window.document.querySelector('.kd-tk-market').textContent, m1Words(), 'prices are present: the ticket is on the strike nearest the spot')
    assert.equal(all('.kd-tk-side .v').map(node => node.textContent).join(' '), '62¢ 39¢')
    await press(buttonText('Add paper fill'))
    const buy = view.host.calls.filter(call => call.method === 'POST')
    assert.equal(buy.length, 1)
    assert.equal(buy[0].url, `${PREFIX}/paper`)
    assert.deepEqual(buy[0].headers, { 'Content-Type': 'application/json' })
    assert.deepEqual(JSON.parse(buy[0].body), {
      ticker: M1, side: 'yes', action: 'buy', limit_cents: 62, contracts: 1, market_open: iso(OPEN_MS), market_close: iso(CLOSE_MS),
      title: 'BTC price up in next 15 mins?',
    })
    assert.match(window.document.querySelector('.kd-write-done').textContent, /^Paper buy filled: 1 YES on .+ at 62¢, the order book's ask\. Nothing was sent to Kalshi\.$/)
    await press(window.document.querySelector(`.kd-ticket button[aria-label="Close YES 2 on ${m1Words()}"]`))
    const close = view.host.calls.filter(call => call.method === 'POST').at(-1)
    assert.equal(close.url, `${PREFIX}/paper/close`)
    assert.deepEqual(JSON.parse(close.body), { id: 'paper-7' })
    assert.equal(view.host.calls.every(call => call.url.startsWith(`${PREFIX}/`)), true)
  } finally {
    await view.unmount()
  }
})

test('the page polls /live every second, and /snapshot with /portfolio, only while it is on screen and the tab is visible', async t => {
  resetWindow()
  const host = deskHost()
  const view = await openPage(host)
  try {
    // /live twice: once at arm, and once more the moment the market list picks the strike to quote (store.mjs, the
    // selection-change re-ask Desktop makes too); /portfolio rides each snapshot read; the watchlist comes in the
    // snapshot and its quotes in /live, so /watchlist is only ever a pin's POST
    assert.deepEqual([host.count('/snapshot'), host.count('/portfolio'), host.count('/live'), host.count('/markets/list')], [1, 1, 2, 1], 'the reads when the page opens')
    assert.deepEqual([host.count('/cup'), host.count('/cup/now'), host.count('/cup/rules')], [1, 1, 1], 'and the open Contest\'s three')
    assert.match(host.calls.filter(call => call.url.startsWith(`${PREFIX}/live`)).at(-1).url, new RegExp(M1), 'the second /live quotes the picked strike')
    assert.deepEqual(intervals(), [1000, 1000, 10000, 30000], '/live 1 s, the Contest\'s 1 s clock, /snapshot the backend\'s 10 s default, /markets/list 30 s')
    const live = host.count('/live')
    const all10 = host.calls.length
    await advance(10_000)
    const perTen = host.count('/live') - live
    assert.equal(perTen, 10, '/live: one read a second while visible')
    t.diagnostic(`visible: /live ${perTen} reads in 10 s (${perTen / 10}/s); all routes ${host.calls.length - all10} in 10 s`)

    await setTab('hidden')
    assert.deepEqual(intervals(), [], 'a hidden tab clears every timer')
    const hiddenFrom = host.calls.length
    await advance(60_000)
    assert.equal(host.calls.length - hiddenFrom, 0, 'nothing is read while the tab is hidden')
    t.diagnostic('hidden: 0 reads in 60 s')

    await setTab('visible')
    assert.deepEqual(intervals(), [1000, 1000, 10000, 30000])
    assert.equal(host.calls.length - hiddenFrom, 6, 'back on screen: one snapshot with its portfolio, one /live, one list read, and the Contest\'s /cup/now and /cup at once')
    const minuteFrom = host.calls.length
    const before = ['/live', '/portfolio', '/cup/now', '/cup', '/cup/rules'].map(path => host.count(path))
    await advance(60_000)
    const [live60, portfolio60, cupNow60, cup60, rules60] = ['/live', '/portfolio', '/cup/now', '/cup', '/cup/rules'].map((path, index) => host.count(path) - before[index])
    t.diagnostic(`visible: ${live60} /live, ${cupNow60} /cup/now, ${cup60} /cup and ${host.calls.length - minuteFrom} reads in all in 60 s`)
    assert.equal(live60, 60)
    assert.equal(portfolio60, 6, 'the portfolio with each snapshot')
    assert.deepEqual([cupNow60, cup60, rules60], [30, 2, 0], 'the Contest: /cup/now every 2 s, /cup every 30 s, its rules read once already')
    assert.equal(host.calls.length - minuteFrom, 106, 'a visible minute: 60 /live, 6 /snapshot, 6 /portfolio, 2 /markets/list, 30 /cup/now, 2 /cup')
    assert.deepEqual([host.count('/watchlist'), host.count('/markets/search')], [0, 0], 'neither is polled')
  } finally {
    await view.unmount()
  }
  assert.deepEqual(intervals(), [], 'leaving the page clears every timer')
  const after = host.calls.length
  await advance(60_000)
  assert.equal(host.calls.length - after, 0, 'nothing is read after the page is left')
})

test('the Contest\'s reads run only while its widget is open and the page on screen', async t => {
  resetWindow()
  const host = deskHost()
  const view = await openPage(host)
  const cupReads = () => host.calls.filter(call => call.url.startsWith(`${PREFIX}/cup`)).length
  try {
    await closeByTap('Contest')
    assert.deepEqual(intervals(), [1000, 10000, 30000], 'closing the Contest clears its clock')
    let from = cupReads()
    await advance(60_000)
    assert.equal(cupReads() - from, 0, 'no /cup read in a minute with the Contest closed')
    t.diagnostic('visible, Contest closed: 0 /cup* reads in 60 s')

    await press(buttonText('+ Widget'))
    await press(byLabel('Add Contest'))
    assert.deepEqual(intervals(), [1000, 1000, 10000, 30000], 'opened again, its clock runs')
    from = cupReads()
    await advance(60_000)
    const open = cupReads() - from
    assert.equal(open, 32, '30 /cup/now and 2 /cup a visible minute')
    t.diagnostic(`visible, Contest open: ${open} /cup* reads in 60 s`)

    await setTab('hidden')
    from = cupReads()
    await advance(60_000)
    assert.equal(cupReads() - from, 0)
    t.diagnostic('hidden, Contest open: 0 /cup* reads in 60 s')
  } finally {
    await view.unmount()
  }
})

test('on a wide window the same page is the full canvas, and narrowing it to a phone switches layouts in place', async () => {
  resetWindow()
  setViewport(1280, 800)
  const view = await openPage()
  try {
    assert.equal(window.document.querySelector('.kd-dash').dataset.layout, 'wide')
    assert.ok(all('.kd-resize').length > 0, 'the wide canvas keeps its resize handles')
    dropDeskSheets(view.node)
    await within(() => { setViewport(PHONE.width, PHONE.height) })
    assert.equal(window.document.querySelector('.kd-dash').dataset.layout, 'phone')
    assert.deepEqual(all('.kd-resize'), [])
    await press(byLabel(`Move ${canvasTitles()[1]} up`))
    assert.equal(window.localStorage.getItem('hermes.plugin.kalshi_desk.layout.v1'), null, 'the phone move left the wide layout alone')
    dropDeskSheets(view.node)
    await within(() => { setViewport(1280, 800) })
    assert.equal(window.document.querySelector('.kd-dash').dataset.layout, 'wide')
  } finally {
    await view.unmount()
  }
})

test('a storage that refuses writes is said on the phone, and the layout still moves', async () => {
  resetWindow()
  const setItem = window.Storage.prototype.setItem
  window.Storage.prototype.setItem = () => { throw new Error('QuotaExceededError') }
  let view
  try {
    view = await openPage()
    const before = canvasTitles()
    await press(byLabel(`Move ${before[1]} up`))
    assert.deepEqual(canvasTitles().slice(0, 2), [before[1], before[0]])
    assert.equal(window.document.querySelector('.kd-nokeep').textContent, 'This browser keeps no storage for the page, so the layout resets when it reloads.')
  } finally {
    window.Storage.prototype.setItem = setItem
    if (view) await view.unmount()
  }
})

// Last: every answer the page was given in this file, scanned for secret material.
test('no answer any route gave the page carries a private key or a password', () => {
  assert.ok(ANSWERED.length >= 50, 'the scan reads the real answers')
  const routes = new Set(ANSWERED.map(item => item.url.slice(PREFIX.length).split('?')[0]))
  const known = [
    '/cup', '/cup/now', '/cup/rules', '/cup/strategy', '/cup/window', '/live', '/live/key/generate', '/live/key/id', '/live/key/test',
    '/live/status', '/market/history', '/markets/list', '/markets/search',
    '/paper', '/paper/cancel', '/paper/close', '/paper/edit', '/portfolio', '/snapshot', '/watchlist',
  ]
  assert.deepEqual([...routes].sort(), known.filter(route => routes.has(route)))
  for (const route of ['/portfolio', '/paper/cancel', '/paper/edit', '/watchlist', '/markets/search', '/cup', '/cup/now', '/cup/rules', '/cup/strategy', '/cup/window', '/live/status', '/live/key/generate', '/live/key/id', '/live/key/test']) {
    assert.ok(routes.has(route), `${route} was answered and is scanned`)
  }
  for (const { url, text } of ANSWERED) {
    assert.doesNotMatch(text, PEM_PRIVATE, url)
    assert.doesNotMatch(text, /"(password|password_hash|secret|basic_auth)"\s*:/i, url)
  }
})
