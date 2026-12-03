// The canvas's React-free parts, read straight from src: the widget registry, the saved layout, the store's three
// timers and owner switch, the LIVE chip's words, the order-book ladder, tenth-of-a-cent prices and the strike
// window. The shipped bundle is driven through Desktop React in mount.test.mjs. Tests named P<n> answer that finding
// of the pane review (REVIEW-pane-1.md); F names the backend contract change of milestone 2.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRegistry } from '../src/registry.mjs'
import {
  FIRST_DEFAULTS, LAYOUT_KEY, MAX_ROWS, MIN_ROWS, ROW_GAP_PX, ROW_PX, addWidget, arrange, cleanLayout, closeWidget, defaultLayout, moveWidget,
  nudgeWidget, readLayout, resizeWidget, rowsFor, rowsHeight, sizeOf, sizeWords, stepSize, toggleExpand, writeLayout,
} from '../src/layout.mjs'
import {
  booksAsked, createDesk, flashClass, knownMarket, staleBookReason, liveChanges, liveQuery, liveRestarted, liveStatus, marketQuote, mergeTail, selectedMarket,
  selectedTicker, tickerName,
} from '../src/store.mjs'
import { deciCents, ladder, levelLimitCents, openingTicker, priceText, quotePrice, quoteWord, strikeWindow } from '../src/format.mjs'
import { askFor } from '../src/pane.mjs'
import { CANVAS_CSS } from '../src/canvas-css.mjs'
import { DESK_CSS } from '../src/desk-theme.mjs'

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..', 'src')

const noop = () => null

function widget(id, extra = {}) {
  return { id, title: id.toUpperCase(), defaultOn: false, span: 6, dock: null, render: noop, ...extra }
}

// The nine widgets the desk ships, in their load order (build.mjs ORDER); mount.test.mjs checks the real registry
// against this list.
const DESK = [
  widget('market', { defaultOn: true, span: 6 }),
  widget('orderbook', { defaultOn: true, span: 3 }),
  widget('review', { defaultOn: true, span: 3 }),
  widget('watchlist', { defaultOn: true, span: 3 }),
  widget('ticket', { defaultOn: true, span: 4, dock: 'right' }),
  widget('portfolio', { defaultOn: true, span: 9 }),
  widget('research', { span: 12 }),
  widget('opening', { span: 12 }),
  widget('realticket', { span: 6 }),
]

const PORTFOLIO_EMPTY = {
  mode: 'paper', source: 'paper', as_of_ms: 0,
  summary: { value_cents: 10000, cash_cents: 10000, positions_value_cents: 0, reserved_cents: 0, change_today_cents: null, change_today_pct: null, unrealized_cents: 0, unrealized_pct: null, realized_cents: 0, fees_paid_cents: 0 },
  positions: [], orders: [], history: [], notes: [],
}

function memoryStorage(seed = {}) {
  const data = new Map(Object.entries(seed))
  return {
    data,
    get: (key, fallback) => (data.has(key) ? structuredClone(data.get(key)) : fallback),
    set: (key, value) => { data.set(key, structuredClone(value)) },
  }
}

// ---- registry ----------------------------------------------------------------------------------------------

test('the registry keeps widgets in load order, frozen, and finds them by id', () => {
  const registry = createRegistry()
  const first = registry.register({ id: 'market', title: '  Market ', defaultOn: true, span: 8, dock: null, render: noop })
  registry.register({ id: 'order-book_2', title: 'Order book', defaultOn: 'yes', span: '4', render: noop })
  assert.deepEqual(registry.list().map(item => [item.id, item.title, item.defaultOn, item.span, item.dock]), [
    ['market', 'Market', true, 8, null],
    ['order-book_2', 'Order book', false, 4, null],
  ])
  assert.equal(Object.isFrozen(first), true)
  assert.equal(registry.byId('order-book_2').title, 'Order book')
  assert.equal(registry.byId('nope'), null)
  registry.list().pop()
  assert.equal(registry.list().length, 2, 'list() hands out a copy')
})

test('the registry refuses a widget that breaks the contract, in words that name the field', () => {
  const registry = createRegistry()
  registry.register(widget('market'))
  const refused = (item, message) => assert.throws(() => registry.register(item), error => error.message === message)
  refused(widget('Market'), 'widget id must be a lowercase word, got "Market"')
  refused({ ...widget('x'), id: undefined }, 'widget id must be a lowercase word, got undefined')
  refused(widget('market'), 'widget market is registered twice')
  refused(widget('blank', { title: '   ' }), 'widget blank has no title')
  refused(widget('norender', { render: null }), 'widget norender has no render component')
  refused(widget('left', { dock: 'left' }), 'widget left: dock is \'right\' or null, got "left"')
  refused(widget('wide', { span: 13 }), 'widget wide: span is 1 to 12 columns, got 13')
  refused(widget('none', { span: 0 }), 'widget none: span is 1 to 12 columns, got 0')
  refused(widget('half', { span: 1.5 }), 'widget half: span is 1 to 12 columns, got 1.5')
  assert.deepEqual(registry.list().map(item => item.id), ['market'], 'a refused widget is not half-registered')
})

test('K: a widget may declare the span it can be resized between; none declared is 1 to 12', () => {
  const registry = createRegistry()
  const plain = registry.register(widget('plain'))
  const bounded = registry.register(widget('bounded', { span: 6, minSpan: 3, maxSpan: 8 }))
  assert.deepEqual([plain.minSpan, plain.maxSpan, bounded.minSpan, bounded.maxSpan], [1, 12, 3, 8])
  const message = item => `widget ${item.id}: minSpan <= span <= maxSpan, each 1 to 12 columns, got ${JSON.stringify({ minSpan: item.minSpan, span: item.span, maxSpan: item.maxSpan })}`
  for (const item of [widget('low', { span: 2, minSpan: 3 }), widget('high', { span: 10, maxSpan: 8 }), widget('zero', { minSpan: 0 }), widget('big', { maxSpan: 13 })]) {
    assert.throws(() => registry.register(item), error => error.message === message(item))
  }
})

// ---- layout ------------------------------------------------------------------------------------------------

// Every canvas widget of DESK in load order: what a layout written by this build knows.
const KNOWN = ['market', 'orderbook', 'review', 'watchlist', 'portfolio', 'research', 'opening', 'realticket']

test('the default layout is the default-on canvas widgets in load order; the docked ticket is never in it', () => {
  assert.deepEqual(defaultLayout(DESK), { v: 1, order: ['market', 'orderbook', 'review', 'watchlist', 'portfolio'], expanded: null, known: KNOWN })
  const split = arrange(DESK, defaultLayout(DESK))
  assert.deepEqual(split.canvas.map(item => item.id), ['market', 'orderbook', 'review', 'watchlist', 'portfolio'])
  assert.deepEqual(split.dock.map(item => item.id), ['ticket'])
  assert.deepEqual(split.closed.map(item => item.id), ['research', 'opening', 'realticket'])
  assert.deepEqual(arrange(DESK, { v: 1, order: [], expanded: null }).dock.map(item => item.id), ['ticket'], 'closing every canvas widget leaves the ticket')
  assert.deepEqual(cleanLayout({ v: 1, order: ['ticket', 'market'], expanded: 'ticket', known: KNOWN }, DESK), { v: 1, order: ['market'], expanded: null, known: KNOWN }, 'a saved layout cannot put the ticket on the canvas')
})

test('a layout is saved under its versioned key and the same layout comes back on the next read', () => {
  assert.equal(LAYOUT_KEY, 'layout.v1')
  const storage = memoryStorage()
  assert.deepEqual(readLayout(storage, DESK), defaultLayout(DESK), 'nothing saved yet: the default')
  let layout = defaultLayout(DESK)
  layout = closeWidget(layout, 'orderbook')
  layout = addWidget(layout, 'research')
  layout = moveWidget(layout, 'research', 'market')
  layout = toggleExpand(layout, 'portfolio')
  writeLayout(storage, layout)
  assert.deepEqual([...storage.data.keys()], ['layout.v1'])
  assert.deepEqual(storage.data.get('layout.v1'), { v: 1, order: ['research', 'market', 'review', 'watchlist', 'portfolio'], expanded: 'portfolio', known: KNOWN })
  assert.deepEqual(readLayout(storage, DESK), { v: 1, order: ['research', 'market', 'review', 'watchlist', 'portfolio'], expanded: 'portfolio', known: KNOWN })
  assert.deepEqual(readLayout(null, DESK), defaultLayout(DESK), 'no storage: the default every time')
})

test('a saved layout from another version, or naming widgets this build lacks, is cleaned or replaced', () => {
  assert.deepEqual(readLayout(memoryStorage({ 'layout.v1': { v: 2, order: ['research'], expanded: null } }), DESK), defaultLayout(DESK))
  assert.deepEqual(readLayout(memoryStorage({ 'layout.v1': 'garbage' }), DESK), defaultLayout(DESK))
  assert.deepEqual(readLayout(memoryStorage({ 'layout.v1': { v: 1, order: 'market', expanded: null } }), DESK), defaultLayout(DESK))
  assert.deepEqual(
    cleanLayout({ v: 1, order: ['gone', 'opening', 'market', 'opening'], expanded: 'gone', known: [...KNOWN, 'gone'] }, DESK),
    { v: 1, order: ['opening', 'market'], expanded: null, known: [...KNOWN, 'gone'] },
    'an id this build lacks leaves the order but stays known',
  )
  assert.deepEqual(cleanLayout({ v: 1, order: [], expanded: null, known: KNOWN }, DESK), { v: 1, order: [], expanded: null, known: KNOWN }, 'every widget closed is a real layout')
})

