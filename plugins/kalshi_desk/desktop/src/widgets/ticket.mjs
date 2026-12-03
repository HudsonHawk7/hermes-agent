// Paper ticket, docked right on a wide desk (first under 720 px): the paper values in use with their Change, the
// selected market in plain words, Buy | Sell, a side with its ask (or bid), contracts, a limit that follows that
// price until it is edited, and the money lines for the chosen action; then this market's position with a Close per
// held row. A paper buy fills at the order book's ask and a sell at its bid, never Kalshi's listed quote; a sell is
// off where nothing is held (paper never sells short); nothing is sent to Kalshi. While /live holds this market's
// book as stale, buying and closing wait, and say so under the button.
import { useId, useState } from 'react'
import { h } from '../jsx.mjs'
import { askFor, dollars, restReason, signed } from '../pane.mjs'
import { averagePrice, bidCents, deciCents, feeEstimateCents, heldCost, heldCount, heldRows, isSettled, openPnl, priceText, quoteSaid, unitsOf } from '../format.mjs'
import { sellRoom } from '../portfolio-model.mjs'
import { CloseButton, PaperInUse, paperFacts } from '../paper-ui.mjs'
import { hasSnapshot, paperNote, readingLine, red, tone } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { marketQuote, namer, selectedMarket, staleBookReason } from '../store.mjs'

function wholeCount(value) {
  const count = Number(value)
  return Number.isInteger(count) && count >= 1 ? count : null
}

function wholeLimit(value) {
  if (value === '' || value == null) return null
  const limit = Number(value)
  return Number.isInteger(limit) && limit >= 1 && limit <= 99 ? limit : null
}

// Why the limit cannot follow the ask, in words, or null when it can.
function askProblem(market, side, words) {
  const SIDE = side.toUpperCase()
  if (market.missing) return `No fresh quote for ${words} right now, so the limit cannot follow the ask. Type a limit to rest one.`
  const units = unitsOf(market[`${side}_ask_dollars`])
  if (units != null && units > 9900 && units < 10000) {
    return `The ask is ${deciCents(market[`${side}_ask_dollars`])}. Paper trades in whole cents up to 99¢, so this side cannot be bought on paper right now.`
  }
  if (askFor(market, side) == null) return `No ${SIDE} ask on ${words} right now; nobody is offering that side. Pick the other side, or type a limit to rest.`
  return null
}

function feeLine(fee, facts) {
  if (fee != null) return `Fee ${dollars(fee)}`
  return facts.feeError ? `Fee not counted: ${facts.feeSetting} cannot be read` : `Fee not counted: ${facts.feeSetting} is NULL, so this is before fees`
}

// What the order would cost at its limit, its taker fee, and what a win pays, in three plain lines. A sell says what
// it brings in, its fee, and its P&L against what the contracts cost.
function MoneyLines({ count, limit, facts, selling, average }) {
  if (count == null || limit == null) {
    return h('div', { className: 'kd-money' }, h('p', { className: 'fdesk-fine' }, `Enter whole contracts and a limit from 1¢ to 99¢ to see the ${selling ? 'proceeds' : 'cost'}.`))
  }
  const fee = facts.rate == null ? null : feeEstimateCents(count, limit, facts.rate)
  if (selling) {
    const proceeds = count * limit
    const net = proceeds - (fee || 0)
    const pnl = average == null ? null : net - Math.round(average * count)
    return h('div', { className: 'kd-money', 'aria-label': 'What this paper sell brings in' },
      h('p', { 'data-money': 'proceeds' }, `Proceeds ${dollars(proceeds)}`),
      h('p', { 'data-money': 'fee' }, feeLine(fee, facts)),
      h('p', { 'data-money': 'net' }, `If it fills you get ${dollars(net)}${fee == null ? ' before fees' : ' after the fee'}${pnl == null ? '' : ` (P&L ${signed(pnl)} against the ${priceText(Math.round(average * 100))} a contract they cost)`}`),
    )
  }
  const cost = count * limit
  const payout = count * 100
  const profit = payout - cost - (fee || 0)
  return h('div', { className: 'kd-money', 'aria-label': 'What this paper buy costs' },
    h('p', { 'data-money': 'cost' }, `Cost ${dollars(cost)}`),
    h('p', { 'data-money': 'fee' }, feeLine(fee, facts)),
    h('p', { 'data-money': 'win' }, `If you are right you get ${dollars(payout)} (profit ${dollars(profit)}${fee == null ? ' before fees' : ''})`),
  )
}

