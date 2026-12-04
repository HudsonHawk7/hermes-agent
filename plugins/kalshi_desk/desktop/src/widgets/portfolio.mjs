// Portfolio: the whole book at a glance, the way Kalshi's own Portfolio page lays it out. A summary row (value, change
// today, unrealized return, positions, cash, realized), then Positions | Orders | History | Fees. It reads the one
// portfolio shape (`GET /portfolio`, README-widgets.md), so the same widget shows the paper book today and a Kalshi
// account when one is wired ("Kalshi account" instead of "Paper portfolio"). Marks move with /live between reads.
// On paper every order can be edited, cancelled, sold or closed here; nothing is sent to Kalshi.
import { useEffect, useId, useState } from 'react'
import { h } from '../jsx.mjs'
import { activityLines, dollars, restReason, signed } from '../pane.mjs'
import { centicentsText, clockLabel, oldWords, priceText, secondsClock, untilCloseWords } from '../format.mjs'
import { CloseButton, paperFacts } from '../paper-ui.mjs'
import { gate, hasSnapshot, marketLabel, paperNote, readingLine, red, tone } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { knownMarket, namer, selectedTicker, staleBookReason } from '../store.mjs'
import { eventWords, feeEvents, filterHistory, livePortfolio, ordersByMarket, sourceLabel } from '../portfolio-model.mjs'

const PF_TABS = [
  { id: 'positions', label: 'Positions' },
  { id: 'orders', label: 'Orders' },
  { id: 'history', label: 'History' },
  { id: 'fees', label: 'Fees' },
]

// Up, down or even, in a word: a number's colour is never the only way it says which.
function wayWord(cents) {
  if (cents == null) return ''
  return cents > 0 ? 'up' : cents < 0 ? 'down' : 'even'
}

function pctWords(cents, pct) {
  if (cents == null) return ''
  return pct == null ? wayWord(cents) : `${wayWord(cents)} ${Math.abs(pct).toFixed(2)}%`
}

