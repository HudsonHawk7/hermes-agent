// Market: pick a series, a time window and a strike; see the selected market against the live spot, its quotes to
// the tenth of a cent, and a chart (LIVE = the spot tail against the line; 5m/15m/1H = the contract's own one-minute
// bars, with this desk's paper fills marked). The last settled markets are their own list, never mixed into the
// open ones. Markets are named in plain words, the ticker in small type under the name.
import { useEffect, useId, useRef, useState } from 'react'
import { h } from '../jsx.mjs'
import { clockLabel, closesLabel, isSettled, lineGeometry, oldWords, quoteLine, quoteSaid, quoteWord, rowBadge, sourceWords, strikeLines, strikeWindow, usdText, volumeText } from '../format.mjs'
import { PinButton, red } from '../ui.mjs'
import { restReason } from '../pane.mjs'
import { registerWidget } from '../registry.mjs'
import { RANGES, RANGE_MINUTES, flashClass, marketQuote, namer, quoteAgeMs, selectedMarket, spotPrice, watchlistTickers } from '../store.mjs'

const RANGE_WORDS = { live: 'LIVE', '5m': '5m', '15m': '15m', '1h': '1H' }
const NEAR_SPOT = 12

function marketSearchText(row, words) {
  return `${row.ticker} ${words} ${row.title || ''} ${row.yes_sub_title || ''} ${row.line ?? ''}`.toLowerCase()
}

// What the market asks of the spot, in words: the line to beat (or stay under, or the range), and how far the
// spot is from it right now. `way` colours the gap green when YES is winning, red when it is not.
function beatWords(market, spot) {
  const strikes = strikeLines(market)
  const price = spot == null || spot === '' || !Number.isFinite(Number(spot)) ? null : Number(spot)
  if (strikes.kind === 'range') {
    const target = `${usdText(strikes.floor)} to ${usdText(strikes.cap)}`
    if (price == null) return { label: 'Range', target, diff: null, way: '' }
    if (price < strikes.floor) return { label: 'Range', target, diff: `${usdText(strikes.floor - price)} under the range`, way: 'down' }
    if (price > strikes.cap) return { label: 'Range', target, diff: `${usdText(price - strikes.cap)} over the range`, way: 'down' }
    return { label: 'Range', target, diff: 'inside the range', way: 'up' }
  }
  if (strikes.kind == null) return { label: 'To beat', target: 'not in the quote', diff: null, way: '' }
  const under = strikes.kind === 'below'
  const strike = strikes.lines[0]
  const label = under ? 'Stay under' : 'To beat'
  if (price == null) return { label, target: usdText(strike), diff: null, way: '' }
  const delta = price - strike
  if (Math.abs(delta) < 0.005) return { label, target: usdText(strike), diff: 'even with the line', way: '' }
  return { label, target: usdText(strike), diff: `${delta > 0 ? '+' : '−'}${usdText(Math.abs(delta))} ${delta > 0 ? 'over' : 'under'}`, way: (delta > 0) !== under ? 'up' : 'down' }
}

// The words each chart line carries: the one line to beat or stay under, or both edges of a range.
function lineWords(market) {
  const strikes = strikeLines(market)
  const words = new Map()
  if (strikes.kind === 'range') {
    words.set(strikes.floor, `range from ${usdText(strikes.floor)}`)
    words.set(strikes.cap, `range to ${usdText(strikes.cap)}`)
  } else if (strikes.kind) {
    words.set(strikes.lines[0], `${strikes.kind === 'below' ? 'stay under' : 'to beat'} ${usdText(strikes.lines[0])}`)
  }
  return { values: strikes.lines, words }
}