// What this side of the selected market holds and what a new sell may still take: the portfolio's numbers when it
// has been read, else the snapshot's paper rows.
function holding(state, facts, ticker, side) {
  if (state.portfolio && Array.isArray(state.portfolio.positions)) {
    const room = sellRoom(state.portfolio, ticker, side)
    const position = state.portfolio.positions.find(item => item.ticker === ticker && item.side === side)
    return { ...room, average: position && position.contracts ? Number(position.cost_cents) / Number(position.contracts) : null }
  }
  const rows = heldRows(facts.placements).filter(row => row.ticker === ticker && row.side === side)
  const held = rows.reduce((sum, row) => sum + heldCount(row), 0)
  const cost = rows.reduce((sum, row) => sum + heldCost(row), 0)
  return { held, covered: 0, free: held, average: held ? cost / held : null }
}

// This market's held rows: per side the contracts, the average price and the open P&L at the live bid, then each
// row with its own Close.
function Position({ state, store, market, facts, words }) {
  const rows = heldRows(facts.placements).filter(row => row.ticker === market.ticker)
  if (!rows.length) return h('p', { className: 'fdesk-fine kd-position-none' }, `No paper position on ${words}.`)
  const quote = marketQuote(state, market)
  const sides = ['yes', 'no'].map(side => {
    const mine = rows.filter(row => row.side === side)
    if (!mine.length) return null
    const held = mine.reduce((sum, row) => sum + heldCount(row), 0)
    const cost = mine.reduce((sum, row) => sum + heldCost(row), 0)
    const pnls = mine.map(row => openPnl(row, quote).cents)
    const pnl = pnls.some(value => value == null) ? null : pnls.reduce((sum, value) => sum + value, 0)
    const bid = bidCents(quote, side)
    const where = quote && quote.quote_source === 'book' ? 'book' : 'listed'
    return h('p', { key: side, className: 'kd-position-side', 'data-side': side },
      `${side.toUpperCase()} · ${held} contract${held === 1 ? '' : 's'} · average ${averagePrice({ filled: held, cost_cents: cost })} · open P&L `,
      h('b', { className: `kd-num ${tone(pnl)}` }, signed(pnl)),
      bid == null ? ' at the last desk read' : ` at the ${bid}¢ ${where} bid`)
  })
  const wait = staleBookReason(state, market.ticker, store.now())
  return h('div', { className: 'kd-position' },
    ...sides.filter(Boolean),
    h('ul', { className: 'kd-position-rows' },
      ...rows.map(row => h('li', { key: row.id },
        h('span', null, `${row.side.toUpperCase()} ${heldCount(row)}/${row.contracts} at ${averagePrice(row)}`),
        h(CloseButton, { row, label: `Close ${row.side.toUpperCase()} ${heldCount(row)} on ${words}`, onClose: store.closePaper, wait })))),
  )
}

// Why the limit cannot follow the bid on a sell, in words, or null when it can.
function bidProblem(market, side, words) {
  if (market.missing) return `No fresh quote for ${words} right now, so the limit cannot follow the bid. Type a limit to rest a sell.`
  if (bidCents(market, side) == null) return `No ${side.toUpperCase()} bid on ${words} right now; nobody is buying that side. Type a limit to rest a sell until someone bids it.`
  return null
}

// Buy | Sell. Sell is off, with its reason under it, while nothing is held on this side of this market.
function ActionSwitch({ store, selling, room, side, words, reasonId }) {
  const SIDE = side.toUpperCase()
  const options = [
    { id: 'buy', label: 'Buy', disabled: false },
    { id: 'sell', label: 'Sell', disabled: room.held <= 0 },
  ]
  return h('div', { className: 'kd-tk-actions' },
    h('div', { className: 'kd-modes kd-tk-action', role: 'radiogroup', 'aria-label': 'Buy or sell' },
      ...options.map(option => h('button', {
        key: option.id,
        type: 'button',
        role: 'radio',
        className: 'kd-mode-opt',
        'aria-checked': (option.id === 'sell') === selling ? 'true' : 'false',
        'aria-describedby': option.id === 'sell' && option.disabled ? reasonId : undefined,
        disabled: option.disabled,
        onClick: () => store.setTicket({ action: option.id, auto: true, ...(option.id === 'sell' ? { count: room.free || room.held } : {}) }),
      }, option.label))),
    room.held <= 0
      ? h('p', { id: reasonId, className: 'fdesk-fine kd-sell-off' }, `Sell is off: no ${SIDE} contracts are held on ${words}, and paper never sells short.`)
      : h('p', { className: 'fdesk-fine kd-sell-room' }, `You hold ${room.held} ${SIDE} here${room.covered ? `; resting sells already cover ${room.covered}, so a new sell can be at most ${room.free}` : ''}.`))
}

