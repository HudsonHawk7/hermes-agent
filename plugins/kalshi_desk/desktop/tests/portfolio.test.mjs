// The portfolio model without a DOM: /live laid over the /portfolio shape, orders grouped by market, what a sell may
// still sell, history in words, its filter, and the fee lines.
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  SOURCE_LABELS, eventWords, feeEvents, filterHistory, livePortfolio, ordersByMarket, sellRoom, sourceLabel,
} from '../src/portfolio-model.mjs'

const M1 = 'KXBTC15M-M1'
const M2 = 'KXBTC15M-M2'

function portfolio(extra = {}) {
  return {
    mode: 'paper',
    source: 'paper',
    as_of_ms: 0,
    summary: {
      value_cents: 9996, cash_cents: 9736, positions_value_cents: 200, reserved_cents: 60, change_today_cents: -4,
      change_today_pct: -0.04, day_start_value_cents: 10000, unrealized_cents: -4, unrealized_pct: -1.96, realized_cents: 0,
      fees_paid_cents: 0,
    },
    positions: [
      { key: `${M1}:yes`, ticker: M1, side: 'yes', contracts: 2, cost_cents: 124, mark_cents: 60, mark_source: 'list', value_cents: 120, unrealized_cents: -4, day_start_mark_cents: 58, change_cents: 2 },
      { key: `${M2}:yes`, ticker: M2, side: 'yes', contracts: 2, cost_cents: 80, mark_cents: 40, mark_source: 'list', value_cents: 80, unrealized_cents: 0, day_start_mark_cents: null, change_cents: null },
    ],
    orders: [
      { id: 'paper-9', ticker: M2, action: 'buy', side: 'no', contracts: 2, filled: 0, limit_cents: 30, current_cents: 39, current_kind: 'ask', current_source: 'list' },
      { id: 'paper-10', ticker: M1, action: 'sell', side: 'yes', contracts: 1, filled: 0, limit_cents: 70, current_cents: 60, current_kind: 'bid', current_source: 'list' },
      { id: 'paper-11', ticker: M2, action: 'sell', side: 'yes', contracts: 3, filled: 2, limit_cents: 45, current_cents: 40, current_kind: 'bid', current_source: 'list' },
    ],
    history: [],
    ...extra,
  }
}

const live = markets => ({ live: { markets }, portfolio: portfolio() })

test('before the first read there is no portfolio, and a source reads as its label', () => {
  assert.equal(livePortfolio({ portfolio: null }), null)
  assert.equal(livePortfolio({ portfolio: { positions: [] } }), null, 'a shape with no summary is not drawn')
  assert.equal(sourceLabel({ source: 'paper' }), 'Paper portfolio')
  assert.equal(sourceLabel({ source: 'live' }), 'Kalshi account')
  assert.equal(sourceLabel(null), SOURCE_LABELS.paper)
})

test('with no /live quote a position keeps the mark the portfolio sent, not live, and the summary is the one sent', () => {
  const drawn = livePortfolio({ live: null, portfolio: portfolio() })
  assert.equal(drawn.positions[0].mark_cents, 60)
  assert.equal(drawn.positions[0].live, false)
  assert.deepEqual(drawn.summary, portfolio().summary)
  assert.deepEqual(drawn.notes, [], 'missing lists come back empty')
})

test('a /live bid re-marks each position, its value, unrealized and change today, and the summary follows from the day-start value', () => {
  const drawn = livePortfolio(live({
    [M1]: { yes_bid_dollars: '0.6600', yes_ask_dollars: '0.6700', no_bid_dollars: '0.3300', no_ask_dollars: '0.3400', quote_source: 'book' },
    [M2]: { yes_bid_dollars: '0.4300', yes_ask_dollars: '0.4400', no_bid_dollars: '0.5600', no_ask_dollars: '0.5700', stale: true },
  }))
  const [one, two] = drawn.positions
  assert.deepEqual([one.mark_cents, one.mark_source, one.value_cents, one.unrealized_cents, one.unrealized_pct, one.change_cents, one.live, one.stale],
    [66, 'book', 132, 8, 6.45, 8, true, false])
  assert.deepEqual([two.mark_cents, two.mark_source, two.value_cents, two.unrealized_cents, two.change_cents, two.stale],
    [43, 'list', 86, 6, null, true], 'no day-start mark: the change is not known; a stale quote says so')
  assert.deepEqual(
    [drawn.summary.value_cents, drawn.summary.positions_value_cents, drawn.summary.change_today_cents, drawn.summary.change_today_pct, drawn.summary.unrealized_cents, drawn.summary.unrealized_pct],
    [10014, 218, 14, 0.14, 14, 6.86],
  )
  assert.equal(drawn.summary.cash_cents, 9736, 'cash is as sent')
  assert.deepEqual(drawn.orders.map(order => [order.id, order.current_cents, order.current_source]),
    [['paper-9', 57, 'list'], ['paper-10', 66, 'book'], ['paper-11', 43, 'list']], 'a buy is priced at its ask, a sell at its bid')
})

