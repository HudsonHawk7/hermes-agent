// Market review: facts about the selected market, nothing predictive. Time left to the second, where the spot sits
// against the line, what each side has to win to break even after the fee at its ask, and how the series' last five
// settled markets ended. Every percent carries its price.
import { h } from '../jsx.mjs'
import { askFor } from '../pane.mjs'
import { breakEven, isSettled, percentText, quoteWord, shortClock, strikeLines, timeLeft, unitsOf, usdText } from '../format.mjs'
import { paperFacts } from '../paper-ui.mjs'
import { registerWidget } from '../registry.mjs'
import { namer, selectedMarket, spotPrice } from '../store.mjs'

function reviewCount(value) {
  const count = Number(value)
  return Number.isInteger(count) && count >= 1 ? count : 1
}

// "$41.20 above the line", "$3.10 under the range", "inside the range"; null without a spot or a line.
function spotAgainstLine(market, spot) {
  const price = spot == null || spot === '' ? null : Number(spot)
  if (price == null || !Number.isFinite(price)) return null
  const strikes = strikeLines(market)
  if (strikes.kind === 'range') {
    if (price < strikes.floor) return { text: `${usdText(strikes.floor - price)} under the range`, way: 'down' }
    if (price > strikes.cap) return { text: `${usdText(price - strikes.cap)} over the range`, way: 'down' }
    return { text: 'inside the range', way: 'up' }
  }
  if (strikes.kind == null) return null
  const line = strikes.kind === 'above' ? strikes.floor : (strikes.cap ?? strikes.floor)
  const gap = price - line
  if (Math.abs(gap) < 0.005) return { text: 'even with the line', way: '' }
  const above = gap > 0
  return { text: `${usdText(Math.abs(gap))} ${above ? 'above' : 'under'} the line`, way: above === (strikes.kind === 'above') ? 'up' : 'down' }
}

// One side's break-even in words: the whole-cent price paper pays at the ask, and the share of wins it needs.
function breakEvenLine(market, side, count, facts) {
  const SIDE = side.toUpperCase()
  if (market.missing) return `${SIDE}: no fresh quote, so no price to break even against.`
  const units = unitsOf(market[`${side}_ask_dollars`])
  if (units != null && units > 9900 && units < 10000) return `${SIDE}: the ask is ${quoteWord(market, side, 'ask')}, above the 99¢ paper can buy.`
  const price = askFor(market, side)
  if (price == null) return `${SIDE}: no ask right now, so no price to break even against.`
  const even = breakEven(price, count, facts.rate)
  const size = `${even.count} contract${even.count === 1 ? '' : 's'}`
  if (even.fee == null && facts.feeError) return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even before the fee, which is not counted until ${facts.feeSetting} is fixed.`
  if (even.fee == null) return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even, before fees (${facts.feeSetting} is NULL).`
  return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even after the ${even.fee}¢ fee on ${size}.`
}

function ReviewWidget({ state, store }) {
  const market = selectedMarket(state)
  if (!market) return h('p', { className: 'fdesk-fine' }, 'Pick a market to review it.')
  const now = store.now()
  const timeZone = state.shot && state.shot.timezone
  const words = namer(state, now)(market)
  const settled = isSettled(market)
  const left = timeLeft(market.close_time, now)
  const against = spotAgainstLine(market, spotPrice(state))
  const facts = paperFacts(state.shot)
  const count = reviewCount(state.ticket.count)
  const series = state.markets && Array.isArray(state.markets.settled) ? state.markets.settled.filter(isSettled).slice(0, 5) : []
  return h('section', { className: 'kd-review' },
    h('p', { className: 'kd-review-name' }, words),
    h('dl', { className: 'kd-facts' },
      h('div', { 'data-fact': 'time' },
        h('dt', null, 'Time left'),
        h('dd', { className: 'kd-num' }, settled
          ? `Settled ${String(market.result).toUpperCase()}`
          : left == null
            ? (market.close_time ? 'Closed; waiting on the result' : 'No close time in the quote')
            : `${left} until the ${shortClock(market.close_time, timeZone, now)} close`)),
      h('div', { 'data-fact': 'spot' },
        h('dt', null, 'Spot against the line'),
        h('dd', { className: `kd-num ${against ? against.way : ''}` }, against ? against.text : 'spot or line not in this read'))),
    settled
      ? null
      : h('div', { className: 'kd-even', 'data-fact': 'break-even' },
        h('h3', null, 'Break-even after the fee'),
        ...['yes', 'no'].map(side => h('p', { key: side, 'data-side': side, className: market.stale === true ? 'kd-stale-v' : undefined }, breakEvenLine(market, side, count, facts))),
        market.stale === true ? h('p', { className: 'kd-old' }, 'These asks are from an old quote; the live feed has not read a newer one.') : null,
        h('p', { className: 'fdesk-fine' }, `At the ask, for the ticket's ${count} contract${count === 1 ? '' : 's'}: the price plus its share of the order's taker fee, out of the $1 a win pays.`)),
    h('div', { className: 'kd-last5', 'data-fact': 'settled' },
      h('h3', null, 'Last five settled in this series'),
      series.length
        ? h('ol', { className: 'kd-last5-list' }, ...series.map(row => h('li', { key: row.ticker, className: row.result === 'yes' ? 'up' : 'down' },
          h('b', null, String(row.result).toUpperCase()),
          ` ${shortClock(row.close_time, timeZone, now)}`)))
        : h('p', { className: 'fdesk-fine' }, state.markets ? 'No settled market in this series yet.' : 'Reading the markets…'),
      series.length ? h('p', { className: 'fdesk-fine' }, 'Newest first. YES paid $1 a YES contract; NO paid $1 a NO contract.') : null),
    h('p', { className: 'fdesk-fine' }, 'Facts from the quote and the series. Not a pick.'),
  )
}

registerWidget({ id: 'review', title: 'Market review', defaultOn: true, span: 3, minSpan: 2, dock: null, render: ReviewWidget })