function TicketForm({ state, store, market, facts, words }) {
  const [write, setWrite] = useState({ busy: false, error: null, done: null })
  const reasonId = `kd-sell-off${useId()}`
  const ticket = state.ticket
  const side = ticket.side
  const SIDE = side.toUpperCase()
  const room = holding(state, facts, market.ticker, side)
  const selling = ticket.action === 'sell' && room.held > 0
  const quoteKind = selling ? 'bid' : 'ask'
  const count = wholeCount(ticket.count)
  const limit = wholeLimit(ticket.limit)
  const problem = selling ? bidProblem(market, side, words) : askProblem(market, side, words)
  const quoteText = market[`${side}_${quoteKind}_dollars`]
  const priceUnits = unitsOf(quoteText)
  const rounded = priceUnits != null && priceUnits % 100 !== 0 && ticket.auto && limit != null
  const wait = staleBookReason(state, market.ticker, store.now())
  const overSold = selling && count != null && count > room.free
  const blocked = facts.feeError != null || wait != null || overSold
  async function add() {
    setWrite({ busy: true, error: null, done: null })
    try {
      const answer = await store.addPaperFill({
        ticker: market.ticker,
        side,
        action: selling ? 'sell' : 'buy',
        limit_cents: limit,
        contracts: count,
        market_open: market.open_time || null,
        market_close: market.close_time || null,
        title: market.title || null,
      })
      // the order is booked; the next limit follows the live quote again, not the one just used
      store.setTicket({ auto: true })
      const row = answer && answer.placement
      const fill = row && Array.isArray(row.fills) && row.fills.length ? row.fills[row.fills.length - 1] : null
      let done
      if (selling) {
        done = row && row.status === 'sold' && fill
          ? `Paper sell filled: ${count} ${SIDE} on ${words} at ${fill.price_cents}¢, the order book's bid. Nothing was sent to Kalshi.`
          : `Paper sell resting: ${count} ${SIDE} on ${words} at ${limit}¢; ${row && row.note ? row.note : 'the book\'s bid is under it'}. Nothing was sent to Kalshi.`
      } else {
        done = row && row.status === 'filled' && fill
          ? `Paper buy filled: ${count} ${SIDE} on ${words} at ${fill.price_cents}¢, the order book's ask. Nothing was sent to Kalshi.`
          : `Paper limit resting: ${count} ${SIDE} on ${words} at ${limit}¢; the book's ask is above it. Nothing was sent to Kalshi.`
      }
      setWrite({ busy: false, error: null, done })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error), done: null })
    }
  }
  const verb = selling ? 'Sell' : 'Buy'
  return h('form', { className: 'kd-ticket-form kalshi-paper-ticket', 'data-action': selling ? 'sell' : 'buy', onSubmit: event => { event.preventDefault(); if (!write.busy && count != null && limit != null && !blocked) add() } },
    h(ActionSwitch, { store, selling, room, side, words, reasonId }),
    h('div', { className: 'kd-tk-sides', role: 'group', 'aria-label': 'Side' },
      ...['yes', 'no'].map(name => h('button', {
        key: name,
        type: 'button',
        className: `kd-tk-side ${name}`,
        'aria-pressed': side === name ? 'true' : 'false',
        onClick: () => store.setTicket({ side: name, auto: true }),
      }, h('span', { className: 'l' }, `${verb} ${name.toUpperCase()}`), h('span', { className: 'v kd-num' }, quoteSaid(market, name, quoteKind))))),
    h('div', { className: 'kd-tk-fields' },
      h('label', null, 'Contracts',
        h('input', { type: 'number', min: 1, step: 1, inputMode: 'numeric', value: ticket.count, onChange: event => store.setTicket({ count: event.target.value }) })),
      h('label', null, 'Limit ¢',
        h('input', { type: 'number', min: 1, max: 99, step: 1, inputMode: 'numeric', value: ticket.limit, onChange: event => store.setTicket({ limit: event.target.value, auto: false }) }))),
    h('p', { className: 'fdesk-fine kd-limit-mode' },
      ticket.auto ? `Limit follows the ${SIDE} ${quoteKind}.` : 'Limit set by hand. ',
      ticket.auto ? null : h('button', { type: 'button', className: 'kd-link', onClick: () => store.setTicket({ auto: true }) }, `Reset to ${quoteKind}`)),
    rounded
      ? h('p', { className: 'fdesk-fine kd-rounded' }, selling
        ? `Bid ${deciCents(quoteText)} → limit ${limit}¢: paper sells in whole cents, rounded down so the limit never asks above the bid.`
        : `Ask ${deciCents(quoteText)} → limit ${limit}¢: paper buys in whole cents, rounded up so the limit reaches the ask.`)
      : null,
    problem ? h('p', { className: 'kalshi-null fdesk-null kalshi-no-ask' }, problem) : null,
    overSold ? h('p', { className: 'kalshi-null fdesk-null kd-oversold' }, `A sell can be at most ${room.free} ${SIDE} here; paper never sells more than it holds.`) : null,
    h(MoneyLines, { count, limit, facts, selling, average: room.average }),
    facts.feeError != null ? red(`No paper fill is booked until ${facts.feeSetting} is fixed; the Portfolio says what is wrong with it.`) : null,
    selling
      ? h('button', { type: 'submit', className: 'fdesk-btn primary kd-add', disabled: write.busy || count == null || limit == null || blocked }, write.busy ? 'Placing paper sell…' : 'Place paper sell')
      : h('button', { type: 'submit', className: 'fdesk-btn primary kd-add', disabled: write.busy || count == null || limit == null || blocked }, write.busy ? 'Adding paper fill…' : 'Add paper fill'),
    wait ? h('p', { className: 'kd-wait', role: 'status' }, wait) : null,
    write.error ? h('p', { className: 'kalshi-null fdesk-null kd-write-error', role: 'alert' }, write.error) : null,
    write.done ? h('p', { className: 'fdesk-fine kd-write-done', role: 'status' }, write.done) : null,
    h('p', { className: 'fdesk-fine' }, selling
      ? `A paper sell reads this market's order book: at or under the book's ${SIDE} bid it fills now at that bid, rounded down to a whole cent, if the best bid holds the whole order, and pays the fee; above it the sell rests until the bid comes up to it, or the market closes. Never at Kalshi's listed quote. Nothing is sent to Kalshi.`
      : `A paper buy reads this market's order book: at or under your limit it fills now at the book's ${SIDE} ask, rounded up to a whole cent, if the best offer holds the whole order, and pays the fee; above it the limit rests. Never at Kalshi's listed quote. Nothing is sent to Kalshi.`),
  )
}

