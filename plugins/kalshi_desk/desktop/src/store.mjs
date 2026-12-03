// The pane's one store, shared by the right-dock pane and the full page. React-free: widgets read `state` and call
// the actions; the store owns every read of the backend (through the `rest` and `load` doors it is given) and the
// three timers, which run only while the desk is on screen: /live every second, /markets/list every 30 s, /snapshot
// on the bot's poll setting or the backend default (every 5 s until a read succeeds).
import { LAG, LIVE_MS, MARKETS_MS, STALE_MS, askFor, restReason, snapshotIntervalMs, startPolling } from './pane.mjs'
import { ageSeconds, clockSeconds, marketWords, openingTicker, unitsOf } from './format.mjs'
import { readLayout, writeLayout } from './layout.mjs'

export const RANGES = ['live', '5m', '15m', '1h']
export const RANGE_MINUTES = { '5m': 5, '15m': 15, '1h': 60 }
export const LIVE_TIMEOUT_MS = 4000
const TAIL_POINTS = 900
const MAX_WATCH = 60
const QUOTE_FIELDS = ['yes_bid_dollars', 'yes_ask_dollars', 'no_bid_dollars', 'no_ask_dollars', 'last_price_dollars']
const PRICE_FIELDS = [...QUOTE_FIELDS, 'yes_bid_cents', 'yes_ask_cents', 'no_bid_cents', 'no_ask_cents', 'last_cents']