test('a layout saved with the old paperbook id opens the Portfolio in its place, the rail joined just before it', () => {
  assert.deepEqual(
    cleanLayout({ v: 1, order: ['market', 'paperbook', 'research'], expanded: 'paperbook', sizes: { paperbook: { w: 8, h: 4 } } }, DESK),
    { v: 1, order: ['market', 'watchlist', 'portfolio', 'research'], expanded: 'portfolio', sizes: { portfolio: { w: 8, h: 4 } }, known: ['market', 'watchlist', 'portfolio', 'research', 'orderbook', 'review', 'opening', 'realticket'] },
  )
  assert.deepEqual(
    cleanLayout({ v: 1, order: ['watchlist', 'paperbook'], expanded: null }, DESK),
    { v: 1, order: ['watchlist', 'portfolio'], expanded: null, known: ['watchlist', 'portfolio', 'market', 'orderbook', 'review', 'research', 'opening', 'realticket'] },
    'a layout that already holds the rail keeps it where it was',
  )
  assert.deepEqual(
    cleanLayout({ v: 1, order: ['paperbook', 'portfolio'], expanded: null }, DESK),
    { v: 1, order: ['watchlist', 'portfolio'], expanded: null, known: ['watchlist', 'portfolio', 'market', 'orderbook', 'review', 'research', 'opening', 'realticket'] },
    'the old and new ids together are one Portfolio',
  )
})

test('known: a default-on widget a saved layout has not seen joins it once at the end; one it has seen and lacks stays closed', () => {
  assert.deepEqual(
    cleanLayout({ v: 1, order: ['review', 'market'], expanded: null }, DESK),
    { v: 1, order: ['review', 'market', 'watchlist'], expanded: null, known: ['review', 'market', 'orderbook', 'portfolio', 'watchlist', 'research', 'opening', 'realticket'] },
    'an old layout with no record has seen its own widgets and the first four defaults: the Paper book it closed is the Portfolio, still closed; the rail is new',
  )
  assert.deepEqual(cleanLayout({ v: 1, order: [], expanded: null }, DESK).order, ['watchlist'], 'an old layout with every widget closed gains only what is new')
  const once = cleanLayout({ v: 1, order: ['market'], expanded: null }, DESK)
  assert.deepEqual(once.order, ['market', 'watchlist'])
  assert.deepEqual(cleanLayout(once, DESK), once, 'read again, nothing more joins')
  const closed = closeWidget(once, 'watchlist')
  assert.deepEqual(cleanLayout(closed, DESK), { v: 1, order: ['market'], expanded: null, known: once.known }, 'closed after it joined, it stays closed')
  const newer = [...DESK, widget('scanner', { defaultOn: true, span: 4 }), widget('notes', { span: 4 })]
  assert.deepEqual(
    cleanLayout(closed, newer),
    { v: 1, order: ['market', 'scanner'], expanded: null, known: [...once.known, 'scanner', 'notes'] },
    'a later build\'s default-on widget joins; its default-off one only becomes known',
  )
  assert.deepEqual(cleanLayout({ v: 1, order: ['market'], expanded: null, known: ['market', 'paperbook'] }, DESK).order, ['market', 'orderbook', 'review', 'watchlist'],
    'a recorded known list is read as written, its old ids renamed: a known Paper book is a known Portfolio')
})

test('reset, move, nudge, close, add and expand each change exactly what they name', () => {
  const start = { v: 1, order: ['a', 'b', 'c', 'd'], expanded: 'c' }
  assert.deepEqual(moveWidget(start, 'd', 'b').order, ['a', 'd', 'b', 'c'])
  assert.deepEqual(moveWidget(start, 'a', 'c').order, ['b', 'c', 'a', 'd'])
  assert.equal(moveWidget(start, 'a', 'a'), start)
  assert.equal(moveWidget(start, 'zz', 'a'), start)
  assert.deepEqual(nudgeWidget(start, 'b', 1).order, ['a', 'c', 'b', 'd'])
  assert.deepEqual(nudgeWidget(start, 'b', -1).order, ['b', 'a', 'c', 'd'])
  assert.equal(nudgeWidget(start, 'a', -1), start, 'the first widget does not move earlier')
  assert.equal(nudgeWidget(start, 'd', 1), start, 'the last widget does not move later')
  assert.deepEqual(closeWidget(start, 'c'), { v: 1, order: ['a', 'b', 'd'], expanded: null })
  assert.deepEqual(closeWidget(start, 'a'), { v: 1, order: ['b', 'c', 'd'], expanded: 'c' })
  assert.deepEqual(addWidget(closeWidget(start, 'a'), 'a').order, ['b', 'c', 'd', 'a'])
  assert.equal(addWidget(start, 'a'), start)
  assert.equal(toggleExpand(start, 'c').expanded, null)
  assert.equal(toggleExpand(start, 'a').expanded, 'a')
  const storage = memoryStorage()
  writeLayout(storage, start)
  writeLayout(storage, defaultLayout(DESK))
  assert.deepEqual(readLayout(storage, DESK), { v: 1, order: ['market', 'orderbook', 'review', 'watchlist', 'portfolio'], expanded: null, known: KNOWN })
})

// A later build: one new default-on widget and one new widget that is off by default.
const LATER = [...DESK, widget('contest', { defaultOn: true, span: 12 }), widget('notes', { span: 6 })]

test('a default-on widget the saved layout has never seen is added once at the end and recorded in known', () => {
  const saved = { v: 1, order: ['review', 'market'], expanded: null, known: KNOWN }
  const opened = cleanLayout(saved, LATER)
  assert.deepEqual(opened, { v: 1, order: ['review', 'market', 'contest'], expanded: null, known: [...KNOWN, 'contest', 'notes'] })
  assert.deepEqual(cleanLayout(opened, LATER), opened, 'read again: added once, never twice')
  assert.deepEqual(arrange(LATER, opened).closed.map(item => item.id), ['orderbook', 'watchlist', 'portfolio', 'research', 'opening', 'realticket', 'notes'],
    'a widget off by default is recorded as seen and stays closed')
})

test('a new widget the person closed stays closed on every later read', () => {
  const closed = closeWidget(cleanLayout({ v: 1, order: ['market'], expanded: null, known: KNOWN }, LATER), 'contest')
  assert.deepEqual(closed.order, ['market'])
  const storage = memoryStorage()
  writeLayout(storage, closed)
  assert.deepEqual(readLayout(storage, LATER), { v: 1, order: ['market'], expanded: null, known: [...KNOWN, 'contest', 'notes'] })
  assert.deepEqual(readLayout(storage, LATER), readLayout(storage, LATER))
})

test('an old saved layout without known knows its own widgets and the four first defaults, so only new ones open', () => {
  assert.deepEqual(FIRST_DEFAULTS, ['market', 'orderbook', 'review', 'paperbook'])
  const old = { v: 1, order: ['market', 'research', 'paperbook'], expanded: 'research' }
  assert.deepEqual(readLayout(memoryStorage({ 'layout.v1': old }), LATER), {
    v: 1, order: ['market', 'research', 'watchlist', 'portfolio', 'contest'], expanded: 'research',
    known: ['market', 'research', 'watchlist', 'portfolio', 'orderbook', 'review', 'opening', 'realticket', 'contest', 'notes'],
  }, 'the Paper book is the Portfolio with the rail before it; the closed Order book and Market review stay closed; the new Contest opens; Opening limits and Real ticket stay off')
  assert.deepEqual(cleanLayout({ v: 1, order: [], expanded: null }, LATER).order, ['watchlist', 'contest'], 'every first widget closed: only the new ones open')
})

test('the default layout knows every canvas widget of its build, so a reset never reopens anything later', () => {
  assert.deepEqual(defaultLayout(LATER), { v: 1, order: ['market', 'orderbook', 'review', 'watchlist', 'portfolio', 'contest'], expanded: null, known: [...KNOWN, 'contest', 'notes'] })
  assert.deepEqual(cleanLayout(closeWidget(defaultLayout(LATER), 'contest'), LATER).order, ['market', 'orderbook', 'review', 'watchlist', 'portfolio'])
})

const MARKET ={ ...DESK[0], minSpan: 3, maxSpan: 12 }

test('K: a resize is clamped to the widget\'s span limits and the grid\'s rows, and back to the default it is no size at all', () => {
  const start = defaultLayout(DESK)
  assert.deepEqual(sizeOf(start, MARKET), { w: 6, h: null }, 'the declared span, as tall as its content')
  const sized = resizeWidget(start, MARKET, { w: 4, h: 3 })
  assert.deepEqual(sized.sizes, { market: { w: 4, h: 3 } })
  assert.deepEqual(sizeOf(sized, MARKET), { w: 4, h: 3 })
  assert.deepEqual(resizeWidget(start, MARKET, { w: 1, h: 0 }).sizes, { market: { w: 3, h: MIN_ROWS } }, 'never narrower than minSpan, never under one row')
  assert.deepEqual(resizeWidget(start, MARKET, { w: 40, h: 99 }).sizes, { market: { w: 12, h: MAX_ROWS } }, 'never past the grid')
  assert.equal(resizeWidget(sized, MARKET, { w: 6, h: null }).sizes, undefined, 'the default size again keeps nothing')
  assert.equal(rowsHeight(3), 3 * ROW_PX + 2 * ROW_GAP_PX)
  assert.equal(rowsFor(0), 1)
  assert.equal(rowsFor(rowsHeight(4)), 4)
  assert.equal(sizeWords('Market', { w: 2, h: 1 }), 'Market is now 2 wide, 1 tall')
  assert.equal(sizeWords('Market', { w: 6, h: null }), 'Market is now 6 wide, as tall as its content')
})