function PaperTicketWidget({ state, store }) {
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  const facts = paperFacts(shot)
  const values = h(PaperInUse, { shot, onSetup: store.setupPaper })
  const market = selectedMarket(state)
  if (!market) return h('section', { className: 'kd-ticket' }, values, h('p', { className: 'fdesk-fine' }, 'No open market to trade in this read.'))
  const words = namer(state, store.now())(market)
  const settled = isSettled(market)
  return h('section', { className: 'kd-ticket' },
    values,
    h('h3', { className: 'kd-tk-market' }, words),
    words === market.ticker ? null : h('p', { className: 'fdesk-fine kd-tk-ticker' }, market.ticker),
    settled
      ? h('p', { className: 'fdesk-fine' }, `This market settled ${String(market.result).toUpperCase()}. Pick an open market to trade.`)
      : h(TicketForm, { key: market.ticker, state, store, market, facts, words }),
    h('h3', { className: 'kd-tk-pos-title' }, 'Position on this market'),
    h(Position, { state, store, market, facts, words }),
  )
}

registerWidget({
  id: 'ticket',
  title: 'Paper ticket',
  defaultOn: true,
  span: 4,
  dock: 'right',
  note: paperNote(state => (state.shot && state.shot.owner ? `Book: ${state.shot.owner}` : null)),
  render: PaperTicketWidget,
})
