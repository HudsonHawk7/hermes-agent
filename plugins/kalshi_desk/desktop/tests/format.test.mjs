// The desk's words and numbers, checked without a DOM: times in the snapshot's zone, badges, the bar chart's
// geometry, markets in plain words, the strike lines, the paper book's rows, and the fee and break-even arithmetic.
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  averagePrice, barGeometry, bidCents, breakEven, centicentsText, closesLabel, dayKey, feeEstimateCents, feeTrades, fillHistory, heldCost, heldCount, heldRows,
  lagWords, lineGeometry, marketWords, NOT_QUOTED, openPnl, percentText, quoteLine, quotePrice, quoteSaid, quoteWord, restingRows, resultWord, rowBadge, secondsClock, shortClock,
  shortTicker, sourceWords, strikeLines, strikeText, timeLabel, timeLeft, untilCloseWords, volumeText,
} from '../src/format.mjs'

const CT = 'America/Chicago'

test('times are drawn in the zone the snapshot names, in the desk\'s own word for it', () => {
  assert.equal(timeLabel('2026-11-29T08:30:00Z', CT), '2:30 AM CT', 'the snapshot says CT, so does every other time')
  assert.equal(timeLabel('2026-07-01T19:05:00Z', CT), '2:05 PM CT')
  assert.equal(timeLabel('2026-11-29T08:30:00Z', 'America/New_York'), '3:30 AM EST', 'another zone gets its short name')
  assert.equal(timeLabel(null, CT), '—')
  assert.equal(timeLabel('not a time', CT), '—')
})

test('a market row says closes or closed, its result badge, and its volume', () => {
  const open = { ticker: 'KXBTC15M-26NOV290330-30', status: 'active', result: '', close_time: '2026-11-29T08:30:00Z', yes_bid_cents: 59, no_bid_cents: 40, volume_fp: '221758.77' }
  assert.equal(closesLabel(open, CT), 'closes 2:30 AM CT')
  assert.deepEqual(rowBadge(open), { kind: 'open', label: 'Open' })
  assert.equal(volumeText(open.volume_fp), '221,759')
  const no = { ...open, status: 'settled', result: 'no', close_time: '2026-11-29T08:15:00Z' }
  assert.equal(closesLabel(no, CT), 'closed 2:15 AM CT')
  assert.deepEqual(rowBadge(no), { kind: 'no', label: 'NO' })
  assert.deepEqual(rowBadge({ ...open, status: 'settled', result: 'yes' }), { kind: 'yes', label: 'YES' })
  assert.equal(shortTicker(open.ticker), '26NOV290330-30')
  assert.equal(volumeText(null), '—')
})

test('the bar chart hugs this window\'s prices, splits cyan from red at even odds, and names its scale', () => {
  const bars = [
    { end_period_ts: 1796113020, yes_close_cents: 60 },
    { end_period_ts: 1796113080, yes_close_cents: 49 },
    { end_period_ts: 1796113140, yes_close_cents: 59 },
  ]
  const geometry = barGeometry(bars, CT)
  assert.equal(geometry.empty, false)
  assert.equal(geometry.bars.length, 3)
  assert.deepEqual(geometry.bars.map(bar => bar.up), [true, false, true])
  assert.ok(geometry.bars[0].height > geometry.bars[1].height, 'a higher close is a taller bar')
  assert.deepEqual(geometry.ticks.map(tick => tick.label), ['70¢', '55¢', '39¢'])
  assert.match(geometry.bars[0].label, /^\d{1,2}:\d{2} (AM|PM) · 60¢$/)
  assert.equal(barGeometry([], CT).empty, true)
  const low = barGeometry([{ yes_close_cents: 2 }, { yes_close_cents: 4 }], CT)
  assert.deepEqual(low.ticks.map(tick => tick.label), ['20¢', '10¢', '0¢'], 'a 2 cent window is still readable')
})