test('K: the arrow keys on the handle step one column or one row, from the rows a content-tall widget fills now', () => {
  let layout = defaultLayout(DESK)
  layout = stepSize(layout, MARKET, 'ArrowRight')
  assert.deepEqual(sizeOf(layout, MARKET), { w: 7, h: null })
  layout = stepSize(layout, MARKET, 'ArrowLeft')
  layout = stepSize(layout, MARKET, 'ArrowLeft')
  assert.deepEqual(sizeOf(layout, MARKET), { w: 5, h: null })
  layout = stepSize(layout, MARKET, 'ArrowDown', 3)
  assert.deepEqual(sizeOf(layout, MARKET), { w: 5, h: 4 }, 'a widget filling 3 rows grows to 4')
  layout = stepSize(layout, MARKET, 'ArrowUp', 99)
  assert.deepEqual(sizeOf(layout, MARKET), { w: 5, h: 3 }, 'a sized widget steps from its own rows, not the measured ones')
  for (let step = 0; step < 20; step += 1) layout = stepSize(layout, MARKET, 'ArrowLeft')
  assert.equal(sizeOf(layout, MARKET).w, 3, 'clamped at minSpan')
  assert.equal(stepSize(layout, MARKET, 'Enter'), layout)
})

test('K: sizes are saved with the positions, cleaned on read, and Reset layout clears them', () => {
  const storage = memoryStorage()
  let layout = resizeWidget(moveWidget(defaultLayout(DESK), 'review', 'market'), DESK[0], { w: 8, h: 2 })
  writeLayout(storage, layout)
  assert.deepEqual(storage.data.get('layout.v1'), { v: 1, order: ['review', 'market', 'orderbook', 'watchlist', 'portfolio'], expanded: null, known: KNOWN, sizes: { market: { w: 8, h: 2 } } })
  assert.deepEqual(readLayout(storage, DESK), layout)
  const dirty = { v: 1, order: ['market'], expanded: null, known: KNOWN, sizes: { market: { w: 30, h: 2 }, ticket: { w: 4, h: 2 }, gone: { w: 2, h: 2 }, review: { w: 'x' }, orderbook: { w: 3, h: 1.5 } } }
  assert.deepEqual(cleanLayout(dirty, DESK).sizes, { market: { w: 12, h: 2 } }, 'a docked, unknown or malformed size is dropped; a too-wide one is clamped')
  assert.deepEqual(cleanLayout({ ...dirty, sizes: 'nope' }, DESK), { v: 1, order: ['market'], expanded: null, known: KNOWN })
  layout = defaultLayout(DESK)
  writeLayout(storage, layout)
  assert.deepEqual(readLayout(storage, DESK), { v: 1, order: ['market', 'orderbook', 'review', 'watchlist', 'portfolio'], expanded: null, known: KNOWN }, 'the default has no sizes')
})

// ---- the store's timers --------------------------------------------------------------------------------------

const SERVER_MS = Date.UTC(2026, 11, 3, 15, 30, 41)

function liveAnswer(extra = {}) {
  return {
    seq: 5,
    owner: 'owner-a',
    server_ms: SERVER_MS,
    feed: { running: true, kalshi: { ok: true, age_ms: 400 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } },
    spot: { price: 53056.1 },
    spot_tail: [[SERVER_MS - 1000, 53050], [SERVER_MS, 53056.1]],
    markets: {},
    book: null,
    ...extra,
  }
}

const READ_AT = '2026-12-03T15:30:00+00:00'

// A snapshot that was read (it has a snapshot_time); `extra` overrides any field.
function shotOf(extra = {}) {
  return { snapshot_time: READ_AT, owner: 'owner-a', poll_seconds: null, poll_default_seconds: 15, ...extra }
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

// The store against fake doors: every read and write is logged ("POST /paper" for a write), each timer is a record
// the test fires by hand, and the /live give-up timer (`later`) is one too, so nothing waits on the wall clock.
function harness({
  shot = shotOf(),
  live = () => liveAnswer(),
  list = () => ({ open: [{ ticker: 'T-1' }, { ticker: 'T-2' }], settled: [] }),
  history = () => ({ bars: [], rows: [] }),
  storage = null,
} = {}) {
  const world = { visible: true, clock: 1000, shot, live, list, history, load: null, write: () => ({ placement: { id: 'paper-1' } }), portfolio: () => PORTFOLIO_EMPTY }
  const calls = []
  // /portfolio rides every snapshot read and write; it is logged apart so the read-order checks stay about the feed
  const portfolioReads = []
  const timers = []
  const laters = []
  const desk = createDesk({
    rest: async (path, opts) => {
      if (opts && opts.method) {
        calls.push(`${opts.method} ${path}`)
        return world.write(path, opts.body)
      }
      if (path === '/portfolio') {
        portfolioReads.push(world.clock)
        return world.portfolio(path)
      }
      calls.push(path)
      if (path.startsWith('/live')) return world.live(path)
      if (path.startsWith('/markets/list')) return world.list(path)
      if (path.startsWith('/market/history')) return world.history(path)
      throw new Error(`unexpected path ${path}`)
    },
    load: async () => {
      calls.push('/snapshot')
      return world.load ? world.load() : world.shot
    },
    visible: () => world.visible,
    schedule: (fn, ms) => {
      timers.push({ fn, ms, cleared: false })
      return timers.length
    },
    clear: (id) => { timers[id - 1].cleared = true },
    later: (fn, ms) => {
      laters.push({ fn, ms, cancelled: false })
      return laters.length
    },
    cancel: (id) => { laters[id - 1].cancelled = true },
    now: () => world.clock,
    storage,
    widgets: DESK,
  })
  const settle = async () => {
    for (let round = 0; round < 6; round += 1) await new Promise(resolve => setTimeout(resolve, 0))
  }
  const armed = () => timers.filter(item => !item.cleared)
  return {
    world, calls, portfolioReads, timers, laters, desk, settle, armed,
    live: () => armed().find(item => item.ms === 1000),
    list: () => armed().find(item => item.ms === 30000),
    snapshot: () => armed().find(item => item.ms !== 1000 && item.ms !== 30000),
  }
}

test('a visible pane reads /live now and every second, the markets every 30 s, and the snapshot on the backend default', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  assert.deepEqual(run.calls.slice(0, 3), ['/snapshot', '/live', '/markets/list'])
  assert.deepEqual(run.calls.slice(3), ['/live?ticker=T-1&books=T-1'], 'the list named the opening market: /live asks for it at once, not a second later')
  assert.deepEqual(run.timers.map(item => [item.ms, item.cleared]), [[5000, true], [1000, false], [30000, false], [15000, false]],
    'snapshot 5 s until read, then poll_default_seconds; live 1 s; list 30 s')
  assert.equal(selectedTicker(run.desk.state), 'T-1')
  run.desk.watch('market', ['T-1', 'T-2'])
  run.live().fn()
  await run.settle()
  assert.equal(run.calls.at(-1), '/live?ticker=T-1&tickers=T-2&books=T-1&since_seq=5', 'the selected ticker, the ones on screen, and the last sequence')
  run.desk.arm()
  assert.equal(run.armed().length, 3, 'a second arm adds no timer')
})

test('the bot\'s own poll setting wins over the backend default for the snapshot timer', async () => {
  const run = harness({ shot: shotOf({ poll_seconds: 8 }) })
  run.desk.arm()
  await run.settle()
  assert.deepEqual(run.armed().map(item => item.ms), [1000, 30000, 8000])
})

test('a hidden pane reads nothing; hiding it clears all three timers and a late tick does not read', async () => {
  const run = harness()
  run.world.visible = false
  run.desk.arm()
  await run.settle()
  assert.deepEqual(run.calls, [])
  assert.deepEqual(run.timers, [])
  run.world.visible = true
  run.desk.arm()
  await run.settle()
  assert.equal(run.armed().length, 3)
  const ticks = run.armed().map(item => item.fn)
  run.desk.stop()
  assert.deepEqual(run.armed(), [], 'every timer is cleared')
  const before = run.calls.length
  for (const tick of ticks) tick()
  await run.settle()
  assert.equal(run.calls.length, before, 'a tick that fires after the stop reads nothing, though the pane says visible')
})

test('P1: a failed first snapshot read retries every 5 s until one succeeds, then follows the poll setting', async () => {
  const run = harness()
  let fail = true
  run.world.load = () => {
    if (fail) throw new Error('404: {"detail":"Plugin not found"}')
    return run.world.shot
  }
  run.desk.arm()
  await run.settle()
  assert.equal(run.desk.state.shot.read_error, 'Plugin not found')
  assert.equal(run.snapshot().ms, 5000, 'a desk never read retries in 5 s')
  fail = false
  run.snapshot().fn()
  await run.settle()
  assert.equal(run.desk.state.shot.read_error, undefined)
  assert.equal(run.desk.state.shot.owner, 'owner-a')
  assert.equal(run.snapshot().ms, 15000, 'read: the timer moves to poll_default_seconds')
  fail = true
  run.snapshot().fn()
  await run.settle()
  assert.equal(run.snapshot().ms, 5000, 'a read that fails later drops back to 5 s')
})

test('P2: a slow older snapshot answer never overwrites a newer one, nor switches the owner', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  const slow = deferred()
  const fast = deferred()
  const queue = [slow, fast]
  run.world.load = () => queue.shift().promise
  const first = run.desk.refresh()
  const second = run.desk.refresh()
  fast.resolve(shotOf({ snapshot_label: 'newer' }))
  await second
  slow.resolve(shotOf({ owner: 'owner-old', snapshot_label: 'older' }))
  await first
  await run.settle()
  assert.equal(run.desk.state.shot.snapshot_label, 'newer')
  assert.equal(run.desk.state.shot.owner, 'owner-a')
  assert.equal(run.calls.filter(path => path.startsWith('/markets/list')).length, 1, 'no owner switch re-read the markets')
})