// A line chart drawn at the width it is shown, so its type stays real type at the dock and wide alike.
function LineChart({ points, lines, marks, valueText, scaleText, minSpan, label, timeZone }) {
  const box = useRef(null)
  const [width, setWidth] = useState(560)
  useEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return undefined
    const watcher = new ResizeObserver(entries => {
      const next = Math.round(entries[0].contentRect.width)
      if (next >= 240) setWidth(next)
    })
    watcher.observe(node)
    return () => watcher.disconnect()
  }, [])
  const height = 200
  const g = lineGeometry(points, { width, height, lines: lines.values, marks, minSpan })
  if (g.empty) return null
  const right = width - g.pad.r
  const ink = 'var(--ui-text-secondary)'
  const at = ms => clockLabel(new Date(ms).toISOString(), timeZone)
  const offAbove = g.lines.filter(line => line.off === 'above')
  const offBelow = g.lines.filter(line => line.off === 'below')
  return h('div', { ref: box, className: 'kd-chart' },
    h('svg', { viewBox: `0 0 ${width} ${height}`, width, height, role: 'img', 'aria-label': label },
      ...g.ticks.map((tick, index) => h('g', { key: `tick-${index}` },
        h('line', { x1: g.pad.l, y1: tick.y, x2: right, y2: tick.y, stroke: 'var(--ui-stroke-secondary)' }),
        h('text', { x: g.pad.l - 8, y: tick.y + 4, textAnchor: 'end', fontSize: 13, fill: ink }, scaleText(tick.v)))),
      ...g.lines.filter(line => line.y != null).map(line => h('g', { key: `line-${line.value}`, 'data-line': String(line.value) },
        h('line', { x1: g.pad.l, y1: line.y, x2: right, y2: line.y, stroke: 'var(--ui-yellow)', strokeWidth: 1.4, strokeDasharray: '6 5' }),
        h('text', { x: g.pad.l + 4, y: line.y - 6, fontSize: 13, fill: 'var(--kd-amber)' }, lines.words.get(line.value) || usdText(line.value)))),
      offAbove.length
        ? h('text', { x: g.pad.l + 4, y: g.pad.t + 12, fontSize: 13, fill: 'var(--kd-amber)' }, `${offAbove.map(line => lines.words.get(line.value)).join(', ')}: above this chart`)
        : null,
      offBelow.length
        ? h('text', { x: g.pad.l + 4, y: height - g.pad.b - 6, fontSize: 13, fill: 'var(--kd-amber)' }, `${offBelow.map(line => lines.words.get(line.value)).join(', ')}: below this chart`)
        : null,
      h('path', { d: g.area, fill: 'var(--ui-cyan)', fillOpacity: 0.14 }),
      h('path', { d: g.path, fill: 'none', stroke: 'var(--ui-cyan)', strokeWidth: 2, strokeLinejoin: 'round', strokeLinecap: 'round' }),
      ...g.marks.map((mark, index) => h('g', { key: `mark-${index}`, className: 'kd-fill-mark', 'data-mark': mark.label },
        h('title', null, mark.label),
        h('rect', { x: mark.x - 5, y: mark.y - 5, width: 10, height: 10, transform: `rotate(45 ${mark.x} ${mark.y})`, fill: 'var(--ui-bg-card)', stroke: 'var(--kd-amber)', strokeWidth: 2 }))),
      h('circle', { className: 'kd-dot', cx: g.dot.x, cy: g.dot.y, r: 4, fill: 'var(--ui-cyan)' }),
      h('text', { x: g.dot.x + 8, y: g.dot.y + 4, fontSize: 13, fontWeight: 600, fill: 'var(--kd-accent)' }, valueText(g.dot.v)),
      h('text', { x: g.pad.l, y: height - 6, fontSize: 13, fill: ink }, at(g.first)),
      h('text', { x: right, y: height - 6, fontSize: 13, fill: ink, textAnchor: 'end' }, at(g.last))),
    g.marks.length ? h('p', { className: 'fdesk-fine kd-mark-key' }, `◆ ${g.marks.length === 1 ? 'your paper fill' : `your ${g.marks.length} paper fills`} on this chart: ${g.marks.map(mark => mark.label).join('; ')}`) : null,
  )
}

// This desk's paper fills on the market, on the YES price scale: a NO fill at 40¢ sits where YES is 60¢.
function fillMarks(rows) {
  const marks = []
  for (const row of rows || []) {
    for (const fill of (row && Array.isArray(row.fills) ? row.fills : [])) {
      const t = Date.parse(fill && fill.at)
      const price = Number(fill && fill.price_cents)
      if (!Number.isFinite(t) || !Number.isFinite(price)) continue
      const SIDE = String(row.side).toUpperCase()
      marks.push({ t, v: row.side === 'no' ? 100 - price : price, label: `${SIDE} ${fill.contracts} at ${price}¢` })
    }
  }
  return marks
}