test('a 0¢ or 100¢ ask is no ask, in the ticket and in words', async () => {
  // real-host run 6 (12/2): four minutes from close the yes book was 0¢/0¢ and the no book 100¢/100¢; the
  // ticket seeded a 0¢ limit as if it were a price
  const { askFor } = await import('../src/pane.mjs')
  const dead = { yes_ask_cents: 0, yes_bid_cents: 0, no_ask_cents: 100, no_bid_cents: 100 }
  assert.equal(askFor(dead, 'yes'), null)
  assert.equal(askFor(dead, 'no'), null)
  assert.equal(askFor({ yes_ask_cents: 24, no_ask_cents: 77 }, 'yes'), 24)
  assert.equal(askFor({ yes_ask_cents: 24, no_ask_cents: 77 }, 'no'), 77)
  assert.equal(quoteWord(dead, 'yes', 'ask'), 'no ask')
  assert.equal(quoteWord(dead, 'no', 'ask'), 'no ask')
  assert.equal(quoteWord({ yes_bid_cents: 59 }, 'yes', 'bid'), '59¢')
  assert.equal(quoteWord({ yes_bid_dollars: '0.0000', yes_bid_cents: 59 }, 'yes', 'bid'), 'no bid', 'the dollar string wins over the whole cents')
})

test('the Real ticket\'s fee estimate follows the schedule, rounded up to the cent', () => {
  assert.equal(feeEstimateCents(10, 59, 0.07), 17, '0.07 x 10 x 0.59 x 0.41 = 16.9 cents, up to 17')
  assert.equal(feeEstimateCents(100, 50, 0.07), 175)
  assert.equal(feeEstimateCents(1, 50, 0.07), 2)
  assert.equal(feeEstimateCents(0, 50, 0.07), null)
  assert.equal(feeEstimateCents(1, 50, null), null)
})

// ---- H: markets in plain words ----------------------------------------------------------------------------------

const NOW = Date.UTC(2026, 11, 3, 15, 20, 0)
const SERIES = [{ ticker: 'KXBTC15M', label: 'BTC 15 minute' }, { ticker: 'KXBTCD', label: 'BTC hourly' }, { ticker: 'KXBTC', label: 'BTC range' }]

test('H: a market reads as its asset, its line and its close, in the snapshot\'s zone', () => {
  const words = row => marketWords(row, { timeZone: CT, now: NOW, series: SERIES })
  assert.equal(words({ ticker: 'KXBTC15M-26DEC031030-30', line: 53056.1, strike_type: 'greater', open_time: '2026-12-03T15:15:00Z', close_time: '2026-12-03T15:30:00Z' }),
    'BTC above $53,056.10 at 9:30 AM (15 min)')
  assert.equal(words({ ticker: 'KXBTCD-26DEC0310-T52699.99', line: 52699.99, strike_type: 'greater', open_time: '2026-12-03T15:00:00Z', close_time: '2026-12-03T16:00:00Z' }),
    'BTC above $52,700 at 10 AM', 'an hour-long window names no minutes, and the .99 edge is the round dollar')
  assert.equal(words({ ticker: 'KXBTC-26DEC0310-B52750', line: 52700, cap: 52799.99, strike_type: 'between', close_time: '2026-12-03T16:00:00Z' }),
    'BTC between $52,700 and $52,800 at 10 AM')
  assert.equal(words({ ticker: 'KXBTCD-26DEC0310-T51999.99', cap: 51999.99, strike_type: 'less', close_time: '2026-12-03T16:00:00Z' }), 'BTC below $52,000 at 10 AM')
  assert.equal(words({ ticker: 'KXBTCD-26DEC0416-T52699.99', line: 52699.99, strike_type: 'greater', close_time: '2026-12-04T22:00:00Z' }), 'BTC above $52,700 at 4 PM on Dec 4',
    'a close on another day names the day')
  assert.equal(marketWords({ ticker: 'KXETH-1', title: 'Ethereum price at 10am?', line: 3000, close_time: '2026-12-03T16:00:00Z' }, { timeZone: CT, now: NOW }), 'Ethereum above $3,000 at 10 AM',
    'no series label: the first word of the market\'s title')
  assert.equal(words({ ticker: 'KXBTC15M-26DEC031030-30', yes_sub_title: 'Target price: $53,056.10' }), 'Target price: $53,056.10', 'no strike: Kalshi\'s own words, never a guessed line')
  assert.equal(words({ ticker: 'KXBTC15M-26DEC031030-30' }), 'KXBTC15M-26DEC031030-30')
  assert.equal(marketWords(null), '—')
})

