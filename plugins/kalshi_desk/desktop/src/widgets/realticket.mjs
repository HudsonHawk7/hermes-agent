// Real ticket: what a real order on the ticket draft would cost, and the desk's own sentence on sending one. It has
// no control: nothing here can send an order.
import { useId } from 'react'
import { h } from '../jsx.mjs'
import { askFor, dollars } from '../pane.mjs'
import { feeEstimateCents } from '../format.mjs'
import { LIVE_NOT_INSTALLED, setrow } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { namer, selectedMarket } from '../store.mjs'

// The snapshot's own sentence: why Live cannot be chosen when it cannot, else what the desk says about sending a
// real order (the same words the top bar and the Account widget draw). Before the first read, LIVE_NOT_INSTALLED.
function liveReason(shot) {
  const live = shot && shot.modes && shot.modes.live
  if (live && live.available !== true && live.reason) return live.reason
  return (live && live.send_reason) || LIVE_NOT_INSTALLED
}

function RealTicket({ shot, ticket, market, words }) {
  const titleId = `kalshi-real-ticket-title${useId()}`
  const keys = (shot && shot.ticket) || {}
  const limit = ticket.limit !== '' && ticket.limit != null ? Number(ticket.limit) : askFor(market, ticket.side)
  const count = Number(ticket.count) || 1
  const amount = market && limit != null ? limit * count : null
  const paper = (shot && shot.paper) || {}
  const rate = paper.fee_rate != null
    ? paper.fee_rate
    : (shot && shot.paper_setup && shot.paper_setup.defaults ? shot.paper_setup.defaults.fee_rate : null)
  const fee = amount != null && rate != null ? feeEstimateCents(count, limit, rate) : null
  return h('section', { className: 'fdesk-modal kalshi-ticket', 'aria-labelledby': titleId },
    h('h3', { id: titleId }, 'Real ticket'),
    h('p', { className: 'kd-live-missing', 'data-live': 'not-installed' }, liveReason(shot)),
    h('div', { className: 'fdesk-amount' }, amount == null ? '—' : dollars(amount)),
    h('p', { className: 'fdesk-read' }, market
      ? `${String(ticket.side || 'yes').toUpperCase()} · ${count} contract${count === 1 ? '' : 's'} · limit ${limit == null ? '—' : limit + '¢'} · ${words} (${market.ticker})`
      : 'No open market in this read.'),
    h('p', { className: 'fdesk-fine' }, amount == null
      ? 'Nothing to price without a market.'
      : `A real order like this would cost ${dollars(amount)}${fee == null ? '' : `, plus about ${dollars(fee)} in taker fees at the schedule`}.`),
    h('div', { style: { margin: '12px 0' } },
      setrow('kalshi.api_key_id', `${keys.api_key_id || 'NULL'} · secret, never shown`, keys.api_key_id === 'set' ? undefined : 'kalshi-null fdesk-null'),
      setrow('kalshi.private_key', `${keys.private_key || 'NULL'} · secret, never shown`, keys.private_key === 'set' ? undefined : 'kalshi-null fdesk-null')),
    h('p', { className: 'fdesk-fine' }, 'Agents have no order tool. Paper trades go through the Paper ticket.'),
  )
}

function RealTicketWidget({ state, store }) {
  const market = selectedMarket(state)
  return h(RealTicket, { shot: state.shot, ticket: state.ticket, market, words: market ? namer(state, store.now())(market) : '' })
}

registerWidget({ id: 'realticket', title: 'Real ticket', defaultOn: false, span: 6, minSpan: 3, dock: null, render: RealTicketWidget })
