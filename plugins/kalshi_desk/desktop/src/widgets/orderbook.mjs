// Order book: Kalshi's public book for the selected market from /live, asks above in red and bids below in green,
// 10 levels a side (5 under 720 px). The YES/NO switch is the ticket's side; a click on a level sets the ticket's
// limit by hand and says so here. A book /live sends as stale is drawn dimmed with its age; one it no longer sends
// is not drawn: its reason is. When Kalshi's listed quote is 2¢ or more off this book, a line says by how much.
import { useState } from 'react'
import { h } from '../jsx.mjs'
import { ageSeconds, ladder, lagWords, levelLimitCents, priceText, sizeText } from '../format.mjs'
import { registerWidget } from '../registry.mjs'
import { marketLabel } from '../ui.mjs'
import { bookFor, flashClass, namer, selectedMarket } from '../store.mjs'

const BOOK_DEPTH = 10

// The feed's notes are lowercase clauses joined by "; ": said here as one sentence.
function noteSentence(note) {
  const text = String(note).trim()
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}${/[.!?]$/.test(text) ? '' : '.'}`
}

function LadderLevel({ state, level, widest, onPick }) {
  const limit = levelLimitCents(level)
  const width = widest > 0 && Number.isFinite(level.size) ? Math.max(2, Math.round((level.size / widest) * 100)) : 0
  const word = level.kind === 'ask' ? 'ask' : 'bid'
  return h('button', {
    type: 'button',
    className: `kd-lev ${level.kind}`,
    disabled: limit == null,
    'aria-label': limit == null ? `${level.price} ${word}, ${sizeText(level.size)} shares` : `${level.price} ${word}, ${sizeText(level.size)} shares. Set the ticket limit to ${limit}¢`,
    onClick: () => onPick(limit),
  },
  h('span', { className: 'bar', style: { width: `${width}%` }, 'aria-hidden': 'true' }),
  h('span', { className: 'kd-num' }, level.price),
  h('span', { className: `kd-num ${flashClass(state, level.key)}` }, sizeText(level.size)),
  h('span', { className: 'kd-num' }, sizeText(level.total)))
}

function OrderBookWidget({ state, store }) {
  const [picked, setPicked] = useState(null)
  const market = selectedMarket(state)
  const side = state.ticket.side
  const ticker = market ? market.ticker : null
  const words = market ? namer(state, store.now())(market) : null
  const book = bookFor(state, ticker)
  const feed = state.live && state.live.feed ? state.live.feed : {}
  const feedBook = feed.book || {}
  const view = book ? ladder(book, side, BOOK_DEPTH) : { bids: [], asks: [], spread: null }
  const best = name => {
    const asks = book ? ladder(book, name, 1).asks : []
    return asks.length ? `ask ${asks[0].price}` : (book ? 'no ask' : '')
  }
  const widest = Math.max(0, ...view.asks.map(level => level.size), ...view.bids.map(level => level.size))
  const late = Math.max(0, store.now() - (state.liveAt ?? store.now()))
  const bookAge = book && state.live.server_ms != null ? Math.max(0, Number(state.live.server_ms) - Number(book.ts_ms)) + late : null
  const age = bookAge != null ? `${ageSeconds(bookAge)} s old` : null
  const old = book && book.stale === true
  // the gap is measured on the selected market's own row, so it is said only beside that market's book
  const lag = book && feed.kalshi && ticker === (state.live && state.live.book && state.live.book.ticker) ? lagWords(feed.kalshi.list_lag) : null
  const pick = limit => {
    store.setTicket({ limit, auto: false })
    setPicked({ ticker, limit, side })
  }
  let body
  if (!ticker) body = h('p', { className: 'fdesk-fine' }, 'Pick a market to see its book.')
  else if (!state.live) body = h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the book…')
  else if (!book && feedBook.note) body = h('p', { className: 'kd-book-note', role: 'status' }, noteSentence(feedBook.note))
  else if (!book) body = h('p', { className: 'fdesk-fine' }, `No book yet for ${words}.`)
  else if (!view.asks.length && !view.bids.length) body = h('p', { className: 'fdesk-fine' }, 'Nobody is bidding on either side of this market.')
  else {
    body = h('div', { className: `kd-ladder${old ? ' kd-stale-v' : ''}` },
      h('div', { className: 'kd-lad-head', 'aria-hidden': 'true' }, h('span', null, 'Price'), h('span', null, 'Shares'), h('span', null, 'Total')),
      h('div', { className: 'kd-asks', role: 'group', 'aria-label': `${side.toUpperCase()} asks, best first` },
        ...view.asks.map(level => h(LadderLevel, { key: level.key, state, level, widest, onPick: pick }))),
      h('div', { className: 'kd-spread' },
        view.spread == null
          ? h('span', null, view.asks.length ? 'No bid on this side' : 'No ask on this side')
          : h('span', null, h('b', { className: 'kd-num' }, priceText(view.spread)), ' spread'),
        h('span', { className: 'kd-num' }, `${view.bids.length ? view.bids[0].price : 'no'} bid · ${view.asks.length ? view.asks[0].price : 'no'} ask`)),
      h('div', { className: 'kd-bids', role: 'group', 'aria-label': `${side.toUpperCase()} bids, best first` },
        ...view.bids.map(level => h(LadderLevel, { key: level.key, state, level, widest, onPick: pick }))))
  }
  const confirm = picked && picked.ticker === ticker && !state.ticket.auto && String(state.ticket.limit) === String(picked.limit)
  return h('section', { className: 'kd-book' },
    words ? h('p', { className: 'kd-book-market' }, ...marketLabel(words, ticker)) : null,
    h('div', { className: 'kd-side', role: 'group', 'aria-label': 'Book side, the ticket side' },
      ...['yes', 'no'].map(name => h('button', { key: name, type: 'button', 'aria-pressed': side === name ? 'true' : 'false', onClick: () => store.setTicket({ side: name, auto: true }) },
        `${name.toUpperCase()} `, h('span', { className: 'kd-num' }, best(name))))),
    old ? h('p', { className: 'kd-old kd-book-old', role: 'status' }, `This book is ${age}: the feed has not read a newer one. Showing the last one.`) : null,
    body,
    lag ? h('p', { className: 'kd-lag', 'data-lag': 'list' }, `${lag}.`) : null,
    h('p', { className: 'kd-book-set', role: 'status' }, confirm ? `Limit set to ${picked.limit}¢ on the paper ticket, ${picked.side.toUpperCase()} side.` : ''),
    h('p', { className: 'fdesk-fine' }, `Kalshi public book · no key${age ? ` · ${age}` : ''}. A click on a level sets the paper ticket's limit.`),
  )
}

registerWidget({ id: 'orderbook', title: 'Order book', defaultOn: true, span: 3, minSpan: 2, dock: null, render: OrderBookWidget })