test('H: strikes in dollars with cents only when they have them, the .99 edge said as the dollar it means', () => {
  assert.equal(strikeText(53056.1), '$53,056.10')
  assert.equal(strikeText('52699.99'), '$52,700')
  assert.equal(strikeText(52000), '$52,000')
  assert.equal(strikeText(52000.5), '$52,000.50')
  assert.equal(strikeText(null), null)
  assert.equal(strikeText('nope'), null)
})

test('H: clocks in the snapshot\'s zone, to the minute for a close and to the second for a fill, dated when not today', () => {
  assert.equal(shortClock('2026-12-03T16:00:00Z', CT, NOW), '10 AM')
  assert.equal(shortClock('2026-12-03T15:30:00Z', CT, NOW), '9:30 AM')
  assert.equal(shortClock('2026-12-04T22:00:00Z', CT, NOW), '4 PM on Dec 4')
  assert.equal(shortClock(null, CT, NOW), '—')
  assert.equal(secondsClock('2026-12-03T15:30:41Z', CT, NOW), '9:30:41 AM')
  assert.equal(secondsClock('2026-12-02T15:30:41Z', CT, NOW), 'Dec 2, 9:30:41 AM')
  assert.equal(secondsClock('not a time', CT, NOW), '—')
  assert.equal(dayKey(Date.UTC(2026, 11, 4, 3, 0, 0), CT), '2026-12-03', '9 PM in Chicago is still the 3rd')
})

test('D: time left to a close, to the second; nothing once it has passed', () => {
  const close = '2026-12-03T15:30:00Z'
  assert.equal(timeLeft(close, Date.UTC(2026, 11, 3, 15, 25, 53)), '4:07')
  assert.equal(timeLeft(close, Date.UTC(2026, 11, 3, 14, 27, 53)), '1:02:07')
  assert.equal(timeLeft(close, Date.UTC(2026, 11, 3, 15, 30, 0)), '0:00')
  assert.equal(timeLeft(close, Date.UTC(2026, 11, 3, 15, 30, 1)), null)
  assert.equal(timeLeft(null, NOW), null)
})

// ---- P11: the lines a market pays on -----------------------------------------------------------------------------

test('P11: an above market has one line, a below (cap-only) market has its cap, a range has both edges', () => {
  assert.deepEqual(strikeLines({ line: 53056.1, strike_type: 'greater' }), { kind: 'above', floor: 53056.1, cap: null, lines: [53056.1] })
  assert.deepEqual(strikeLines({ cap: 52000, strike_type: 'less' }), { kind: 'below', floor: null, cap: 52000, lines: [52000] })
  assert.deepEqual(strikeLines({ line: '52000', strike_type: 'less' }), { kind: 'below', floor: 52000, cap: null, lines: [52000] }, 'a less market Kalshi wrote with a floor')
  assert.deepEqual(strikeLines({ line: 52700, cap: 52799.99 }), { kind: 'range', floor: 52700, cap: 52799.99, lines: [52700, 52799.99] })
  assert.deepEqual(strikeLines({ ticker: 'X' }), { kind: null, floor: null, cap: null, lines: [] })
})

test('P11: the chart draws each line near the data and names the far ones at the edge they lie beyond', () => {
  const points = [{ t: 0, v: 100 }, { t: 60000, v: 101 }]
  const chart = lineGeometry(points, { lines: [100.5, 200, 50], marks: [{ t: 30000, v: 100.2, label: 'YES 2 at 62¢' }, { t: 90000, v: 100, label: 'after the window' }] })
  assert.deepEqual(chart.lines.map(line => [line.value, line.off, typeof line.y]), [[100.5, null, 'number'], [200, 'above', 'object'], [50, 'below', 'object']])
  assert.deepEqual(chart.marks.map(mark => mark.label), ['YES 2 at 62¢'], 'a fill outside the drawn window is not drawn')
  assert.ok(chart.marks[0].x > chart.pad.l && chart.marks[0].x < chart.width - chart.pad.r)
  const near = lineGeometry(points, { lines: [102.5] })
  assert.ok(near.lines[0].y >= near.pad.t, 'a near line joins the scale and sits inside the plot')
  assert.equal(lineGeometry([], {}).empty, true)
})

