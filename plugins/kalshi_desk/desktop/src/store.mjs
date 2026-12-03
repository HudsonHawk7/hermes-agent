// The pane's one store, shared by the right-dock pane and the full page. React-free: widgets read `state` and call
// the actions; the store owns every read of the backend (through the `rest` and `load` doors it is given) and the
// three timers, which run only while the desk is on screen: /live every second, /markets/list every 30 s, /snapshot
// on the bot's poll setting or the backend default (every 5 s until a read succeeds).
import { LAG, LIVE_MS, MARKETS_MS, STALE_MS, askFor, restReason, snapshotIntervalMs, startPolling } from './pane.mjs'
import { ageSeconds, bidCents, clockSeconds, heldRows, isSettled, marketWords, openingTicker, unitsOf } from './format.mjs'
import { readLayout, writeLayout } from './layout.mjs'

export const RANGES = ['live', '5m', '15m', '1h']
export const RANGE_MINUTES = { '5m': 5, '15m': 15, '1h': 60 }
export const LIVE_TIMEOUT_MS = 4000
const TAIL_POINTS = 900
const MAX_WATCH = 60
export const MAX_BOOKS = 8
const QUOTE_FIELDS = ['yes_bid_dollars', 'yes_ask_dollars', 'no_bid_dollars', 'no_ask_dollars', 'last_price_dollars']
const PRICE_FIELDS = [...QUOTE_FIELDS, 'yes_bid_cents', 'yes_ask_cents', 'no_bid_cents', 'no_ask_cents', 'last_cents']

