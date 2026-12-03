// Paper ticket, docked right on a wide desk (first under 720 px): the paper values in use with their Change, the
// selected market in plain words, a side with its ask, contracts, a limit that follows the ask until it is edited,
// what the order costs, its fee and what a win pays; then this market's position with a Close per held row. A paper
// buy fills at the order book's ask, never Kalshi's listed quote; nothing is sent to Kalshi. While /live holds this
// market's book as stale, buying and closing wait, and say so under the button.
import { useState } from 'react'
import { h } from '../jsx.mjs'
import { askFor, dollars, restReason, signed } from '../pane.mjs'
import { averagePrice, bidCents, deciCents, feeEstimateCents, heldRows, isSettled, openPnl, quoteWord, unitsOf } from '../format.mjs'
import { CloseButton, PaperInUse, paperFacts } from '../paper-ui.mjs'
import { hasSnapshot, readingLine, red, tone } from '../ui.mjs'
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

// What the order would cost at its limit, its taker fee, and what a win pays, in three plain lines.
function MoneyLines({ count, limit, facts }) {
  if (count == null || limit == null) {
    return h('div', { className: 'kd-money' }, h('p', { className: 'fdesk-fine' }, 'Enter whole contracts and a limit from 1¢ to 99¢ to see the cost.'))
  }
  const cost = count * limit
  const fee = facts.rate == null ? null : feeEstimateCents(count, limit, facts.rate)
  const payout = count * 100
  const profit = payout - cost - (fee || 0)
  return h('div', { className: 'kd-money', 'aria-label': 'What this paper buy costs' },
    h('p', { 'data-money': 'cost' }, `Cost ${dollars(cost)}`),
    h('p', { 'data-money': 'fee' }, fee != null
      ? `Fee ${dollars(fee)}`
      : facts.feeError ? `Fee not counted: ${facts.feeSetting} cannot be read` : `Fee not counted: ${facts.feeSetting} is NULL, so this is before fees`),
    h('p', { 'data-money': 'win' }, `If you are right you get ${dollars(payout)} (profit ${dollars(profit)}${fee == null ? ' before fees' : ''})`),
  )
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
    const held = mine.reduce((sum, row) => sum + Number(row.filled || 0), 0)
    const cost = mine.reduce((sum, row) => sum + Number(row.cost_cents || 0), 0)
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
        h('span', null, `${row.side.toUpperCase()} ${row.filled}/${row.contracts} at ${averagePrice(row)}`),
        h(CloseButton, { row, label: `Close ${row.side.toUpperCase()} ${row.filled} on ${words}`, onClose: store.closePaper, wait })))),
  )
}

function TicketForm({ state, store, market, facts, words }) {
  const [write, setWrite] = useState({ busy: false, error: null, done: null })
  const ticket = state.ticket
  const side = ticket.side
  const SIDE = side.toUpperCase()
  const count = wholeCount(ticket.count)
  const limit = wholeLimit(ticket.limit)
  const problem = askProblem(market, side, words)
  const askText = market[`${side}_ask_dollars`]
  const askUnits = unitsOf(askText)
  const rounded = askUnits != null && askUnits % 100 !== 0 && ticket.auto && limit != null
  const wait = staleBookReason(state, market.ticker, store.now())
  const blocked = facts.feeError != null || wait != null
  async function add() {
    setWrite({ busy: true, error: null, done: null })
    try {
      const answer = await store.addPaperFill({
        ticker: market.ticker,
        side,
        action: 'buy',
        limit_cents: limit,
        contracts: count,
        market_open: market.open_time || null,
        market_close: market.close_time || null,
      })
      // the order is booked; the next limit follows the live ask again, not the one just used
      store.setTicket({ auto: true })
      const row = answer && answer.placement
      const fill = row && row.status === 'filled' && Array.isArray(row.fills) && row.fills.length ? row.fills[row.fills.length - 1] : null
      setWrite({
        busy: false,
        error: null,
        done: fill
          ? `Paper buy filled: ${count} ${SIDE} on ${words} at ${fill.price_cents}¢, the order book's ask. Nothing was sent to Kalshi.`
          : `Paper limit resting: ${count} ${SIDE} on ${words} at ${limit}¢; the book's ask is above it. Nothing was sent to Kalshi.`,
      })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error), done: null })
    }
  }
  return h('form', { className: 'kd-ticket-form kalshi-paper-ticket', onSubmit: event => { event.preventDefault(); if (!write.busy && count != null && limit != null && !blocked) add() } },
    h('div', { className: 'kd-tk-sides', role: 'group', 'aria-label': 'Side' },
      ...['yes', 'no'].map(name => h('button', {
        key: name,
        type: 'button',
        className: `kd-tk-side ${name}`,
        'aria-pressed': side === name ? 'true' : 'false',
        onClick: () => store.setTicket({ side: name, auto: true }),
      }, h('span', { className: 'l' }, `Buy ${name.toUpperCase()}`), h('span', { className: 'v kd-num' }, quoteWord(market, name, 'ask'))))),
    h('div', { className: 'kd-tk-fields' },
      h('label', null, 'Contracts',
        h('input', { type: 'number', min: 1, step: 1, inputMode: 'numeric', value: ticket.count, onChange: event => store.setTicket({ count: event.target.value }) })),
      h('label', null, 'Limit ¢',
        h('input', { type: 'number', min: 1, max: 99, step: 1, inputMode: 'numeric', value: ticket.limit, onChange: event => store.setTicket({ limit: event.target.value, auto: false }) }))),
    h('p', { className: 'fdesk-fine kd-limit-mode' },
      ticket.auto ? `Limit follows the ${SIDE} ask.` : 'Limit set by hand. ',
      ticket.auto ? null : h('button', { type: 'button', className: 'kd-link', onClick: () => store.setTicket({ auto: true }) }, 'Reset to ask')),
    rounded ? h('p', { className: 'fdesk-fine kd-rounded' }, `Ask ${deciCents(askText)} → limit ${limit}¢: paper buys in whole cents, rounded up so the limit reaches the ask.`) : null,
    problem ? h('p', { className: 'kalshi-null fdesk-null kalshi-no-ask' }, problem) : null,
    h(MoneyLines, { count, limit, facts }),
    facts.feeError != null ? red(`No paper fill is booked until ${facts.feeSetting} is fixed; the Paper book says what is wrong with it.`) : null,
    h('button', { type: 'submit', className: 'fdesk-btn primary kd-add', disabled: write.busy || count == null || limit == null || blocked }, write.busy ? 'Adding paper fill…' : 'Add paper fill'),
    wait ? h('p', { className: 'kd-wait', role: 'status' }, wait) : null,
    write.error ? h('p', { className: 'kalshi-null fdesk-null kd-write-error', role: 'alert' }, write.error) : null,
    write.done ? h('p', { className: 'fdesk-fine kd-write-done', role: 'status' }, write.done) : null,
    h('p', { className: 'fdesk-fine' }, `A paper buy reads this market's order book: at or under your limit it fills now at the book's ${SIDE} ask, rounded up to a whole cent, if the best offer holds the whole order, and pays the fee; above it the limit rests. Never at Kalshi's listed quote. Nothing is sent to Kalshi.`),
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
  note: state => (state.shot && state.shot.owner ? `Book: ${state.shot.owner}` : null),
  render: PaperTicketWidget,
})