// ---- P12: a quote names itself once ------------------------------------------------------------------------------

test('P12: a quote line says "ask 62¢" or "ask —", never "ask no ask"; a held-back quote says no fresh quote', () => {
  const row = { yes_ask_dollars: '0.6200', yes_bid_dollars: '0.0000', no_ask_dollars: '0.0420' }
  assert.equal(quotePrice(row, 'yes', 'ask'), '62¢')
  assert.equal(quotePrice(row, 'yes', 'bid'), '—')
  assert.equal(quoteWord(row, 'yes', 'bid'), 'no bid')
  assert.equal(quotePrice(row, 'no', 'ask'), '4.2¢')
  assert.equal(quotePrice({ ...row, missing: true }, 'yes', 'ask'), '—')
  assert.equal(quoteWord({ ...row, missing: true }, 'yes', 'ask'), 'no fresh quote')
  assert.equal(quoteWord({ ...row, stale: true, age_ms: 4000 }, 'yes', 'ask'), '62¢', 'H: a stale quote keeps its price; the widget dims it and says its age')
  assert.equal(quoteWord({ yes_ask_cents: 100 }, 'yes', 'ask'), 'no ask')
})

// ---- the fee and what a paper buy needs to win --------------------------------------------------------------------

test('the fee follows the backend\'s exact arithmetic, and break-even counts it per contract', () => {
  assert.equal(feeEstimateCents(10, 60, '0.07'), 17, '0.07 x 10 x 0.60 x 0.40 = 16.8 cents, up to 17')
  assert.equal(feeEstimateCents(1, 62, '0.07'), 2)
  assert.equal(feeEstimateCents(1, 62, 'seven percent'), null)
  assert.deepEqual(breakEven(62, 1, '0.07'), { percent: 64, fee: 2, count: 1 })
  assert.equal(percentText(breakEven(62, 1, '0.07').percent), '64%', 'YES at 62¢ needs to win 64% of the time')
  assert.equal(percentText(breakEven(60, 10, '0.07').percent), '61.7%')
  assert.deepEqual(breakEven(60, 10, null), { percent: 60, fee: null, count: 10 }, 'a NULL rate: before fees')
  assert.equal(breakEven(null, 1, '0.07'), null)
  assert.equal(percentText(null), '—')
})

// ---- the paper book, tab by tab ------------------------------------------------------------------------------------

const BOOK = [
  { id: 'p1', ticker: 'T-1', side: 'yes', action: 'buy', status: 'open', contracts: 3, filled: 2, cost_cents: 124, fee_cents: 4, unrealized_cents: -6, mark_cents: 59,
    fills: [{ at: '2026-12-03T15:20:05Z', contracts: 2, price_cents: 62, fee_centicents: 330 }] },
  { id: 'p2', ticker: 'T-2', side: 'no', action: 'buy', status: 'open', contracts: 4, filled: 0, limit_cents: 30, fills: [] },
  { id: 'p3', ticker: 'T-0', side: 'yes', action: 'buy', status: 'settled', result: 'yes', contracts: 1, filled: 1, cost_cents: 50, pnl_cents: 48, fee_cents: 2,
    fills: [{ at: '2026-12-03T14:10:00Z', contracts: 1, price_cents: 50, fee_centicents: 175 }] },
  { id: 'p4', ticker: 'T-0', side: 'no', action: 'buy', status: 'settled', result: 'yes', contracts: 3, filled: 3, cost_cents: 100, pnl_cents: -103, fee_cents: 3,
    fills: [{ at: '2026-12-03T14:05:00Z', contracts: 3, price_cents: 33, fee_centicents: 155 }] },
  { id: 'p5', ticker: 'T-9', side: 'yes', action: 'buy', status: 'closed', contracts: 1, filled: 1, cost_cents: 50, pnl_cents: -2, fee_cents: 4,
    fills: [{ at: '2026-12-03T14:00:00Z', contracts: 1, price_cents: 50, fee_centicents: 175 }], close: { at: '2026-12-03T14:07:00Z', contracts: 1, price_cents: 52, fee_centicents: 175 } },
]