export const BOOT_SHOT = {
  lag: LAG,
  ticket: { api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' },
}

// `outside` is the row of a market picked from outside the list on screen (a search result, a position or a pin in
// another series): the list's 30 s re-read keeps it selected instead of moving to the list's opening market. `kept`
// marks a market picked from the list that a later read did not carry but that has not ended: `outside` holds its
// last row so it stays named, and it is let go when Kalshi says it ended.
function blankSelection(range = 'live') {
  return { series: null, event: null, ticker: null, range, outside: null, kept: false }
}

// Kalshi's statuses for a market that no longer trades.
const ENDED_STATUSES = new Set(['closed', 'settled', 'determined', 'finalized', 'disputed', 'amended'])

// True when Kalshi's own row says the market has ended: a result, an ended status, or its close time has passed.
export function marketEnded(row, nowMs) {
  if (!row) return false
  if (isSettled(row) || ENDED_STATUSES.has(String(row.status || '').toLowerCase())) return true
  const closes = Date.parse(row.close_time || '')
  return Number.isFinite(closes) && closes <= nowMs
}

// A new market (or series, or owner) starts the ticket over: a buy whose limit follows the ask.
function freshTicket(ticket) {
  return { ...ticket, auto: true, action: 'buy' }
}

function listsTicker(markets, ticker) {
  const has = list => Array.isArray(list) && list.some(row => row && row.ticker === ticker)
  return Boolean(markets && ticker && (has(markets.open) || has(markets.settled)))
}

// ---- selectors: what a widget reads -------------------------------------------------------------------------

// The market the desk is on: the one picked, else the list's opening market (the strike nearest the spot for one
// event's strikes, the soonest window for a 15-minute series), else the snapshot's.
export function selectedTicker(state) {
  if (state.selection.ticker) return state.selection.ticker
  const open = state.markets && Array.isArray(state.markets.open) ? state.markets.open : []
  const opening = openingTicker(open, spotPrice(state))
  if (opening) return opening
  const shot = state.shot || {}
  return shot.selected && shot.selected.ticker ? shot.selected.ticker : null
}

// A market row with the freshest quote laid over it: /live's view of that ticker when it has one. /live sends an old
// quote for up to 15 s marked `stale` with its age, and it is shown that way (dimmed, its age said). A ticker the
// last /live answer was asked for and has nothing at all for is `missing`: no number is shown for it.
export function marketQuote(state, row) {
  if (!row) return null
  const live = state.live && state.live.markets ? state.live.markets[row.ticker] : null
  if (live) return { ...row, ...live }
  if (state.live && Array.isArray(state.liveAsked) && state.liveAsked.includes(row.ticker)) {
    const blank = { ...row, missing: true }
    for (const field of PRICE_FIELDS) blank[field] = null
    return blank
  }
  return row
}

// How long ago /live drew from its source: the server's own age plus the time since this answer arrived.
function drift(state, now) {
  return Math.max(0, now - (state.liveAt ?? now))
}

// How old a market row's prices are, in ms: the book's age when it is priced from the book, the listed quote's when
// it is listed. Null for a row /live has not priced.
export function quoteAgeMs(state, row, now) {
  if (!row || row.missing || !state.live || state.live.server_ms == null) return null
  const at = row.quote_ts_ms ?? row.ts_ms
  if (at == null) return null
  return Math.max(0, Number(state.live.server_ms) - Number(at)) + drift(state, now)
}

// The order book /live holds for a ticker (the selected market's `book`, or one of the asked-for `books`), or null.
export function bookFor(state, ticker) {
  const live = state.live
  if (!live || !ticker) return null
  if (live.books && live.books[ticker]) return live.books[ticker]
  return live.book && live.book.ticker === ticker ? live.book : null
}

// Why a paper buy or Close on this market waits, in a sentence, or null: /live holds its book but it is stale.
// The backend reads a fresh book itself for every fill; the buttons stay off so a stale ladder is never acted on.
export function staleBookReason(state, ticker, now) {
  const book = bookFor(state, ticker)
  if (!book || book.stale !== true) return null
  const age = book.age_ms == null ? null : Number(book.age_ms) + drift(state, now)
  return `The order book for this market is ${age == null ? 'old' : `${Math.round(age / 1000)} s old`}; buying and closing wait for a fresh one.`
}

// The held positions as `{ ticker, side, opened_at }`, newest first: the portfolio's when it has been read, else the
// snapshot's paper rows.
export function heldPositions(state) {
  const portfolio = state.portfolio
  if (portfolio && Array.isArray(portfolio.positions)) return portfolio.positions.filter(item => item && item.ticker)
  const paper = state.shot && state.shot.paper
  return heldRows(paper && Array.isArray(paper.placements) ? paper.placements : [])
    .slice()
    .sort((a, b) => String(b.opened_at || '').localeCompare(String(a.opened_at || '')))
}

// The books the pane asks /live for: the markets with positions first, newest position first, then the selected
// market, MAX_BOOKS at most. The backend adds the pinned markets after these while there is room, and always reads
// the selected market's own book.
export function booksAsked(state, ticker) {
  return [...new Set([...heldPositions(state).map(row => row.ticker), ticker].filter(Boolean))].slice(0, MAX_BOOKS)
}

// The pinned tickers, newest pin first (kalshi.watchlist, read with the snapshot).
export function watchlistTickers(state) {
  const watch = state.shot && state.shot.watchlist
  return watch && Array.isArray(watch.tickers) ? watch.tickers.filter(Boolean) : []
}

// True when the desk reads from a stand-in address, not the market (kalshi.public_base_url and its two siblings).
export function readingTestData(state) {
  const fromLive = state.live && state.live.endpoints
  const fromShot = state.shot && state.shot.endpoints
  return Boolean((fromLive && fromLive.test_data) || (!fromLive && fromShot && fromShot.test_data))
}

export function selectedMarket(state) {
  const ticker = selectedTicker(state)
  if (!ticker) return null
  const shot = state.shot || {}
  const markets = state.markets || {}
  const outside = state.selection.outside && state.selection.outside.ticker === ticker ? [state.selection.outside] : []
  const lists = [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : [], outside]
  for (const list of lists) {
    const row = Array.isArray(list) ? list.find(item => item && item.ticker === ticker) : null
    if (row) return marketQuote(state, row)
  }
  return marketQuote(state, { ticker })
}

// A market row's plain-word name on this desk: its zone, its today, and the series labels the list sent.
export function namer(state, now) {
  const options = { timeZone: state.shot && state.shot.timezone, now, series: state.markets && state.markets.series }
  return row => marketWords(row, options)
}

// A ticker the desk holds or lists, as the row it knows best (for a name), else null. A market outside the list on
// screen (a pin, a position in another series) is known from the row /live sent for it.
export function knownMarket(state, ticker) {
  const shot = state.shot || {}
  const markets = state.markets || {}
  const history = state.history && state.history.market ? [state.history.market] : []
  const outside = state.selection && state.selection.outside ? [state.selection.outside] : []
  for (const list of [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : [], history, outside]) {
    const row = Array.isArray(list) ? list.find(item => item && item.ticker === ticker) : null
    if (row) return row
  }
  const live = state.live && state.live.markets ? state.live.markets[ticker] : null
  return live && typeof live === 'object' ? { ...live, ticker } : null
}

// A paper row's market in plain words when the desk knows that market's strikes, else its ticker.
export function tickerName(state, now, ticker) {
  const row = knownMarket(state, ticker)
  return row ? namer(state, now)(row) : ticker
}

export function spotPrice(state) {
  if (state.live && state.live.spot && state.live.spot.price != null) return state.live.spot.price
  if (state.markets && state.markets.spot && state.markets.spot.price != null) return state.markets.spot.price
  return state.shot && state.shot.spot != null ? state.shot.spot : null
}

// The CSS class a number wears for the second after it changed: green up, red down. Two names per direction so a
// number that moves the same way twice in a row replays the flash.
export function flashClass(state, key) {
  const way = state.flash ? state.flash[key] : null
  return way ? `kd-fx-${way}-${state.tick % 2}` : ''
}

// The chip's three lanes, in the order a price is built: the book, Kalshi's listed quote, the spot.
export const CHIP_LANES = [
  { name: 'book', label: 'book', source: 'Kalshi' },
  { name: 'kalshi', label: 'list', source: 'Kalshi' },
  { name: 'spot', label: 'spot', source: 'Coinbase' },
]

// The feed's own limits, fixed ages whatever a lane's backoff: older than STALE_MS (pane.mjs) is behind (amber,
// said); older than DROP_MS is gone, never shown as an age.
export const DROP_MS = 15000

const STREAM_DOWN = /spot stream (reconnecting|unavailable)/

// A lane's trouble in a few plain words, from its cause: who answered how.
function causeWords(part, source) {
  const cause = String((part && part.cause) || '')
  if (/\b429\b/.test(cause)) return `${source} is turning reads away (429)`
  if (STREAM_DOWN.test(cause)) return 'the Coinbase stream is down, so spot is read once a second'
  if (/loop (could not start|stopped)/.test(cause)) return `the ${source} reader stopped and restarts on its own`
  if (cause && !/timed out|timeout/i.test(cause)) return `${source} did not answer`
  return `${source} answered slowly`
}

function sentence(text) {
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

// A lane reading cleanly again at a slower interval (/live's `recovering`): what is true now, not what went wrong.
// Its prices are old only because it reads less often for a while, so the banner says when that ends.
function recoveringWords(part, late) {
  const back = part && part.recovering
  if (!back || part.cause) return null
  const seconds = Math.max(0, Math.ceil((Number(back.in_ms) - late) / 1000))
  return `${back.source || 'Kalshi'} is answering again; reads are back to every ${Number(back.back_to_ms) / 1000} s in ${seconds} s.`
}

// True when the last /live answer is older than DROP_MS: nothing in it may be shown as current any more.
export function liveExpired(state, now) {
  return state.live != null && state.liveAt != null && now - state.liveAt > DROP_MS
}

// One lane's chip text: its age; "starting" before its first read; "reconnecting" past DROP_MS (never a big age).
function laneText(label, age) {
  if (age == null) return `${label} starting`
  if (age > DROP_MS) return `${label} reconnecting`
  return `${label} ${ageSeconds(age)} s`
}

// The LIVE chip and the one banner line under the top bar. The chip says each lane's age ("book 0.3 s · list 0.9 s
// · spot 0.1 s"), amber when that lane is older than STALE_MS (a fixed 3 s, whatever its backoff) or not ok. Fresh
// only when every lane is in time and nothing is wrong; anything else is "Delayed" with ONE plain sentence, the worst
// lane's. A spot read by REST because the Coinbase stream is down is said in the banner without making it Delayed.
export function liveStatus(state, now, timeZone) {
  const dropped = state.liveDropped === true || liveExpired(state, now)
  const live = dropped ? null : state.live
  if (!live) {
    const word = state.liveError ? 'Not live' : (dropped ? 'Reconnecting' : 'Connecting')
    const banner = state.liveError
      ? `The live read failed: ${state.liveError}`
      : (dropped ? 'Reconnecting to the live feed; the last prices were over 15 s old and are not shown.' : null)
    return { fresh: false, word, clock: null, lanes: [], banner }
  }
  const late = drift(state, now)
  const feed = live.feed || {}
  const lanes = CHIP_LANES.map(({ name, label, source }) => {
    const part = feed[name] || {}
    const age = part.age_ms != null ? Number(part.age_ms) + late : null
    const amber = part.ok === false || (age != null && age > STALE_MS)
    return { name, label, source, part, age, amber, text: laneText(label, age), note: part.note || null }
  })
  let banner = null
  let trouble = true
  if (state.liveError) {
    banner = `The live read failed: ${state.liveError}. Showing the last numbers.`
  } else if (feed.running === false) {
    banner = 'The live feed is not running.'
  } else {
    const behind = lanes
      .filter(lane => lane.part.stale_ms != null || (lane.age != null && lane.age > STALE_MS && lane.age <= DROP_MS))
      .map(lane => ({ lane, ms: lane.part.stale_ms != null ? Number(lane.part.stale_ms) + late : lane.age }))
      .filter(item => item.ms <= DROP_MS)
      .sort((a, b) => b.ms - a.ms)[0]
    const failing = lanes.filter(lane => lane.part.ok === false).sort((a, b) => (b.age ?? Infinity) - (a.age ?? Infinity))[0]
    const streamDown = lanes.find(lane => lane.name === 'spot' && STREAM_DOWN.test(String(lane.part.cause || '')))
    if (behind) {
      banner = recoveringWords(behind.lane.part, late)
        || `Prices are ${Math.round(behind.ms / 1000)} s behind: ${causeWords(behind.lane.part, behind.lane.source)}. Showing the last ones.`
    } else if (failing) {
      banner = `${sentence(causeWords(failing.part, failing.source))}.`
    } else if (lanes[1].age == null) {
      banner = 'No Kalshi quote has arrived yet.'
    } else if (streamDown) {
      banner = `${sentence(causeWords(streamDown.part, streamDown.source))}.`
      trouble = false
    } else {
      trouble = false
    }
  }
  const fresh = !trouble && !lanes.some(lane => lane.amber)
  return {
    fresh,
    word: fresh ? 'Live' : 'Delayed',
    clock: live.server_ms != null ? clockSeconds(live.server_ms, timeZone) : null,
    lanes,
    banner,
  }
}

// ---- /live --------------------------------------------------------------------------------------------------

function watchList(ticker, watched) {
  return [...new Set(watched)].filter(item => item && item !== ticker).slice(0, MAX_WATCH)
}

export function liveQuery(ticker, watched, sinceSeq, books = []) {
  const others = watchList(ticker, watched)
  const booked = [...new Set(books)].filter(Boolean).slice(0, MAX_BOOKS)
  const parts = []
  if (ticker) parts.push(`ticker=${encodeURIComponent(ticker)}`)
  if (others.length) parts.push(`tickers=${others.map(encodeURIComponent).join(',')}`)
  if (booked.length) parts.push(`books=${booked.map(encodeURIComponent).join(',')}`)
  if (sinceSeq != null) parts.push(`since_seq=${sinceSeq}`)
  return parts.length ? `/live?${parts.join('&')}` : '/live'
}

// The spot tail arrives whole on the first read and as the newer points after; keyed by time, capped at 15 minutes.
export function mergeTail(old, fresh) {
  const points = new Map()
  for (const point of [...(old || []), ...(fresh || [])]) {
    if (Array.isArray(point) && Number.isFinite(Number(point[0]))) points.set(Number(point[0]), point)
  }
  return [...points.values()].sort((a, b) => Number(a[0]) - Number(b[0])).slice(-TAIL_POINTS)
}

// A backend that started again: a new `boot`, or (from a backend that sends none) a sequence that went backwards.
export function liveRestarted(prev, next) {
  if (!prev || !next) return false
  if (prev.boot != null && next.boot != null) return prev.boot !== next.boot
  return prev.seq != null && next.seq != null && Number(next.seq) < Number(prev.seq)
}

// Which numbers moved between two /live answers: the spot, each quote of each market, each book level's size.
export function liveChanges(prev, next) {
  const out = {}
  if (!prev || !next) return out
  const compare = (key, before, after) => {
    if (before == null || after == null || before === after) return
    out[key] = after > before ? 'up' : 'down'
  }
  const number = value => (value == null || value === '' || !Number.isFinite(Number(value)) ? null : Number(value))
  compare('spot', number(prev.spot && prev.spot.price), number(next.spot && next.spot.price))
  for (const [ticker, row] of Object.entries(next.markets || {})) {
    const before = prev.markets ? prev.markets[ticker] : null
    if (!before) continue
    for (const field of QUOTE_FIELDS) compare(`${ticker}:${field}`, unitsOf(before[field]), unitsOf(row[field]))
  }
  if (prev.book && next.book && prev.book.ticker === next.book.ticker) {
    for (const side of ['yes_bids', 'no_bids']) {
      const sizes = new Map((prev.book[side] || []).map(level => [level[1], Number(level[2])]))
      for (const level of next.book[side] || []) compare(`book:${side}:${level[1]}`, sizes.has(level[1]) ? sizes.get(level[1]) : null, Number(level[2]))
    }
  }
  return out
}

// With AUTO on, the ticket's limit is the selected market's ask on the ticket's side (a buy) or its bid rounded down
// (a sell), every time either moves.
function syncTicket(state) {
  const ticket = state.ticket
  if (!ticket.auto) return state
  const market = selectedMarket(state)
  const price = ticket.action === 'sell' ? bidCents(market, ticket.side) : askFor(market, ticket.side)
  const limit = price == null ? '' : price
  return limit === ticket.limit ? state : { ...state, ticket: { ...ticket, limit } }
}

// ---- the store ----------------------------------------------------------------------------------------------

export function createDesk({
  rest, load, visible, schedule, clear,
  now = () => Date.now(),
  later = (fn, ms) => setTimeout(fn, ms),
  cancel = id => clearTimeout(id),
  storage = null,
  widgets = [],
}) {
  let state = {
    shot: BOOT_SHOT,
    live: null,
    liveAsked: [],
    liveError: null,
    liveAt: null,
    liveDropped: false,
    tick: 0,
    flash: {},
    markets: null,
    marketsError: null,
    history: null,
    selection: blankSelection(),
    ticket: { action: 'buy', side: 'yes', count: 1, limit: '', auto: true },
    portfolio: null,
    portfolioError: null,
    layout: readLayout(storage, widgets),
    layoutKept: storage != null,
    switching: null,
  }
  const listeners = new Set()
  const watched = new Map()
  let disposed = false
  let liveBusy = false
  let liveReq = 0
  let liveSeq = null
  let pendingOwner = null
  let shotAsk = 0
  let marketsAsk = 0
  let historyAsk = 0
  let portfolioAsk = 0

  function set(patch) {
    state = syncTicket({ ...state, ...patch })
    for (const fn of listeners) fn(state)
  }

  // Drop a /live read in flight: its answer was asked for a market, an owner or a pane that is no longer current.
  function abandonLive() {
    liveReq += 1
    liveBusy = false
  }

  // A new bot behind the same pane: its own desk, its own markets, its own sequence numbers. Nothing of the
  // previous bot's selection, tail or desk carries over; until its snapshot answers, the desk says it is reading.
  function followOwner(owner, rereadSnapshot) {
    pendingOwner = rereadSnapshot ? owner : null
    liveSeq = null
    historyAsk += 1
    portfolioAsk += 1
    abandonLive()
    const patch = {
      selection: blankSelection(state.selection.range),
      markets: null,
      marketsError: null,
      history: null,
      live: null,
      liveDropped: false,
      liveAsked: [],
      liveError: null,
      flash: {},
      ticket: freshTicket(state.ticket),
      portfolio: null,
      portfolioError: null,
    }
    if (rereadSnapshot) Object.assign(patch, { shot: { ...BOOT_SHOT, owner }, switching: owner })
    set(patch)
    if (rereadSnapshot) refresh()
    loadMarkets()
  }

  // Only the newest snapshot read applies: a slow older answer never overwrites a newer one.
  async function refresh() {
    if (disposed || !visible()) return
    const ask = ++shotAsk
    try {
      const next = await load()
      if (ask !== shotAsk || disposed) return
      const before = state.shot
      const arrived = pendingOwner != null && next && next.owner === pendingOwner
      set({ shot: next, switching: arrived ? null : state.switching })
      if (arrived) pendingOwner = null
      else if (pendingOwner == null && before && before.owner && next && next.owner && before.owner !== next.owner) followOwner(next.owner, false)
      await loadPortfolio()
    } catch (error) {
      if (ask !== shotAsk || disposed) return
      // the GM's 404 of 12/1 was exactly this promise, rejected and unread: the pane stayed on its boot state
      set({ shot: { ...state.shot, read_error: restReason(error) } })
    }
    snapshotPoll.follow()
  }

  // The portfolio rides the snapshot's timer and every write; its numbers between reads move with /live (the
  // Portfolio widget lays the live bids over it). Only the newest read applies.
  async function loadPortfolio() {
    if (disposed) return
    const ask = ++portfolioAsk
    try {
      const answer = await rest('/portfolio')
      if (ask !== portfolioAsk || disposed) return
      if (!answer || typeof answer !== 'object' || !answer.summary || !Array.isArray(answer.positions)) {
        set({ portfolioError: 'the portfolio came back without its summary and positions' })
        return
      }
      set({ portfolio: answer, portfolioError: null })
    } catch (error) {
      if (ask === portfolioAsk && !disposed) set({ portfolioError: restReason(error) })
    }
  }

  // A /live that never answers is given up after LIVE_TIMEOUT_MS, said on the chip, and the next tick asks again.
  function withTimeout(promise) {
    return new Promise((resolve, reject) => {
      const timer = later(() => reject(new Error(`the live read took over ${LIVE_TIMEOUT_MS / 1000} s; asking again`)), LIVE_TIMEOUT_MS)
      Promise.resolve(promise).then(
        value => { cancel(timer); resolve(value) },
        error => { cancel(timer); reject(error) },
      )
    })
  }

  // A pane back after a long hide holds a /live answer past DROP_MS: it is dropped before anything draws it, and the
  // chip says it is reconnecting until the next answer.
  function expireLive() {
    if (!liveExpired(state, now())) return
    liveSeq = null
    set({ live: null, liveAsked: [], liveDropped: true, flash: {} })
  }

  async function liveTick() {
    if (disposed || !visible()) return
    expireLive()
    if (liveBusy) return
    const mine = ++liveReq
    liveBusy = true
    const ticker = selectedTicker(state)
    const others = watchList(ticker, [...watched.values()].flat())
    const askedSeq = liveSeq
    let answer
    try {
      answer = await withTimeout(rest(liveQuery(ticker, others, askedSeq, booksAsked(state, ticker))))
    } catch (error) {
      if (mine !== liveReq) return
      liveBusy = false
      set({ liveError: restReason(error), flash: {} })
      expireLive()
      return
    }
    if (mine !== liveReq) return
    liveBusy = false
    if (!answer || typeof answer !== 'object') {
      set({ liveError: 'the live read answered with nothing', flash: {} })
      return
    }
    const shotOwner = state.shot && state.shot.owner
    if (answer.owner && shotOwner && answer.owner !== shotOwner && answer.owner !== pendingOwner) {
      // another bot's answer, asked with the last bot's market and sequence: none of it is kept
      followOwner(answer.owner, true)
      return
    }
    const prev = state.live
    const restarted = liveRestarted(prev, answer)
    const asked = ticker ? [ticker, ...others] : others
    if (restarted && askedSeq != null) {
      // asked with the old process's sequence: its tail is a slice of the new one. Start over from a whole tail.
      liveSeq = null
      set({ live: { ...answer, spot_tail: [] }, liveAsked: asked, liveError: null, liveAt: now(), liveDropped: false, tick: state.tick + 1, flash: {} })
      liveTick()
      return
    }
    liveSeq = answer.seq ?? null
    const merged = { ...answer, spot_tail: mergeTail(restarted ? null : prev && prev.spot_tail, answer.spot_tail) }
    set({ live: merged, liveAsked: asked, liveError: null, liveAt: now(), liveDropped: false, tick: state.tick + 1, flash: liveChanges(prev, merged) })
    if (answer.owner && answer.owner === shotOwner && pendingOwner != null && pendingOwner !== shotOwner) {
      // the switch went back before its snapshot came: the desk on screen is the live owner's again
      pendingOwner = null
      set({ switching: null })
    }
  }

  async function loadMarkets() {
    if (disposed) return
    const ask = ++marketsAsk
    const { series, event } = state.selection
    const query = [series ? `series=${encodeURIComponent(series)}` : null, event ? `event=${encodeURIComponent(event)}` : null].filter(Boolean)
    try {
      const answer = await rest(`/markets/list${query.length ? `?${query.join('&')}` : ''}`)
      if (ask !== marketsAsk || disposed) return
      if (!answer || typeof answer !== 'object' || !Array.isArray(answer.open)) {
        set({ marketsError: 'the markets list came back without its open markets' })
        return
      }
      const pinned = state.selection.ticker
      const listed = list => Array.isArray(list) && list.some(row => row && row.ticker === pinned)
      // A market picked from the list that this read does not carry is let go only once Kalshi says it ended (the
      // window closed or settled); then the desk moves to the list's opening market. A read that missed it (a
      // partial list while Kalshi is slow) keeps it, with its last row. A market picked from outside the list
      // (search, a position, a pin) stays.
      const fromList = pinned && (!state.selection.outside || state.selection.kept)
      const carried = listed(answer.open) || listed(answer.settled)
      let selection = null
      let unpin = false
      if (fromList && !carried) {
        const last = knownMarket(state, pinned) || { ticker: pinned }
        unpin = marketEnded(marketQuote(state, last), now())
        selection = unpin
          ? { ...state.selection, ticker: null, outside: null, kept: false }
          : { ...state.selection, outside: { ...last, ticker: pinned }, kept: true }
      } else if (fromList && state.selection.kept) {
        selection = { ...state.selection, outside: null, kept: false }
      }
      const before = selectedTicker(state)
      set({
        markets: answer,
        marketsError: null,
        ...(selection ? { selection } : {}),
        ...(unpin ? { ticket: freshTicket(state.ticket) } : {}),
      })
      const after = selectedTicker(state)
      if (after !== before) {
        abandonLive()
        liveTick()
      }
      if (state.selection.range !== 'live' && (!state.history || state.history.ticker !== after)) loadHistory()
    } catch (error) {
      if (ask === marketsAsk && !disposed) set({ marketsError: restReason(error) })
    }
  }

  async function loadHistory() {
    if (disposed) return
    const ticker = selectedTicker(state)
    const minutes = RANGE_MINUTES[state.selection.range] || 60
    const ask = ++historyAsk
    if (!ticker) {
      set({ history: null })
      return
    }
    try {
      const answer = await rest(`/market/history?ticker=${encodeURIComponent(ticker)}&minutes=${minutes}`)
      if (ask !== historyAsk || disposed) return
      const body = answer && typeof answer === 'object' ? answer : {}
      set({
        history: {
          ticker,
          minutes,
          market: body.market && typeof body.market === 'object' ? body.market : null,
          bars: Array.isArray(body.bars) ? body.bars : [],
          error: body.bars_error || null,
          rows: Array.isArray(body.rows) ? body.rows : [],
          rowsError: body.rows_error || null,
        },
      })
    } catch (error) {
      if (ask === historyAsk && !disposed) set({ history: { ticker, minutes, market: null, bars: [], error: restReason(error), rows: [], rowsError: null } })
    }
  }

  function listTick() {
    loadMarkets()
    if (state.selection.range !== 'live') loadHistory()
  }

  const snapshotPoll = startPolling({ visible, refresh, schedule, clear, interval: () => snapshotIntervalMs(state.shot) })
  const livePoll = startPolling({ visible, refresh: liveTick, schedule, clear, interval: () => LIVE_MS })
  const listPoll = startPolling({ visible, refresh: listTick, schedule, clear, interval: () => MARKETS_MS })

  // A write while the desk is switching bots would land on the new bot's book under the old bot's numbers.
  function checkOwner() {
    if (pendingOwner != null) throw new Error(`Switching to ${pendingOwner}'s desk; reading it now. Nothing was sent.`)
  }

  async function afterWrite(answer) {
    // the next read applies the quote, so a limit at or above the ask shows its fill at once
    await refresh()
    return answer
  }

  function stop() {
    snapshotPoll.stop()
    livePoll.stop()
    listPoll.stop()
    abandonLive()
  }

  function selectMarket(ticker, row = null) {
    const name = ticker || null
    const outside = name && !listsTicker(state.markets, name)
      ? (row && row.ticker === name ? row : knownMarket(state, name) || { ticker: name })
      : null
    set({ selection: { ...state.selection, ticker: name, outside, kept: false }, ticket: freshTicket(state.ticket) })
    if (state.selection.range !== 'live') loadHistory()
    abandonLive()
    liveTick()
  }

  function setTicket(patch) {
    const next = { ...state.ticket, ...(typeof patch === 'function' ? patch(state.ticket) : patch) }
    set({ ticket: { action: next.action === 'sell' ? 'sell' : 'buy', side: next.side === 'no' ? 'no' : 'yes', count: next.count, limit: next.limit, auto: next.auto === true } })
  }

  return {
    get state() { return state },
    now,
    later,
    cancel,
    subscribe(fn) {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    arm() {
      if (disposed) return
      expireLive()
      snapshotPoll.arm()
      livePoll.arm()
      listPoll.arm()
    },
    stop,
    // The plugin unloaded: timers stop for good and late answers are dropped.
    dispose() {
      disposed = true
      stop()
      listeners.clear()
    },
    get disposed() { return disposed },
    poll: snapshotPoll,
    refresh,
    liveTick,
    loadMarkets,
    loadHistory,
    // A widget names the tickers it shows; /live quotes them with the selected one (60 at most).
    watch(id, tickers) {
      watched.set(id, Array.isArray(tickers) ? tickers.filter(Boolean) : [])
    },
    loadPortfolio,
    // `row` is the market's row when it comes from outside the list on screen (a search result), so the desk can
    // name and trade it before /live has quoted it.
    selectMarket,
    setSeries(series) {
      set({ selection: { ...blankSelection(state.selection.range), series: series || null }, markets: null, marketsError: null, ticket: freshTicket(state.ticket) })
      loadMarkets()
    },
    setEvent(event) {
      set({ selection: { ...state.selection, event: event || null, ticker: null, outside: null, kept: false }, markets: null, marketsError: null, ticket: freshTicket(state.ticket) })
      loadMarkets()
    },
    setRange(range) {
      if (!RANGES.includes(range)) return
      set({ selection: { ...state.selection, range } })
      const history = state.history
      if (range !== 'live' && (!history || history.ticker !== selectedTicker(state) || history.minutes !== RANGE_MINUTES[range])) loadHistory()
    },
    setTicket,
    // A position's Sell: its market on the desk, the ticket in sell mode on its side for every held contract, the
    // limit following the book's bid.
    sellFrom(position, row = null) {
      selectMarket(position.ticker, row)
      setTicket({ action: 'sell', side: position.side, count: Number(position.contracts), auto: true })
    },
    // The layout applies at once; a storage that refuses the write turns the "layout resets on reload" line on.
    setLayout(layout) {
      set({ layout })
      if (storage) {
        const kept = writeLayout(storage, layout)
        if (kept !== state.layoutKept) set({ layoutKept: kept })
      }
    },
    refreshNow() {
      return Promise.all([refresh(), loadMarkets(), liveTick()])
    },
    async saveRule(form) {
      checkOwner()
      return afterWrite(await rest('/opening/rule', {
        method: 'POST',
        body: {
          series: 'KXBTC15M',
          side: form.side,
          max_price_cents: Number(form.max_price_cents),
          contracts: Number(form.contracts),
          max_markets_per_day: Number(form.max_markets_per_day),
          daily_dollar_cap: Number(form.daily_dollar_cap),
          place_within_seconds: form.place_within_seconds === '' || form.place_within_seconds == null ? null : Number(form.place_within_seconds),
          enabled: form.enabled === true,
        },
      }))
    },
    async setupPaper(form) {
      checkOwner()
      // the write is done; a re-read that fails is a read error on the pane, not a failed setup
      return afterWrite(await rest('/paper/setup', { method: 'POST', body: form }))
    },
    // The desk's one mode. Live is the owner's arming click: it names the environment and both caps the desk showed
    // (shot.modes.live), and the backend refuses it when config says otherwise now. Paper is the off.
    async setMode(mode) {
      checkOwner()
      const live = (state.shot && state.shot.modes && state.shot.modes.live) || {}
      const body = mode === 'live'
        ? { mode, environment: live.environment ?? null, order_cap_usd: live.order_cap_usd ?? null, daily_cap_usd: live.daily_cap_usd ?? null }
        : { mode }
      return afterWrite(await rest('/mode', { method: 'POST', body }))
    },
    // A live-desk write the Account widget makes (key, caps, test). It POSTs, then re-reads the snapshot so the mode
    // control sees a newly connected key; the answer is the route's own.
    async liveWrite(path, body) {
      checkOwner()
      return afterWrite(await rest(path, { method: 'POST', body }))
    },
    async liveRead(path) {
      checkOwner()
      return rest(path)
    },
    async addPaperFill(body) {
      checkOwner()
      return afterWrite(await rest('/paper', { method: 'POST', body }))
    },
    async closePaper(id) {
      checkOwner()
      return afterWrite(await rest('/paper/close', { method: 'POST', body: { id } }))
    },
    // A position held over several paper rows closes row by row, oldest first; the first refusal stops it and is
    // thrown, and the desk is re-read either way so what did close shows.
    async closePosition(ids) {
      checkOwner()
      const answers = []
      try {
        for (const id of ids) answers.push(await rest('/paper/close', { method: 'POST', body: { id } }))
      } finally {
        await refresh()
      }
      return answers
    },
    // `{ id }` cancels one resting paper order, `{ ticker }` every one resting on that market.
    async cancelPaper(body) {
      checkOwner()
      return afterWrite(await rest('/paper/cancel', { method: 'POST', body }))
    },
    // `{ id, contracts?, limit_cents? }`: only the fields that changed.
    async editPaper(body) {
      checkOwner()
      return afterWrite(await rest('/paper/edit', { method: 'POST', body }))
    },
    // Pin or unpin a market (kalshi.watchlist). The answer is the list as written; the backend quotes it from the
    // next /live.
    async pin(ticker, pinned) {
      checkOwner()
      const answer = await rest('/watchlist', { method: 'POST', body: { ticker, pinned: pinned === true } })
      if (answer && Array.isArray(answer.tickers)) {
        set({ shot: { ...state.shot, watchlist: { ...(state.shot.watchlist || {}), ...answer, error: null } } })
      }
      return answer
    },
    searchKalshi(query) {
      return rest(`/markets/search?q=${encodeURIComponent(query)}`)
    },
  }
}
