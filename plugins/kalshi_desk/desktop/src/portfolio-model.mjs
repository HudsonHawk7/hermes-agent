// The portfolio as the widgets draw it: the /portfolio shape (README-widgets.md, "The portfolio shape") with /live
// laid over it, so a position's mark, value and change move every second between reads. Pure functions of the
// store's state; the same for a paper portfolio and a Kalshi account.
import { askFor } from './pane.mjs'
import { bidCents } from './format.mjs'
import { knownMarket, marketQuote, quoteAgeMs } from './store.mjs'

export const SOURCE_LABELS = { paper: 'Paper portfolio', live: 'Kalshi account' }

export function sourceLabel(portfolio) {
  return SOURCE_LABELS[portfolio && portfolio.source === 'live' ? 'live' : 'paper']
}

function pct(part, whole) {
  if (part == null || !whole) return null
  return Math.round((part * 10000) / whole) / 100
}

// The /live row of a ticker with the desk's best-known row under it, or null when /live has not quoted it.
function liveQuote(state, ticker) {
  if (!state.live || !state.live.markets || !state.live.markets[ticker]) return null
  return marketQuote(state, knownMarket(state, ticker) || { ticker })
}

function sourceOf(quote) {
  return quote.quote_source === 'book' ? 'book' : 'list'
}

// A position re-marked to the live bid of its side when /live holds one; else as the portfolio sent it. A stale
// row (the stale rule: older than three reads) keeps its price and carries its age, as the Market card shows it.
function markPosition(state, position, now) {
  const quote = liveQuote(state, position.ticker)
  const bid = quote ? bidCents(quote, position.side) : null
  if (bid == null) {
    const stale = position.stale === true
    return { ...position, live: false, stale, age_ms: stale && position.age_ms != null ? Number(position.age_ms) : null }
  }
  const stale = quote.stale === true
  const cost = Number(position.cost_cents || 0)
  const value = bid * Number(position.contracts || 0)
  const unrealized = value - cost
  const start = position.day_start_mark_cents
  return {
    ...position,
    mark_cents: bid,
    mark_source: sourceOf(quote),
    value_cents: value,
    unrealized_cents: unrealized,
    unrealized_pct: pct(unrealized, cost),
    change_cents: start == null ? null : bid - Number(start),
    live: true,
    stale,
    age_ms: stale ? quoteAgeMs(state, quote, now ?? state.liveAt ?? 0) : null,
  }
}

// A resting order's current price on its side: the ask for a buy, the bid for a sell, live when /live has it.
function priceOrder(state, order) {
  const quote = liveQuote(state, order.ticker)
  const price = quote ? (order.action === 'sell' ? bidCents(quote, order.side) : askFor(quote, order.side)) : null
  if (price == null) return order
  return { ...order, current_cents: price, current_source: sourceOf(quote) }
}

// The summary re-added from the re-marked positions: cash and reserved as sent, the positions at their live marks,
// the change against the value the day started at (the sent change moved by the same amount when the account gave
// no day-start value).
function liveSummary(base, positions) {
  if (!positions.some(item => item.live)) return base
  const marked = positions.filter(item => item.value_cents != null)
  const positionsValue = marked.reduce((sum, item) => sum + Number(item.value_cents), 0)
  const value = Number(base.value_cents) - Number(base.positions_value_cents || 0) + positionsValue
  const cost = marked.reduce((sum, item) => sum + Number(item.cost_cents || 0), 0)
  const unrealized = marked.length ? marked.reduce((sum, item) => sum + Number(item.unrealized_cents), 0) : base.unrealized_cents
  const start = base.day_start_value_cents != null
    ? Number(base.day_start_value_cents)
    : (base.change_today_cents == null ? null : Number(base.value_cents) - Number(base.change_today_cents))
  const change = start == null ? null : value - start
  return {
    ...base,
    value_cents: value,
    positions_value_cents: positionsValue,
    unrealized_cents: unrealized,
    unrealized_pct: pct(unrealized, cost),
    change_today_cents: change,
    change_today_pct: change == null ? null : pct(change, start),
  }
}

// The portfolio the widgets draw, or null before the first read. `now` (the store's clock) ages a stale mark.
export function livePortfolio(state, now = null) {
  const portfolio = state.portfolio
  if (!portfolio || typeof portfolio !== 'object' || !portfolio.summary) return null
  const positions = (Array.isArray(portfolio.positions) ? portfolio.positions : []).map(item => markPosition(state, item, now))
  return {
    ...portfolio,
    summary: liveSummary(portfolio.summary, positions),
    positions,
    orders: (Array.isArray(portfolio.orders) ? portfolio.orders : []).map(item => priceOrder(state, item)),
    history: Array.isArray(portfolio.history) ? portfolio.history : [],
    notes: Array.isArray(portfolio.notes) ? portfolio.notes : [],
  }
}

// Resting orders grouped by market, in the order their markets first appear (newest order first).
export function ordersByMarket(orders) {
  const groups = new Map()
  for (const order of orders || []) {
    if (!groups.has(order.ticker)) groups.set(order.ticker, { ticker: order.ticker, title: order.title, orders: [] })
    groups.get(order.ticker).orders.push(order)
  }
  return [...groups.values()]
}

// What a resting sell may still sell on one side of a market: the held contracts less those other resting sells
// already cover.
export function sellRoom(portfolio, ticker, side) {
  const held = (portfolio && Array.isArray(portfolio.positions) ? portfolio.positions : [])
    .filter(item => item.ticker === ticker && item.side === side)
    .reduce((sum, item) => sum + Number(item.contracts || 0), 0)
  const covered = (portfolio && Array.isArray(portfolio.orders) ? portfolio.orders : [])
    .filter(item => item.action === 'sell' && item.ticker === ticker && item.side === side)
    .reduce((sum, item) => sum + Number(item.contracts || 0) - Number(item.filled || 0), 0)
  return { held, covered, free: Math.max(0, held - covered) }
}

const SIDE_WORD = side => (side === 'no' ? 'NO' : 'YES')

// A history line's event in words: "Bought YES", "Sold NO", "Settled YES".
export function eventWords(event) {
  const side = SIDE_WORD(event.side)
  if (event.kind === 'fill') return `Bought ${side}`
  if (event.kind === 'sell') return `Sold ${side}`
  if (event.kind === 'close') return `Closed ${side} at the bid`
  if (event.kind === 'settle') return `Settled ${String(event.result || '').toUpperCase() || 'with no result'}`
  if (event.kind === 'cancel') return `Cancelled ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  if (event.kind === 'expire') return `Expired ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  if (event.kind === 'edit') return `Edited ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  return String(event.kind || '')
}

// The history lines that match: one market's when `ticker` is set, and every word of `text` somewhere in the line's
// words, its market's name or its reason.
export function filterHistory(history, { ticker = null, text = '', nameOf = value => value } = {}) {
  const words = String(text || '').toLowerCase().split(/\s+/).filter(Boolean)
  return (history || []).filter(event => {
    if (ticker && event.ticker !== ticker) return false
    if (!words.length) return true
    const said = `${eventWords(event)} ${event.ticker || ''} ${event.title || ''} ${nameOf(event.ticker)} ${event.reason || ''}`.toLowerCase()
    return words.every(word => said.includes(word))
  })
}

// Every trade that paid a fee (a buy fill, a sale, a close), newest first.
export function feeEvents(history) {
  return (history || []).filter(event => ['fill', 'sell', 'close'].includes(event.kind))
}