function pfTile(label, value, cls, sub) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v kd-num${cls ? ' ' + cls : ''}` }, value),
    sub ? h('div', { className: 's' }, sub) : null)
}

function Summary({ portfolio, view, facts }) {
  const s = portfolio.summary
  const paper = portfolio.source !== 'live'
  const reserved = Number(s.reserved_cents || 0)
  const change = s.change_today_cents
  const since = s.change_today_since ? `since you started today at ${view.clock(s.change_today_since)}` : 'today'
  const held = portfolio.positions.length
  const feeWord = paper && facts.beforeFees ? 'before fees' : 'after fees'
  return h('div', { className: 'fdesk-kpis kd-kpis kd-pf-summary' },
    pfTile('Portfolio value', dollars(s.value_cents), '', `cash ${dollars(s.cash_cents)} + positions ${dollars(s.positions_value_cents)}${reserved ? ` + ${dollars(reserved)} held for resting buys` : ''}`),
    pfTile('Change today', change == null ? '—' : signed(change), tone(change), change == null ? 'Nothing booked yet today' : `${pctWords(change, s.change_today_pct)} ${since}`),
    pfTile('Unrealized return', s.unrealized_cents == null ? '—' : signed(s.unrealized_cents), tone(s.unrealized_cents),
      held ? (s.unrealized_cents == null ? 'no bid to mark to' : `${pctWords(s.unrealized_cents, s.unrealized_pct)} on what the held contracts cost`) : 'Nothing held'),
    pfTile('Positions', dollars(s.positions_value_cents), '', held ? `${held} position${held === 1 ? '' : 's'} at the bid` : 'Nothing held'),
    pfTile('Cash', dollars(s.cash_cents), '', reserved ? `${dollars(reserved)} more held for resting buys` : (paper && s.starting_cash_cents != null ? `of ${dollars(s.starting_cash_cents)} paper` : 'free to trade')),
    pfTile('Realized', s.realized_cents == null ? '—' : signed(s.realized_cents), tone(s.realized_cents), `fees paid ${dollars(s.fees_paid_cents)}, ${feeWord}`))
}

function MarketCell({ words, ticker, testData = false, onOpen }) {
  return h('td', { className: 'kd-mcell' },
    h('button', { type: 'button', className: 'kd-open-market', 'aria-label': `Open ${ticker}`, onClick: () => onOpen(ticker) }, ...marketLabel(words, ticker)),
    testData ? h('span', { className: 'kd-tdtag', 'data-test-data': 'true' }, 'test data') : null)
}

// A click anywhere on a row opens its market, except on a control of its own.
function opensOnClick(view, ticker) {
  return {
    className: 'kd-open-row',
    onClick: event => {
      const inner = event.target && event.target.closest ? event.target.closest('button, a, input, select, summary') : null
      if (!inner) view.open(ticker)
    },
  }
}

function PfTable({ heads, rows, label }) {
  return h('div', { className: 'fdesk-table-wrap' },
    h('table', { className: 'fdesk-table kd-book-table', 'aria-label': label },
      h('thead', null, h('tr', null, ...heads.map((name, index) => h('th', { key: `h-${index}`, scope: 'col' }, name)))),
      h('tbody', null, ...rows)))
}

function markWords(position) {
  if (position.mark_cents == null) return '—'
  const where = position.mark_source === 'book' ? 'book' : 'listed'
  const old = position.stale ? ` · ${oldWords(position.age_ms)}` : ''
  return `${position.mark_cents}¢ ${where} bid${position.live ? '' : ' at the last read'}${old}`
}

function changeWords(cents) {
  if (cents == null) return 'not known yet'
  if (cents === 0) return 'no change'
  return `${cents > 0 ? '▲ +' : '▼ −'}${Math.abs(cents)}¢`
}

function PositionsTab({ positions, view, store, writable }) {
  return h(PfTable, {
    label: 'Positions',
    heads: ['Market', 'Side', 'Contracts', 'Average', 'Mark', 'Value', 'Unrealized', 'Today', ''],
    rows: positions.map(position => {
      const words = view.nameOf(position.ticker, position.title)
      const SIDE = String(position.side).toUpperCase()
      const what = `${SIDE} ${position.contracts} on ${words}`
      return h('tr', { key: position.key, 'data-position': position.key, ...opensOnClick(view, position.ticker) },
        h(MarketCell, { words, ticker: position.ticker, testData: position.test_data === true, onOpen: view.open }),
        h('td', null, SIDE),
        h('td', { className: 'kd-num' }, String(position.contracts)),
        h('td', { className: 'kd-num' }, position.average_cents == null ? '—' : priceText(Math.round(Number(position.average_cents) * 100))),
        h('td', { className: `kd-num${position.stale ? ' kd-stale-v' : ''}` }, markWords(position)),
        h('td', { className: 'kd-num' }, dollars(position.value_cents)),
        h('td', { className: `kd-num ${tone(position.unrealized_cents)}` }, position.unrealized_cents == null ? '—' : `${signed(position.unrealized_cents)}${position.unrealized_pct == null ? '' : ` (${pctWords(position.unrealized_cents, position.unrealized_pct)})`}`),
        h('td', { className: `kd-num ${tone(position.change_cents)}` }, changeWords(position.change_cents)),
        h('td', { className: 'kd-pf-acts' }, writable
          ? [
            h('button', { key: 'sell', type: 'button', className: 'fdesk-btn', 'aria-label': `Sell ${what}`, onClick: () => view.sell(position, words) }, 'Sell'),
            h(CloseButton, { key: 'close', row: { id: position.key }, label: `Close ${what}`, onClose: () => store.closePosition(position.rows || []), wait: view.waitOf(position.ticker) }),
          ]
          : null))
    }),
  })
}

function orderWords(order, words) {
  return `${order.action === 'sell' ? 'Sell' : 'Buy'} ${String(order.side).toUpperCase()} ${order.contracts} at ${order.limit_cents}¢ on ${words}`
}

function expiryWords(expires, view) {
  if (!expires || expires.kind === 'market_close') return untilCloseWords(expires && expires.at, view.timeZone, view.now)
  if (expires.kind === 'time') return `until ${view.clock(expires.at)}`
  return 'Good \'til canceled'
}

// One resting order. Contracts and Limit are fields: Save appears once either changed, Enter saves, Escape puts
// them back. ✕ cancels the order at once (paper: nothing to lose but the order).
function OrderRow({ order, words, view, store, writable }) {
  const start = { contracts: String(order.contracts), limit: String(order.limit_cents) }
  const [draft, setDraft] = useState(start)
  const [write, setWrite] = useState({ busy: false, error: null })
  const changed = draft.contracts !== start.contracts || draft.limit !== start.limit
  const what = orderWords(order, words)
  async function run(action) {
    setWrite({ busy: true, error: null })
    try {
      await action()
      setWrite({ busy: false, error: null })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error) })
    }
  }
  function save() {
    const body = { id: order.id }
    if (draft.contracts !== start.contracts) body.contracts = Number(draft.contracts)
    if (draft.limit !== start.limit) body.limit_cents = Number(draft.limit)
    return run(() => store.editPaper(body))
  }
  function keys(event) {
    if (event.key === 'Enter') {
      event.preventDefault()
      if (changed && !write.busy) save()
    } else if (event.key === 'Escape') {
      event.preventDefault()
      setDraft(start)
      setWrite({ busy: false, error: null })
    }
  }
  const field = (name, label, extra) => (writable
    ? h('input', { type: 'number', className: 'kd-edit kd-num', step: 1, inputMode: 'numeric', 'aria-label': `${label} for ${what}`, value: draft[name], disabled: write.busy, onChange: event => setDraft({ ...draft, [name]: event.target.value }), onKeyDown: keys, ...extra })
    : String(name === 'contracts' ? order.contracts : `${order.limit_cents}¢`))
  const current = order.current_cents == null ? '—' : `${order.current_cents}¢ ${order.current_kind === 'bid' ? 'bid' : 'ask'}${order.current_source === 'book' ? '' : ', listed'}`
  return h('tr', { 'data-order': order.id, ...opensOnClick(view, order.ticker) },
    h('td', { className: 'kd-order-what' },
      h('b', null, `${order.action === 'sell' ? 'Sell' : 'Buy'} ${String(order.side).toUpperCase()}`),
      order.test_data ? h('span', { className: 'kd-tdtag', 'data-test-data': 'true' }, 'test data') : null,
      order.note ? h('span', { className: 'fdesk-fine kd-order-note' }, order.note) : null,
      write.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error', role: 'alert' }, write.error) : null),
    h('td', { className: 'kd-num' }, String(order.filled || 0)),
    h('td', null, field('contracts', 'Contracts', { min: 1 })),
    h('td', null, field('limit', 'Limit in cents', { min: 1, max: 99 })),
    h('td', { className: 'kd-num' }, current),
    h('td', { className: 'kd-num' }, dollars(order.cash_held_cents || 0)),
    h('td', { className: 'kd-num' }, dollars(order.fees_cents || 0)),
    h('td', { className: 'kd-num' }, secondsClock(order.placed_at, view.timeZone, view.now)),
    h('td', null, expiryWords(order.expires, view)),
    h('td', { className: 'kd-pf-acts' }, writable
      ? [
        changed ? h('button', { key: 'save', type: 'button', className: 'fdesk-btn primary kd-save', 'aria-label': `Save ${what}`, disabled: write.busy, onClick: save }, write.busy ? 'Saving…' : 'Save') : null,
        h('button', { key: 'cancel', type: 'button', className: 'kd-wbtn kd-cancel', 'aria-label': `Cancel ${what}`, disabled: write.busy, onClick: () => run(() => store.cancelPaper({ id: order.id })) }, '✕'),
      ]
      : null))
}

// "Cancel all for <market>": asks first, in a line under the market's name, then cancels every order resting there.
function CancelAll({ group, words, store }) {
  const [asking, setAsking] = useState(false)
  const [write, setWrite] = useState({ busy: false, error: null })
  const count = group.orders.length
  async function cancelAll() {
    setWrite({ busy: true, error: null })
    try {
      await store.cancelPaper({ ticker: group.ticker })
      setWrite({ busy: false, error: null })
      setAsking(false)
    } catch (error) {
      setWrite({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-cancel-all' },
    asking
      ? h('span', { className: 'kd-confirm', role: 'group', 'aria-label': `Confirm cancelling every order on ${words}` },
        h('span', null, `Cancel all ${count} resting order${count === 1 ? '' : 's'} on ${words}?`),
        h('button', { type: 'button', className: 'fdesk-btn', disabled: write.busy, onClick: cancelAll }, write.busy ? 'Cancelling…' : 'Yes, cancel all'),
        h('button', { type: 'button', className: 'kd-ghost', disabled: write.busy, onClick: () => setAsking(false) }, 'Keep them'))
      : h('button', { type: 'button', className: 'kd-ghost', 'aria-label': `Cancel all for ${words}`, onClick: () => setAsking(true) }, 'Cancel all'),
    write.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error', role: 'alert' }, write.error) : null)
}

function OrdersTab({ orders, view, store, writable }) {
  return h('div', { className: 'kd-order-groups' },
    ...ordersByMarket(orders).map(group => {
      const words = view.nameOf(group.ticker, group.title)
      return h('section', { key: group.ticker, className: 'kd-order-group', 'data-ticker': group.ticker, 'aria-label': `Orders on ${words}` },
        h('div', { className: 'kd-order-head' },
          h('button', { type: 'button', className: 'kd-open-market', 'aria-label': `Open ${group.ticker}`, onClick: () => view.open(group.ticker) }, ...marketLabel(words, group.ticker)),
          h('span', { className: 'kd-count' }, `${group.orders.length} resting`),
          writable ? h(CancelAll, { group, words, store }) : null),
        h(PfTable, {
          label: `Resting orders on ${words}`,
          heads: ['Order', 'Filled', 'Contracts', 'Limit', 'Current', 'Cash', 'Fees', 'Placed', 'Expiration', ''],
          rows: group.orders.map(order => h(OrderRow, { key: `${order.id}:${order.contracts}:${order.limit_cents}:${order.edits || 0}`, order, words, view, store, writable })),
        }))
    }))
}

function editWords(edit) {
  if (!edit) return ''
  const parts = []
  if (Array.isArray(edit.contracts) && edit.contracts[0] !== edit.contracts[1]) parts.push(`contracts ${edit.contracts[0]} → ${edit.contracts[1]}`)
  if (Array.isArray(edit.limit_cents) && edit.limit_cents[0] !== edit.limit_cents[1]) parts.push(`limit ${edit.limit_cents[0]}¢ → ${edit.limit_cents[1]}¢`)
  return parts.join(', ')
}

function HistoryTab({ lines, view }) {
  return h(PfTable, {
    label: 'History',
    heads: ['Time', 'Market', 'What', 'Contracts', 'Price', 'Fee', 'P&L', 'Why'],
    rows: lines.map(event => h('tr', { key: event.id, 'data-event': event.kind, ...opensOnClick(view, event.ticker) },
      h('td', { className: 'kd-num' }, secondsClock(event.at, view.timeZone, view.now)),
      h(MarketCell, { words: view.nameOf(event.ticker, event.title), ticker: event.ticker, testData: event.test_data === true, onOpen: view.open }),
      h('td', null, eventWords(event)),
      h('td', { className: 'kd-num' }, event.contracts == null ? '—' : String(event.contracts)),
      h('td', { className: 'kd-num' }, event.price_cents == null ? '—' : `${event.price_cents}¢`),
      h('td', { className: 'kd-num' }, event.fee_cents == null ? (['fill', 'sell', 'close'].includes(event.kind) ? 'booked before fees' : '—') : dollars(event.fee_cents)),
      h('td', { className: `kd-num ${tone(event.pnl_cents)}` }, event.pnl_cents == null ? '—' : signed(event.pnl_cents)),
      h('td', { className: 'why' }, event.reason || editWords(event.edit) || ''))),
  })
}

function tradeWords(event) {
  const SIDE = String(event.side).toUpperCase()
  if (event.kind === 'sell') return `Sell ${SIDE} at the book bid`
  if (event.kind === 'close') return `Close ${SIDE} at the book bid`
  return `Buy ${SIDE}`
}

function FeesTab({ lines, view, total }) {
  return h('div', null,
    h(PfTable, {
      label: 'Fees',
      heads: ['Time', 'Market', 'Trade', 'Contracts', 'Price', 'Fee a contract', 'Fee'],
      rows: lines.map(event => h('tr', { key: event.id, ...opensOnClick(view, event.ticker) },
        h('td', { className: 'kd-num' }, secondsClock(event.at, view.timeZone, view.now)),
        h(MarketCell, { words: view.nameOf(event.ticker, event.title), ticker: event.ticker, testData: event.test_data === true, onOpen: view.open }),
        h('td', null, tradeWords(event)),
        h('td', { className: 'kd-num' }, event.contracts == null ? '—' : String(event.contracts)),
        h('td', { className: 'kd-num' }, event.price_cents == null ? '—' : `${event.price_cents}¢`),
        h('td', { className: 'kd-num' }, event.fee_centicents == null || !event.contracts ? '—' : centicentsText(Number(event.fee_centicents) / Number(event.contracts))),
        h('td', { className: 'kd-num' }, event.fee_centicents == null ? 'booked before fees' : centicentsText(event.fee_centicents)))),
    }),
    h('p', { className: 'kd-totals', 'data-totals': 'fees' }, `Fees paid ${dollars(total)}`),
    h('p', { className: 'fdesk-fine' }, 'Every paper fill takes the ask and every sale and Close takes the bid, so each pays the taker fee. Each order\'s fee is rounded up to a whole cent once, on its total.'))
}

const PF_EMPTY = {
  positions: 'No paper position held. Pick a market and press Add paper fill.',
  orders: 'No resting order. A buy under the ask, or a sell over the bid, waits here until the book reaches it or the market closes.',
  history: 'Nothing has happened in this portfolio yet.',
  fees: 'No fee paid yet. Each paper fill, sale and Close lands here with its fee.',
}

// The lines only a paper book has: its fee rate, rows booked before fees, settlement trouble, and what it started on.
function paperLines(shot, facts) {
  const activity = activityLines(shot.paper_activity)
  return [
    facts.feeError
      ? red(`${facts.feeError} No paper fill is booked until it is fixed.`)
      : facts.beforeFees
        ? red(`${facts.feeSetting} is NULL. P&L is before fees.`)
        : h('p', { className: 'fdesk-fine kalshi-fees' }, `Fees: Kalshi's taker schedule at ${facts.paper.fee_rate} × P × (1 − P) per contract, paid on every fill. P&L is after fees.`),
    !facts.beforeFees && facts.paper.before_fees_rows > 0
      ? h('p', { className: 'fdesk-fine kalshi-before-fees-rows' }, `${facts.paper.before_fees_rows} ${facts.paper.before_fees_rows === 1 ? 'row was' : 'rows were'} booked before the desk charged fees, so no fee was taken on ${facts.paper.before_fees_rows === 1 ? 'its' : 'their'} fills. Each says so.`)
      : null,
    shot.paper_error && shot.paper_error !== facts.feeError ? red(`Paper book: ${shot.paper_error}`) : null,
    ...activity.map(line => h('p', { className: line.kind === 'error' ? 'kalshi-null fdesk-null' : 'fdesk-fine' }, line.text)),
  ]
}

