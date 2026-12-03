// The Contest widget, loaded from the shipped plugin.js against Desktop React 19 and driven through the DOM: every
// state (not started, running, paused, halted, finished, failed reads), every control, and the polling, through a fake
// backend and fake intervals. A console warning or error fails the test. The last test checks that every kind of
// button the widget drew was pressed somewhere in this file, and prints the list Playwright drives.
import test, { after, afterEach } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

process.env.TZ = 'America/Chicago'

const HERE = dirname(fileURLToPath(import.meta.url))
const BUNDLE = join(HERE, '..', 'plugin.js')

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
  assert.ok(root, 'LOCALAPPDATA is unset; the widget must load against Desktop React, not a stub')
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
// the DOM exists before react-dom loads (see mount.test.mjs)
const dom = new JSDOM('<!DOCTYPE html><html><body></body></html>', { url: 'http://localhost/' })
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

async function loadBundle() {
  const folder = mkdtempSync(join(tmpdir(), 'kalshi-contest-'))
  const sdk = join(folder, 'sdk.mjs')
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
    '        return () => {}',
    '      },',
    '    }',
    '  },',
    '  navigate() {},',
    '}',
    '',
  ].join('\n'))
  const rewritten = readFileSync(BUNDLE, 'utf8')
    .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
    .replace("'react/jsx-runtime'", `'${JSX_URL}'`)
    .replace(/from 'react'/g, `from '${REACT_URL}'`)
  const file = join(folder, 'plugin.mjs')
  writeFileSync(file, rewritten)
  const plugin = (await import(pathToFileURL(file).href)).default
  return { plugin, cleanup: () => rmSync(folder, { recursive: true, force: true }) }
}

const LOADED = await loadBundle()
after(() => LOADED.cleanup())

const tick = () => new Promise(resolve => setTimeout(resolve, 0))

async function within(fn) {
  await React.act(async () => {
    await fn()
    for (let round = 0; round < 8; round += 1) await tick()
  })
}

// ---- the clock and the backend ----------------------------------------------------------------------------------------

const MINUTE = 60000
const QUARTER = 15 * MINUTE
// 2:06:46 PM in Chicago: the 2:00 to 2:15 PM window closes in 08:14, the 2:00 to 3:00 PM hour in 53:14.
const START_MS = Date.UTC(2026, 11, 3, 20, 6, 46)
const M15_OPENS = Date.UTC(2026, 11, 3, 20, 0)
const M15_CLOSES = M15_OPENS + QUARTER
const HOUR_CLOSES = M15_OPENS + 60 * MINUTE
const PAST = k => Date.UTC(2026, 11, 3, 19, 0) + k * QUARTER

const PRIMARY = 'alpha-double-down'
const GROUP = [PRIMARY, 'alpha-double-down-safe']

const SAYS = {
  [PRIMARY]: 'Buys the side the 15-minute market leans to at 5 minutes left and doubles the bet after a loss.',
  'alpha-double-down-safe': 'Like Double down, but stops doubling at 4 contracts.',
  'house-trend': 'Buys YES when the spot is above the line with 3 minutes left.',
  'house-fade': 'Buys NO when the YES ask is above 80¢.',
  'luck-coin': 'Flips a coin for the side and bets 1 contract.',
  'luck-dice': 'Bets 1 contract on a side picked at random, doubling after a loss.',
}

// 14: the short label each player carries as data (cup/rules_short.json in the shipped cup)
const SHORT = {
  [PRIMARY]: 'Leaning side at 5 min, double after a loss',
  'alpha-double-down-safe': 'Double down, capped at 4',
  'house-trend': 'YES above the line, 3 min left',
  'house-fade': 'NO when YES is over 80¢',
  'luck-coin': 'Coin toss, 1 contract',
  'luck-dice': 'Random side, double after a loss',
}

function rulesBody() {
  const rule = (id, owner, control) => ({ id, owner, control, family: 'both', says: SAYS[id], short: SHORT[id], rule: { id } })
  return {
    frozen: false,
    primary: PRIMARY,
    primary_group: GROUP,
    rules: [
      rule('house-trend', 'house', false),
      rule('luck-coin', 'luck', true),
      rule('alpha-double-down-safe', 'alpha', false),
      rule(PRIMARY, 'alpha', false),
      rule('house-fade', 'house', false),
      rule('luck-dice', 'luck', true),
    ],
  }
}

function standingsRow(id, owner, extra) {
  return {
    id, owner, says: SAYS[id] || `${id} rule.`, control: false, family: 'both', status: 'traded', rank: null,
    windows: 41, trades: 20, wins: 10, losses: 10, skips: 1, skip_reasons: { 'thin book': 1 },
    net_cc: 0, net_per_contract_cc: 0, fees_cc: 3100, peak_stake: 1, peak_stake_cc: 4100, longest_losing_run: 2,
    standing: 'behind', standing_text: 'behind', best_luck: false,
    ...extra,
  }
}

const P_NETS = [8000, 7000, 6000, 5000, 4000, 3500, 3000, 2500, 1500, 500]

// 16 players: the owner's two, two others, ten more, and two luck controls; ranks follow net.
function leaderRowsFixture() {
  const rows = [
    standingsRow(PRIMARY, 'alpha', { net_cc: 12000, net_per_contract_cc: 150, trades: 20, wins: 12, losses: 8, peak_stake: 8, peak_stake_cc: 32800, longest_losing_run: 3, standing: 'ahead', standing_text: 'ahead but not proven yet (needs 30 traded windows)' }),
    standingsRow('alpha-double-down-safe', 'alpha', { net_cc: -4000, net_per_contract_cc: -60, trades: 18, wins: 8, losses: 10, peak_stake: 4, peak_stake_cc: 16400, longest_losing_run: 4 }),
    standingsRow('house-trend', 'house', { net_cc: 30000, net_per_contract_cc: 400, trades: 35, wins: 22, losses: 13, standing: 'leading', standing_text: 'leading' }),
    standingsRow('house-fade', 'house', { net_cc: 9000, net_per_contract_cc: 200, trades: 30, wins: 17, losses: 13, longest_losing_run: 3, standing: 'ahead', standing_text: 'ahead but not proven yet (the luck test has not cleared it)' }),
    ...P_NETS.map((net, index) => standingsRow(`house-p${String(index + 1).padStart(2, '0')}`, 'house', {
      net_cc: net, net_per_contract_cc: net / 100, standing: 'no_better_than_luck', standing_text: 'no better than luck so far',
      trades: index === 9 ? 40 : 20, longest_losing_run: index === 8 ? 6 : 2,
    })),
    standingsRow('luck-coin', 'luck', { control: true, net_cc: 2000, net_per_contract_cc: 100, standing: 'luck', standing_text: 'best luck control', best_luck: true }),
    standingsRow('luck-dice', 'luck', { control: true, net_cc: -9000, net_per_contract_cc: -110, trades: 30, wins: 25, losses: 5, longest_losing_run: 1, standing: 'luck', standing_text: 'luck control' }),
  ]
  rows.slice().sort((a, b) => b.net_cc - a.net_cc).forEach((row, index) => { row.rank = index + 1 })
  return rows
}