test('C: held rows are filled buys not yet settled or sold; resting rows are open limits with contracts unfilled', () => {
  assert.deepEqual(heldRows(BOOK).map(row => row.id), ['p1'])
  assert.deepEqual(restingRows(BOOK).map(row => row.id), ['p1', 'p2'], 'a part-filled limit is held and still resting')
  assert.deepEqual(heldRows(null), [])
  assert.deepEqual(BOOK.map(resultWord), ['open', 'open', 'won', 'lost', 'closed early'])
})

test('C: the average price keeps the hundredth of a cent; the bid rounds down the way a paper close sells', () => {
  assert.equal(averagePrice(BOOK[0]), '62¢')
  assert.equal(averagePrice(BOOK[3]), '33.33¢')
  assert.equal(averagePrice(BOOK[1]), null)
  assert.equal(bidCents({ yes_bid_dollars: '0.6150' }, 'yes'), 61)
  assert.equal(bidCents({ yes_bid_dollars: '0.0000' }, 'yes'), null, 'nobody bidding')
  assert.equal(bidCents({ yes_bid_dollars: '0.6150', missing: true }, 'yes'), null, 'a held-back quote marks nothing')
  assert.equal(bidCents({ yes_bid_dollars: '0.6150', stale: true }, 'yes'), 61, 'a stale quote still marks, at its own bid')
  assert.equal(bidCents({ no_bid_cents: 40 }, 'no'), 40)
  assert.equal(bidCents(null, 'yes'), null)
})

test('C: open P&L is marked to the live bid when there is one, else to the last desk read', () => {
  assert.deepEqual(openPnl(BOOK[0], { yes_bid_dollars: '0.6100' }), { cents: -2, mark: 61, live: true }, '2 x 61¢ less the 124¢ paid')
  assert.deepEqual(openPnl(BOOK[0], null), { cents: -6, mark: 59, live: false })
  assert.deepEqual(openPnl({ ...BOOK[0], unrealized_cents: null }, null), { cents: null, mark: 59, live: false })
})

test('a buy row part sold holds only what is left, at what that part cost; one sold away is no longer held', () => {
  const part = { ...BOOK[0], status: 'filled', contracts: 2, filled: 2, sold: 1, sold_cost_cents: 62 }
  assert.equal(heldCount(part), 1)
  assert.equal(heldCost(part), 62)
  assert.equal(heldCount({ filled: 1, sold: 3 }), 0, 'never below nothing')
  assert.equal(heldCost({}), 0)
  assert.deepEqual(openPnl(part, { yes_bid_dollars: '0.6100' }), { cents: -1, mark: 61, live: true }, '1 x 61¢ less the 62¢ the held one cost')
  assert.deepEqual(heldRows([part, { ...part, id: 'gone', sold: 2, sold_cost_cents: 124 }]).map(row => row.id), ['p1'])
})

test('a resting paper order expires when its market closes, said at the close\'s own clock, with the date when not today', () => {
  const now = Date.parse('2026-12-03T17:40:00Z')
  assert.equal(untilCloseWords('2026-12-03T18:00:00Z', CT, now), 'until the market closes at 12:00 PM')
  assert.equal(untilCloseWords('2026-12-04T15:15:00Z', CT, now), 'until the market closes at 9:15 AM on Dec 4')
  assert.equal(untilCloseWords(null, CT, now), 'until the market closes', 'a close the desk does not know is not made up')
})

test('C: fills history is one line per filled buy, newest first, with its result and P&L', () => {
  const lines = fillHistory(BOOK, ticker => (ticker === 'T-1' ? { yes_bid_dollars: '0.6100' } : null))
  assert.deepEqual(lines.map(line => [line.row.id, line.at, line.contracts, line.price, line.fee, line.result, line.pnl]), [
    ['p1', '2026-12-03T15:20:05Z', 2, '62¢', 4, 'open', -2],
    ['p3', '2026-12-03T14:10:00Z', 1, '50¢', 2, 'won', 48],
    ['p4', '2026-12-03T14:05:00Z', 3, '33.33¢', 3, 'lost', -103],
    ['p5', '2026-12-03T14:00:00Z', 1, '50¢', 4, 'closed early', -2],
  ])
})