function MarketChart({ state, store, market }) {
  const range = state.selection.range
  const timeZone = state.shot && state.shot.timezone
  let body
  if (range === 'live') {
    const tail = (state.live && state.live.spot_tail) || []
    const points = tail.map(point => ({ t: Number(point[0]), v: Number(point[1]) }))
    const lines = lineWords(market)
    body = points.length
      ? h(LineChart, { points, lines, marks: [], valueText: usdText, scaleText: usdText, minSpan: 5, timeZone, label: `Spot, last ${Math.max(1, Math.round((points[points.length - 1].t - points[0].t) / 60000))} minutes, against ${[...lines.words.values()].join(' and ') || 'no line'}` })
      : h('p', { className: 'fdesk-fine kd-chart-empty' }, state.live ? 'The spot stream has sent no points yet.' : 'Waiting for the live feed.')
  } else {
    const minutes = RANGE_MINUTES[range]
    const history = state.history
    if (!market) body = null
    else if (!history || history.ticker !== market.ticker) body = h('p', { className: 'fdesk-fine kd-chart-empty' }, 'Reading this market’s one-minute bars…')
    else if (history.error) body = red(`Bars read failed: ${history.error}`)
    else {
      const all = history.bars
        .filter(bar => bar && bar.yes_close_cents != null && bar.end_period_ts != null)
        .map(bar => ({ t: Number(bar.end_period_ts) * 1000, v: Number(bar.yes_close_cents) }))
      // a settled market's bars end at its close: the window ends there too, not at the wall clock
      const end = isSettled(market) && all.length ? Math.max(...all.map(point => point.t)) : store.now()
      const points = all.filter(point => point.t >= end - minutes * 60000 && point.t <= end)
      const marks = fillMarks(history.rows)
      const cents = value => `${Math.round(value)}¢`
      body = points.length
        ? h(LineChart, { points, lines: { values: [], words: new Map() }, marks, valueText: cents, scaleText: cents, minSpan: 4, timeZone, label: `Yes price, one-minute bars, ${minutes} minutes${marks.length ? `, with ${marks.length} paper fill${marks.length === 1 ? '' : 's'} marked` : ''}` })
        : h('p', { className: 'fdesk-fine kd-chart-empty' }, `No one-minute bars for this market in the last ${minutes} minutes${isSettled(market) ? ' before its close' : ''}.`)
    }
  }
  return h('div', { className: 'kd-chartbox' },
    body,
    state.history && state.history.rowsError && range !== 'live' ? red(`Your paper fills on this market could not be read: ${state.history.rowsError}`) : null,
    h('div', { className: 'kd-ranges', role: 'group', 'aria-label': 'Chart range' },
      ...RANGES.map(name => h('button', { key: name, type: 'button', 'aria-pressed': name === range ? 'true' : 'false', onClick: () => store.setRange(name) }, RANGE_WORDS[name])),
      h('span', { className: 'note' }, range === 'live' ? 'Spot against the line' : 'Yes price, one-minute bars')),
  )
}

// "4 s old" for a quote /live sent as stale, in amber beside the dimmed number; null for a fresh one.
function staleWords(state, store, row) {
  if (!row || row.stale !== true) return null
  return oldWords(quoteAgeMs(state, row, store.now()))
}

function QuoteBox({ state, store, market, side }) {
  const settled = isSettled(market)
  const ask = quoteSaid(market, side, 'ask')
  const SIDE = side === 'yes' ? 'Yes' : 'No'
  const old = settled ? null : staleWords(state, store, market)
  return h('button', { type: 'button', className: `kd-qbtn ${side}`, 'aria-pressed': state.ticket.side === side ? 'true' : 'false', onClick: () => store.setTicket({ side, auto: true }) },
    h('span', { className: 'l' }, SIDE),
    h('span', { className: `v kd-num ${old ? 'kd-stale-v ' : ''}${flashClass(state, `${market.ticker}:${side}_ask_dollars`)}` }, settled ? (market.result === side ? '$1' : '0¢') : ask),
    h('span', { className: 's kd-num' },
      settled
        ? `settled ${market.result}`
        : market.missing ? 'the live feed has no quote for this market' : quoteLine(market, side),
      old ? h('span', { className: 'kd-old' }, ` · ${old}`) : null))
}