export const BOOT_SHOT = {
  lag: LAG,
  ticket: { live_orders_enabled: null, live_message: 'kalshi.live_orders_enabled is NULL. Real orders are off.', api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' },
}

function blankSelection(range = 'live') {
  return { series: null, event: null, ticker: null, range }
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

// A market row with the freshest quote laid over it: /live's view of that ticker when it has one. A ticker the last
// /live answer was asked for and left out is stale on the backend: its old numbers are dropped, never shown.
export function marketQuote(state, row) {
  if (!row) return null
  const live = state.live && state.live.markets ? state.live.markets[row.ticker] : null
  if (live) return { ...row, ...live }
  if (state.live && Array.isArray(state.liveAsked) && state.liveAsked.includes(row.ticker)) {
    const blank = { ...row, stale: true }
    for (const field of PRICE_FIELDS) blank[field] = null
    return blank
  }
  return row
}

export function selectedMarket(state) {
  const ticker = selectedTicker(state)
  if (!ticker) return null
  const shot = state.shot || {}
  const markets = state.markets || {}
  const lists = [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : []]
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

// A ticker the desk holds or lists, as the row it knows best (for a name), else null.
export function knownMarket(state, ticker) {
  const shot = state.shot || {}
  const markets = state.markets || {}
  const history = state.history && state.history.market ? [state.history.market] : []
  for (const list of [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : [], history]) {
    const row = Array.isArray(list) ? list.find(item => item && item.ticker === ticker) : null
    if (row) return row
  }
  return null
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

const FEED_SILENT = { kalshi: 'Kalshi quotes are not answering.', book: 'The order book is not answering.', spot: 'The spot stream is not answering.' }

// The LIVE chip in words. Fresh only when every feed is ok and the quotes and spot are under 3 s old, counting the
// time since this answer arrived; anything else is "Delayed" with the reason in plain sentences.
export function liveStatus(state, now, timeZone) {
  const live = state.live
  if (!live) {
    if (state.liveError) return { fresh: false, word: 'Not live', clock: null, age: null, lines: [`The live read failed: ${state.liveError}`] }
    return { fresh: false, word: 'Connecting', clock: null, age: null, lines: [] }
  }
  const drift = Math.max(0, now - (state.liveAt ?? now))
  const feed = live.feed || {}
  const lines = []
  if (state.liveError) lines.push(`The live read failed: ${state.liveError}. The numbers shown are from the last answer.`)
  if (feed.running === false) lines.push('The live feed is not running.')
  for (const name of ['kalshi', 'book', 'spot']) {
    const part = feed[name]
    if (part && part.ok === false) lines.push(part.note || FEED_SILENT[name])
  }
  const quotes = feed.kalshi && feed.kalshi.age_ms != null ? Number(feed.kalshi.age_ms) + drift : null
  const kalshiOk = !(feed.kalshi && feed.kalshi.ok === false)
  if (kalshiOk && quotes == null) lines.push('No Kalshi quote has arrived yet.')
  if (kalshiOk && quotes != null && quotes > STALE_MS) lines.push(`Quotes are ${ageSeconds(quotes)} s old.`)
  const spot = feed.spot && feed.spot.age_ms != null && feed.spot.ok !== false ? Number(feed.spot.age_ms) + drift : null
  if (spot != null && spot > STALE_MS) lines.push(`Spot is ${ageSeconds(spot)} s old.`)
  const fresh = lines.length === 0
  return {
    fresh,
    word: fresh ? 'Live' : 'Delayed',
    clock: live.server_ms != null ? clockSeconds(live.server_ms, timeZone) : null,
    age: quotes == null ? null : `quotes ${ageSeconds(quotes)} s old`,
    lines,
  }
}

// ---- /live --------------------------------------------------------------------------------------------------

function watchList(ticker, watched) {
  return [...new Set(watched)].filter(item => item && item !== ticker).slice(0, MAX_WATCH)
}

export function liveQuery(ticker, watched, sinceSeq) {
  const others = watchList(ticker, watched)
  const parts = []
  if (ticker) parts.push(`ticker=${encodeURIComponent(ticker)}`)
  if (others.length) parts.push(`tickers=${others.map(encodeURIComponent).join(',')}`)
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

// With AUTO on, the ticket's limit is the selected market's ask on the ticket's side, every time either moves.
function syncTicket(state) {
  const ticket = state.ticket
  if (!ticket.auto) return state
  const ask = askFor(selectedMarket(state), ticket.side)
  const limit = ask == null ? '' : ask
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
    tick: 0,
    flash: {},
    markets: null,
    marketsError: null,
    history: null,
    selection: blankSelection(),
    ticket: { side: 'yes', count: 1, limit: '', auto: true },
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
    abandonLive()
    const patch = {
      selection: blankSelection(state.selection.range),
      markets: null,
      marketsError: null,
      history: null,
      live: null,
      liveAsked: [],
      liveError: null,
      flash: {},
      ticket: { ...state.ticket, auto: true },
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
    } catch (error) {
      if (ask !== shotAsk || disposed) return
      // the GM's 404 of 12/1 was exactly this promise, rejected and unread: the pane stayed on its boot state
      set({ shot: { ...state.shot, read_error: restReason(error) } })
    }
    snapshotPoll.follow()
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

  async function liveTick() {
    if (disposed || !visible() || liveBusy) return
    const mine = ++liveReq
    liveBusy = true
    const ticker = selectedTicker(state)
    const others = watchList(ticker, [...watched.values()].flat())
    const askedSeq = liveSeq
    let answer
    try {
      answer = await withTimeout(rest(liveQuery(ticker, others, askedSeq)))
    } catch (error) {
      if (mine !== liveReq) return
      liveBusy = false
      set({ liveError: restReason(error), flash: {} })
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
      set({ live: { ...answer, spot_tail: [] }, liveAsked: asked, liveError: null, liveAt: now(), tick: state.tick + 1, flash: {} })
      liveTick()
      return
    }
    liveSeq = answer.seq ?? null
    const merged = { ...answer, spot_tail: mergeTail(restarted ? null : prev && prev.spot_tail, answer.spot_tail) }
    set({ live: merged, liveAsked: asked, liveError: null, liveAt: now(), tick: state.tick + 1, flash: liveChanges(prev, merged) })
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
      // a pinned window that ended and left the list: the desk moves to the list's opening market, not a dead one
      const unpin = pinned && !listed(answer.open) && !listed(answer.settled)
      const before = selectedTicker(state)
      set({
        markets: answer,
        marketsError: null,
        ...(unpin ? { selection: { ...state.selection, ticker: null }, ticket: { ...state.ticket, auto: true } } : {}),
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

  return {
    get state() { return state },
    now,
    subscribe(fn) {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    arm() {
      if (disposed) return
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
    selectMarket(ticker) {
      set({ selection: { ...state.selection, ticker: ticker || null }, ticket: { ...state.ticket, auto: true } })
      if (state.selection.range !== 'live') loadHistory()
      abandonLive()
      liveTick()
    },
    setSeries(series) {
      set({ selection: { ...blankSelection(state.selection.range), series: series || null }, markets: null, marketsError: null, ticket: { ...state.ticket, auto: true } })
      loadMarkets()
    },
    setEvent(event) {
      set({ selection: { ...state.selection, event: event || null, ticker: null }, markets: null, marketsError: null, ticket: { ...state.ticket, auto: true } })
      loadMarkets()
    },
    setRange(range) {
      if (!RANGES.includes(range)) return
      set({ selection: { ...state.selection, range } })
      const history = state.history
      if (range !== 'live' && (!history || history.ticker !== selectedTicker(state) || history.minutes !== RANGE_MINUTES[range])) loadHistory()
    },
    setTicket(patch) {
      const next = { ...state.ticket, ...(typeof patch === 'function' ? patch(state.ticket) : patch) }
      set({ ticket: { side: next.side === 'no' ? 'no' : 'yes', count: next.count, limit: next.limit, auto: next.auto === true } })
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
    async addPaperFill(body) {
      checkOwner()
      return afterWrite(await rest('/paper', { method: 'POST', body }))
    },
    async closePaper(id) {
      checkOwner()
      return afterWrite(await rest('/paper/close', { method: 'POST', body: { id } }))
    },
  }
}