test('a /live answer for another owner re-reads the snapshot and the markets at once and drops the old selection', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  run.desk.selectMarket('T-2')
  await run.settle()
  assert.equal(run.desk.state.selection.ticker, 'T-2')
  run.world.live = () => liveAnswer({ owner: 'owner-b', seq: 1, spot_tail: [[SERVER_MS + 5000, 53060]] })
  run.world.shot = shotOf({ owner: 'owner-b' })
  run.world.list = () => ({ open: [{ ticker: 'B-1' }], settled: [] })
  const before = run.calls.length
  run.live().fn()
  await run.settle()
  assert.deepEqual(run.calls.slice(before, before + 3), ['/live?ticker=T-2&books=T-2&since_seq=5', '/snapshot', '/markets/list'])
  assert.deepEqual(run.calls.slice(before + 3), ['/live?ticker=B-1&books=B-1'], 'the new owner\'s opening market is asked for at once, with no old sequence')
  assert.equal(run.desk.state.shot.owner, 'owner-b')
  assert.equal(run.desk.state.switching, null, 'the snapshot arrived: the desk is no longer switching')
  assert.equal(run.desk.state.selection.ticker, null)
  assert.equal(selectedTicker(run.desk.state), 'B-1')
  assert.deepEqual(run.desk.state.live.spot_tail, [[SERVER_MS + 5000, 53060]], 'nothing of the last bot\'s spot tail is kept')
  const after = run.calls.length
  run.live().fn()
  await run.settle()
  assert.deepEqual(run.calls.slice(after), ['/live?ticker=B-1&books=B-1&since_seq=1'], 'the same owner again reads nothing more, on its own sequence')
})

test('a snapshot that names another owner re-reads the markets without reading the snapshot twice', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  run.world.shot = shotOf({ owner: 'owner-b' })
  run.world.live = () => liveAnswer({ owner: 'owner-b', seq: 1, spot_tail: [[SERVER_MS + 5000, 53060]] })
  const before = run.calls.length
  await run.desk.refresh()
  await run.settle()
  assert.deepEqual(run.calls.slice(before), ['/snapshot', '/markets/list', '/live?ticker=T-1&books=T-1'], 'the snapshot once; then the markets, and /live for the market the new list opens on, with no old sequence')
  assert.deepEqual(run.desk.state.live.spot_tail, [[SERVER_MS + 5000, 53060]], 'nothing of the last bot\'s spot tail is kept')
})

test('I: setMode posts the one mode and re-reads; Live echoes the environment and caps the desk showed; the backend\'s refusal comes back as its sentence, and nothing changes', async () => {
  const live = { available: false, reason: 'Connect your Kalshi account first.', environment: 'demo', order_cap_usd: '5.00', daily_cap_usd: '20.00' }
  const run = harness({ shot: shotOf({ modes: { paper: { available: true, reason: null }, live } }) })
  run.desk.arm()
  await run.settle()
  const bodies = []
  run.world.write = (path, body) => {
    bodies.push(body)
    if (path === '/mode' && body.mode === 'live') throw new Error('409: {"detail":"Connect your Kalshi account first. The desk stays on Paper."}')
    return { mode: body.mode, written: ['kalshi.mode'] }
  }
  const reads = run.calls.filter(path => path === '/snapshot').length
  await assert.rejects(run.desk.setMode('live'), error => error.message.includes('Connect your Kalshi account first. The desk stays on Paper.'))
  assert.equal(run.calls.filter(path => path === '/snapshot').length, reads, 'a refused write re-reads nothing')
  assert.deepEqual(await run.desk.setMode('paper'), { mode: 'paper', written: ['kalshi.mode'] })
  assert.deepEqual(bodies, [{ mode: 'live', environment: 'demo', order_cap_usd: '5.00', daily_cap_usd: '20.00' }, { mode: 'paper' }], 'Live sends back exactly the terms shown; Paper sends the mode alone')
  assert.deepEqual(run.calls.filter(path => path.startsWith('POST')), ['POST /mode', 'POST /mode'])
  assert.equal(run.calls.filter(path => path === '/snapshot').length, reads + 1, 'a saved mode re-reads the desk')
})

test('E: the pane asks for the held markets\' books first, newest first, then the selected market, 8 at most; a stale book says why buying waits', () => {
  const held = Array.from({ length: 9 }, (_, index) => ({ id: `p${index}`, ticker: `H-${index}`, side: 'yes', action: 'buy', status: 'filled', contracts: 1, filled: 1, opened_at: `2026-12-03T15:0${index}:00Z` }))
  const state = { shot: { paper: { placements: [...held, { ...held[2], id: 'again' }] } } }
  assert.deepEqual(booksAsked(state, 'SEL'), ['H-8', 'H-7', 'H-6', 'H-5', 'H-4', 'H-3', 'H-2', 'H-1'], 'positions fill the 8; the backend reads the selected market\'s own book whatever this list holds')
  assert.deepEqual(booksAsked(state, 'H-3'), ['H-8', 'H-7', 'H-6', 'H-5', 'H-4', 'H-3', 'H-2', 'H-1'], 'a market held and selected is asked for once')
  const two = { shot: { paper: { placements: held.slice(0, 2) } } }
  assert.deepEqual(booksAsked(two, 'SEL'), ['H-1', 'H-0', 'SEL'], 'with room, the selected market follows the positions')
  const read = { shot: two.shot, portfolio: { positions: [{ ticker: 'P-2', opened_at: '2026-12-03T16:00:00Z' }, { ticker: 'P-1', opened_at: '2026-12-03T15:00:00Z' }] } }
  assert.deepEqual(booksAsked(read, 'SEL'), ['P-2', 'P-1', 'SEL'], 'once the portfolio is read, its positions are the ones asked for')
  assert.deepEqual(booksAsked({ shot: {} }, null), [])
  const live = { server_ms: 10000, book: { ticker: 'SEL', stale: true, age_ms: 4200 }, books: { 'H-1': { ticker: 'H-1', ts_ms: 9800 } } }
  assert.equal(staleBookReason({ live, liveAt: 1000 }, 'SEL', 1300), 'The order book for this market is 5 s old; buying and closing wait for a fresh one.')
  assert.equal(staleBookReason({ live, liveAt: 1000 }, 'H-1', 1300), null, 'a fresh book lets it through')
  assert.equal(staleBookReason({ live, liveAt: 1000 }, 'NONE', 1300), null, 'no book in /live: the backend reads one itself for the fill')
})

test('P4: a paper write while the desk switches bots is refused before any POST, and works once the new desk is read', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  const held = deferred()
  run.world.load = () => held.promise
  run.world.live = () => liveAnswer({ owner: 'owner-b', seq: 1 })
  run.live().fn()
  await run.settle()
  assert.equal(run.desk.state.switching, 'owner-b')
  assert.equal(run.desk.state.shot.owner, 'owner-b', 'the old desk is not drawn under the new name')
  assert.equal(run.desk.state.shot.snapshot_time, undefined, 'the widgets say they are reading')
  const refusal = 'Switching to owner-b\'s desk; reading it now. Nothing was sent.'
  for (const write of [
    () => run.desk.addPaperFill({ ticker: 'T-1' }),
    () => run.desk.closePaper('paper-1'),
    () => run.desk.saveRule({ side: 'yes' }),
    () => run.desk.setupPaper({ cash_usd: 100 }),
  ]) {
    await assert.rejects(write(), error => error.message === refusal)
  }
  assert.equal(run.calls.some(path => path.startsWith('POST')), false, 'no write reached the backend')
  held.resolve(shotOf({ owner: 'owner-b' }))
  await run.settle()
  assert.equal(run.desk.state.switching, null)
  run.world.load = null
  run.world.shot = shotOf({ owner: 'owner-b' })
  await run.desk.addPaperFill({ ticker: 'T-1' })
  assert.deepEqual(run.calls.filter(path => path.startsWith('POST')), ['POST /paper'])
})

test('P5: a /live that never answers is given up after 4 s, said on the chip, and the next tick asks again', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  const stuck = deferred()
  run.world.live = () => stuck.promise
  run.live().fn()
  await run.settle()
  const giveUp = run.laters.filter(item => !item.cancelled)
  assert.deepEqual(giveUp.map(item => item.ms), [4000], 'one give-up timer, at 4 s')
  const asked = run.calls.length
  run.live().fn()
  await run.settle()
  assert.equal(run.calls.length, asked, 'a tick while the read is out asks nothing more')
  giveUp[0].fn()
  await run.settle()
  assert.equal(run.desk.state.liveError, 'the live read took over 4 s; asking again')
  assert.equal(liveStatus(run.desk.state, run.world.clock, 'America/Chicago').word, 'Delayed')
  run.world.live = () => liveAnswer({ seq: 6 })
  run.live().fn()
  await run.settle()
  assert.equal(run.calls.at(-1), '/live?ticker=T-1&books=T-1&since_seq=5', 'the next tick asks again')
  assert.equal(run.desk.state.liveError, null)
  stuck.resolve(liveAnswer({ seq: 99, owner: 'owner-late' }))
  await run.settle()
  assert.equal(run.desk.state.live.seq, 6, 'the given-up answer is dropped when it finally lands')
})

test('P5 / P23: picking a market while /live is out asks for the new ticker at once and drops the late answer', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  const slow = deferred()
  run.world.live = path => (path.includes('ticker=T-1') ? slow.promise : liveAnswer({ seq: 7, markets: { 'T-2': { yes_ask_dollars: '0.4100' } } }))
  run.live().fn()
  await run.settle()
  run.desk.selectMarket('T-2')
  await run.settle()
  assert.match(run.calls.at(-1), /^\/live\?ticker=T-2/, 'the new market is read now, not after the stuck read')
  slow.resolve(liveAnswer({ seq: 6, markets: { 'T-1': { yes_ask_dollars: '0.9000' } } }))
  await run.settle()
  assert.equal(run.desk.state.live.seq, 7)
  assert.deepEqual(Object.keys(run.desk.state.live.markets), ['T-2'])
})