function MarketHead({ state, store, market, spot, words }) {
  if (!market) {
    return h('div', { className: 'kalshi-quote-card' }, h('p', { className: 'fdesk-fine' }, 'No open market in this read.'))
  }
  const timeZone = state.shot && state.shot.timezone
  const beat = beatWords(market, spot)
  return h('div', { className: 'kalshi-quote-card' },
    h('div', { className: 'kd-mhead' },
      h('div', { className: 'kd-mname' },
        h('div', { className: 'kd-mtitle-row' },
          h('div', { className: 'kd-mtitle' }, words),
          h(PinButton, { ticker: market.ticker, words, pinned: watchlistTickers(state).includes(market.ticker), onPin: store.pin })),
        h('div', { className: 'kd-mtick' }, `${market.ticker} · ${closesLabel(market, timeZone)}`)),
      h('div', { className: 'kd-beat' },
        h('div', { className: 'l' }, `${beat.label} `, h('b', { className: 'kd-num' }, beat.target)),
        h('div', { className: `spot kd-num ${flashClass(state, 'spot')}` }, spot == null ? 'spot not in this read' : usdText(spot)),
        beat.diff ? h('div', { className: `diff kd-num ${beat.way}` }, beat.diff) : null)),
    h('div', { className: 'kd-quotes' },
      h(QuoteBox, { state, store, market, side: 'yes' }),
      h(QuoteBox, { state, store, market, side: 'no' })),
    isSettled(market) ? null : h(SourceLine, { state, store, market }),
  )
}

// Where these prices came from: the order book and its age, or Kalshi's listed quote.
function SourceLine({ state, store, market }) {
  const words = sourceWords(market, quoteAgeMs(state, market, store.now()))
  if (!words) return null
  return h('p', { className: 'kd-srcline', 'data-source': market.quote_source }, sentenceCase(words))
}