test('C: the fees tab lists every buy fill and every close, newest first, in the centicents the ledger booked', () => {
  assert.deepEqual(feeTrades(BOOK).map(trade => [trade.row.id, trade.kind, trade.contracts, trade.price, centicentsText(trade.centicents)]), [
    ['p1', 'buy', 2, 62, '3.3¢'],
    ['p3', 'buy', 1, 50, '1.75¢'],
    ['p5', 'close', 1, 52, '1.75¢'],
    ['p4', 'buy', 3, 33, '1.55¢'],
    ['p5', 'buy', 1, 50, '1.75¢'],
  ])
  assert.equal(centicentsText(1680), '16.8¢')
  assert.equal(centicentsText(100), '1¢')
  assert.equal(centicentsText(null), '—')
})

// ---- E: each number says its source ------------------------------------------------------------------------------

test('E: the source line names the order book with its age, or Kalshi\'s listed quote and that it can trail', () => {
  assert.equal(sourceWords({ quote_source: 'book' }, 300), 'from the order book, 0.3 s old')
  assert.equal(sourceWords({ quote_source: 'list' }, 900), 'Kalshi\'s listed quote (can trail the book by seconds)')
  assert.equal(sourceWords({ quote_source: 'book', missing: true }, 300), null)
  assert.equal(sourceWords({}, 300), null, 'a row /live has not priced says nothing about a source')
})

test('E: the lag sentence appears at a 2¢ gap or more on either side, never under it', () => {
  assert.equal(lagWords({ yes_ask_gap_c: 1, no_ask_gap_c: -1 }), null)
  assert.equal(lagWords({ yes_ask_gap_c: 2, no_ask_gap_c: null }), 'Kalshi\'s listed quote is 2¢ behind this book')
  assert.equal(lagWords({ yes_ask_gap_c: -1, no_ask_gap_c: -4 }), 'Kalshi\'s listed quote is 4¢ behind this book')
  assert.equal(lagWords({ yes_ask_gap_c: null, no_ask_gap_c: null }), null)
  assert.equal(lagWords(null), null)
})

// 2: the e2e run's hourly-range market with an empty book showed "—" on the Market card (13 of 16 runs).
test('2: an empty side of a book-priced row is said in words on the card and the ticket, never a dash', () => {
  // the row feed.py quote_from_book makes from {yes: [], no: []}: every side None, priced from the book
  const empty = {
    ticker: 'KXBTC-26DEC0311-B52650', quote_source: 'book', quote_ts_ms: 1,
    yes_bid_dollars: null, yes_ask_dollars: null, no_bid_dollars: null, no_ask_dollars: null,
    yes_bid_cents: null, yes_ask_cents: null, no_bid_cents: null, no_ask_cents: null,
  }
  assert.equal(quoteSaid(empty, 'yes', 'ask'), 'no ask')
  assert.equal(quoteSaid(empty, 'no', 'ask'), 'no ask')
  assert.equal(quoteSaid(empty, 'yes', 'bid'), 'no bid')
  assert.equal(quoteLine(empty, 'yes'), 'no bid · no ask')
  const oneSided = { ...empty, yes_bid_dollars: '0.3000', no_ask_dollars: '0.7000' }
  assert.equal(quoteLine(oneSided, 'yes'), 'bid 30¢ · no ask')
  assert.equal(quoteLine(oneSided, 'no'), 'no bid · ask 70¢')
  assert.equal(quoteLine({ ...empty, missing: true }, 'yes'), 'no fresh quote · no fresh quote')
  assert.equal(quoteWord(empty, 'yes', 'ask'), 'no ask', 'the list rows say it too')
})

test('2: a row nothing has priced yet is "not quoted yet" on the card and ticket; the list keeps its dash filler', () => {
  const bare = { ticker: 'KXBTC15M-X' }
  assert.equal(quoteWord(bare, 'yes', 'ask'), '—')
  assert.equal(quoteSaid(bare, 'yes', 'ask'), NOT_QUOTED)
  assert.equal(quoteLine(bare, 'yes'), NOT_QUOTED)
  assert.equal(quoteLine({ ticker: 'T', yes_bid_dollars: '0.6100', yes_ask_dollars: '0.6200' }, 'yes'), 'bid 61¢ · ask 62¢')
})