test('P23: a /live answer for the old owner that lands after the snapshot named the new one changes nothing', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  run.desk.selectMarket('T-2')
  await run.settle()
  const late = deferred()
  run.world.live = path => (path.includes('ticker=T-2') ? late.promise : liveAnswer({ owner: 'owner-b', seq: 1 }))
  run.live().fn()
  await run.settle()
  run.world.shot = shotOf({ owner: 'owner-b' })
  run.world.list = () => ({ open: [{ ticker: 'B-1' }], settled: [] })
  await run.desk.refresh()
  await run.settle()
  assert.equal(run.desk.state.shot.owner, 'owner-b')
  const reads = run.calls.filter(path => path === '/snapshot').length
  late.resolve(liveAnswer({ owner: 'owner-a', seq: 9 }))
  await run.settle()
  assert.equal(run.desk.state.shot.owner, 'owner-b')
  assert.equal(run.desk.state.switching, null)
  assert.equal(selectedTicker(run.desk.state), 'B-1')
  assert.equal(run.calls.filter(path => path === '/snapshot').length, reads, 'the late answer does not switch the desk back')
  assert.notEqual(run.desk.state.live && run.desk.state.live.seq, 9)
})

test('F / P23: a backend that started again (a new boot, or a sequence that went back) restarts the spot tail and asks without since_seq', async () => {
  const run = harness({ live: () => liveAnswer({ boot: 'boot-1', seq: 40, spot_tail: [[1, 10], [2, 11]] }) })
  run.desk.arm()
  await run.settle()
  run.world.live = () => liveAnswer({ boot: 'boot-1', seq: 41, spot_tail: [[3, 12]] })
  run.live().fn()
  await run.settle()
  assert.deepEqual(run.desk.state.live.spot_tail, [[1, 10], [2, 11], [3, 12]], 'the same process: the tail grows')
  const answers = [
    liveAnswer({ boot: 'boot-2', seq: 2, spot_tail: [[3, 12]] }),
    liveAnswer({ boot: 'boot-2', seq: 3, spot_tail: [[7, 20], [8, 21]] }),
  ]
  run.world.live = () => answers.shift()
  const before = run.calls.length
  run.live().fn()
  await run.settle()
  assert.deepEqual(run.calls.slice(before), ['/live?ticker=T-1&books=T-1&since_seq=41', '/live?ticker=T-1&books=T-1'], 'a new boot: asked again at once, from no sequence')
  assert.deepEqual(run.desk.state.live.spot_tail, [[7, 20], [8, 21]], 'only the new process\'s tail; nothing of the old one')
  assert.equal(liveRestarted({ seq: 50 }, { seq: 3 }), true, 'no boot field: a sequence that went back')
  assert.equal(liveRestarted({ boot: 'a', seq: 50 }, { boot: 'a', seq: 3 }), false, 'the boot field wins when both send one')
  assert.equal(liveRestarted({ boot: 'a', seq: 1 }, { boot: 'b', seq: 9 }), true)
})

test('P23: the spot tail keeps its newest 900 points', () => {
  const old = Array.from({ length: 890 }, (_, index) => [index, index])
  const fresh = Array.from({ length: 20 }, (_, index) => [890 + index, 890 + index])
  const merged = mergeTail(old, fresh)
  assert.equal(merged.length, 900)
  assert.deepEqual(merged[0], [10, 10])
  assert.deepEqual(merged.at(-1), [909, 909])
})

test('F: a market the last /live was asked for and left out shows no number, never the old one', async () => {
  const row = { ticker: 'T-1', yes_ask_dollars: '0.6200', yes_bid_dollars: '0.6100', yes_ask_cents: 62 }
  const state = { live: { markets: {} }, liveAsked: ['T-1'], markets: { open: [row] }, selection: { ticker: 'T-1' }, shot: {} }
  const quote = marketQuote(state, row)
  assert.equal(quote.missing, true)
  assert.equal(quote.yes_ask_dollars, null)
  assert.equal(quote.yes_ask_cents, null)
  assert.equal(quoteWord(quote, 'yes', 'ask'), 'no fresh quote')
  assert.equal(quotePrice(quote, 'yes', 'ask'), '—')
  assert.equal(askFor(quote, 'yes'), null, 'the ticket\'s limit cannot follow a quote the feed held back')
  assert.equal(selectedMarket(state).missing, true)
  const stale = marketQuote({ ...state, live: { markets: { 'T-1': { yes_ask_dollars: '0.6300', stale: true, age_ms: 4000 } } } }, row)
  assert.deepEqual([stale.missing, stale.stale, stale.yes_ask_dollars], [undefined, true, '0.6300'], 'H: a stale quote is shown with its age, not blanked')
  assert.equal(quoteWord(stale, 'yes', 'ask'), '63¢')
  assert.equal(marketQuote({ ...state, liveAsked: [] }, row).yes_ask_dollars, '0.6200', 'a ticker /live was not asked for keeps the list\'s quote')
  assert.equal(marketQuote({ ...state, live: { markets: { 'T-1': { yes_ask_dollars: '0.6400' } } } }, row).yes_ask_dollars, '0.6400')
})

test('P6: with a bar range on, a series change reads the new market\'s history at once, and so does a rollover', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  run.desk.setRange('15m')
  await run.settle()
  assert.equal(run.calls.at(-1), '/market/history?ticker=T-1&minutes=15')
  run.world.list = () => ({ open: [{ ticker: 'X-1' }], settled: [] })
  run.desk.setSeries('KXOTHER')
  await run.settle()
  assert.ok(run.calls.includes('/markets/list?series=KXOTHER'))
  assert.ok(run.calls.includes('/market/history?ticker=X-1&minutes=15'), 'no 30 s wait for the new market\'s bars')
  run.world.list = () => ({ open: [{ ticker: 'X-2' }], settled: [] })
  run.list().fn()
  await run.settle()
  assert.ok(run.calls.includes('/market/history?ticker=X-2&minutes=15'), 'the window rolled over: its bars are read on the list tick')
})

test('P9: the history asks for the range\'s minutes and a new range re-reads it', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  run.desk.setRange('5m')
  await run.settle()
  run.desk.setRange('1h')
  await run.settle()
  assert.deepEqual(run.calls.filter(path => path.startsWith('/market/history')), [
    '/market/history?ticker=T-1&minutes=5',
    '/market/history?ticker=T-1&minutes=60',
  ])
  assert.equal(run.desk.state.history.minutes, 60)
  run.desk.setRange('live')
  run.desk.setRange('1h')
  await run.settle()
  assert.equal(run.calls.filter(path => path.startsWith('/market/history')).length, 2, 'the same market and minutes are not read twice')
})

test('the history read keeps the backend\'s market row, so a paper row on a market no list shows is named in words', async () => {
  const market = { ticker: 'OLD-1', title: 'BTC price at 9:30?', line: 51999.99, strike_type: 'greater', close_time: '2026-12-03T15:30:00Z' }
  const run = harness({ shot: shotOf({ timezone: 'America/Chicago' }), history: () => ({ ticker: 'OLD-1', market, bars: [], rows: [] }) })
  run.desk.arm()
  await run.settle()
  assert.equal(tickerName(run.desk.state, SERVER_MS, 'OLD-1'), 'OLD-1', 'not listed and not read: the ticker')
  run.desk.selectMarket('OLD-1')
  run.desk.setRange('15m')
  await run.settle()
  assert.deepEqual(run.desk.state.history.market, market)
  assert.deepEqual(knownMarket(run.desk.state, 'OLD-1'), market)
  assert.equal(tickerName(run.desk.state, SERVER_MS, 'OLD-1'), 'BTC above $52,000 at 9:30 AM')
})

test('P10 and 5: a picked window is let go only when Kalshi says it ended; a partial or slow list keeps it, and a settled one stays', async () => {
  const closes = '1970-01-01T00:00:05.000Z'
  const run = harness({ list: () => ({ open: [{ ticker: 'T-1', title: 'Window one', status: 'active', close_time: closes }, { ticker: 'T-2' }], settled: [] }) })
  run.desk.arm()
  await run.settle()
  run.desk.selectMarket('T-1')
  run.desk.setTicket({ contracts: 3 })
  await run.settle()
  const ticket = run.desk.state.ticket
  // Kalshi slow: the list ran out of time and came back without the picked window
  run.world.list = () => ({ open: [{ ticker: 'T-2' }], settled: [], partial: true, error: 'Kalshi is slow: showing what loaded.' })
  run.list().fn()
  await run.settle()
  assert.equal(selectedTicker(run.desk.state), 'T-1', '5: a market missing from a partial list has not ended, so it stays picked')
  assert.equal(run.desk.state.ticket, ticket, '5: the ticket is not retargeted under him')
  assert.equal(selectedMarket(run.desk.state).title, 'Window one', 'the kept pick keeps its last row, so it stays named')
  // a full list that lacks it while Kalshi still says it is open: still kept
  run.world.list = () => ({ open: [{ ticker: 'T-2' }], settled: [] })
  run.list().fn()
  await run.settle()
  assert.equal(selectedTicker(run.desk.state), 'T-1')
  assert.equal(run.desk.state.ticket, ticket)
  // back in the list: an ordinary pick again
  run.world.list = () => ({ open: [{ ticker: 'T-1', title: 'Window one', status: 'active', close_time: closes }, { ticker: 'T-2' }], settled: [] })
  run.list().fn()
  await run.settle()
  assert.deepEqual([run.desk.state.selection.ticker, run.desk.state.selection.kept, run.desk.state.selection.outside], ['T-1', false, null])
  // the window's close time passes and the list no longer carries it: Kalshi says it ended, so the desk moves on
  run.world.clock = 6000
  run.world.list = () => ({ open: [{ ticker: 'T-2' }], settled: [], partial: true })
  run.list().fn()
  await run.settle()
  assert.equal(run.desk.state.selection.ticker, null)
  assert.equal(selectedTicker(run.desk.state), 'T-2')
  assert.notEqual(run.desk.state.ticket, ticket, 'the ticket starts over on the real close')
  assert.match(run.calls.at(-1), /^\/live\?ticker=T-2/, 'the next /live asks for the new market')
  // a status of closed on /live says it too, whatever the clock
  run.world.clock = 1000
  run.world.list = () => ({ open: [{ ticker: 'T-3', status: 'active', close_time: closes }, { ticker: 'T-2' }], settled: [] })
  run.list().fn()
  await run.settle()
  run.desk.selectMarket('T-3')
  await run.settle()
  run.world.live = () => liveAnswer({ seq: 6, markets: { 'T-3': { status: 'closed', yes_bid_dollars: '0.9900' } } })
  run.live().fn()
  await run.settle()
  run.world.list = () => ({ open: [{ ticker: 'T-2' }], settled: [] })
  run.list().fn()
  await run.settle()
  assert.equal(selectedTicker(run.desk.state), 'T-2', 'Kalshi said closed on /live')
  run.world.list = () => ({ open: [{ ticker: 'T-3' }], settled: [{ ticker: 'T-2', status: 'settled', result: 'yes' }] })
  run.desk.selectMarket('T-2')
  run.list().fn()
  await run.settle()
  assert.equal(run.desk.state.selection.ticker, 'T-2', 'a settled market he picked stays picked')
})

