// Paper book: this desk's paper ledger in four tabs (held positions, resting limits, every fill with how it ended,
// every fee paid), under a strip of cash, money in positions and P&L. Open rows are marked to the book bid when /live
// holds a fresh book, else the listed bid, and say which. Read-only but for Close, which sells a held row at the book
// bid on paper. A row written while the desk read test data says so. Nothing here sends anything to Kalshi.
import { useEffect, useId, useState } from 'react'
import { h } from '../jsx.mjs'
import { activityLines, dollars, signed } from '../pane.mjs'
import { averagePrice, centicentsText, dayKey, feeTrades, fillHistory, heldRows, openPnl, restingRows, secondsClock, shortClock } from '../format.mjs'
import { CloseButton, paperFacts } from '../paper-ui.mjs'
import { gate, hasSnapshot, marketLabel, readingLine, red, tone } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { knownMarket, marketQuote, namer, selectedTicker, staleBookReason } from '../store.mjs'

const BOOK_TABS = [
  { id: 'positions', label: 'Positions' },
  { id: 'orders', label: 'Orders' },
  { id: 'fills', label: 'Fills history' },
  { id: 'fees', label: 'Fees' },
]

function bookTile(label, value, cls, sub) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v kd-num${cls ? ' ' + cls : ''}` }, value),
    sub ? h('div', { className: 's' }, sub) : null)
}

// How the held rows were valued: at the live bid, at the last desk read's mark, or not at all.
function markWords(marked) {
  const rows = count => `${count} row${count === 1 ? '' : 's'}`
  return [
    marked.live ? `${rows(marked.live)} at the live bid` : null,
    marked.read ? `${rows(marked.read)} at the last desk read` : null,
    marked.none ? `${rows(marked.none)} with no bid to mark` : null,
  ].filter(Boolean).join(', ')
}

// A row's market, as a button that opens that market on the desk (the same as picking it in the Market list). A row
// written while the desk read from a stand-in address carries `test_data`; it says so wherever it is listed.
function MarketCell({ words, ticker, row = null, onOpen }) {
  return h('td', { className: 'kd-mcell' },
    h('button', { type: 'button', className: 'kd-open-market', 'aria-label': `Open ${ticker}`, onClick: () => onOpen(ticker) }, ...marketLabel(words, ticker)),
    row && row.test_data === true ? h('span', { className: 'kd-tdtag', 'data-test-data': 'true' }, 'test data') : null)
}

// A click anywhere on a row opens its market, except on a control of its own (Close).
function rowOpens(view, ticker) {
  return {
    className: 'kd-open-row',
    onClick: event => {
      const inner = event.target && event.target.closest ? event.target.closest('button, a, input, select, summary') : null
      if (!inner) view.open(ticker)
    },
  }
}

// Which bid a mark is: the order book's or Kalshi's listed one, now or at the last desk read.
function markText(pnl, quote, row) {
  if (pnl.mark == null) return '—'
  if (pnl.live) return `${pnl.mark}¢ ${quote && quote.quote_source === 'book' ? 'book' : 'listed'} bid`
  return `${pnl.mark}¢ ${row.mark_source === 'book' ? 'book' : 'listed'} bid at the last read`
}

function BookTable({ heads, rows, label }) {
  return h('div', { className: 'fdesk-table-wrap' },
    h('table', { className: 'fdesk-table kd-book-table', 'aria-label': label },
      h('thead', null, h('tr', null, ...heads.map((name, index) => h('th', { key: `h-${index}`, scope: 'col' }, name)))),
      h('tbody', null, ...rows)))
}

function PositionsTab({ rows, view, store }) {
  if (!rows.length) return null
  return h(BookTable, {
    label: 'Positions',
    heads: ['Market', 'Side', 'Held', 'Average', 'Mark', 'Open P&L', ''],
    rows: rows.map(row => {
      const words = view.nameOf(row.ticker)
      const quote = view.quoteOf(row.ticker)
      const pnl = openPnl(row, quote)
      return h('tr', { key: row.id, 'data-row': row.id, ...rowOpens(view, row.ticker) },
        h(MarketCell, { words, ticker: row.ticker, row, onOpen: view.open }),
        h('td', null, String(row.side).toUpperCase()),
        h('td', { className: 'kd-num' }, `${row.filled}/${row.contracts}`),
        h('td', { className: 'kd-num' }, averagePrice(row) || '—'),
        h('td', { className: 'kd-num' }, markText(pnl, quote, row)),
        h('td', { className: `kd-num ${tone(pnl.cents)}` }, signed(pnl.cents)),
        h('td', null, h(CloseButton, { row, label: `Close ${String(row.side).toUpperCase()} ${row.filled} on ${words}`, onClose: store.closePaper, wait: view.waitOf(row.ticker) })))
    }),
  })
}

function OrdersTab({ rows, view }) {
  if (!rows.length) return null
  return h(BookTable, {
    label: 'Resting orders',
    heads: ['Placed', 'Market', 'Side', 'Limit', 'Filled', 'Cash held', 'Ends'],
    rows: rows.map(row => h('tr', { key: row.id, 'data-row': row.id, ...rowOpens(view, row.ticker) },
      h('td', { className: 'kd-num' }, secondsClock(row.opened_at, view.timeZone, view.now)),
      h(MarketCell, { words: view.nameOf(row.ticker), ticker: row.ticker, row, onOpen: view.open }),
      h('td', null, String(row.side).toUpperCase()),
      h('td', { className: 'kd-num' }, `${row.limit_cents}¢`),
      h('td', { className: 'kd-num' }, `${row.filled || 0}/${row.contracts}`),
      h('td', { className: 'kd-num' }, dollars(row.reserved_cents || 0)),
      h('td', null, row.market_close ? `at the ${shortClock(row.market_close, view.timeZone, view.now)} close` : 'at the close'))),
  })
}

function FillsTab({ lines, view, facts }) {
  if (!lines.length) return null
  const contracts = lines.reduce((sum, line) => sum + line.contracts, 0)
  const fees = lines.reduce((sum, line) => sum + (line.fee || 0), 0)
  const pnls = lines.map(line => line.pnl)
  const pnl = pnls.some(value => value == null) ? null : pnls.reduce((sum, value) => sum + value, 0)
  return h('div', null,
    h(BookTable, {
      label: 'Fills history',
      heads: ['Time', 'Market', 'Side', 'Contracts', 'Price', 'Fee', 'Result', 'P&L'],
      rows: lines.map(line => h('tr', { key: line.row.id, 'data-row': line.row.id, ...rowOpens(view, line.row.ticker) },
        h('td', { className: 'kd-num' }, secondsClock(line.at, view.timeZone, view.now)),
        h(MarketCell, { words: view.nameOf(line.row.ticker), ticker: line.row.ticker, row: line.row, onOpen: view.open }),
        h('td', null, String(line.row.side).toUpperCase()),
        h('td', { className: 'kd-num' }, String(line.contracts)),
        h('td', { className: 'kd-num' }, `${line.price || '—'}${line.fills > 1 ? ` over ${line.fills} fills` : ''}`),
        h('td', { className: 'kd-num' }, `${line.fee == null ? '—' : dollars(line.fee)}${line.row.before_fees && !facts.beforeFees ? ', booked before fees' : ''}`),
        h('td', { 'data-result': line.result }, line.result),
        h('td', { className: `kd-num ${tone(line.pnl)}` }, signed(line.pnl)))),
    }),
    h('p', { className: 'kd-totals', 'data-totals': 'fills' },
      `${lines.length} trade${lines.length === 1 ? '' : 's'} · ${contracts} contract${contracts === 1 ? '' : 's'} · fees ${dollars(fees)} · P&L `,
      h('b', { className: `kd-num ${tone(pnl)}` }, signed(pnl)),
      facts.beforeFees ? ' before fees' : ' after fees'),
    h('p', { className: 'fdesk-fine' }, 'Open rows are marked to the order book\'s bid when the desk holds a fresh book, else to Kalshi\'s listed bid, and the Mark column says which. Closed early means sold at the book bid with Close. A row marked test data was written while the desk read from a stand-in, not the market.'),
  )
}

function FeesTab({ trades, view, total }) {
  if (!trades.length) return null
  return h('div', null,
    h(BookTable, {
      label: 'Fees',
      heads: ['Time', 'Market', 'Trade', 'Contracts', 'Price', 'Fee a contract', 'Fee'],
      rows: trades.map((trade, index) => h('tr', { key: `${trade.row.id}-${trade.kind}-${index}`, ...rowOpens(view, trade.row.ticker) },
        h('td', { className: 'kd-num' }, secondsClock(trade.at, view.timeZone, view.now)),
        h(MarketCell, { words: view.nameOf(trade.row.ticker), ticker: trade.row.ticker, row: trade.row, onOpen: view.open }),
        h('td', null, trade.kind === 'close' ? `Close ${String(trade.row.side).toUpperCase()} at the book bid` : `Buy ${String(trade.row.side).toUpperCase()}`),
        h('td', { className: 'kd-num' }, String(trade.contracts)),
        h('td', { className: 'kd-num' }, Number.isFinite(trade.price) ? `${trade.price}¢` : '—'),
        h('td', { className: 'kd-num' }, trade.centicents == null || !trade.contracts ? '—' : centicentsText(Number(trade.centicents) / trade.contracts)),
        h('td', { className: 'kd-num' }, trade.centicents == null ? 'booked before fees' : centicentsText(trade.centicents)))),
    }),
    h('p', { className: 'kd-totals', 'data-totals': 'fees' }, `Fees paid ${dollars(total)}`),
    h('p', { className: 'fdesk-fine' }, 'Every paper fill takes the ask and every Close takes the bid, so each pays the taker fee. Each order\'s fee is rounded up to a whole cent once, on its total.'),
  )
}

const EMPTY = {
  positions: 'No paper position held. Pick a market and press Add paper fill.',
  orders: 'No resting paper limit. A limit under the ask waits here until the ask comes down to it, or the market closes.',
  fills: 'No paper trades yet. Pick a market and press Add paper fill.',
  fees: 'No paper fee paid yet. Each paper fill and each Close lands here with its fee.',
}

function PaperBookWidget({ state, store }) {
  const [tab, setTab] = useState('positions')
  const [onlyThis, setOnlyThis] = useState(false)
  const uid = useId()
  const shot = state.shot
  const facts = paperFacts(shot)
  const held = heldRows(facts.placements)
  const watchKey = held.map(row => row.ticker).join(',')
  useEffect(() => {
    store.watch(`paperbook${uid}`, watchKey ? watchKey.split(',') : [])
    return () => store.watch(`paperbook${uid}`, [])
  }, [store, uid, watchKey])
  if (!hasSnapshot(shot)) return readingLine()
  const now = store.now()
  const timeZone = shot.timezone
  const name = namer(state, now)
  const view = {
    now,
    timeZone,
    quoteOf: ticker => marketQuote(state, knownMarket(state, ticker) || { ticker }),
    waitOf: ticker => staleBookReason(state, ticker, now),
    open: ticker => store.selectMarket(ticker),
    nameOf: ticker => {
      const row = knownMarket(state, ticker)
      return row ? name(row) : ticker
    },
  }
  const summary = facts.paper.summary || {}
  let inPositions = 0
  let openCents = 0
  const marked = { live: 0, read: 0, none: 0 }
  for (const row of held) {
    const pnl = openPnl(row, view.quoteOf(row.ticker))
    if (pnl.mark == null || pnl.cents == null) {
      marked.none += 1
      continue
    }
    marked[pnl.live ? 'live' : 'read'] += 1
    inPositions += pnl.mark * Number(row.filled)
    openCents += pnl.cents
  }
  const today = (facts.paper.days || {})[dayKey(now, timeZone)] || {}
  const realizedToday = Number(today.pnl_cents || 0)
  const realized = Number(summary.realized_cents || 0)
  const feeWord = facts.beforeFees ? 'before fees' : 'after fees'
  const picked = selectedTicker(state)
  const mine = rows => (onlyThis ? rows.filter(row => row.ticker === picked) : rows)
  const rows = {
    positions: mine(held),
    orders: mine(restingRows(facts.placements)),
    fills: fillHistory(mine(facts.placements), view.quoteOf),
    fees: feeTrades(mine(facts.placements)),
  }
  const activity = activityLines(shot.paper_activity)
  const panelId = `kd-book-panel${uid}`
  const tabId = id => `kd-book-tab-${id}${uid}`
  const moveTab = (event, index) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = BOOK_TABS[(index + step + BOOK_TABS.length) % BOOK_TABS.length]
    setTab(next.id)
    const button = event.currentTarget.parentNode && event.currentTarget.parentNode.querySelector(`[data-tab="${next.id}"]`)
    if (button) button.focus()
  }
  let body
  if (!rows[tab].length) {
    body = h('p', { className: 'fdesk-fine kd-book-empty' }, onlyThis && picked ? `Nothing on ${view.nameOf(picked)} in this tab.` : EMPTY[tab])
  } else if (tab === 'positions') body = h(PositionsTab, { rows: rows.positions, view, store })
  else if (tab === 'orders') body = h(OrdersTab, { rows: rows.orders, view })
  else if (tab === 'fills') body = h(FillsTab, { lines: rows.fills, view, facts })
  else body = h(FeesTab, { trades: rows.fees, view, total: mine(facts.placements).reduce((sum, row) => sum + Number(row.fee_cents || 0), 0) })
  return h('section', { className: 'kd-paperbook kalshi-paper' },
    h('div', { className: 'fdesk-kpis kd-kpis kalshi-paper-summary' },
      bookTile('Cash', dollars(summary.cash_left_cents), '', Number(summary.reserved_cents || 0) > 0 ? `${dollars(summary.reserved_cents)} more held for resting limits` : `of ${dollars(summary.cash_cents)} paper`),
      bookTile('In positions', dollars(inPositions), '', held.length ? markWords(marked) : 'Nothing held'),
      bookTile('P&L today', signed(realizedToday + openCents), tone(realizedToday + openCents), `${signed(realizedToday)} closed today, ${signed(openCents)} open, ${feeWord}`),
      bookTile('P&L all time', signed(realized + openCents), tone(realized + openCents), `${signed(realized)} closed, ${signed(openCents)} open, ${feeWord}`)),
    facts.feeError
      ? red(`${facts.feeError} No paper fill is booked until it is fixed.`)
      : facts.beforeFees
        ? red(`${facts.feeSetting} is NULL. P&L is before fees.`)
        : h('p', { className: 'fdesk-fine kalshi-fees' }, `Fees: Kalshi's taker schedule at ${facts.paper.fee_rate} × P × (1 − P) per contract, paid on every fill. P&L is after fees.`),
    !facts.beforeFees && facts.paper.before_fees_rows > 0
      ? h('p', { className: 'fdesk-fine kalshi-before-fees-rows' }, `${facts.paper.before_fees_rows} ${facts.paper.before_fees_rows === 1 ? 'row was' : 'rows were'} booked before the desk charged fees, so no fee was taken on ${facts.paper.before_fees_rows === 1 ? 'its' : 'their'} fills. Each says so.`)
      : null,
    shot.paper_error && shot.paper_error !== facts.feeError ? red(`Paper book: ${shot.paper_error}`) : null,
    ...activity.map((line, index) => h('p', { key: `activity-${index}`, className: line.kind === 'error' ? 'kalshi-null fdesk-null' : 'fdesk-fine' }, line.text)),
    h('div', { className: 'kd-book-bar' },
      h('div', { className: 'kd-book-tabs', role: 'tablist', 'aria-label': 'Paper book' },
        ...BOOK_TABS.map((item, index) => h('button', {
          key: item.id,
          id: tabId(item.id),
          type: 'button',
          role: 'tab',
          'data-tab': item.id,
          'aria-selected': tab === item.id ? 'true' : 'false',
          'aria-controls': panelId,
          tabIndex: tab === item.id ? 0 : -1,
          onClick: () => setTab(item.id),
          onKeyDown: event => moveTab(event, index),
        }, item.label, ' ', h('span', { className: 'kd-count kd-num' }, String(rows[item.id].length))))),
      h('button', { type: 'button', className: 'kd-ghost kd-only', 'aria-pressed': onlyThis ? 'true' : 'false', disabled: !picked, onClick: () => setOnlyThis(!onlyThis) }, 'This market only')),
    h('div', { id: panelId, role: 'tabpanel', 'aria-labelledby': tabId(tab), className: 'kd-book-panel' }, body),
    h('p', { className: 'fdesk-fine' }, `Started at ${dollars(summary.cash_cents)} paper cash. Sends nothing. ${facts.beforeFees ? 'Before fees.' : 'After fees.'} The max per fill is kalshi.paper_max_contracts. Book ${facts.paper.book}.`),
    h('details', { className: 'kd-about' },
      h('summary', null, 'About paper trading'),
      h('div', { className: 'fdesk-gates' },
        gate('What an agent may do', 'Read markets, the quote, and this written-style status. Propose a paper fill, which this desk can refuse. No tool can place, size, or time a real trade. No tool can move money.'),
        gate('What stays off', 'Live trading is not installed in this build. Both keys stay NULL. A later real order would need your confirm, with the dollar amount on the button. Not this build.', true))),
  )
}

registerWidget({ id: 'paperbook', title: 'Paper book', defaultOn: true, span: 12, minSpan: 4, dock: null, render: PaperBookWidget })
