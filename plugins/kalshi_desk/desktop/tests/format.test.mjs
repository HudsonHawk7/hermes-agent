// The desk's words and numbers, checked without a DOM: times in the snapshot's zone, badges, the bar chart's
// geometry, the Why column, and the Real ticket's fee estimate.
import test from 'node:test'
import assert from 'node:assert/strict'
import { barGeometry, canClose, closesLabel, entryCents, feeEstimateCents, noLine, rowBadge, rowPnlCents, shortTicker, timeLabel, volumeText, whyText, yesLine } from '../src/format.mjs'
import { dollars } from '../src/pane.mjs'

const CT = 'America/Chicago'

test('times are drawn in the zone the snapshot names, in the desk\'s own word for it', () => {
  assert.equal(timeLabel('2026-11-29T08:30:00Z', CT), '2:30 AM CT', 'the snapshot says CT, so does every other time')
  assert.equal(timeLabel('2026-07-01T19:05:00Z', CT), '2:05 PM CT')
  assert.equal(timeLabel('2026-11-29T08:30:00Z', 'America/New_York'), '3:30 AM EST', 'another zone gets its short name')
  assert.equal(timeLabel(null, CT), '—')
  assert.equal(timeLabel('not a time', CT), '—')
})

test('a market row says closes or closed, its result badge, and its prices in the mockup\'s words', () => {
  const open = { ticker: 'KXBTC15M-26NOV290330-30', status: 'active', result: '', close_time: '2026-11-29T08:30:00Z', yes_bid_cents: 59, no_bid_cents: 40, volume_fp: '221758.77' }
  assert.equal(closesLabel(open, CT), 'closes 2:30 AM CT')
  assert.deepEqual(rowBadge(open), { kind: 'open', label: 'Open' })
  assert.equal(yesLine(open), 'Yes 59¢')
  assert.equal(noLine(open), 'No 40¢')
  assert.equal(volumeText(open.volume_fp), '221,759')
  const no = { ...open, status: 'settled', result: 'no', close_time: '2026-11-29T08:15:00Z' }
  assert.equal(closesLabel(no, CT), 'closed 2:15 AM CT')
  assert.deepEqual(rowBadge(no), { kind: 'no', label: 'NO' })
  assert.equal(yesLine(no), 'Yes 0¢')
  assert.equal(noLine(no), 'No paid $1')
  const yes = { ...open, status: 'settled', result: 'yes' }
  assert.equal(yesLine(yes), 'Yes $1')
  assert.equal(noLine(yes), 'No paid $0')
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

test('the Why column says where a paper row is and what it paid', () => {
  const resting = { status: 'open', filled: 0, contracts: 4, limit_cents: 55, fee_cents: 0 }
  assert.equal(whyText(resting, dollars), 'resting at 55¢ · ask has not reached it')
  assert.equal(entryCents(resting), null)
  assert.equal(canClose(resting), false)
  const held = { action: 'buy', status: 'open', filled: 1, contracts: 4, cost_cents: 50, mark_cents: 48, unrealized_cents: -2, fee_cents: 2 }
  assert.equal(whyText(held, dollars), 'filled at 50¢ · mark is the live 48¢ bid · fee $0.02')
  assert.equal(entryCents(held), 50)
  assert.equal(rowPnlCents(held), -2)
  assert.equal(canClose(held), true)
  const settled = { action: 'buy', status: 'settled', result: 'yes', side: 'yes', filled: 1, contracts: 1, cost_cents: 50, pnl_cents: 48, fee_cents: 2 }
  assert.equal(whyText(settled, dollars), 'settled yes · paid $1 a contract · fee $0.02')
  assert.equal(rowPnlCents(settled), 48)
  assert.equal(canClose(settled), false)
  const closed = { action: 'buy', status: 'closed', filled: 1, contracts: 1, cost_cents: 50, pnl_cents: -2, fee_cents: 4, close: { price_cents: 52 } }
  assert.equal(whyText(closed, dollars), 'closed at the 52¢ bid · fee $0.04')
  assert.equal(canClose(closed), false)
  const died = { action: 'buy', status: 'expired', filled: 0, contracts: 2, limit_cents: 30, fee_cents: 0 }
  assert.equal(whyText(died, dollars), 'not filled · died at close')
})

test('a 0¢ or 100¢ ask is no ask, in the ticket and in words', async () => {
  // real-host run 6 (12/2): four minutes from close the yes book was 0¢/0¢ and the no book 100¢/100¢; the
  // ticket seeded a 0¢ limit as if it were a price
  const { askFor, priceWord } = await import('../src/pane.mjs')
  const dead = { yes_ask_cents: 0, yes_bid_cents: 0, no_ask_cents: 100, no_bid_cents: 100 }
  assert.equal(askFor(dead, 'yes'), null)
  assert.equal(askFor(dead, 'no'), null)
  assert.equal(askFor({ yes_ask_cents: 24, no_ask_cents: 77 }, 'yes'), 24)
  assert.equal(askFor({ yes_ask_cents: 24, no_ask_cents: 77 }, 'no'), 77)
  assert.equal(priceWord(0, 'ask'), 'no ask')
  assert.equal(priceWord(100, 'ask'), 'no ask')
  assert.equal(priceWord(null, 'bid'), 'no bid')
  assert.equal(priceWord(59, 'bid'), '59¢')
})

test('the Real ticket\'s fee estimate follows the schedule, rounded up to the cent', () => {
  assert.equal(feeEstimateCents(10, 59, 0.07), 17, '0.07 x 10 x 0.59 x 0.41 = 16.9 cents, up to 17')
  assert.equal(feeEstimateCents(100, 50, 0.07), 175)
  assert.equal(feeEstimateCents(1, 50, 0.07), 2)
  assert.equal(feeEstimateCents(0, 50, 0.07), null)
  assert.equal(feeEstimateCents(1, 50, null), null)
})