test('6 and 13: a stale /live row marks the position at its price with its age, and a stale mark the portfolio sent keeps its age', () => {
  const state = live({ [M1]: { yes_bid_dollars: '0.5200', quote_source: 'book', stale: true, quote_ts_ms: 6000 } })
  state.live.server_ms = 10000
  state.liveAt = 50000
  const [one] = livePortfolio(state, 51000).positions
  assert.deepEqual([one.mark_cents, one.mark_source, one.stale, one.age_ms], [52, 'book', true, 5000], 'the row is 4 s old, plus 1 s since /live answered')
  const sent = portfolio()
  sent.positions[1] = { ...sent.positions[1], mark_source: 'book', stale: true, age_ms: 4000 }
  const [, two] = livePortfolio({ live: null, portfolio: sent }).positions
  assert.deepEqual([two.mark_cents, two.live, two.stale, two.age_ms], [40, false, true, 4000])
  const [fresh] = livePortfolio({ live: null, portfolio: portfolio() }).positions
  assert.deepEqual([fresh.stale, fresh.age_ms], [false, null])
})

test('an account that sends no day-start value moves its sent change by what the marks moved', () => {
  const state = live({ [M1]: { yes_bid_dollars: '0.6100' } })
  state.portfolio.summary = { ...state.portfolio.summary, day_start_value_cents: null }
  const drawn = livePortfolio(state)
  assert.equal(drawn.summary.value_cents, 9998, 'M1 at 61¢ (+2), M2 at the 40¢ sent')
  assert.equal(drawn.summary.change_today_cents, -2, 'the sent −4 moved by +2')
})

test('orders group under their market in the order the markets first appear', () => {
  const groups = ordersByMarket(portfolio().orders)
  assert.deepEqual(groups.map(group => [group.ticker, group.orders.map(order => order.id)]), [[M2, ['paper-9', 'paper-11']], [M1, ['paper-10']]])
  assert.deepEqual(ordersByMarket(null), [])
})

test('a sell may sell what is held less what other resting sells already cover; paper never sells short', () => {
  const book = portfolio()
  assert.deepEqual(sellRoom(book, M1, 'yes'), { held: 2, covered: 1, free: 1 })
  assert.deepEqual(sellRoom(book, M2, 'yes'), { held: 2, covered: 1, free: 1 }, 'a part-filled sell covers only what is left of it')
  assert.deepEqual(sellRoom(book, M1, 'no'), { held: 0, covered: 0, free: 0 })
  assert.deepEqual(sellRoom({ positions: [{ ticker: M1, side: 'yes', contracts: 1 }], orders: [{ ticker: M1, side: 'yes', action: 'sell', contracts: 3, filled: 0 }] }, M1, 'yes'),
    { held: 1, covered: 3, free: 0 })
  assert.deepEqual(sellRoom(null, M1, 'yes'), { held: 0, covered: 0, free: 0 })
})

const HISTORY = [
  { id: 'e7', kind: 'edit', action: 'buy', side: 'no', ticker: M2, reason: null },
  { id: 'e6', kind: 'expire', action: 'sell', side: 'yes', ticker: M1, reason: 'the market closed with the sell resting' },
  { id: 'e5', kind: 'cancel', action: 'buy', side: 'no', ticker: M2, reason: 'cancelled on the desk' },
  { id: 'e4', kind: 'settle', side: 'yes', result: 'no', ticker: M1 },
  { id: 'e3', kind: 'close', side: 'yes', ticker: M1, fee_cents: 2 },
  { id: 'e2', kind: 'sell', side: 'yes', ticker: M2, title: 'Fed above 4%?', fee_cents: 1 },
  { id: 'e1', kind: 'fill', side: 'no', ticker: M2, fee_cents: null },
]

test('each history event reads in words', () => {
  assert.deepEqual(HISTORY.map(eventWords), [
    'Edited buy NO', 'Expired sell YES', 'Cancelled buy NO', 'Settled NO', 'Closed YES at the bid', 'Sold YES', 'Bought NO',
  ])
  assert.equal(eventWords({ kind: 'settle', side: 'yes', result: '' }), 'Settled with no result')
})

test('the history filter keeps one market\'s lines, and lines holding every typed word in their words, market name or reason', () => {
  assert.deepEqual(filterHistory(HISTORY, { ticker: M1 }).map(event => event.id), ['e6', 'e4', 'e3'])
  assert.deepEqual(filterHistory(HISTORY, { text: 'NO' }).map(event => event.id), ['e7', 'e5', 'e4', 'e1'], 'case does not matter')
  assert.deepEqual(filterHistory(HISTORY, { text: 'market closed' }).map(event => event.id), ['e6'], 'a reason matches')
  assert.deepEqual(filterHistory(HISTORY, { text: 'fed' }).map(event => event.id), ['e2'], 'the market title matches')
  assert.deepEqual(filterHistory(HISTORY, { text: 'bitcoin', nameOf: ticker => (ticker === M1 ? 'Bitcoin above $93,250' : ticker) }).map(event => event.id), ['e6', 'e4', 'e3'],
    'the name the desk gives a market matches')
  assert.deepEqual(filterHistory(HISTORY, { ticker: M2, text: 'sold' }).map(event => event.id), ['e2'])
  assert.deepEqual(filterHistory(HISTORY, { text: '   ' }).length, HISTORY.length, 'blank words filter nothing')
  assert.deepEqual(filterHistory(null), [])
})

test('the Fees tab lists every trade that pays a fee: buys, sales and closes', () => {
  assert.deepEqual(feeEvents(HISTORY).map(event => event.id), ['e3', 'e2', 'e1'])
  assert.deepEqual(feeEvents(undefined), [])
})