test('P8: an hourly list opens on the strike nearest the spot; a 15-minute list on its soonest window', () => {
  const hourly = Array.from({ length: 61 }, (_, index) => ({ ticker: `H-${index}`, line: 50000 + index * 100, close_time: '2026-12-03T16:00:00Z' }))
  assert.equal(openingTicker(hourly, 53056.1), 'H-31', 'the 53,100 strike is the nearest to 53,056.10')
  assert.equal(openingTicker(hourly, null), 'H-0', 'no spot: the first')
  const windows = [
    { ticker: 'W-1', line: 53000, close_time: '2026-12-03T15:45:00Z' },
    { ticker: 'W-2', line: 53060, close_time: '2026-12-03T16:00:00Z' },
  ]
  assert.equal(openingTicker(windows, 53056.1), 'W-1')
  const state = { selection: { ticker: null }, markets: { open: hourly, spot: { price: 53056.1 } }, live: null, shot: {} }
  assert.equal(selectedTicker(state), 'H-31')
  const kept = strikeWindow(hourly, 53056.1, 12, 'H-0')
  assert.equal(kept.rows.length, 12)
  assert.ok(kept.rows.some(row => row.ticker === 'H-0'), 'the selected strike is always in the window')
})

test('P26: a storage whose read throws opens on the default layout; one whose write throws still moves the widget', () => {
  const broken = { get: () => { throw new SyntaxError('Unexpected token n in JSON') }, set: () => {} }
  assert.deepEqual(readLayout(broken, DESK), defaultLayout(DESK))
  const full = { get: () => null, set: () => { throw new Error('QuotaExceededError') } }
  assert.equal(writeLayout(full, defaultLayout(DESK)), false)
  assert.equal(writeLayout(memoryStorage(), defaultLayout(DESK)), true)
  const run = harness({ storage: full })
  assert.equal(run.desk.state.layoutKept, true, 'nothing refused yet')
  const moved = nudgeWidget(run.desk.state.layout, 'market', 1)
  run.desk.setLayout(moved)
  assert.deepEqual(run.desk.state.layout.order, ['orderbook', 'market', 'review', 'watchlist', 'portfolio'], 'the move applies in memory')
  assert.equal(run.desk.state.layoutKept, false, 'the pane says the layout resets on reload')
})

test('P3: a disposed desk arms nothing and drops a late answer', async () => {
  const run = harness()
  run.desk.arm()
  await run.settle()
  const late = deferred()
  run.world.live = () => late.promise
  run.live().fn()
  await run.settle()
  run.desk.dispose()
  assert.deepEqual(run.armed(), [])
  const scheduled = run.timers.length
  run.desk.arm()
  assert.equal(run.timers.length, scheduled, 'arm after dispose schedules nothing')
  const seen = []
  run.desk.subscribe(state => seen.push(state))
  late.resolve(liveAnswer({ seq: 50 }))
  await run.settle()
  assert.deepEqual(seen, [], 'no state change after dispose')
})

// ---- the LIVE chip -------------------------------------------------------------------------------------------

function chip(live, { liveAt = 1000, now = 1200, liveError = null } = {}) {
  return liveStatus({ live, liveAt, liveError }, now, 'America/Chicago')
}

const laneTexts = status => status.lanes.map(lane => [lane.text, lane.amber])

test('fresh lanes read Live, the server clock to the second, and each lane\'s age: book, list, spot', () => {
  const status = chip(liveAnswer())
  assert.deepEqual([status.fresh, status.word, status.clock, status.banner], [true, 'Live', '9:30:41 AM CT', null])
  assert.deepEqual(laneTexts(status), [['book 0.5 s', false], ['list 0.6 s', false], ['spot 0.4 s', false]])
})

test('a lane past a fixed 3 s is amber and Delayed with one sentence, however far its loop has backed off', () => {
  const backedOff = {
    running: true,
    kalshi: { ok: false, age_ms: 0, every_ms: 10000, stale_ms: 4000, cause: 'Kalshi answered 429; slowed to every 10 s' },
    book: { ok: true, age_ms: 300, every_ms: 1000 },
    spot: { ok: true, age_ms: 200 },
  }
  const status = chip(liveAnswer({ feed: backedOff }))
  assert.equal(status.word, 'Delayed')
  assert.equal(status.banner, 'Prices are 4 s behind: Kalshi is turning reads away (429). Showing the last ones.')
  assert.deepEqual(laneTexts(status)[1], ['list 0.2 s', true], 'the lane that is not ok is amber')
  const slow = { running: true, kalshi: { ok: true, age_ms: 3500, every_ms: 5000 }, book: { ok: true, age_ms: 100 }, spot: { ok: true, age_ms: 100 } }
  const late = chip(liveAnswer({ feed: slow }))
  assert.deepEqual(laneTexts(late)[1], ['list 3.7 s', true], '3.7 s is past 3 s even on a lane that reads every 5 s')
  assert.equal(late.banner, 'Prices are 4 s behind: Kalshi answered slowly. Showing the last ones.')
  assert.equal(late.fresh, false)
})

test('one banner line, the worst lane wins; a lane that fails without an age says its cause', () => {
  const two = {
    running: true,
    kalshi: { ok: false, age_ms: 0, stale_ms: 5000, cause: 'Kalshi read failed: timed out' },
    book: { ok: false, age_ms: 0, stale_ms: 9000, cause: 'Kalshi answered 429; slowed to every 2 s' },
    spot: { ok: true, age_ms: 100 },
  }
  assert.equal(chip(liveAnswer({ feed: two })).banner, 'Prices are 9 s behind: Kalshi is turning reads away (429). Showing the last ones.')
  const failing = { running: true, kalshi: { ok: true, age_ms: 400 }, book: { ok: true, age_ms: 300 }, spot: { ok: false, age_ms: 900, cause: 'Coinbase read failed: refused' } }
  assert.equal(chip(liveAnswer({ feed: failing })).banner, 'Coinbase did not answer.')
  assert.equal(chip(liveAnswer({ feed: { running: false, kalshi: { ok: false }, book: { ok: false }, spot: { ok: true, age_ms: 200 } } })).banner, 'The live feed is not running.')
  assert.equal(chip(liveAnswer({ feed: { running: true } })).banner, 'No Kalshi quote has arrived yet.')
})

// 3: the e2e run measured 57 s of "Kalshi did not answer" on clean reads, while the lane stepped back from 5 s.
test('3: once reads succeed the banner says Kalshi is answering again and when reads are back to every second, never a blame', () => {
  const recovering = {
    running: true,
    kalshi: { ok: true, age_ms: 400, every_ms: 1000 },
    book: { ok: false, age_ms: 4200, every_ms: 5000, stale_ms: 4200, cause: null, note: 'Kalshi is answering again; reads are back to every 1 s in 54 s; the book is 4 s old; showing the one last read', recovering: { every_ms: 5000, back_to_ms: 1000, in_ms: 54000, source: 'Kalshi' } },
    spot: { ok: true, age_ms: 200 },
  }
  const status = chip(liveAnswer({ feed: recovering }))
  assert.equal(status.banner, 'Kalshi is answering again; reads are back to every 1 s in 54 s.')
  assert.doesNotMatch(status.banner, /did not answer|answered slowly|turning reads away/)
  assert.equal(status.word, 'Delayed', 'the prices are still 4 s old, and the chip says so')
  const later = chip(liveAnswer({ feed: recovering }), { liveAt: 1000, now: 3200 })
  assert.equal(later.banner, 'Kalshi is answering again; reads are back to every 1 s in 52 s.', 'the count follows the answer\'s age')
  const stillFailing = { ...recovering, book: { ...recovering.book, cause: 'Kalshi answered 429; slowed to every 5 s', recovering: null } }
  assert.equal(chip(liveAnswer({ feed: stillFailing })).banner, 'Prices are 4 s behind: Kalshi is turning reads away (429). Showing the last ones.', 'while it still fails, the cause is said')
  const atTwo = { ...recovering, book: { ok: true, age_ms: 1900, every_ms: 2000, stale_ms: null, cause: null, recovering: { every_ms: 2000, back_to_ms: 1000, in_ms: 20000, source: 'Kalshi' } } }
  assert.equal(chip(liveAnswer({ feed: atTwo })).banner, null, 'prices in time while it steps down: nothing to say')
})

test('a lane with no read yet says "starting", never a dash or an age', () => {
  const status = chip(liveAnswer({ feed: { running: true, kalshi: { ok: true, age_ms: null }, book: { ok: true, age_ms: null }, spot: { ok: true, age_ms: null } } }))
  assert.deepEqual(laneTexts(status), [['book starting', false], ['list starting', false], ['spot starting', false]])
})