const PLAYED = [
  { id: 'm15-a', family: 'm15', n: 1, opens_ms: PAST(0), closes_ms: PAST(1), closed: true, settled: true, void: null, scored: true },
  { id: 'hour-a', family: 'hourly', n: 2, opens_ms: PAST(0), closes_ms: PAST(4), closed: true, settled: false, void: 'feed outage', scored: false },
  { id: 'm15-b', family: 'm15', n: 3, opens_ms: PAST(1), closes_ms: PAST(2), closed: true, settled: false, void: null, scored: false },
  { id: 'gap', family: 'hourly', n: null, opens_ms: PAST(2), closes_ms: PAST(3), closed: true, settled: false, void: 'no spot at open', scored: false },
]

function boardBody(extra = {}) {
  const { cup = {}, ...rest } = extra
  return {
    cup: { status: 'running', scored: 41, target: 100, in_flight: 2, starts_at: Date.UTC(2026, 11, 3, 10, 0), sha: 'abc', primary: PRIMARY, primary_group: GROUP, paused: false, about_hours: 20, ...cup },
    runner: { state: 'running', owner_pid: 4100, heartbeat_age_s: 1, problems: [] },
    void_rate_by_hour: [],
    tables: { combined: leaderRowsFixture(), m15: [], hourly: [] },
    ladder: [],
    verdict: { state: 'running', text: 'no strategy has 30 traded windows yet', leader: null, primary: PRIMARY },
    verdicts: {},
    windows: PLAYED,
    standings_as_of_window: 41,
    standings_ts_ms: START_MS - 20000,
    standings_ms: 7900,
    standings_behind: false,
    standings_note: null,
    ...rest,
  }
}

function notStartedBoard() {
  return {
    cup: { status: 'not started', scored: 0, target: 100, in_flight: 0, starts_at: null, sha: null, primary: null, primary_group: [], paused: false, about_hours: 20 },
    runner: { state: 'no runner', owner_pid: null, heartbeat_age_s: null, problems: [] },
    void_rate_by_hour: [], tables: { combined: [], m15: [], hourly: [] }, ladder: [],
    verdict: { state: 'not started', text: 'No cup has been started.', leader: null, primary: null },
    verdicts: {}, windows: [], standings_as_of_window: null, standings_ts_ms: null, standings_ms: null, standings_behind: false, standings_note: null,
  }
}

function live(id, state, extra = {}) {
  return { id, state, side: null, contracts: 0, entry_price: null, why: null, gap: false, at_risk_cc: 0, pnl_at_bid_cc: null, bid: null, last: null, waiting_for: null, entry_ms: null, next_bet: null, ...extra }
}

function nowBody(at, extra = {}) {
  return {
    ts_ms: at, age_ms: 0, stale: false, epoch: 3, pid: 4100, status: 'running', paused: false, scored: 41, in_flight: 2, closed: 41, target: 100,
    standings: { ts_ms: START_MS - 20000, as_of_window: 41, ms: 7900, busy: false, error: null },
    feed: { quotes: { ok: true }, book: { ok: true }, spot: { ok: true } },
    problems: [],
    windows: [
      {
        id: 'hour-b', family: 'hourly', n: 44, opens_ms: M15_OPENS, closes_ms: HOUR_CLOSES, left_s: 3194, legs: [], void: false,
        strategies: [live(PRIMARY, 'waiting', { waiting_for: 'time', entry_ms: HOUR_CLOSES - 10 * MINUTE, next_bet: 1 })],
      },
      {
        id: 'm15-c', family: 'm15', n: 43, opens_ms: M15_OPENS, closes_ms: M15_CLOSES, left_s: 494, legs: [], void: false,
        strategies: [
          live(PRIMARY, 'holding', { side: 'yes', contracts: 4, entry_price: '0.4100', at_risk_cc: 16800, pnl_at_bid_cc: 2000 }),
          live('house-fade', 'holding', { side: 'no', contracts: 10, entry_price: '0.5500', at_risk_cc: 56000 }),
          live('house-p05', 'holding', { side: 'yes', contracts: 20, entry_price: '0.4500', at_risk_cc: 90000, pnl_at_bid_cc: -1000 }),
          live('house-trend', 'waiting', { waiting_for: 'time', entry_ms: M15_CLOSES - 2 * MINUTE, next_bet: 2 }),
          live('house-p01', 'skipped', { why: 'thin book' }),
          live('house-p02', 'waiting', { waiting_for: 'm15_call', next_bet: 3 }),
          live('house-p03', 'waiting', { waiting_for: 'fill' }),
          live('house-p04', 'waiting', { waiting_for: 'scan', entry_ms: M15_CLOSES - MINUTE, next_bet: 1 }),
          live('house-p06', 'waiting', { waiting_for: 'rebuy' }),
          live('house-p07', 'done', { gap: true }),
          live('luck-coin', 'done', { why: 'traded and flat', pnl_at_bid_cc: -300 }),
        ],
      },
    ],
    ...extra,
  }
}

// What ctx.rest throws for a refused route: "<status>: <json body>".
function refused(status, detail) {
  return new Error(`${status}: ${JSON.stringify({ detail })}`)
}