function sentenceCase(text) {
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

function StrikeRow({ state, store, row, on, name }) {
  const quote = marketQuote(state, row)
  const timeZone = state.shot && state.shot.timezone
  const words = name(quote)
  const old = staleWords(state, store, quote)
  const dim = old ? 'kd-stale-v ' : ''
  const said = old ? `, ${old}` : ''
  return h('div', { className: 'kd-strike-wrap' }, h('button', { type: 'button', className: `fdesk-row kd-strike${on ? ' on' : ''}${old ? ' stale' : ''}`, 'data-ticker': row.ticker, 'aria-pressed': on ? 'true' : 'false', onClick: () => store.selectMarket(row.ticker) },
    h('span', { className: 'kd-sname' },
      h('span', { className: 'title' }, words),
      h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(quote, timeZone)} · vol ${volumeText(quote.volume_fp)}`,
        old ? h('span', { className: 'kd-old' }, ` · ${old}`) : null)),
    quote.missing
      ? h('span', { className: 'kd-px kd-nofresh' }, quoteWord(quote, 'yes', 'ask'))
      : [
        h('span', { key: 'yes', className: `kd-px kd-num ${dim}${flashClass(state, `${row.ticker}:yes_ask_dollars`)}`, 'aria-label': `Yes ask ${quoteWord(quote, 'yes', 'ask')}${said}` }, quoteWord(quote, 'yes', 'ask')),
        h('span', { key: 'no', className: `kd-px kd-num ${dim}${flashClass(state, `${row.ticker}:no_ask_dollars`)}`, 'aria-label': `No ask ${quoteWord(quote, 'no', 'ask')}${said}` }, quoteWord(quote, 'no', 'ask')),
      ]),
  h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

function SettledRow({ state, store, row, on, name }) {
  const badge = rowBadge(row)
  const words = name(row)
  return h('div', { className: 'kd-strike-wrap' },
    h('button', { type: 'button', className: `fdesk-row kd-strike${on ? ' on' : ''}`, 'data-ticker': row.ticker, 'aria-pressed': on ? 'true' : 'false', onClick: () => store.selectMarket(row.ticker) },
      h('span', { className: 'kd-sname' },
        h('span', { className: 'title' }, words),
        h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(row, state.shot && state.shot.timezone)}`)),
      h('span', { className: 'kd-px kd-result' }, h('span', { className: `fdesk-badge ${badge.kind}` }, badge.kind === 'yes' || badge.kind === 'no' ? `${badge.label} won` : badge.label))),
    h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

export const SEARCH_WAIT_MS = 400

// One market found across Kalshi: its event and outcome in Kalshi's words, when it closes, its Yes and No asks
// from Kalshi's list; a click opens it on the desk (Market card, book, ticket and review follow).
function FoundRow({ state, store, row, timeZone, onOpened }) {
  const outcome = row.yes_sub_title || row.title || row.ticker
  const words = row.event_title && row.event_title !== outcome ? `${row.event_title}: ${outcome}` : outcome
  return h('li', { className: 'kd-found', 'data-ticker': row.ticker },
    h('button', {
      type: 'button',
      className: 'kd-found-open',
      onClick: () => {
        store.selectMarket(row.ticker, row)
        onOpened(words)
      },
    },
    h('span', { className: 'kd-sname' },
      h('span', { className: 'title' }, words),
      h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(row, timeZone)}`)),
    h('span', { className: 'kd-found-px kd-num', 'aria-label': `Yes ask ${quoteWord(row, 'yes', 'ask')}, No ask ${quoteWord(row, 'no', 'ask')}` },
      `Yes ${quoteWord(row, 'yes', 'ask')} · No ${quoteWord(row, 'no', 'ask')}`)),
    h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

// "Search all of Kalshi": every open Kalshi market by its words, asked 400 ms after the typing stops, at most 25
// rows. A failed or turned-away read is said in Kalshi's words; nothing is retried behind the owner's back.
function KalshiSearch({ state, store }) {
  const [query, setQuery] = useState('')
  const [found, setFound] = useState({ status: 'idle', answer: null, error: null })
  const [opened, setOpened] = useState('')
  const timer = useRef(null)
  const asked = useRef(0)
  useEffect(() => () => {
    if (timer.current != null) store.cancel(timer.current)
  }, [store])
  async function run(words) {
    timer.current = null
    const mine = ++asked.current
    setFound({ status: 'busy', answer: null, error: null })
    try {
      const answer = await store.searchKalshi(words)
      if (mine === asked.current) setFound({ status: 'done', answer: answer && Array.isArray(answer.results) ? answer : { results: [], notes: [] }, error: null })
    } catch (error) {
      if (mine === asked.current) setFound({ status: 'error', answer: null, error: restReason(error) })
    }
  }
  function change(value) {
    setQuery(value)
    setOpened('')
    if (timer.current != null) store.cancel(timer.current)
    timer.current = null
    asked.current += 1
    const words = value.trim()
    if (words.length < 2) {
      setFound({ status: words ? 'short' : 'idle', answer: null, error: null })
      return
    }
    setFound({ status: 'waiting', answer: null, error: null })
    timer.current = store.later(() => run(words), SEARCH_WAIT_MS)
  }
  const timeZone = state.shot && state.shot.timezone
  const answer = found.answer
  let body = null
  if (found.status === 'short') body = h('p', { className: 'fdesk-fine kd-search-say' }, 'Type at least 2 characters to search Kalshi.')
  else if (found.status === 'waiting' || found.status === 'busy') body = h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, 'Searching Kalshi…')
  else if (found.status === 'error') body = h('p', { className: 'kalshi-null fdesk-null kd-search-error', role: 'alert' }, found.error)
  else if (found.status === 'done') {
    const notes = (answer.notes || []).map((note, index) => h('p', { key: `note-${index}`, className: 'fdesk-fine kd-search-note' }, note))
    body = answer.results.length
      ? h('div', null,
        h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, answer.total > answer.results.length
          ? `The first ${answer.results.length} of ${answer.total} open markets that match, soonest close first.`
          : `${answer.results.length} open market${answer.results.length === 1 ? '' : 's'} match, soonest close first.`),
        h('ul', { className: 'kd-found-list', 'aria-label': 'Kalshi markets found' },
          ...answer.results.map(row => h(FoundRow, { key: row.ticker, state, store, row, timeZone, onOpened: setOpened }))),
        ...notes)
      : h('div', null, h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, `No open Kalshi market matches “${query.trim()}”.`), ...notes)
  }
  return h('section', { className: 'kd-kalshi-search', 'aria-label': 'Search all of Kalshi' },
    h('input', { className: 'fdesk-search', type: 'search', placeholder: 'Search all of Kalshi: a word, a name, a ticker', 'aria-label': 'Search all of Kalshi', value: query, onChange: event => change(event.target.value) }),
    body,
    opened ? h('p', { className: 'kd-book-set kd-search-opened', role: 'status' }, `${opened} is open on the desk.`) : null)
}

function MarketWidget({ state, store }) {
  const [query, setQuery] = useState('')
  const [showAll, setShowAll] = useState(false)
  const uid = useId()
  const seriesSeen = useRef([])
  const markets = state.markets
  if (markets && Array.isArray(markets.series)) seriesSeen.current = markets.series
  const market = selectedMarket(state)
  const spot = spotPrice(state)
  const name = namer(state, store.now())
  const open = markets && Array.isArray(markets.open) ? markets.open : []
  const settled = markets && Array.isArray(markets.settled) ? markets.settled : []
  const pickedTicker = market ? market.ticker : null
  const needle = query.trim().toLowerCase()
  const matches = needle ? open.filter(row => marketSearchText(row, name(row)).includes(needle)) : open
  const view = needle || showAll ? { rows: matches, hidden: 0 } : strikeWindow(matches, spot, NEAR_SPOT, pickedTicker)
  const shown = view.rows.map(row => row.ticker)
  useEffect(() => {
    store.watch(`market${uid}`, shown)
    return () => store.watch(`market${uid}`, [])
  }, [store, uid, shown.join(',')])
  const chosenSeries = state.selection.series || (markets && markets.selected_series)
  const events = markets && Array.isArray(markets.events) ? markets.events : []
  const settledTitle = `kd-settled-title${uid}`
  return h('section', { className: 'kd-market' },
    seriesSeen.current.length
      ? h('div', { className: 'kd-series', role: 'group', 'aria-label': 'Series' },
        ...seriesSeen.current.map(item => h('button', { key: item.ticker, type: 'button', className: 'kd-ghost', 'aria-pressed': item.ticker === chosenSeries ? 'true' : 'false', onClick: () => store.setSeries(item.ticker) }, item.label || item.ticker)))
      : null,
    events.length
      ? h('label', { className: 'kd-event' }, 'Time window',
        h('select', { value: markets.selected_event || '', onChange: event => store.setEvent(event.target.value) },
          ...events.map(item => h('option', { key: item.event_ticker, value: item.event_ticker }, item.sub_title || item.title || item.event_ticker))))
      : null,
    h(KalshiSearch, { state, store }),
    h(MarketHead, { state, store, market, spot, words: market ? name(market) : '' }),
    h(MarketChart, { state, store, market }),
    h('input', { className: 'fdesk-search', type: 'search', placeholder: 'Search this list: strike, time or ticker', 'aria-label': 'Search markets', value: query, onChange: event => setQuery(event.target.value) }),
    state.marketsError ? red(`The markets list could not be read: ${state.marketsError}`) : null,
    markets && markets.error ? red(markets.error) : null,
    !markets
      ? (state.marketsError ? null : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the markets…'))
      : h('div', null,
        h('p', { className: 'fdesk-fine kd-list-say' }, markets.partial
          ? `Open markets, a partial list: Kalshi did not list them all in time.${state.selection.kept ? ' The market you picked is not in it and stays picked until Kalshi says it closed.' : ''} Click one to chart and trade it.`
          : 'Open markets. Click one to chart and trade it.'),
        h('div', { className: 'kd-list-head' }, h('span', null, 'Market'), h('span', null, 'Yes ask'), h('span', null, 'No ask')),
        view.rows.length
          ? h('div', { className: 'kalshi-market-rows' }, ...view.rows.map(row => h(StrikeRow, { key: row.ticker, state, store, row, name, on: row.ticker === pickedTicker })))
          : h('p', { className: 'fdesk-fine' }, open.length ? 'No match. Try a strike, a time or a ticker.' : 'No open market in this series right now.'),
        !needle && open.length > NEAR_SPOT
          ? h('div', { className: 'kd-more' },
            h('span', { className: 'fdesk-fine' }, showAll ? `All ${open.length} strikes.` : `The ${NEAR_SPOT} strikes nearest the spot, of ${open.length}.`),
            h('button', { type: 'button', className: 'kd-ghost', onClick: () => setShowAll(!showAll) }, showAll ? `Show the ${NEAR_SPOT} nearest the spot` : `Show all ${open.length}`))
          : null,
        h('section', { className: 'kd-settled', 'aria-labelledby': settledTitle },
          h('h3', { id: settledTitle }, 'Last settled, how each ended'),
          settled.length
            ? h('div', { className: 'kalshi-settled-rows' }, ...settled.map(row => h(SettledRow, { key: row.ticker, state, store, row, name, on: row.ticker === pickedTicker })))
            : h('p', { className: 'fdesk-fine' }, 'No settled market in this series yet.'))),
  )
}

registerWidget({ id: 'market', title: 'Market', defaultOn: true, span: 6, minSpan: 3, dock: null, render: MarketWidget })