test('H3: while the Coinbase stream is down spot is read once a second, and the banner says so until the stream is back', () => {
  const down = 'spot stream reconnecting (could not connect: OSError: refused); polling Coinbase every 1 s'
  const polling = { running: true, kalshi: { ok: true, age_ms: 400 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, mode: 'poll', age_ms: 200, cause: down, note: down } }
  const status = chip(liveAnswer({ feed: polling }))
  assert.equal(status.banner, 'The Coinbase stream is down, so spot is read once a second.')
  assert.equal(status.word, 'Live', 'spot still arrives every second: the desk is live, and says how')
  assert.equal(status.lanes[2].note, down)
  const back = { ...polling, spot: { ok: true, mode: 'stream', age_ms: 100, cause: null, note: null } }
  assert.equal(chip(liveAnswer({ feed: back })).banner, null, 'the sentence clears when the stream returns')
})

test('H1 / 11:16 CT: a /live answer past 15 s is dropped: the chip says Reconnecting, never a three-digit age', () => {
  const idle = chip(liveAnswer(), { liveAt: 1000, now: 1000 + 635700 })
  assert.deepEqual([idle.word, idle.lanes, idle.clock], ['Reconnecting', [], null])
  assert.equal(idle.banner, 'Reconnecting to the live feed; the last prices were over 15 s old and are not shown.')
  assert.doesNotMatch(JSON.stringify(idle), /\d{3}(\.\d)? s/)
  const lane = chip(liveAnswer({ feed: { running: true, kalshi: { ok: false, age_ms: 40000 }, book: { ok: true, age_ms: 300 }, spot: { ok: true, age_ms: 200 } } }))
  assert.deepEqual(laneTexts(lane)[1], ['list reconnecting', true], 'a lane whose last good read is over 15 s old says reconnecting')
})

test('a failed live read says so: Not live before any answer, Delayed over the last answer after one', () => {
  assert.deepEqual(chip(null), { fresh: false, word: 'Connecting', clock: null, lanes: [], banner: null })
  assert.deepEqual(chip(null, { liveError: '502: gateway timeout' }), {
    fresh: false, word: 'Not live', clock: null, lanes: [], banner: 'The live read failed: 502: gateway timeout',
  })
  const over = chip(liveAnswer(), { liveError: 'timed out' })
  assert.equal(over.word, 'Delayed')
  assert.equal(over.banner, 'The live read failed: timed out. Showing the last numbers.')
})

test('H1: the store drops a /live answer past 15 s before anything draws it, when the pane comes back', async () => {
  const run = harness({ live: () => liveAnswer({ markets: { 'T-1': { yes_ask_dollars: '0.6200' } } }) })
  run.desk.arm()
  await run.settle()
  assert.equal(run.desk.state.live.markets['T-1'].yes_ask_dollars, '0.6200')
  run.world.visible = false
  run.desk.stop()
  run.world.clock += 600000
  const stuck = deferred()
  run.world.live = () => stuck.promise
  run.world.visible = true
  run.desk.arm()
  assert.equal(run.desk.state.live, null, 'the ten-minute-old answer is gone before the new read lands')
  assert.equal(liveStatus(run.desk.state, run.world.clock, 'America/Chicago').word, 'Reconnecting')
  assert.equal(marketQuote(run.desk.state, { ticker: 'T-1', yes_ask_dollars: '0.5000' }).yes_ask_dollars, '0.5000', 'no old /live price is laid over the list')
  stuck.resolve(liveAnswer({ seq: 9, markets: {}, feed: { running: true, kalshi: { ok: true, age_ms: null }, book: { ok: true, age_ms: null }, spot: { ok: true, age_ms: null } } }))
  await run.settle()
  assert.deepEqual(laneTexts(liveStatus(run.desk.state, run.world.clock, 'America/Chicago')), [['book starting', false], ['list starting', false], ['spot starting', false]])
})

test('a changed number flashes up or down, under a class that alternates so the same move replays', () => {
  const prev = {
    spot: { price: 53056.1 },
    markets: { 'T-1': { yes_ask_dollars: '0.6200', no_ask_dollars: '0.3900' } },
    book: { ticker: 'T-1', yes_bids: [[62, '0.6200', 100]], no_bids: [[37, '0.3700', 40]] },
  }
  const next = {
    spot: { price: 53050 },
    markets: { 'T-1': { yes_ask_dollars: '0.6350', no_ask_dollars: '0.3900' }, 'T-9': { yes_ask_dollars: '0.1000' } },
    book: { ticker: 'T-1', yes_bids: [[62, '0.6200', 120]], no_bids: [[37, '0.3700', 40], [36, '0.3650', 5]] },
  }
  assert.deepEqual(liveChanges(prev, next), { spot: 'down', 'T-1:yes_ask_dollars': 'up', 'book:yes_bids:0.6200': 'up' })
  assert.deepEqual(liveChanges(null, next), {})
  assert.deepEqual(liveChanges(prev, { ...next, book: { ...next.book, ticker: 'T-2' } })['book:yes_bids:0.6200'], undefined, 'another market\'s book is not a move')
  assert.equal(flashClass({ flash: { spot: 'down' }, tick: 3 }, 'spot'), 'kd-fx-down-1')
  assert.equal(flashClass({ flash: { spot: 'down' }, tick: 4 }, 'spot'), 'kd-fx-down-0')
  assert.equal(flashClass({ flash: { spot: 'down' }, tick: 4 }, 'T-1:yes_ask_dollars'), '')
})

test('the live query names the selected ticker once, the others at most 60, and the last sequence', () => {
  assert.equal(liveQuery(null, [], null), '/live')
  assert.equal(liveQuery('T-1', ['T-2', 'T-1', 'T-2', null, ''], 0), '/live?ticker=T-1&tickers=T-2&since_seq=0')
  assert.equal(liveQuery('T-1', [], 4, ['T-1', 'T-3', 'T-1', '', null]), '/live?ticker=T-1&books=T-1,T-3&since_seq=4', 'books once each, in the order asked')
  assert.equal(liveQuery('T-1', [], null, Array.from({ length: 12 }, (_, index) => `B-${index}`)).split('books=')[1].split(',').length, 8, 'at most 8 books')
  const many = Array.from({ length: 70 }, (_, index) => `M-${index}`)
  const query = liveQuery('T-1', many, null)
  assert.equal(query.split('tickers=')[1].split(',').length, 60)
  assert.deepEqual(mergeTail([[1, 10], [2, 11]], [[2, 12], [3, 13]]), [[1, 10], [2, 12], [3, 13]])
})

// ---- prices ------------------------------------------------------------------------------------------------

test('prices keep the tenth of a cent Kalshi sends and no more', () => {
  assert.equal(deciCents('0.0420'), '4.2¢')
  assert.equal(deciCents('0.6200'), '62¢')
  assert.equal(deciCents('0.9950'), '99.5¢')
  assert.equal(deciCents('0.0425'), '4.25¢')
  assert.equal(deciCents('0.0010'), '0.1¢')
  assert.equal(deciCents(''), '—')
  assert.equal(deciCents(null), '—')
  assert.equal(deciCents('n/a'), '—')
  assert.equal(priceText(6350), '63.5¢')
  assert.equal(quoteWord({ yes_ask_dollars: '0.0420' }, 'yes', 'ask'), '4.2¢')
  assert.equal(quoteWord({ yes_ask_dollars: '0.0000' }, 'yes', 'ask'), 'no ask')
  assert.equal(quoteWord({ no_bid_dollars: '1.0000' }, 'no', 'bid'), 'no bid')
  assert.equal(quoteWord({ yes_ask_cents: 24 }, 'yes', 'ask'), '24¢', 'an older row with only cents still reads')
  assert.equal(askFor({ yes_ask_dollars: '0.0420' }, 'yes'), 5, 'a 4.2¢ ask sets a 5¢ limit, the whole cent that reaches it')
  assert.equal(askFor({ no_ask_dollars: '0.6200' }, 'no'), 62)
  assert.equal(askFor({ yes_ask_dollars: '0.0000', yes_ask_cents: 4 }, 'yes'), null, 'the dollar string wins over the cents')
})

// ---- the order book ----------------------------------------------------------------------------------------

const BOOK = {
  ticker: 'T-1',
  yes_bids: [[62, '0.6200', 100], [61, '0.6150', 50.5], [60, '0.6000', 10]],
  no_bids: [[37, '0.3700', 40], [36, '0.3650', 20]],
}

const rung = level => [level.kind, level.price, level.size, level.total, level.key]

test('the YES ladder: bids are the YES bids, asks are 1 minus the NO bids, best first, with running totals', () => {
  const view = ladder(BOOK, 'yes')
  assert.deepEqual(view.bids.map(rung), [
    ['bid', '62¢', 100, 100, 'book:yes_bids:0.6200'],
    ['bid', '61.5¢', 50.5, 150.5, 'book:yes_bids:0.6150'],
    ['bid', '60¢', 10, 160.5, 'book:yes_bids:0.6000'],
  ])
  assert.deepEqual(view.asks.map(rung), [
    ['ask', '63¢', 40, 40, 'book:no_bids:0.3700'],
    ['ask', '63.5¢', 20, 60, 'book:no_bids:0.3650'],
  ])
  assert.deepEqual(view.asks.map(level => level.dollars), ['0.6300', '0.6350'])
  assert.equal(view.spread, 100)
  assert.equal(priceText(view.spread), '1¢')
})