function PortfolioWidget({ state, store }) {
  const [tab, setTab] = useState('positions')
  const [onlyThis, setOnlyThis] = useState(false)
  const [filter, setFilter] = useState('')
  const [said, setSaid] = useState('')
  const uid = useId()
  const portfolio = livePortfolio(state, store.now())
  const watchKey = portfolio ? [...new Set([...portfolio.positions, ...portfolio.orders].map(item => item.ticker))].join(',') : ''
  useEffect(() => {
    store.watch(`portfolio${uid}`, watchKey ? watchKey.split(',') : [])
    return () => store.watch(`portfolio${uid}`, [])
  }, [store, uid, watchKey])
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  if (!portfolio) {
    return h('section', { className: 'kd-portfolio' },
      state.portfolioError ? red(`The portfolio could not be read: ${state.portfolioError}`) : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the portfolio…'))
  }
  const now = store.now()
  const timeZone = shot.timezone
  const name = namer(state, now)
  const facts = paperFacts(shot)
  const paper = portfolio.source !== 'live'
  const view = {
    now,
    timeZone,
    clock: value => clockLabel(value, timeZone),
    waitOf: ticker => staleBookReason(state, ticker, now),
    open: ticker => store.selectMarket(ticker, knownMarket(state, ticker)),
    nameOf: (ticker, title = null) => {
      const row = knownMarket(state, ticker)
      return row ? name(row) : (title || ticker)
    },
    sell: (position, words) => {
      store.sellFrom(position, knownMarket(state, position.ticker))
      setSaid(`The ticket is set to sell ${position.contracts} ${String(position.side).toUpperCase()} on ${words}, the limit following the book's bid.`)
    },
  }
  const picked = selectedTicker(state)
  const mine = rows => (onlyThis && picked ? rows.filter(row => row.ticker === picked) : rows)
  const history = mine(portfolio.history)
  const rows = {
    positions: mine(portfolio.positions),
    orders: mine(portfolio.orders),
    history: filterHistory(history, { text: filter, nameOf: ticker => view.nameOf(ticker) }),
    fees: feeEvents(history),
  }
  const panelId = `kd-pf-panel${uid}`
  const tabId = id => `kd-pf-tab-${id}${uid}`
  const moveTab = (event, index) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = PF_TABS[(index + step + PF_TABS.length) % PF_TABS.length]
    setTab(next.id)
    const button = event.currentTarget.parentNode && event.currentTarget.parentNode.querySelector(`[data-tab="${next.id}"]`)
    if (button) button.focus()
  }
  let body
  if (!rows[tab].length) {
    let words = PF_EMPTY[tab]
    if (!paper && tab === 'positions') words = 'No position held on the Kalshi account.'
    if (tab === 'history' && filter.trim() && history.length) words = `No history line matches “${filter.trim()}”.`
    else if (onlyThis && picked) words = `Nothing on ${view.nameOf(picked)} in this tab.`
    body = h('p', { className: 'fdesk-fine kd-book-empty' }, words)
  } else if (tab === 'positions') body = h(PositionsTab, { positions: rows.positions, view, store, writable: paper })
  else if (tab === 'orders') body = h(OrdersTab, { orders: rows.orders, view, store, writable: paper })
  else if (tab === 'history') body = h(HistoryTab, { lines: rows.history, view })
  else body = h(FeesTab, { lines: rows.fees, view, total: portfolio.summary.fees_paid_cents })
  return h('section', { className: 'kd-portfolio', 'data-source': portfolio.source },
    h('p', { className: 'kd-pf-mode' },
      h('b', { className: 'kd-pf-label' }, sourceLabel(portfolio)),
      ` · read at ${secondsClock(portfolio.as_of_ms, timeZone, now)}`,
      paper ? ' · nothing here is sent to Kalshi' : ' · read only on this desk: orders are changed on Kalshi'),
    state.portfolioError ? red(`The last portfolio read failed: ${state.portfolioError}. Showing the one before it.`) : null,
    h(Summary, { portfolio, view, facts }),
    ...portfolio.notes.map((note, index) => h('p', { key: `note-${index}`, className: 'fdesk-fine kd-pf-note' }, note)),
    ...(paper ? paperLines(shot, facts) : []),
    h('div', { className: 'kd-book-bar' },
      h('div', { className: 'kd-book-tabs', role: 'tablist', 'aria-label': 'Portfolio' },
        ...PF_TABS.map((item, index) => h('button', {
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
    tab === 'history'
      ? h('input', { className: 'fdesk-search kd-pf-filter', type: 'search', placeholder: 'Filter: a word, a market, a reason', 'aria-label': 'Filter history', value: filter, onChange: event => setFilter(event.target.value) })
      : null,
    h('div', { id: panelId, role: 'tabpanel', 'aria-labelledby': tabId(tab), className: 'kd-book-panel' }, body),
    h('p', { className: 'kd-book-set kd-pf-said', role: 'status' }, said),
    paper
      ? h('p', { className: 'fdesk-fine' }, `Started at ${dollars(portfolio.summary.starting_cash_cents)} paper cash. Sends nothing. ${facts.beforeFees ? 'Before fees.' : 'After fees.'} The max per fill is kalshi.paper_max_contracts. Book ${facts.paper.book}.`)
      : null,
    paper
      ? h('details', { className: 'kd-about' },
        h('summary', null, 'About paper trading'),
        h('div', { className: 'fdesk-gates' },
          gate('What an agent may do', 'Read markets, the quote, and this written-style status. Propose a paper fill, which this desk can refuse. No tool can place, size, or time a real trade. No tool can move money.'),
          gate('What stays off', 'Live trading is not installed in this build. Both keys stay NULL. A later real order would need your confirm, with the dollar amount on the button. Not this build.', true)))
      : null,
  )
}

registerWidget({ id: 'portfolio', title: 'Portfolio', defaultOn: true, span: 9, minSpan: 4, dock: null, note: paperNote(), render: PortfolioWidget })