const SHOT = {
  snapshot_time: '2026-12-03T20:06:00+00:00', snapshot_label: '2:06 PM CT', timezone: 'America/Chicago',
  lag: 'Public prices can lag the book by a few seconds. No key.', poll_seconds: null, poll_setting: 'kalshi.poll_seconds',
  selected: null, settled: [], bars: [], read: 'a written read. not a pick.', owner: 'owner-a',
  paper: { on: false, setting: 'kalshi.paper_cash_usd', message: 'kalshi.paper_cash_usd is NULL. Paper desk is off.' },
  opening: { rule: { on: false, setting: 'kalshi.opening_limits_enabled', state: 'off', message: 'kalshi.opening_limits_enabled is off. The next open is skipped.', place_within_seconds: 5, live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' }, sends: false }, log: [], day: null },
  ticket: { live_orders_enabled: null, live_message: 'kalshi.live_orders_enabled is NULL. Real orders are off.', api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' },
}

// ---- the harness ---------------------------------------------------------------------------------------------------

// Mounts the desk pane with the real plugin and fake intervals and clock. `routes` maps a /cup path (without its
// query) to an answer or to a function of (path, opts, the clock now); any other /cup path fails the test.
async function openDesk(routes) {
  const realNow = Date.now
  const realSet = globalThis.setInterval
  const realClear = globalThis.clearInterval
  const timers = []
  let clock = START_MS
  Date.now = () => clock
  globalThis.setInterval = (fn, ms) => {
    timers.push({ fn, ms, cleared: false })
    return timers.length
  }
  globalThis.clearInterval = id => {
    if (timers[id - 1]) timers[id - 1].cleared = true
  }
  const calls = []
  const listeners = []
  const disposers = []
  const contributions = []
  globalThis.__kalshiVisibilityListeners = listeners
  globalThis.__kalshiVisible = false
  const ctx = {
    registerMany: items => { contributions.push(...items); return () => {} },
    onDispose: fn => { disposers.push(fn) },
    rest: async (path, opts) => {
      calls.push({ path, method: (opts && opts.method) || 'GET', body: opts && opts.body })
      if (path === '/snapshot') return SHOT
      if (path.startsWith('/live')) return { seq: 1, owner: 'owner-a', server_ms: clock, feed: { running: true, kalshi: { ok: true, age_ms: 500 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } }, spot: { price: 93300.5 }, spot_tail: [], markets: {}, book: null }
      if (path.startsWith('/markets/list')) return { open: [], settled: [] }
      const bare = path.split('?')[0]
      if (!(bare in routes)) throw new Error(`unexpected host REST path ${path}`)
      const answer = routes[bare]
      return typeof answer === 'function' ? answer(path, opts, clock) : answer
    },
  }
  const handle = LOADED.plugin.register(ctx)
  globalThis.__kalshiVisible = true
  await handle.refresh()
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await within(() => { root.render(contributions.find(item => item.area === 'panes').render()) })
  noteButtons()
  const cupTimers = () => timers.filter(item => !item.cleared && item.ms === 1000)
  return {
    calls,
    cupReads: () => calls.filter(call => call.path.startsWith('/cup')).map(call => (call.method === 'GET' ? call.path : `${call.method} ${call.path}`)),
    get clock() { return clock },
    timers: cupTimers,
    allTimers: () => timers.slice(),
    // moves the clock one second at a time, firing the Contest's 1 s timer each second
    async advance(seconds) {
      for (let step = 0; step < seconds; step += 1) {
        clock += 1000
        const [timer] = cupTimers()
        assert.ok(timer, 'the Contest has no 1 s timer armed')
        await within(() => { timer.fn() })
      }
      noteButtons()
    },
    async show(visible) {
      globalThis.__kalshiVisible = visible
      await within(() => { for (const fn of listeners) fn(visible) })
    },
    async close() {
      await React.act(async () => { root.unmount() })
      host.remove()
      for (const dispose of disposers) dispose()
      Date.now = realNow
      globalThis.setInterval = realSet
      globalThis.clearInterval = realClear
      globalThis.__kalshiVisible = false
      delete globalThis.__kalshiVisibilityListeners
    },
  }
}

const widget = () => document.querySelector('[data-widget="contest"] .kd-cup')
const texts = (selector, root = widget()) => [...root.querySelectorAll(selector)].map(node => node.textContent)
const textOf = (selector, root = widget()) => {
  const node = root.querySelector(selector)
  return node ? node.textContent : null
}
const nameOf = node => node.getAttribute('aria-label') || node.textContent.trim()
const buttons = () => [...widget().querySelectorAll('button')]
const named = name => buttons().find(node => nameOf(node) === name)
const paragraphs = () => texts('p')
const has = sentence => paragraphs().includes(sentence)

// Every kind of button the widget draws, and every kind pressed. Names that carry a player or a window are counted
// by their shape.
const SEEN = new Set()
const PRESSED = new Set()

function kindOf(name) {
  if (/^Open the .* window, /.test(name)) return 'Open the <window>'
  if (/^Open /.test(name)) return 'Open <player>'
  if (/^Read .* again$/.test(name) && name !== 'Read this window again') return 'Read <player> again'
  if (/^Back to /.test(name) && name !== 'Back to leaderboard') return 'Back to <player>'
  if (/^Show all \d+ players$/.test(name)) return 'Show all <N> players'
  if (/^Show the top \d+$/.test(name)) return 'Show the top <N>'
  return name
}

function noteButtons() {
  if (!widget()) return
  for (const node of buttons()) {
    const name = nameOf(node)
    assert.ok(name, `a Contest button has no name: ${node.outerHTML}`)
    SEEN.add(node.classList.contains('kd-cup-row') ? '<player row>' : kindOf(name))
  }
}

async function press(name) {
  noteButtons()
  const node = named(name)
  assert.ok(node, `no button named "${name}"; the widget has ${JSON.stringify(buttons().map(nameOf))}`)
  assert.equal(node.disabled, false, `"${name}" is disabled`)
  PRESSED.add(kindOf(name))
  await within(() => { node.click() })
  noteButtons()
}

function leaderIds() {
  return [...widget().querySelectorAll('.kd-cup-board tbody tr')].map(row => row.dataset.player)
}

function leaderCells(id) {
  const row = widget().querySelector(`.kd-cup-board tbody tr[data-player="${id}"]`)
  return row ? [...row.querySelectorAll('td')].map(cell => cell.textContent) : null
}

// What GET /cup/now answers before a contest is started (11: a 200, not a 404).
const NOT_STARTED_NOW = { status: 'not started', ts_ms: null, age_ms: null, stale: false, paused: false, scored: 0, in_flight: 0, closed: 0, target: 100, feed: null, problems: [], windows: [] }

// ---- not started -----------------------------------------------------------------------------------------------------

test('the clock under test is Chicago time', () => {
  assert.equal(new Date(START_MS).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }), '2:06 PM')
})

const rowNames = () => texts('.kd-cup-group .kd-cup-row')
const openRows = () => [...widget().querySelectorAll('.kd-cup-row[aria-expanded="true"]')]

test('14: before a start the summary and Start lead, each player is one row of name and short label, and a press opens its whole rule in place, one at a time', async () => {
  const desk = await openDesk({
    '/cup': () => notStartedBoard(),
    '/cup/now': () => NOT_STARTED_NOW,
    '/cup/rules': rulesBody(),
  })
  try {
    const all = [...widget().querySelectorAll('*')]
    const start = named('Start contest')
    const firstGroup = widget().querySelector('.kd-cup-group')
    assert.ok(all.indexOf(widget().querySelector('.kd-cup-summary')) < all.indexOf(start), 'the summary comes first')
    assert.ok(all.indexOf(start) < all.indexOf(firstGroup), 'Start comes before the list in DOM order')
    assert.deepEqual(texts('.kd-cup-group h3'), ['Your double-down strategy (2)', 'Other strategies (2)', 'Luck (controls) (2)'])
    assert.deepEqual(rowNames(), [
      `Double downYour strategy${SHORT[PRIMARY]}`,
      `Double down safe${SHORT['alpha-double-down-safe']}`,
      `Trend${SHORT['house-trend']}`,
      `Fade${SHORT['house-fade']}`,
      `Coin${SHORT['luck-coin']}`,
      `Dice${SHORT['luck-dice']}`,
    ], 'his own first and marked as his, then other strategies, then the luck controls')
    const shown = widget().textContent
    for (const sentence of Object.values(SAYS)) assert.ok(!shown.includes(sentence), `no full sentence by default: ${sentence}`)
    assert.equal(widget().querySelector('.kd-cup-says'), null)
    assert.deepEqual(openRows(), [])
    for (const row of widget().querySelectorAll('.kd-cup-row')) {
      assert.equal(row.tagName, 'BUTTON', 'a row is a button, so Enter opens it too')
      assert.equal(row.getAttribute('aria-expanded'), 'false')
    }

    const trend = widget().querySelector('[data-rule="house-trend"] .kd-cup-row')
    PRESSED.add('<player row>')
    await within(() => { trend.click() })
    assert.deepEqual(texts('.kd-cup-says'), [SAYS['house-trend']], 'opening one shows exactly one sentence')
    assert.deepEqual(openRows(), [trend])
    assert.equal(document.getElementById(trend.getAttribute('aria-controls')).textContent, SAYS['house-trend'])

    const coin = widget().querySelector('[data-rule="luck-coin"] .kd-cup-row')
    await within(() => { coin.click() })
    assert.deepEqual(texts('.kd-cup-says'), [SAYS['luck-coin']], 'opening another closes the first')
    assert.deepEqual(openRows(), [coin])
    assert.equal(trend.getAttribute('aria-expanded'), 'false')

    await within(() => { coin.click() })
    assert.equal(widget().querySelector('.kd-cup-says'), null, 'a second press closes it')
    assert.equal(coin.getAttribute('aria-controls'), null)
  } finally {
    await desk.close()
  }
})

test('not started: one summary line, the runner and the judging in fine print, and Start asks first', async () => {
  let started = false
  const desk = await openDesk({
    '/cup': () => notStartedBoard(),
    '/cup/now': () => NOT_STARTED_NOW,
    '/cup/rules': rulesBody(),
    '/cup/start': (_path, opts) => {
      started = true
      assert.deepEqual(opts, { method: 'POST', body: { confirm: true } })
      return { posted: 1 }
    },
  })
  try {
    assert.deepEqual(desk.cupReads(), ['/cup/now', '/cup', '/cup/rules'], 'mounted and on screen: the three cup reads at once')
    assert.deepEqual(paragraphs(), [
      '6 strategies, luck controls included, play the same Bitcoin markets side by side on paper for 100 windows (15-minute and hourly), about 20 hours.',
      'No contest runner is running on this machine right now.',
      'Each strategy bets by its own written rule. The luck controls show what chance alone makes, so a strategy only counts as better when it beats the best of them by more than luck could explain. Money is paper money; Kalshi is only read for prices. Press a player to read its rule.',
      'Paper money only. Nothing is sent to Kalshi.',
    ])
    assert.equal(widget().querySelector('.kd-cup-red'), null, '11: not started is a normal state, not a red line')
    assert.ok(!has('The cup runner has not written what it is doing yet.'))
    assert.equal(widget().querySelector('.kd-cup-confirm'), null)
    await press('Start contest')
    assert.equal(textOf('.kd-cup-confirm p'), 'Starts now and runs about 20 hours. Paper money only. Nothing is sent to Kalshi.')
    assert.equal(started, false, 'the first press only asks')
    await press('Cancel')
    assert.equal(widget().querySelector('.kd-cup-confirm'), null, 'Cancel takes the question away and sends nothing')
    assert.equal(started, false)
    await press('Start contest')
    await press('Yes, start the contest')
    assert.equal(started, true)
    assert.equal(textOf('.kd-cup-post'), 'Start sent. The contest runner picks it up within 2 seconds.')
    assert.deepEqual(desk.cupReads().slice(3), ['POST /cup/start', '/cup/now', '/cup'], 'the start is posted, then the cup is read again at once')
    assert.equal(widget().querySelector('.kd-cup-confirm'), null)
  } finally {
    await desk.close()
  }
})

test('not started: a refused start is said in the backend\'s own sentence, and the button says why it waits while the start is sent', async () => {
  let answer
  const desk = await openDesk({
    '/cup': () => notStartedBoard(),
    '/cup/now': () => NOT_STARTED_NOW,
    '/cup/rules': () => { throw refused(500, "The cup's files could not be read: rules_default.json is missing") },
    '/cup/start': () => new Promise((resolve, reject) => { answer = { resolve, reject } }),
  })
  try {
    assert.ok(has("Could not read the strategies: The cup's files could not be read: rules_default.json is missing"))
    await press('Start contest')
    await press('Yes, start the contest')
    const start = named('Start contest')
    assert.equal(start.disabled, true, 'one start at a time')
    const why = document.getElementById(start.getAttribute('aria-describedby'))
    assert.equal(why.textContent, 'Sending the start…')
    await within(() => { answer.reject(refused(409, 'A cup is already here (cup-1); archive it before starting a new one.')) })
    assert.equal(textOf('.kd-cup-post'), 'A cup is already here (cup-1); archive it before starting a new one.')
    assert.equal(widget().querySelector('.kd-cup-post').className, 'kd-cup-red kd-cup-post')
    assert.equal(named('Start contest').disabled, false)
  } finally {
    await desk.close()
  }
})

// ---- running ---------------------------------------------------------------------------------------------------------

test('running: each open window counts down from the data, the runner is said in words, and the reads follow the brief', async () => {
  let board = boardBody()
  let now = at => nowBody(at)
  const desk = await openDesk({ '/cup': () => board, '/cup/now': (_path, _opts, at) => now(at), '/cup/rules': rulesBody() })
  try {
    assert.deepEqual(texts('.kd-cup-clock'), ['Window 42 of 100 · closes in 08:14', 'Window 43 of 100 · closes in 53:14'])
    assert.deepEqual(texts('.kd-cup-clocks .kd-cup-fine'), ['15-minute window, 2:00 PM to 2:15 PM', 'hourly window, 2:00 PM to 3:00 PM'])
    assert.equal(textOf('.kd-cup-status'), 'Running')
    assert.equal(textOf('.kd-cup-head .kd-cup-fine'), '41 of 100 windows scored; started 4:00 AM.')
    assert.deepEqual(texts('.kd-cup-health p'), ['Runner healthy: prices from the order book, reported 0 s ago.'])
    assert.equal(textOf('.kd-cup-verdict'), 'Luck test: no strategy has 30 traded windows yet')
    assert.equal(widget().querySelector('.kd-cup-behind'), null, 'standings level with the runner: no note')
    assert.deepEqual(desk.cupReads(), ['/cup/now', '/cup', '/cup/rules'])
    await desk.advance(1)
    assert.deepEqual(texts('.kd-cup-clock'), ['Window 42 of 100 · closes in 08:13', 'Window 43 of 100 · closes in 53:13'], 'the countdown moves every second')
    assert.deepEqual(texts('.kd-cup-health p'), ['Runner healthy: prices from the order book, reported 1 s ago.'])
    assert.deepEqual(desk.cupReads().slice(3), [], 'the 1 s tick reads nothing new before 2 s')
    await desk.advance(1)
    assert.deepEqual(desk.cupReads().slice(3), ['/cup/now'], '/cup/now every 2 s')
    now = at => nowBody(at, { scored: 42, standings: { ts_ms: at, as_of_window: 42, ms: 7800, busy: false, error: null } })
    board = boardBody({ cup: { scored: 42 }, standings_ts_ms: desk.clock + 2000, standings_as_of_window: 42 })
    await desk.advance(2)
    assert.deepEqual(desk.cupReads().slice(4), ['/cup/now', '/cup'], 'new standings in now.json: /cup is read at once')
    assert.equal(textOf('.kd-cup-head .kd-cup-fine'), '42 of 100 windows scored; started 4:00 AM.')
    const stamp = desk.clock
    board = boardBody({ cup: { scored: 42 }, standings_ts_ms: stamp, standings_behind: true, standings_note: 'Standings as of window 42; window 43 is being scored.' })
    now = at => nowBody(at, { scored: 42, standings: { ts_ms: stamp, as_of_window: 42, ms: 7800, busy: true, error: null } })
    await desk.advance(30)
    const reads = desk.cupReads().slice(6)
    assert.equal(reads.filter(path => path === '/cup/now').length, 15, 'fifteen /cup/now reads in 30 s')
    assert.ok(reads.includes('/cup'), '/cup is read again within 30 s')
    assert.equal(textOf('.kd-cup-behind'), 'Standings as of window 42; window 43 is being scored.')
    assert.equal(desk.timers().length, 1)
    await desk.show(false)
    assert.deepEqual(desk.timers(), [], 'hidden: the Contest timer is cleared')
    const hidden = desk.cupReads().length
    await within(() => { for (const timer of desk.allTimers()) timer.fn() })
    assert.equal(desk.cupReads().length, hidden, 'a tick that fires after the hide reads nothing')
    await desk.show(true)
    assert.equal(desk.timers().length, 2, 'shown again: the desk\'s own 1 s live timer and the Contest\'s are armed again')
  } finally {
    await desk.close()
  }
})

test('running: Pause posts and shows the pause in words with a Resume button; Resume posts; a halted contest says why Pause is off', async () => {
  let board = boardBody()
  let status = { status: 'running', paused: false }
  const desk = await openDesk({
    '/cup': () => board,
    '/cup/now': (_path, _opts, at) => nowBody(at, status),
    '/cup/rules': rulesBody(),
    '/cup/pause': () => {
      board = boardBody({ cup: { paused: true } })
      status = { status: 'paused', paused: true }
      return { posted: 2 }
    },
    '/cup/resume': () => {
      board = boardBody({ cup: { paused: false } })
      status = { status: 'running', paused: false }
      return { posted: 3 }
    },
  })
  try {
    assert.equal(named('Pause').disabled, false)
    assert.equal(widget().querySelector('.kd-cup-paused'), null)
    await press('Pause')
    assert.deepEqual(desk.cupReads().slice(3), ['POST /cup/pause', '/cup/now', '/cup'])
    assert.equal(textOf('.kd-cup-post'), 'Pause sent. The contest runner applies it within 2 seconds.')
    assert.equal(textOf('.kd-cup-paused'), 'Paused: open positions are kept; no new bets')
    assert.equal(textOf('.kd-cup-status'), 'Paused')
    assert.equal(named('Pause'), undefined)
    await press('Resume')
    assert.deepEqual(desk.cupReads().slice(6), ['POST /cup/resume', '/cup/now', '/cup'])
    assert.equal(textOf('.kd-cup-post'), 'Resume sent. The contest runner applies it within 2 seconds.')
    assert.equal(widget().querySelector('.kd-cup-paused'), null)
    assert.equal(textOf('.kd-cup-status'), 'Running')
    const halted = 'halted: the cup folder is over its 100 MB cap; no new windows'
    status = { status: halted, paused: false, windows: [], problems: [{ code: 'halted', text: halted, level: 'red', since_ms: desk.clock }] }
    board = boardBody({ cup: { status: halted } })
    await desk.advance(2)
    await desk.advance(30)
    assert.equal(textOf('.kd-cup-status'), halted)
    assert.deepEqual(texts('.kd-cup-health p'), [halted])
    assert.equal(widget().querySelector('.kd-cup-health p').className, 'kd-cup-red')
    const pause = named('Pause')
    assert.equal(pause.disabled, true)
    assert.equal(document.getElementById(pause.getAttribute('aria-describedby')).textContent, `Pause works while the contest runs; it is ${halted}.`)
    assert.equal(widget().querySelector('.kd-cup-clocks'), null, 'no countdown while halted')
  } finally {
    await desk.close()
  }
})

test('running: no open window says how many are scored; a runner gone quiet and a feed that stopped are said in red', async () => {
  const desk = await openDesk({
    '/cup': () => boardBody(),
    '/cup/now': (_path, _opts, at) => nowBody(at - 15000, { age_ms: 15000, stale: true, feed: { quotes: { ok: false, note: 'rate limited' }, book: { ok: true }, spot: { ok: false } } }),
    '/cup/rules': rulesBody(),
  })
  try {
    assert.deepEqual(texts('.kd-cup-health p'), [
      'The contest runner has not reported for 15 s; the numbers are not moving.',
      'Not trading: Kalshi prices are not arriving (rate limited).',
      'Not trading: the Bitcoin price is not arriving.',
    ])
    assert.equal(leaderCells(PRIMARY).at(-1), 'not playing this window', 'a stale now.json is not shown as live')
  } finally {
    await desk.close()
  }
  const quiet = await openDesk({ '/cup': () => boardBody(), '/cup/now': (_path, _opts, at) => nowBody(at, { windows: [], in_flight: 0 }), '/cup/rules': rulesBody() })
  try {
    assert.deepEqual(texts('.kd-cup-clock'), ['No window open: 41 of 100 scored; the next opens on the quarter hour.'])
  } finally {
    await quiet.close()
  }
})

test('test data: a contest started on test data says TEST DATA (not the market) in the widget; a real-market contest does not; a data switch is said in red', async () => {
  const real = await openDesk({ '/cup': () => boardBody({ cup: { test_data: false } }), '/cup/now': (_path, _opts, at) => nowBody(at), '/cup/rules': rulesBody() })
  try {
    assert.equal(widget().querySelector('.kd-testdata'), null, 'a real-market contest carries no label')
  } finally {
    await real.close()
  }
  const switched = 'paused: this contest started on test data and the feed now reads Kalshi\'s real market; no new windows or bets until it reads test data again'
  const desk = await openDesk({
    '/cup': () => boardBody({ cup: { test_data: true } }),
    '/cup/now': (_path, _opts, at) => nowBody(at, { problems: [{ code: 'test_data', text: switched, level: 'red', since_ms: at }] }),
    '/cup/rules': rulesBody(),
  })
  try {
    const label = widget().querySelector('.kd-testdata')
    assert.equal(label.textContent, 'TEST DATA (not the market)')
    assert.equal(label.getAttribute('role'), 'note')
    assert.deepEqual(texts('.kd-cup-health p'), [switched])
    assert.equal(widget().querySelector('.kd-cup-health p').className, 'kd-cup-red')
  } finally {
    await desk.close()
  }
})

// ---- the leaderboard -------------------------------------------------------------------------------------------------

const COLUMN_LABELS = ['Rank', 'Player', 'Net $', 'Windows traded', 'Wins–losses', 'At risk now', 'Biggest stake', 'Longest losing run', 'Status', 'This window']

test('leaderboard: net first, your strategy pinned and marked, the best luck control always shown, every cell in words', async () => {
  const desk = await openDesk({ '/cup': () => boardBody(), '/cup/now': (_path, _opts, at) => nowBody(at), '/cup/rules': rulesBody() })
  try {
    assert.deepEqual(texts('.kd-cup-board thead th'), COLUMN_LABELS.map(label => (label === 'Net $' ? 'Net $ ▼' : label)))
    assert.equal(widget().querySelector('.kd-cup-board th[aria-sort="descending"] button').getAttribute('aria-label'), 'Sort by Net $')
    assert.deepEqual(leaderIds(), [PRIMARY, 'house-trend', 'house-fade', 'house-p01', 'house-p02', 'house-p03', 'house-p04', 'house-p05', 'house-p06', 'house-p07', 'house-p08', 'luck-coin'])
    assert.equal(widget().querySelector(`tr[data-player="${PRIMARY}"]`).className, 'mine')
    assert.equal(widget().querySelector('tr[data-player="luck-coin"]').className, 'comparison')
    assert.deepEqual(leaderCells(PRIMARY), ['2', `Double downYour strategy${SHORT[PRIMARY]}`, '+$1.20', '20', '12–8', '$1.68', '8 ($3.28)', '3', 'ahead but not proven yet (needs 30 traded windows)',
      '15 min: holding 4 YES at 41¢ (+$0.20); hour: waiting: decides at 2:50 PM (bet 1)'])
    assert.deepEqual(leaderCells('house-trend'), ['1', `TrendOther${SHORT['house-trend']}`, '+$3.00', '35', '22–13', '$0.00', '1 ($0.41)', '2', 'leading', 'waiting: decides at 2:13 PM (bet 2)'])
    assert.deepEqual(leaderCells('luck-coin'), ['12', `CoinLuck, shown for comparison${SHORT['luck-coin']}`, '+$0.20', '20', '10–10', '$0.00', '1 ($0.41)', '2', 'best luck control', 'traded and flat (−$0.03)'])
    const live = id => leaderCells(id).at(-1)
    assert.equal(live('house-fade'), 'holding 10 NO at 55¢ (no bid to mark it)')
    assert.equal(live('house-p01'), 'skipped: thin book')
    assert.equal(live('house-p02'), 'waiting for the 15-minute call (bet 3)')
    assert.equal(live('house-p03'), 'decided; it fills on the next second')
    assert.equal(live('house-p04'), 'watching for its price until 2:14 PM (bet 1)')
    assert.equal(live('house-p05'), 'holding 20 YES at 45¢ (−$0.10)')
    assert.equal(live('house-p06'), 'sold at its target; may buy back')
    assert.equal(live('house-p07'), 'done: no trade this window (the runner was down for part of this window)')
    assert.equal(live('house-p08'), 'not playing this window')
    assert.equal(leaderCells('house-p05')[5], '$9.00')
    assert.deepEqual([...widget().querySelectorAll(`tr[data-player="${PRIMARY}"] td[data-label]`)].map(cell => cell.dataset.label), COLUMN_LABELS.filter(label => label !== 'Player'),
      'every cell carries its column name for the narrow layout')
    assert.equal(textOf('.kd-cup-board .kd-cup-bar span'), '5 more not shown.')
    await press('Show all 16 players')
    assert.equal(leaderIds().length, 16, 'all players, the luck control in its own place')
    assert.deepEqual(leaderIds().slice(-5), ['luck-coin', 'house-p09', 'house-p10', 'alpha-double-down-safe', 'luck-dice'])
    assert.equal(widget().querySelector('tr.comparison'), null)
    assert.deepEqual(leaderCells('alpha-double-down-safe').slice(0, 2), ['15', `Double down safeYour double-down${SHORT['alpha-double-down-safe']}`])
    await press('Show the top 10')
    assert.equal(leaderIds().length, 12)
    assert.equal(textOf('.kd-cup-board > .kd-cup-fine'), 'Ranked by net per contract per window, after fees. Your strategy is pinned first; the best luck control is always shown.')
  } finally {
    await desk.close()
  }
})

test('leaderboard: every column sorts, the first press in its natural order and the second reversed; your strategy stays first', async () => {
  const desk = await openDesk({ '/cup': () => boardBody(), '/cup/now': (_path, _opts, at) => nowBody(at), '/cup/rules': rulesBody() })
  const expected = {
    Rank: ['house-trend', 'ascending'],
    Player: ['luck-coin', 'ascending'],
    'Net $': ['house-trend', 'descending'],
    'Windows traded': ['house-p10', 'descending'],
    'Wins–losses': ['luck-dice', 'descending'],
    'At risk now': ['house-p05', 'descending'],
    'Biggest stake': ['alpha-double-down-safe', 'descending'],
    'Longest losing run': ['house-p09', 'descending'],
    Status: ['house-trend', 'ascending'],
    'This window': ['house-fade', 'ascending'],
  }
  try {
    for (const [label, [first, order]] of Object.entries(expected)) {
      await press(`Sort by ${label}`)
      assert.equal(leaderIds()[0], PRIMARY, `${label}: your strategy is pinned`)
      assert.equal(leaderIds()[1], first, `${label}: the first row after yours`)
      const sorted = widget().querySelector('.kd-cup-board th:not([aria-sort="none"])')
      assert.equal(sorted.getAttribute('aria-sort'), order, `${label}: aria-sort`)
      assert.equal(sorted.querySelector('button').getAttribute('aria-label'), `Sort by ${label}`)
    }
    await press('Sort by This window')
    assert.equal(widget().querySelector('.kd-cup-board th[aria-sort="descending"] button').getAttribute('aria-label'), 'Sort by This window')
    assert.equal(leaderIds()[1], 'house-p08', 'reversed: players not in this window first')
  } finally {
    await desk.close()
  }
})

// ---- a player and a window -------------------------------------------------------------------------------------------

function strategyBody() {
  const line = (k, family, extra) => ({ window: `${family}-${k}`, family, n: k + 1, opens_ms: PAST(k), closes_ms: PAST(k + 1), net_cc: null, bet: null, result: null, void: null, skip_reason: null, next_bet: null, at_cap: null, ...extra })
  return {
    id: PRIMARY,
    says: SAYS[PRIMARY],
    rule: { id: PRIMARY },
    windows: [
      line(0, 'm15', { net_cc: 5200, bet: 1, result: 'won', next_bet: 1, at_cap: false }),
      line(1, 'm15', { net_cc: -4300, bet: 1, result: 'lost', next_bet: 2, at_cap: false }),
      line(2, 'm15', { net_cc: 0, result: 'did not trade', skip_reason: 'thin book', next_bet: 2, at_cap: false }),
      { ...line(0, 'hourly', { result: 'void', void: 'feed outage' }), closes_ms: PAST(4) },
      line(3, 'm15', { net_cc: -9000, bet: 2, result: 'lost', next_bet: 4, at_cap: true }),
    ],
    ladder_path: [1, 1, 2],
  }
}

function windowBody() {
  return {
    summary: {
      id: 'm15-0', family: 'm15', n: 1, opens_ms: PAST(0), closes_ms: PAST(1),
      legs: [
        { ticker: 'KXBTC15M-26DEC031315-T93250', role: 'above', line: '93250.5', cap: null },
        { ticker: 'KXBTC15M-26DEC031315-B93250', role: 'range', line: '93200', cap: '93299.99' },
      ],
      closed: true,
      settles: { 'KXBTC15M-26DEC031315-T93250': 'yes' },
      void: null,
      nets_cc: { 'luck-coin': -1300, [PRIMARY]: 5200, 'house-trend': null },
      file: null,
    },
    events: [
      { kind: 'window_open', window: 'm15-0', ts_ms: PAST(0) },
      { kind: 'fill', window: 'm15-0', strategy: PRIMARY, action: 'buy', side: 'yes', contracts: 1, price: '0.4100', why: 'entry', ts_ms: PAST(0) + 10 * MINUTE },
      { kind: 'settle', window: 'm15-0', ticker: 'KXBTC15M-26DEC031315-T93250', result: 'yes', ts_ms: PAST(1) + 2000 },
    ],
  }
}

test('player detail: Open <player> shows the rule, every standings column by name, the stake ladder and its windows; a window opens and Back returns each step', async () => {
  let failPlayer = true
  const desk = await openDesk({
    '/cup': () => boardBody(),
    '/cup/now': (_path, _opts, at) => nowBody(at),
    '/cup/rules': rulesBody(),
    '/cup/strategy': path => {
      assert.equal(path, `/cup/strategy?id=${PRIMARY}`)
      if (failPlayer) throw refused(500, "The cup's files could not be read: events.jsonl is locked")
      return strategyBody()
    },
    '/cup/window': path => {
      assert.equal(path, '/cup/window?id=m15-0')
      return windowBody()
    },
  })
  try {
    await press('Open Double down')
    assert.equal(textOf('[data-player-detail] h3'), 'Double downYour strategy')
    assert.equal(textOf('[data-player-detail] > p'), SAYS[PRIMARY])
    assert.ok(has("Could not read Double down's windows: The cup's files could not be read: events.jsonl is locked"))
    failPlayer = false
    await press('Read Double down again')
    const facts = Object.fromEntries([...widget().querySelectorAll('.kd-cup-facts div')].map(node => [node.querySelector('dt').textContent, node.querySelector('dd').textContent]))
    assert.deepEqual(facts, {
      'Rank (by net per contract per window)': '2',
      Status: 'ahead but not proven yet (needs 30 traded windows)',
      Plays: '15-minute and hourly windows',
      'Luck control': 'no',
      Traded: 'traded',
      'Windows counted': '41',
      'Windows traded': '20',
      Wins: '12',
      Losses: '8',
      'Windows skipped': '1',
      'Why it skipped': 'thin book ×1',
      'Net after fees': '+$1.20',
      'Net per contract per window': '1.50¢',
      'Fees paid': '$0.31',
      'Biggest bet (contracts)': '8',
      'Biggest bet (dollars)': '$3.28',
      'Longest losing run': '3',
    })
    assert.equal(textOf('[data-player-detail] .kd-cup-fine'), 'Bets in order: 1, 1, 2 contracts.')
    const ladder = [...widget().querySelectorAll('[aria-label="Stake ladder"] tbody tr')].map(row => [...row.querySelectorAll('td')].map(cell => cell.textContent))
    assert.deepEqual(ladder, [
      ['15-minute window, 1:00 PM to 1:15 PM', '1', 'won', '+$0.52', '1'],
      ['15-minute window, 1:15 PM to 1:30 PM', '1', 'lost', '−$0.43', '2'],
      ['15-minute window, 1:30 PM to 1:45 PM', '—', 'did not trade: thin book', '$0.00', '2'],
      ['hourly window, 1:00 PM to 2:00 PM', '—', 'void: feed outage', '—', '—'],
      ['15-minute window, 1:45 PM to 2:00 PM', '2', 'lost', '−$0.90', '4 (at the cap)'],
    ])
    await press('Open the 15-minute window, 1:00 PM to 1:15 PM')
    assert.equal(textOf('[data-window-detail] h3'), '15-minute window, 1:00 PM to 1:15 PM: settled')
    assert.deepEqual([...widget().querySelectorAll('[aria-label="Markets in this window"] tbody tr')].map(row => [...row.querySelectorAll('td')].map(cell => cell.textContent)), [
      ['KXBTC15M-26DEC031315-T93250', 'above', '$93,250.50', 'YES'],
      ['KXBTC15M-26DEC031315-B93250', 'range', '$93,200.00 to $93,299.99', 'not settled yet'],
    ])
    assert.deepEqual(texts('.kd-cup-nets li'), ['Double down: +$0.52', 'Coin: −$0.13', 'Trend: waiting on the result'])
    assert.equal(textOf('[data-window-detail] summary'), 'Every event in this window (3)')
    assert.deepEqual(texts('.kd-cup-events li'), ['1:00 PM window opened', '1:10 PM filled Double down: buy YES 1 at 41¢ (entry)', '1:15:02 PM settled KXBTC15M-26DEC031315-T93250 (yes)'])
    await press('Back to Double down')
    assert.ok(widget().querySelector('[data-player-detail]'), 'back to the player it came from')
    await press('Back to leaderboard')
    assert.equal(leaderIds()[0], PRIMARY)
  } finally {
    await desk.close()
  }
})

test('windows tab: every counted window newest first with its state; a window opens and Back to leaderboard returns; a failed window read can be read again', async () => {
  let fail = true
  const desk = await openDesk({
    '/cup': () => boardBody(),
    '/cup/now': (_path, _opts, at) => nowBody(at),
    '/cup/rules': rulesBody(),
    '/cup/window': () => {
      if (fail) throw refused(404, 'No window m15-a in this cup.')
      return windowBody()
    },
  })
  try {
    assert.equal(named('Leaderboard').getAttribute('aria-selected'), 'true')
    await press('Sort by Status')
    await press('Windows')
    assert.equal(named('Windows').getAttribute('aria-selected'), 'true')
    assert.deepEqual(texts('.kd-cup-windows li'), [
      '15-minute window, 1:15 PM to 1:30 PMclosed, being scored',
      'hourly window, 1:00 PM to 2:00 PMvoid: feed outage',
      '15-minute window, 1:00 PM to 1:15 PMscored, window 1',
    ])
    await press('Open the 15-minute window, 1:00 PM to 1:15 PM')
    assert.ok(has('Could not read this window: No window m15-a in this cup.'))
    fail = false
    await press('Read this window again')
    assert.equal(textOf('[data-window-detail] h3'), '15-minute window, 1:00 PM to 1:15 PM: settled')
    await press('Back to leaderboard')
    assert.equal(named('Windows').getAttribute('aria-selected'), 'true', 'Back returns to the tab it left')
    await press('Leaderboard')
    assert.equal(widget().querySelector('.kd-cup-board th[aria-sort="ascending"] button').getAttribute('aria-label'), 'Sort by Status', 'and keeps the sort')
  } finally {
    await desk.close()
  }
})

// ---- finished ----------------------------------------------------------------------------------------------------------

function finishedBoard(verdict, coinPer) {
  const rows = leaderRowsFixture().filter(row => ['house-trend', PRIMARY, 'alpha-double-down-safe', 'luck-coin'].includes(row.id))
  const coin = rows.find(row => row.id === 'luck-coin')
  coin.net_per_contract_cc = coinPer
  rows.slice().sort((a, b) => b.net_cc - a.net_cc).forEach((row, index) => { row.rank = index + 1 })
  return boardBody({ cup: { status: 'finished', scored: 100, in_flight: 0 }, verdict, tables: { combined: rows, m15: [], hourly: [] } })
}

const FINISHED_CASES = [
  ['a proven leader', { state: 'leader', leader: 'house-trend', text: 'house-trend leads: it beat the best control, luck-coin, by 3.00¢ a contract' }, 100,
    'Trend won with +$3.00 over 100 windows, 3.00¢ a contract per window more than the best luck control, Coin (+$0.20). The standings\' luck test says this lead is real: house-trend leads: it beat the best control, luck-coin, by 3.00¢ a contract. Your double-down strategies: Double down +$1.20 (rank 2 of 4, ahead but not proven yet (needs 30 traded windows)); Double down safe −$0.40 (rank 4 of 4, behind).'],
  ['a first place luck may explain', { state: 'no_winner', leader: null, text: 'no strategy beat the best control by more than luck explains' }, 100,
    'Trend finished first with +$3.00, 3.00¢ a contract per window ahead of the best luck control, Coin (+$0.20). That is not proven: the standings\' luck test does not clear it (no strategy beat the best control by more than luck explains), so it may be luck. Your double-down strategies: Double down +$1.20 (rank 2 of 4, ahead but not proven yet (needs 30 traded windows)); Double down safe −$0.40 (rank 4 of 4, behind).'],
  ['luck on top', { state: 'no_winner', leader: null, text: 'no strategy beat the best control' }, 500,
    'No strategy beat luck: the best luck control, Coin, made 5.00¢ a contract per window (+$0.20), at least as much as the top strategy, Trend (+$3.00). Your double-down strategies: Double down +$1.20 (rank 2 of 4, ahead but not proven yet (needs 30 traded windows)); Double down safe −$0.40 (rank 4 of 4, behind).'],
]

for (const [name, verdict, coinPer, summary] of FINISHED_CASES) {
  test(`finished, ${name}: the heading, the table and a summary the verdict supports`, async () => {
    const desk = await openDesk({
      '/cup': () => finishedBoard(verdict, coinPer),
      '/cup/now': (_path, _opts, at) => nowBody(at, { status: 'finished', scored: 100, in_flight: 0, windows: [] }),
      '/cup/rules': rulesBody(),
    })
    try {
      assert.equal(textOf('.kd-cup-finished .kd-cup-clock'), 'Contest finished: 100 windows')
      assert.equal(textOf('.kd-cup-summary'), summary)
      assert.equal(named('Pause'), undefined, 'nothing to pause')
      assert.equal(texts('.kd-cup-board thead th').at(-1), 'Status', 'no live column once it is over')
      assert.deepEqual(leaderIds(), [PRIMARY, 'house-trend', 'luck-coin', 'alpha-double-down-safe'])
    } finally {
      await desk.close()
    }
  })
}

// ---- failed reads ------------------------------------------------------------------------------------------------------

test('failed reads: a first failure is one red sentence with Try again; a later one keeps the numbers dimmed with their age; never blank', async () => {
  let boardAnswer = null
  let boardFails = true
  let nowFails = false
  const desk = await openDesk({
    '/cup': () => {
      if (boardAnswer) return boardAnswer.promise
      if (boardFails) throw refused(500, "The cup's files could not be read: standings.json is not readable JSON")
      return boardBody()
    },
    '/cup/now': (_path, _opts, at) => {
      if (nowFails) throw new Error('fetch failed')
      return nowBody(at)
    },
    '/cup/rules': rulesBody(),
  })
  try {
    assert.deepEqual(paragraphs().slice(0, 1), ["Could not read the contest: The cup's files could not be read: standings.json is not readable JSON"])
    assert.equal(widget().querySelector('p').className, 'kd-cup-red')
    boardFails = false
    let release
    boardAnswer = { promise: new Promise(resolve => { release = resolve }) }
    await press('Try again')
    assert.equal(paragraphs()[0], 'Reading the contest…', 'while the read is out the widget says so')
    boardAnswer = null
    await within(() => { release(boardBody()) })
    assert.equal(leaderIds()[0], PRIMARY)
    nowFails = true
    await desk.advance(2)
    assert.ok(has('Could not read what the runner is doing: fetch failed. The live numbers are from 2 s ago.'))
    assert.ok(widget().querySelector('.kd-cup-running > .kd-cup-dim .kd-cup-clocks'), 'the last countdown is dimmed, not dropped')
    nowFails = false
    boardFails = true
    await desk.advance(28)
    assert.ok(has("Could not read the standings: The cup's files could not be read: standings.json is not readable JSON. The table below is from 30 s ago."))
    assert.equal(widget().querySelector('.kd-cup-board').className, 'kd-cup-board kd-cup-dim')
    assert.equal(leaderIds()[0], PRIMARY, 'the last table stays')
    boardFails = false
    await desk.advance(30)
    assert.equal(widget().querySelector('.kd-cup-board').className, 'kd-cup-board', 'a good read clears it')
    assert.equal(widget().querySelector('.kd-cup-errors'), null)
  } finally {
    await desk.close()
  }
})

// ---- every control -----------------------------------------------------------------------------------------------------

// The Contest's buttons by accessible name, for Playwright. Names in <> stand for a player or a window.
const CONTROLS = [
  'Back to <player>',
  '<player row>',
  'Back to leaderboard',
  'Cancel',
  'Leaderboard',
  'Open <player>',
  'Open the <window>',
  'Pause',
  'Read <player> again',
  'Read this window again',
  'Resume',
  'Show all <N> players',
  'Show the top <N>',
  ...COLUMN_LABELS.map(label => `Sort by ${label}`),
  'Start contest',
  'Try again',
  'Windows',
  'Yes, start the contest',
].sort()

test('every control the Contest drew was pressed in this file, and the list is the one Playwright drives', () => {
  assert.deepEqual([...SEEN].filter(name => !PRESSED.has(name)).sort(), [], 'a control was drawn but never pressed')
  assert.deepEqual([...SEEN].sort(), CONTROLS)
})