test('the NO ladder mirrors it, and depth cuts each side to the best levels', () => {
  const view = ladder(BOOK, 'no')
  assert.deepEqual(view.bids.map(rung), [
    ['bid', '37¢', 40, 40, 'book:no_bids:0.3700'],
    ['bid', '36.5¢', 20, 60, 'book:no_bids:0.3650'],
  ])
  assert.deepEqual(view.asks.map(rung), [
    ['ask', '38¢', 100, 100, 'book:yes_bids:0.6200'],
    ['ask', '38.5¢', 50.5, 150.5, 'book:yes_bids:0.6150'],
    ['ask', '40¢', 10, 160.5, 'book:yes_bids:0.6000'],
  ])
  const deep = { ticker: 'T-1', yes_bids: Array.from({ length: 14 }, (_, index) => [60 - index, (0.6 - index / 100).toFixed(4), 1]), no_bids: [] }
  assert.equal(ladder(deep, 'yes', 10).bids.length, 10)
  assert.equal(ladder(deep, 'yes', 5).bids.at(-1).price, '56¢')
  assert.deepEqual(ladder(deep, 'yes').asks, [])
  assert.equal(ladder(deep, 'yes').spread, null)
  assert.deepEqual(ladder(null, 'yes'), { bids: [], asks: [], spread: null })
})

test('a ladder level sets a whole-cent limit that reaches it: asks round up, bids round down', () => {
  const view = ladder(BOOK, 'yes')
  assert.deepEqual(view.asks.map(levelLimitCents), [63, 64])
  assert.deepEqual(view.bids.map(levelLimitCents), [62, 61, 60])
  assert.equal(levelLimitCents({ kind: 'ask', units: 9950 }), null, 'no whole-cent limit from 1 to 99 reaches a 99.5¢ ask')
  assert.equal(levelLimitCents({ kind: 'bid', units: 50 }), null)
})

// ---- strikes -----------------------------------------------------------------------------------------------

test('a long strike list shows the 12 nearest the spot in strike order, and says how many are hidden', () => {
  const rows = Array.from({ length: 30 }, (_, index) => ({ ticker: `S-${index}`, line: 52000 + index * 100 }))
  const near = strikeWindow(rows, 53056.1)
  assert.deepEqual(near.rows.map(row => row.line), [52500, 52600, 52700, 52800, 52900, 53000, 53100, 53200, 53300, 53400, 53500, 53600])
  assert.equal(near.hidden, 18)
  const blind = strikeWindow(rows, null)
  assert.deepEqual(blind.rows.map(row => row.line), [52000, 52100, 52200, 52300, 52400, 52500, 52600, 52700, 52800, 52900, 53000, 53100])
  assert.equal(blind.hidden, 18)
  assert.deepEqual(strikeWindow(rows.slice(0, 12), 53056.1), { rows: rows.slice(0, 12), hidden: 0 })
  const ranges = [{ ticker: 'R-1', line: 52000, cap: 52250 }, { ticker: 'R-2', line: 53000, cap: 53250 }, { ticker: 'R-3', cap: 54000 }]
  assert.deepEqual(strikeWindow(ranges, 53100, 1).rows.map(row => row.ticker), ['R-2'], 'a range sits at its middle')
})

// ---- the stylesheet ------------------------------------------------------------------------------------------

function splitTop(text) {
  const parts = []
  let depth = 0
  let start = 0
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] === '(') depth += 1
    else if (text[index] === ')') depth -= 1
    else if (text[index] === ',' && depth === 0) {
      parts.push(text.slice(start, index).trim())
      start = index + 1
    }
  }
  parts.push(text.slice(start).trim())
  return parts.filter(Boolean)
}

// Every plain rule of a stylesheet, in order, with the @container / @media block it sits in (null for none).
// Keyframes are skipped: they style no element.
function cssRules(css) {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const rules = []
  let at = null
  let index = 0
  while (index < text.length) {
    const open = text.indexOf('{', index)
    if (open < 0) break
    const head = text.slice(index, open).trim()
    if (head.startsWith('@keyframes')) {
      let depth = 0
      let cursor = open
      do {
        if (text[cursor] === '{') depth += 1
        else if (text[cursor] === '}') depth -= 1
        cursor += 1
      } while (depth > 0)
      index = cursor
      continue
    }
    if (head.startsWith('@')) {
      at = head.replace(/\s+/g, ' ')
      index = open + 1
      continue
    }
    const close = text.indexOf('}', open)
    const decls = Object.fromEntries(text.slice(open + 1, close).split(';').map(part => part.trim()).filter(Boolean)
      .map(part => [part.slice(0, part.indexOf(':')).trim(), part.slice(part.indexOf(':') + 1).trim()]))
    rules.push({ at, selectors: splitTop(head), decls })
    index = close + 1
    const shut = text.slice(index).match(/^\s*\}/)
    if (shut && at) {
      at = null
      index += shut[0].length
    }
  }
  return rules
}

const px = value => {
  const found = /^([\d.]+)px$/.exec(value || '')
  return found ? Number(found[1]) : null
}

test('the stylesheet reader finds plain rules, their container block, and every selector of a list', () => {
  const rules = cssRules('.a,.b:not(.c,.d){font-size:12px;color:red}\n@container x (max-width: 9px){\n.e{order:1}\n}\n@keyframes k{from{opacity:0}to{opacity:1}}\n.f{order:2}')
  assert.deepEqual(rules, [
    { at: null, selectors: ['.a', '.b:not(.c,.d)'], decls: { 'font-size': '12px', color: 'red' } },
    { at: '@container x (max-width: 9px)', selectors: ['.e'], decls: { order: '1' } },
    { at: null, selectors: ['.f'], decls: { order: '2' } },
  ])
})

test('P21: the canvas stylesheet sets no text under 13 px', () => {
  const small = cssRules(CANVAS_CSS).filter(rule => px(rule.decls['font-size']) != null && px(rule.decls['font-size']) < 13)
  assert.deepEqual(small.map(rule => rule.selectors.join(',')), [])
})

test('P21: every desk-theme text under 13 px is raised to 13 px or more by a .kd rule that outranks it', () => {
  const mine = cssRules(CANVAS_CSS).filter(rule => rule.at === null)
  const raisedTo = selector => {
    const sizes = mine.filter(rule => rule.selectors.includes(`.kd ${selector}`)).map(rule => px(rule.decls['font-size'])).filter(size => size != null)
    return sizes.length ? sizes.at(-1) : null
  }
  const small = cssRules(DESK_CSS).filter(rule => px(rule.decls['font-size']) != null && px(rule.decls['font-size']) < 13)
  assert.ok(small.length >= 20, 'the desk theme carries its small text: the check reads real rules')
  const missing = small.flatMap(rule => rule.selectors).filter(selector => !(raisedTo(selector) >= 13))
  assert.deepEqual(missing, [])
})

test('P21: no widget draws chart text under 13 px', () => {
  const files = [...readdirSync(SRC).filter(name => name.endsWith('.mjs')), ...readdirSync(join(SRC, 'widgets')).map(name => `widgets/${name}`)]
  const small = []
  let seen = 0
  for (const name of files) {
    for (const found of readFileSync(join(SRC, name), 'utf8').matchAll(/fontSize:\s*([\d.]+)/g)) {
      seen += 1
      if (Number(found[1]) < 13) small.push(`${name}: fontSize ${found[1]}`)
    }
  }
  assert.ok(seen >= 9, 'the market and research charts set their text size')
  assert.deepEqual(small, [])
})

test('P21: the paper rule switch colours its words with the desk\'s readable up and down inks, not the raw host ones', () => {
  const rules = cssRules(CANVAS_CSS)
  const colour = selector => rules.filter(rule => rule.selectors.includes(selector)).map(rule => rule.decls.color).filter(Boolean).at(-1)
  assert.equal(colour('.kd .fdesk-switch button.on'), 'var(--kd-up)')
  assert.equal(colour('.kd .fdesk-switch button.off'), 'var(--kd-down)')
})

test('P19: the paper book\'s money tiles never cut a number: 18 px, wrapping, two columns, four from 640 px', () => {
  const rules = cssRules(CANVAS_CSS)
  const last = (selector, property, at = null) => rules.filter(rule => rule.at === at && rule.selectors.includes(selector) && rule.decls[property] != null).map(rule => rule.decls[property]).at(-1)
  assert.equal(last('.kd .kd-kpis .v', 'font-size'), '18px')
  assert.equal(last('.kd .fdesk-kpi .v', 'text-overflow'), 'clip')
  assert.equal(last('.kd .fdesk-kpi .v', 'white-space'), 'normal')
  assert.equal(last('.kd .fdesk-kpi .v', 'overflow'), 'visible')
  assert.equal(last('.kd .kd-kpis', 'grid-template-columns'), 'repeat(2,minmax(0,1fr))')
  assert.equal(last('.kd .kd-kpis', 'grid-template-columns', '@container fdesk (min-width: 640px)'), 'repeat(4,minmax(0,1fr))')
  const cut = rules.filter(rule => rule.selectors.some(selector => selector.includes('kpi')) && rule.decls['text-overflow'] === 'ellipsis')
  assert.deepEqual(cut, [], 'no money tile rule ellipsizes')
})

test('a container-query rule is never undone by a later plain rule for the same selector and property', () => {
  const rules = cssRules(DESK_CSS + CANVAS_CSS)
  const shadowed = []
  rules.forEach((rule, index) => {
    if (rule.at === null) return
    for (const later of rules.slice(index + 1)) {
      if (later.at !== null) continue
      for (const selector of rule.selectors.filter(item => later.selectors.includes(item))) {
        for (const property of Object.keys(rule.decls).filter(name => later.decls[name] != null)) shadowed.push(`${rule.at} ${selector} ${property}`)
      }
    }
  })
  assert.deepEqual(shadowed, [])
})

test('P18: an expanded widget hides the others only on a canvas under 720 px, and fills the row above it', () => {
  const rules = cssRules(CANVAS_CSS)
  const hide = rules.filter(rule => rule.selectors.some(selector => selector.includes(':has(.kd-w.expanded)')))
  assert.deepEqual(hide.map(rule => [rule.at, rule.decls.display]), [['@container fdesk (max-width: 719px)', 'none']])
  const fill = rules.filter(rule => rule.selectors.includes('.kd-w.expanded'))
  assert.deepEqual(fill.map(rule => [rule.at, rule.decls['grid-column']]), [['@container fdesk (min-width: 720px)', '1/-1']])
})
