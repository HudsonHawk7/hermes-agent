// Real ticket: what a real order on the ticket draft would cost, drawn locked. It never sends.
import { useId } from 'react'
import { h } from '../jsx.mjs'
import { askFor, dollars, ticketModel } from '../pane.mjs'
import { feeEstimateCents } from '../format.mjs'
import { setrow } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { namer, selectedMarket } from '../store.mjs'

function RealTicket({ shot, ticket, market, words }) {
  const titleId = `kalshi-real-ticket-title${useId()}`
  const model = ticketModel(shot.ticket || {})
  const live = shot.ticket || {}
  const limit = ticket.limit !== '' && ticket.limit != null ? Number(ticket.limit) : askFor(market, ticket.side)
  const count = Number(ticket.count) || 1
  const amount = market && limit != null ? limit * count : null
  const rate = shot.paper && shot.paper.fee_rate != null
    ? shot.paper.fee_rate
    : (shot.paper_setup && shot.paper_setup.defaults ? shot.paper_setup.defaults.fee_rate : null)
  const fee = amount != null && rate != null ? feeEstimateCents(count, limit, rate) : null
  return h('section', { className: 'fdesk-modal kalshi-ticket', 'aria-labelledby': titleId },
    h('h3', { id: titleId }, 'Real ticket · locked'),
    h('p', { className: 'fdesk-fine', style: { marginTop: 0 } }, 'This is the only way a real order would ever be asked. v1 does not send it.'),
    h('div', { className: 'fdesk-amount' }, amount == null ? '—' : dollars(amount)),
    h('p', { className: 'fdesk-read' }, market
      ? `${String(ticket.side || 'yes').toUpperCase()} · ${count} contract${count === 1 ? '' : 's'} · limit ${limit == null ? '—' : limit + '¢'} · ${words} (${market.ticker})`
      : 'No open market in this read.'),
    h('p', { className: 'fdesk-fine' }, amount == null
      ? 'Nothing to price without a market.'
      : `You would pay ${dollars(amount)} if this were live${fee == null ? '' : `, plus about ${dollars(fee)} in taker fees at the schedule`}. It is not.`),
    h('div', { style: { margin: '12px 0' } },
      setrow('kalshi.live_orders_enabled', live.live_orders_enabled == null ? 'NULL · off' : 'set · the ticket stays locked in v1', model.liveRed ? 'kalshi-live-red kalshi-null fdesk-null' : 'kalshi-live'),
      setrow('kalshi.api_key_id', `${live.api_key_id || 'NULL'} · secret, never shown`, live.api_key_id === 'set' ? undefined : 'kalshi-null fdesk-null'),
      setrow('kalshi.private_key', `${live.private_key || 'NULL'} · secret, never shown`, live.private_key === 'set' ? undefined : 'kalshi-null fdesk-null')),
    h('div', { className: 'fdesk-actions' },
      h('button', { type: 'button', className: 'fdesk-btn', disabled: true, 'aria-disabled': 'true' }, live.live_orders_enabled == null ? 'Off · live_orders_enabled is NULL' : 'Locked · v1 does not send')),
    h('p', { className: 'fdesk-fine' }, 'Place binds to KalshiOrders.Confirm. An agent session cannot press it. Agents have no order tool.'),
  )
}

function RealTicketWidget({ state, store }) {
  const market = selectedMarket(state)
  return h(RealTicket, { shot: state.shot, ticket: state.ticket, market, words: market ? namer(state, store.now())(market) : '' })
}

registerWidget({ id: 'realticket', title: 'Real ticket', defaultOn: false, span: 6, dock: null, render: RealTicketWidget })
