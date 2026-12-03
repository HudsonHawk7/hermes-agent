import { PANES_AREA, host } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { h } from './jsx.mjs'
import { LAG, PANE_ID, PLUGIN_ID, activityLines, askFor, cents, dollars, lineText, pollIntervalMs, priceWord, restReason, signed, startPolling, ticketModel } from './pane.mjs'
import { barGeometry, canClose, clockLabel, closesLabel, dockTicker, entryCents, feeEstimateCents, isSettled, noLine, openingLogBadge, rowBadge, rowPnlCents, shortTicker, timeLabel, volumeText, whyText, withoutKey, yesLine } from './format.mjs'
import { DESK_CSS } from '../../../desktop_shared/desk-theme.mjs'

// The five views of the approved mockup (kalshi-desk-mockup/kalshi-desk.html), in its words.
const VIEWS = ['Markets', 'Research', 'Paper desk', 'Opening limits', 'Real ticket']
const SERIES_LABEL = 'BTC 15 min'

function nullLine(setting, message) {
  return h('p', { className: 'kalshi-null fdesk-null' }, message || `${setting} is NULL`)
}

// The pane draws before its first snapshot answers; until then every tab says so instead of showing an empty
// boot state as if it were the desk.
function readingLine() {
  return h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the desk…')
}

function hasSnapshot(shot) {
  return Boolean(shot && shot.snapshot_time)
}

function red(text) {
  return h('p', { className: 'kalshi-null fdesk-null' }, text)
}

function tone(centsValue) {
  if (centsValue == null) return ''
  return Number(centsValue) > 0 ? 'up' : Number(centsValue) < 0 ? 'down' : ''
}

function kpi(label, value, cls) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v${cls ? ' ' + cls : ''}` }, value),
  )
}

function fact(label, value, cls) {
  return h('div', null, h('span', null, label), h('b', { className: cls || undefined }, value))
}

function setrow(label, value, cls) {
  return h('div', { className: 'fdesk-setrow' }, h('span', null, label), h('b', { className: cls || undefined }, value))
}

function gate(title, text, isRed) {
  return h('div', { className: 'fdesk-gate' },
    h('h3', null, title),
    h('p', { className: isRed ? 'kalshi-null fdesk-null' : undefined }, text),
  )
}

function gapText(market, spot) {
  if (!market || market.line == null || spot == null || spot === '') return '—'
  const delta = Number(spot) - Number(market.line)
  if (!Number.isFinite(delta)) return '—'
  if (Math.abs(delta) < 0.005) return 'even with the line'
  return `${dollars(Math.round(Math.abs(delta) * 100))} ${delta < 0 ? 'under' : 'over'}`
}

function pickMarket(shot, ticker) {
  const all = [...((shot && shot.open) || []), ...((shot && shot.settled) || [])]
  return all.find(row => row.ticker === ticker) || (shot && shot.selected) || null
}

function openingEnabledLine(rule) {
  if (rule.on === true) {
    if (rule.message) return rule.message
    const side = rule.side || '—'
    const price = rule.max_price_cents == null ? '—' : rule.max_price_cents
    const contracts = rule.contracts == null ? '—' : rule.contracts
    return `kalshi.opening_limits_enabled is on. Side ${side}. Max price ${price} cents. Contracts ${contracts}.`
  }
  return rule.message || 'kalshi.opening_limits_enabled is NULL. Opening limits are off.'
}

function openingWithinLine(rule) {
  if (rule.place_within_seconds == null) {
    return 'kalshi.opening_place_within_seconds is NULL. Do not place.'
  }
  return `kalshi.opening_place_within_seconds is ${rule.place_within_seconds}. A named setting.`
}

// ---- chrome ------------------------------------------------------------------------------------------------

// The pane's own chrome stays two rows tall at every width so the tabs never jump between views: title + two
// tags, then one status line with the times and the red live-orders word.
function Header({ shot }) {
  const paper = shot.paper || {}
  const live = shot.ticket || {}
  return h('header', { className: 'fdesk-top' },
    h('h1', null, 'Kalshi desk'),
    h('span', { className: `fdesk-tag ${paper.on ? 'paper' : 'off'}` }, paper.on ? 'Paper on' : 'Paper off'),
    h('span', { className: 'fdesk-tag off' }, live.live_orders_enabled == null ? 'Live orders off' : 'Live orders locked'),
  )
}

function StatusLine({ shot, market }) {
  const live = shot.ticket || {}
  const closes = market && market.close_time
    ? ` · ${isSettled(market) ? 'closed' : 'closes'} ${timeLabel(market.close_time, shot.timezone)}`
    : ''
  return h('div', { className: 'fdesk-status' },
    h('span', { className: 'line' }, 'Snapshot ', h('b', null, shot.snapshot_label || '—'), closes, ' · public prices, can lag a few seconds · no key'),
    h('span', { className: 'line kalshi-null fdesk-null', style: { margin: 0 } }, live.live_message || 'kalshi.live_orders_enabled is NULL'),
  )
}

// ---- Markets -----------------------------------------------------------------------------------------------

function MarketRow({ row, on, timeZone, onSelect }) {
  const badge = rowBadge(row)
  return h('button', { type: 'button', className: `fdesk-row${on ? ' on' : ''}`, 'data-ticker': row.ticker, onClick: () => onSelect(row.ticker) },
    h('div', null,
      h('div', { className: 'title' }, h('span', { className: `fdesk-badge ${badge.kind}` }, badge.label), row.title || row.ticker),
      h('div', { className: 'meta' }, `${lineText(row)} · ${closesLabel(row, timeZone)} · `, h('span', { style: { whiteSpace: 'nowrap' } }, `vol ${volumeText(row.volume_fp)}`))),
    h('div', { className: 'fdesk-px' },
      h('div', { className: 'yes' }, yesLine(row)),
      h('div', { className: 'no' }, noLine(row))),
  )
}

function QuoteCard({ shot, market, setView }) {
  if (!market) {
    return h('div', { className: 'fdesk-card kalshi-quote-card' },
      h('h2', null, 'Selected contract'),
      h('p', { className: 'fdesk-fine' }, 'No open market in this read.'))
  }
  const settled = isSettled(market)
  const spot = shot.spot
    ? `$${Number(shot.spot).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : (shot.spot_error ? 'spot read failed' : 'spot not in this read')
  return h('div', { className: 'fdesk-card kalshi-quote-card' },
    h('h2', null, 'Selected contract'),
    h('div', { className: 'title', style: { fontWeight: 600 } }, market.title || market.ticker),
    h('p', { className: 'fdesk-fine', style: { marginTop: 4 } }, market.ticker),
    h('div', { className: 'fdesk-quote' },
      h('div', { className: 'fdesk-q yes' },
        h('div', { className: 'l' }, 'Yes'),
        h('div', { className: 'v' }, settled ? (market.result === 'yes' ? '$1' : '0¢') : priceWord(market.yes_bid_cents, 'bid')),
        h('div', { className: 's' }, settled ? `settled ${market.result}` : `bid ${priceWord(market.yes_bid_cents, 'bid')} · ask ${priceWord(market.yes_ask_cents, 'ask')}`)),
      h('div', { className: 'fdesk-q' },
        h('div', { className: 'l' }, 'No'),
        h('div', { className: 'v' }, settled ? (market.result === 'no' ? '$1' : '0¢') : priceWord(market.no_bid_cents, 'bid')),
        h('div', { className: 's' }, settled ? `result ${String(market.result).toUpperCase()}` : `bid ${priceWord(market.no_bid_cents, 'bid')} · ask ${priceWord(market.no_ask_cents, 'ask')}`))),
    h('div', { className: 'fdesk-facts' },
      fact('Line', lineText(market)),
      fact('Spot', spot),
      fact('Vs the line', gapText(market, shot.spot)),
      fact('Volume', volumeText(market.volume_fp))),
    h('div', { className: 'fdesk-actions' },
      h('button', { type: 'button', className: 'fdesk-btn primary', onClick: () => setView('Research') }, 'Research'),
      h('button', { type: 'button', className: 'fdesk-btn', onClick: () => setView('Paper desk') }, 'Paper desk'),
      h('button', { type: 'button', className: 'fdesk-btn stub', onClick: () => setView('Real ticket') }, 'Real ticket')),
    h('p', { className: 'fdesk-fine' }, 'Research and the paper desk are live. The real ticket opens the lock; it does not send.'),
  )
}

function Markets({ shot, market, onSelect, setView }) {
  const [query, setQuery] = useState('')
  if (!hasSnapshot(shot)) return readingLine()
  const rows = [...(shot.open || []), ...(shot.settled || [])]
  const needle = query.trim().toLowerCase()
  const shown = rows.filter(row => !needle || `${row.ticker} ${row.title || ''} ${lineText(row)}`.toLowerCase().includes(needle))
  return h('section', { className: 'fdesk-grid kalshi-markets' },
    h('div', { className: 'fdesk-card' },
      h('h2', null, `Markets · ${shot.series || 'KXBTC15M'} · ${SERIES_LABEL}`),
      h('input', { className: 'fdesk-search', type: 'search', placeholder: 'Search ticker or line', 'aria-label': 'Search markets', value: query, onChange: event => setQuery(event.target.value) }),
      shot.markets_error ? red(`Public read failed: ${shot.markets_error}`) : null,
      shown.length
        ? h('div', { className: 'kalshi-market-rows' }, ...shown.map(row => h(MarketRow, { key: row.ticker, row, on: Boolean(market && market.ticker === row.ticker), timeZone: shot.timezone, onSelect })))
        : h('p', { className: 'fdesk-fine' }, rows.length ? 'No match. Try BTC or a time.' : 'No open market in this read.')),
    h(QuoteCard, { shot, market, setView }),
  )
}

// ---- Research ----------------------------------------------------------------------------------------------

// The chart is drawn at the width it is shown, so its type is real 11 px type at the dock and wide alike; the
// first and last bars are labelled always, every bar when there is room.
function BarChart({ bars, timeZone }) {
  const box = useRef(null)
  const [width, setWidth] = useState(640)
  useEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return undefined
    const watcher = new ResizeObserver(entries => {
      const next = Math.round(entries[0].contentRect.width)
      if (next >= 200) setWidth(next)
    })
    watcher.observe(node)
    return () => watcher.disconnect()
  }, [])
  const geometry = barGeometry(bars, timeZone, width)
  const bottom = 160
  const labelled = new Set(geometry.bars.length <= Math.floor(width / 90) ? geometry.bars.map((_, index) => index) : [0, geometry.bars.length - 1])
  return h('div', { ref: box },
    h('svg', { className: 'fdesk-chart', viewBox: `0 0 ${geometry.width} ${geometry.height}`, width: geometry.width, height: geometry.height, role: 'img', 'aria-label': geometry.bars.map(bar => bar.label).join(', ') },
      h('line', { x1: 44, y1: 16, x2: 44, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      h('line', { x1: 44, y1: bottom, x2: geometry.width - 12, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      ...geometry.ticks.map((tick, index) => h('text', { key: `tick-${index}`, x: 6, y: tick.y + 4, fill: 'currentColor', fillOpacity: 0.6, fontSize: 11 }, tick.label)),
      ...geometry.bars.map((bar, index) => h('g', { key: `bar-${index}` },
        h('rect', { x: bar.x, y: bar.y, width: bar.width, height: bar.height, fill: bar.up ? 'var(--ui-cyan)' : 'var(--ui-red)' }),
        labelled.has(index)
          ? h('text', { x: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? bar.x + bar.width : bar.x, y: 182, fill: 'currentColor', fillOpacity: 0.75, fontSize: 11, textAnchor: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? 'end' : 'start' }, bar.label)
          : null))),
  )
}

function Research({ shot, onRefresh }) {
  if (!hasSnapshot(shot)) return readingLine()
  const bars = (shot.bars || []).filter(bar => bar && bar.yes_close_cents != null)
  const settled = [...(shot.settled || [])].filter(isSettled).reverse()
  const count = `${bars.length} one-minute bar${bars.length === 1 ? '' : 's'}`
  return h('section', { className: 'fdesk-grid kalshi-research' },
    h('div', { className: 'fdesk-card' },
      h('h2', null, `Yes price · this window only · ${count}`),
      !bars.length
        ? (shot.bars_error ? red(`Bars read failed: ${shot.bars_error}`) : null)
        : h(BarChart, { bars, timeZone: shot.timezone }),
      h('p', { className: 'fdesk-fine kalshi-bars-line' }, !bars.length && !shot.bars_error
        ? `${count} returned. No older bars. The window just opened; the first bar lands at the next minute.`
        : `${count} returned. No older bars.`),
      settled.length
        ? h('div', { className: 'fdesk-path' }, ...settled.map(row => h('div', { className: 'fdesk-chip', key: row.ticker },
          h('b', { className: row.result === 'yes' ? 'up' : 'down' }, String(row.result).toUpperCase()),
          clockLabel(row.close_time, shot.timezone))))
        : null,
      h('p', { className: 'fdesk-fine' }, `Last settled windows, oldest on the left, closes in ${timeLabel(settled[0] ? settled[0].close_time : null, shot.timezone).replace(/^.*\s/, '') || 'CT'}. Green paid $1. Red paid $0.`)),
    h('div', { className: 'fdesk-card' },
      h('h2', null, 'Written read · information, not a pick'),
      h('div', { className: 'fdesk-not-pick' }, 'Not a pick'),
      h('p', { className: 'fdesk-read kalshi-read', style: { fontSize: 13 } }, shot.read || '—'),
      h('div', { className: 'fdesk-actions' }, h('button', { type: 'button', className: 'fdesk-btn', onClick: onRefresh }, 'Refresh read')),
      h('p', { className: 'fdesk-fine' }, 'The read states the price, the line, the spot and the path. It never says buy, sell or recommend; the desk refuses a read that does.')),
  )
}

// ---- Paper desk --------------------------------------------------------------------------------------------

function seedForm(defaults) {
  return {
    cash_usd: defaults.cash_usd ?? '',
    max_contracts: defaults.max_contracts ?? '',
    fee_rate: defaults.fee_rate ?? '',
  }
}

// The settings door at the red NULL line: the GM turns paper trading on from the desk itself. The values shown
// come from the snapshot (what is set, else the schedule's proposal), and he changes them before anything is
// written. Nothing here is a key or a live switch.
function PaperSetup({ setup, onSetup }) {
  const defaults = (setup && setup.defaults) || {}
  const [form, setForm] = useState(() => seedForm(defaults))
  const [touched, setTouched] = useState(false)
  const [state, setState] = useState({ busy: false, error: null })
  useEffect(() => {
    if (!touched) setForm(seedForm(defaults))
  }, [touched, defaults.cash_usd, defaults.max_contracts, defaults.fee_rate])
  if (!setup) {
    return readingLine()
  }
  if (setup.writable !== true) {
    const names = setup.settings || []
    return red(`This Hermes cannot write settings from the desk. ${names.join(', ')} stay NULL.`)
  }
  function field(name, value) {
    setTouched(true)
    setForm(current => ({ ...current, [name]: value }))
  }
  async function turnOn() {
    setState({ busy: true, error: null })
    try {
      await onSetup({
        cash_usd: Number(form.cash_usd),
        max_contracts: Number(form.max_contracts),
        fee_rate: form.fee_rate === '' ? null : Number(form.fee_rate),
      })
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  const feeName = (setup.settings || []).slice(-1)[0] || 'the fee rate'
  return h('section', { className: 'kalshi-paper-setup' },
    h('p', { className: 'fdesk-read', style: { fontSize: 13 } }, 'Turn on paper trading: a local book marked to the public quote. No money, no key, nothing is sent.'),
    h('div', { className: 'fdesk-form' },
      h('label', null, 'Starting cash, dollars',
        h('input', { type: 'number', min: 1, step: '0.01', value: form.cash_usd, onChange: event => field('cash_usd', event.target.value) })),
      h('label', null, 'Max contracts per paper fill',
        h('input', { type: 'number', min: 1, step: 1, value: form.max_contracts, onChange: event => field('max_contracts', event.target.value) })),
      h('label', null, 'Taker fee rate',
        h('input', { type: 'number', min: 0, max: 1, step: '0.0001', value: form.fee_rate, onChange: event => field('fee_rate', event.target.value) })),
      h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy, onClick: turnOn }, state.busy ? 'Turning on…' : 'Turn on paper trading')),
    h('p', { className: 'fdesk-fine kalshi-fee-source' }, `Fee rate from the ${setup.fee_source}. Blank keeps ${feeName} as it is; NULL there means P&L before fees, said in red.`),
    (setup.set || []).length
      ? h('p', { className: 'fdesk-fine kalshi-fine' }, `Already set and shown above: ${setup.set.join(', ')}. A value left as it is is not written again.`)
      : null,
    state.error ? red(state.error) : null,
  )
}

// A paper buy limit on the selected market. It fills when the ask is at or under it, at the ask, and pays the
// fee; nothing is sent to Kalshi. The limit starts at the side's ask so the first fill is one click.
function PaperTicket({ market, ticket, setTicket, onFill }) {
  const [state, setState] = useState({ busy: false, error: null })
  const ask = askFor(market, ticket.side)
  useEffect(() => {
    setTicket(current => (current.limit_cents === '' && ask != null ? { ...current, limit_cents: ask } : current))
  }, [ask])
  if (!market) {
    return h('p', { className: 'fdesk-fine' }, 'No open market to trade in this read.')
  }
  function field(name, value) {
    setTicket(current => {
      const next = { ...current, [name]: value }
      if (name === 'side') {
        const sideAsk = askFor(market, value)
        next.limit_cents = sideAsk == null ? '' : sideAsk
      }
      return next
    })
  }
  async function add() {
    setState({ busy: true, error: null })
    try {
      await onFill({
        ticker: market.ticker,
        side: ticket.side,
        action: 'buy',
        limit_cents: Number(ticket.limit_cents),
        contracts: Number(ticket.contracts),
        market_open: market.open_time || null,
        market_close: market.close_time || null,
      })
      // the fill is booked; the next limit starts from the live ask again, not the one just used
      setTicket(current => ({ ...current, limit_cents: '' }))
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('form', { className: 'fdesk-form kalshi-paper-ticket', onSubmit: event => { event.preventDefault(); add() } },
    h('label', null, 'Side',
      h('select', { value: ticket.side, onChange: event => field('side', event.target.value) },
        h('option', { value: 'yes' }, 'YES'),
        h('option', { value: 'no' }, 'NO'))),
    h('label', null, 'Count',
      h('input', { type: 'number', min: 1, step: 1, value: ticket.contracts, onChange: event => field('contracts', event.target.value) })),
    h('label', null, 'Limit ¢',
      h('input', { type: 'number', min: 1, max: 99, step: 1, placeholder: ask == null ? 'no ask' : undefined, value: ticket.limit_cents, onChange: event => field('limit_cents', event.target.value) })),
    h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy || ticket.limit_cents === '' || ticket.limit_cents == null, onClick: add }, state.busy ? 'Adding…' : 'Add paper fill'),
    ask == null
      ? h('p', { className: 'kalshi-null fdesk-null kalshi-no-ask', style: { flexBasis: '100%' } }, `No ${String(ticket.side).toUpperCase()} ask on ${market.ticker} right now; nobody is offering that side. Pick the other side, or type a limit to rest.`)
      : null,
    h('p', { className: 'fdesk-fine', style: { flexBasis: '100%', margin: 0 } },
      `Paper ticket on ${market.ticker} · yes ask ${priceWord(market.yes_ask_cents, 'ask')} · no ask ${priceWord(market.no_ask_cents, 'ask')}. A buy limit on the paper book: it fills when the ask is at or under it, at the ask, and pays the fee. Nothing is sent to Kalshi.`),
    state.error ? h('p', { className: 'kalshi-null fdesk-null', style: { flexBasis: '100%' } }, state.error) : null,
  )
}

function PaperRow({ row, onClose, bookBeforeFees }) {
  const [state, setState] = useState({ busy: false, error: null })
  const pnl = rowPnlCents(row)
  const entry = entryCents(row)
  async function close() {
    setState({ busy: true, error: null })
    try {
      await onClose(row.id)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  // at the dock the table keeps Contract · Entry · P&L · Why: the side and count ride on the contract cell, Mark
  // folds into the Why words and Close sits at the end of Why; wide, the mockup's full table with its own Close column
  const closeButton = canClose(row)
    ? h('button', { type: 'button', className: 'fdesk-btn', disabled: state.busy, onClick: close, 'aria-label': `Close ${shortTicker(row.ticker)}` }, state.busy ? 'Closing…' : 'Close')
    : null
  return h('tr', { 'data-row': row.id },
    h('td', { className: 'contract', title: row.ticker },
      h('span', { className: 'dock-hide' }, shortTicker(row.ticker)),
      h('span', { className: 'dock-only' }, dockTicker(row.ticker)),
      h('span', { className: 'dock-only fdesk-src' }, `${String(row.side).toUpperCase()} · ${row.filled}/${row.contracts}`)),
    h('td', { className: 'dock-hide' }, String(row.side).toUpperCase()),
    h('td', { className: 'dock-hide' }, `${row.filled}/${row.contracts}`),
    h('td', null, entry == null ? `${row.limit_cents}¢ limit` : `${entry}¢`),
    h('td', { className: 'dock-hide' }, row.mark_cents == null ? '—' : `${row.mark_cents}¢`),
    h('td', { className: tone(pnl) }, signed(pnl)),
    h('td', { className: 'why' },
      whyText(row, dollars, { bookBeforeFees }),
      state.error ? h('span', { className: 'kalshi-null fdesk-null' }, ` ${state.error}`) : null,
      closeButton ? h('span', { className: 'dock-only', style: { marginTop: 6 } }, closeButton) : null),
    h('td', { className: 'dock-hide' }, closeButton),
  )
}

function PaperDesk({ shot, onSetup, onFill, onClose, ticket, setTicket, market }) {
  if (!hasSnapshot(shot)) return readingLine()
  const paper = shot.paper || {}
  if (!paper.on) {
    return h('section', { className: 'fdesk-card kalshi-paper' },
      h('h2', null, 'Paper desk · off'),
      nullLine(paper.setting, paper.message),
      h(PaperSetup, { setup: shot.paper_setup, onSetup }),
    )
  }
  const totals = paper.summary || {}
  const activity = activityLines(shot.paper_activity)
  const rows = paper.placements || []
  return h('section', { className: 'fdesk-card kalshi-paper' },
    h('h2', null, `Paper desk · marked to the ${shot.snapshot_label || 'latest'} quote · ${paper.before_fees ? 'before fees' : 'after fees'}`),
    h('div', { className: 'fdesk-kpis five kalshi-paper-summary' },
      kpi('Cash left', dollars(totals.cash_left_cents)),
      kpi('Equity', dollars(totals.equity_cents)),
      kpi('Realized', signed(totals.realized_cents), tone(totals.realized_cents)),
      kpi('Open P&L', signed(totals.open_cents), tone(totals.open_cents)),
      kpi('Fees', dollars(totals.fees_cents))),
    paper.fee_error
      ? red(`${paper.fee_error} No paper fill is booked until it is fixed.`)
      : paper.before_fees
        ? red(`${paper.fee_setting} is NULL. P&L is before fees.`)
        : h('p', { className: 'fdesk-fine kalshi-fees' }, `Fees: Kalshi's taker schedule at ${paper.fee_rate} × P × (1 − P) per contract, paid on every fill. P&L is after fees.`),
    !paper.before_fees && paper.before_fees_rows > 0
      ? h('p', { className: 'fdesk-fine kalshi-before-fees-rows' }, `${paper.before_fees_rows} ${paper.before_fees_rows === 1 ? 'row was' : 'rows were'} booked before the desk charged fees, so no fee was taken on ${paper.before_fees_rows === 1 ? 'its' : 'their'} fills. Each says so.`)
      : null,
    shot.paper_error && shot.paper_error !== paper.fee_error ? red(`Paper book: ${shot.paper_error}`) : null,
    ...activity.map((line, index) => h('p', { key: `activity-${index}`, className: line.kind === 'error' ? 'kalshi-null fdesk-null' : 'fdesk-fine' }, line.text)),
    rows.length
      ? h('div', { className: 'fdesk-table-wrap' },
        h('table', { className: 'fdesk-table' },
          h('thead', null, h('tr', null, ...['Contract', 'Side', 'Count', 'Entry', 'Mark', 'P&L', 'Why', ''].map((name, index) =>
            h('th', { key: `h-${index}`, className: ['Side', 'Count', 'Mark', ''].includes(name) ? 'dock-hide' : undefined }, name)))),
          h('tbody', { className: 'kalshi-paper-rows' }, ...rows.map(row => h(PaperRow, { key: row.id, row, onClose, bookBeforeFees: Boolean(paper.before_fees) })))))
      : h('p', { className: 'fdesk-fine' }, 'No paper rows yet. Add a paper fill below.'),
    h(PaperTicket, { market, ticket, setTicket, onFill }),
    h('p', { className: 'fdesk-fine' }, `Started at ${dollars(totals.cash_cents)} paper cash. Sends nothing. ${paper.before_fees ? 'Before fees.' : 'After fees.'} The max per fill is kalshi.paper_max_contracts. Book ${paper.book}.`),
    h('div', { className: 'fdesk-gates' },
      gate('What an agent may do', 'Read markets, the quote, and this written-style status. Propose a paper fill, which this desk can refuse. No tool can place, size, or time a real trade. No tool can move money.'),
      gate('What stays off', `${(shot.ticket && shot.ticket.live_message) || 'kalshi.live_orders_enabled is NULL. Real orders are off.'} Both keys stay NULL. A later real order would need your confirm, with the dollar amount on the button. Not this build.`, true)),
  )
}

// ---- Opening limits ----------------------------------------------------------------------------------------

function formAsRule(form) {
  return {
    side: form.side,
    contracts: form.contracts === '' ? null : Number(form.contracts),
    max_price_cents: form.max_price_cents === '' ? null : Number(form.max_price_cents),
    daily_dollar_cap: form.daily_dollar_cap === '' ? null : Number(form.daily_dollar_cap),
  }
}

function armLine(form) {
  const price = form.max_price_cents === '' || form.max_price_cents == null ? '—' : `${form.max_price_cents}¢`
  const cap = form.daily_dollar_cap === '' || form.daily_dollar_cap == null ? '—' : `$${Number(form.daily_dollar_cap).toFixed(2)}`
  return `Each new KXBTC15M at its open · ${String(form.side || 'yes').toUpperCase()} · ${form.contracts || '—'} contracts · limit ${price} · max daily ${cap}`
}

function Opening({ shot, onSave, armOpen, onArm, onArmClose }) {
  const opening = shot.opening || {}
  const rule = opening.rule || {}
  const live = rule.live_armed || {}
  const day = opening.day
  const log = opening.log || []
  const [form, setForm] = useState({
    side: rule.side || 'yes',
    max_price_cents: rule.max_price_cents ?? '',
    contracts: rule.contracts ?? '',
    max_markets_per_day: rule.max_markets_per_day ?? '',
    daily_dollar_cap: rule.daily_dollar_cap ?? '',
    place_within_seconds: rule.place_within_seconds ?? '',
    enabled: rule.on === true,
  })
  const [state, setState] = useState({ busy: false, error: null, saved: false })
  function field(name, value) {
    setState(current => ({ ...current, saved: false }))
    setForm(current => ({ ...current, [name]: value }))
  }
  async function save() {
    setState({ busy: true, error: null, saved: false })
    try {
      await onSave({ ...form, series: 'KXBTC15M' })
      setState({ busy: false, error: null, saved: true })
    } catch (error) {
      setState({ busy: false, error: restReason(error), saved: false })
    }
  }
  return h('section', { className: 'fdesk-grid opening kalshi-opening' },
    h('div', { className: 'fdesk-card' },
      h('h2', { className: 'kalshi-kicker' }, 'Opening limits · you set this · an agent cannot'),
      h('div', { className: 'fdesk-rule-grid' },
        h('div', { className: 'fdesk-static' }, 'Series', h('span', { className: 'fdesk-static-value' }, 'KXBTC15M'), h('span', { className: 'fdesk-src' }, 'Fixed · the only series in this snapshot')),
        h('label', null, 'Side',
          h('select', { value: form.side, onChange: event => field('side', event.target.value) },
            h('option', { value: 'yes' }, 'YES'),
            h('option', { value: 'no' }, 'NO'))),
        h('label', null, 'Max price ¢',
          h('input', { type: 'number', min: 1, max: 99, placeholder: 'not set', value: form.max_price_cents, onChange: event => field('max_price_cents', event.target.value) })),
        h('label', null, 'Contracts / market',
          h('input', { type: 'number', min: 1, placeholder: 'not set', value: form.contracts, onChange: event => field('contracts', event.target.value) })),
        h('label', null, 'Max markets / day',
          h('input', { type: 'number', min: 1, placeholder: 'not set', value: form.max_markets_per_day, onChange: event => field('max_markets_per_day', event.target.value) })),
        h('label', null, 'Daily dollar cap, $',
          h('input', { type: 'number', min: 0, step: '0.01', placeholder: 'not set', value: form.daily_dollar_cap, onChange: event => field('daily_dollar_cap', event.target.value) })),
        h('label', null, 'Place within, seconds of the open',
          h('input', { type: 'number', min: 1, max: 300, placeholder: 'not set', value: form.place_within_seconds, onChange: event => field('place_within_seconds', event.target.value) }))),
      h('div', { className: 'fdesk-switch' },
        h('span', null, 'Paper rule'),
        h('button', { type: 'button', className: form.enabled ? 'on' : 'off', 'aria-pressed': form.enabled ? 'true' : 'false', onClick: () => field('enabled', !form.enabled) }, form.enabled ? 'On' : 'Off')),
      h('div', { className: 'fdesk-actions' },
        h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy, onClick: save }, state.busy ? 'Saving…' : 'Save rule'),
        state.saved ? h('span', { className: 'fdesk-fine', style: { margin: 0, alignSelf: 'center' } }, 'Saved. Nothing was sent.') : null),
      state.error ? red(state.error) : null,
      h('p', { className: 'fdesk-fine' }, 'Save writes the rule into this desk’s ledger. Nothing is sent. The rule stays off until you turn it on; off, the next open is skipped and the log says so.'),
      h('div', { className: 'fdesk-facts stack', style: { marginTop: 8, marginBottom: 0 } },
        fact('kalshi.opening_limits_enabled', withoutKey('kalshi.opening_limits_enabled', openingEnabledLine(rule)), rule.on ? 'kalshi-on' : 'kalshi-null fdesk-null'),
        fact('kalshi.opening_place_within_seconds', withoutKey('kalshi.opening_place_within_seconds', openingWithinLine(rule)), rule.place_within_seconds == null ? 'kalshi-null fdesk-null' : undefined),
        fact('kalshi.opening_live_armed', withoutKey('kalshi.opening_live_armed', live.message || 'kalshi.opening_live_armed is NULL. Paper only.'), 'kalshi-null fdesk-null')),
      h('div', { className: 'fdesk-lockbox kalshi-arm-lock' },
        h('h3', null, 'Live arm · later card · locked'),
        h('p', { className: 'fdesk-read', style: { fontSize: 13 } }, armLine(form)),
        h('div', { className: 'fdesk-actions' },
          h('button', { type: 'button', className: 'fdesk-btn stub', onClick: () => onArm && onArm() }, 'Arm live'),
          h('button', { type: 'button', className: 'fdesk-btn', disabled: true, 'aria-disabled': 'true' }, 'Off · opening_live_armed is NULL')),
        h('p', { className: 'fdesk-fine' }, 'Arm live opens the confirm. It does not arm. An agent cannot arm this, size it, or time it. No tool can arm, size, or time this rule.'),
        // the confirm draws here, inside the lock box and the pane's own scroll, never below the pane's edge
        armOpen ? h(ArmConfirm, { rule: { ...rule, ...formAsRule(form) }, onClose: onArmClose }) : null)),
    h('div', { className: 'fdesk-card' },
      h('h2', null, 'Paper book at each open · not a Kalshi receipt'),
      h('div', { className: 'fdesk-kpis two' },
        kpi('Fill rate', day && day.placed ? `${day.filled_contracts || 0} / ${day.placed_contracts || 0}` : '—'),
        kpi('Day P&L', day && day.placed && day.pnl_cents != null ? signed(day.pnl_cents) : '—', tone(day && day.placed ? day.pnl_cents : null)),
        kpi('Markets today', day && day.placed ? `${day.placed}${rule.max_markets_per_day ? ' / ' + rule.max_markets_per_day : ''}` : '0'),
        kpi('Dollars used', day && day.placed ? dollars((day.cost_cents || 0) + (day.fees_cents || 0)) : '—')),
      log.length
        ? h('div', { className: 'fdesk-table-wrap' }, h('table', { className: 'fdesk-table kalshi-opening-log' },
          h('thead', null, h('tr', null, ...['Window', 'Placed', 'Result', 'Fill', 'P&L'].map((name, index) => h('th', { key: `o-${index}` }, name)))),
          h('tbody', null, ...log.map((row, index) => h('tr', { key: `${row.ticker || 'skip'}-${index}` },
            h('td', null, shortTicker(row.ticker) || '—'),
            h('td', null, row.placed ? timeLabel(row.placed, shot.timezone) : '—'),
            h('td', null, h('span', { className: `fdesk-badge ${openingLogBadge(row.result)}` }, row.result), row.reason ? ` ${row.reason}` : ''),
            h('td', null, row.fill),
            h('td', { className: tone(row.pnl_cents) }, row.pnl_cents == null ? '—' : signed(row.pnl_cents)))))))
        : h('p', { className: 'fdesk-fine' }, 'No opening rows in this ledger.'),
      h('p', { className: 'fdesk-fine' }, `${day && day.placed
        ? `Today ${day.filled_contracts || 0}/${day.placed_contracts || 0} filled · P&L ${day.pnl_cents == null ? '—' : signed(day.pnl_cents)} ${day.before_fees ? 'before' : 'after'} fees · fees ${dollars(day.fees_cents || 0)}.`
        : 'No opening order today; a paper fill from the Paper desk is not one.'} Not a receipt. One order per market. A restart must not place a second. Unfilled size dies at that close.`)),
  )
}

function ArmConfirm({ rule, onClose }) {
  const side = (rule.side || '—').toUpperCase()
  const count = rule.contracts ?? '—'
  const limit = rule.max_price_cents == null ? '—' : `${rule.max_price_cents}¢`
  const cap = rule.daily_dollar_cap == null ? '—' : `$${Number(rule.daily_dollar_cap).toFixed(2)}`
  return h('section', { className: 'fdesk-modal kalshi-arm-confirm', role: 'dialog', 'aria-label': 'Arm live, locked', 'data-testid': 'kalshi-arm-confirm' },
    h('h3', null, 'Arm live · locked'),
    h('p', { className: 'fdesk-fine', style: { marginTop: 0 } }, 'A later card only. This confirm would show the rule before any real order. v1 does not send it.'),
    h('div', { className: 'fdesk-amount' }, cap),
    h('p', { className: 'fdesk-fine', style: { marginTop: 0 } }, 'Max daily dollars.'),
    h('div', { style: { margin: '12px 0' } },
      setrow('Ticker', 'Each new KXBTC15M at its open'),
      setrow('Side', side),
      setrow('Count', String(count)),
      setrow('Limit', limit),
      setrow('Max daily dollars', cap),
      setrow('kalshi.opening_live_armed', 'NULL · off', 'kalshi-null fdesk-null')),
    h('div', { className: 'fdesk-actions' },
      h('button', { type: 'button', className: 'fdesk-btn', onClick: onClose }, 'Close'),
      h('button', { type: 'button', className: 'fdesk-btn', disabled: true, 'aria-disabled': 'true' }, 'Off · opening_live_armed is NULL')),
    h('p', { className: 'fdesk-fine' }, 'kalshi.opening_live_armed stays NULL. An agent session cannot press this. No tool can arm, size, or time this rule.'),
  )
}

// ---- Real ticket -------------------------------------------------------------------------------------------

function RealTicket({ shot, ticket, market, setView }) {
  const model = ticketModel(shot.ticket || {})
  const live = shot.ticket || {}
  const limit = ticket.limit_cents !== '' && ticket.limit_cents != null ? Number(ticket.limit_cents) : askFor(market, ticket.side)
  const count = Number(ticket.contracts) || 1
  const amount = market && limit != null ? limit * count : null
  const rate = shot.paper && shot.paper.fee_rate != null
    ? Number(shot.paper.fee_rate)
    : (shot.paper_setup && shot.paper_setup.defaults ? shot.paper_setup.defaults.fee_rate : null)
  const fee = amount != null && rate != null ? feeEstimateCents(count, limit, rate) : null
  return h('section', { className: 'fdesk-modal kalshi-ticket', role: 'dialog', 'aria-labelledby': 'kalshi-real-ticket-title' },
    h('h3', { id: 'kalshi-real-ticket-title' }, 'Real ticket · locked'),
    h('p', { className: 'fdesk-fine', style: { marginTop: 0 } }, 'This is the only way a real order would ever be asked. v1 does not send it.'),
    h('div', { className: 'fdesk-amount' }, amount == null ? '—' : dollars(amount)),
    h('p', { className: 'fdesk-read' }, market
      ? `${String(ticket.side || 'yes').toUpperCase()} · ${count} contract${count === 1 ? '' : 's'} · limit ${limit == null ? '—' : limit + '¢'} · ${market.ticker}`
      : 'No open market in this read.'),
    h('p', { className: 'fdesk-fine' }, amount == null
      ? 'Nothing to price without a market.'
      : `You would pay ${dollars(amount)} if this were live${fee == null ? '' : `, plus about ${dollars(fee)} in taker fees at the schedule`}. It is not.`),
    h('div', { style: { margin: '12px 0' } },
      setrow('kalshi.live_orders_enabled', live.live_orders_enabled == null ? 'NULL · off' : 'set · the ticket stays locked in v1', model.liveRed ? 'kalshi-live-red kalshi-null fdesk-null' : 'kalshi-live'),
      setrow('kalshi.api_key_id', `${live.api_key_id || 'NULL'} · secret, never shown`, live.api_key_id === 'set' ? undefined : 'kalshi-null fdesk-null'),
      setrow('kalshi.private_key', `${live.private_key || 'NULL'} · secret, never shown`, live.private_key === 'set' ? undefined : 'kalshi-null fdesk-null')),
    h('div', { className: 'fdesk-actions' },
      h('button', { type: 'button', className: 'fdesk-btn', onClick: () => setView('Markets') }, 'Back to markets'),
      h('button', { type: 'button', className: 'fdesk-btn', disabled: true, 'aria-disabled': 'true' }, live.live_orders_enabled == null ? 'Off · live_orders_enabled is NULL' : 'Locked · v1 does not send')),
    h('p', { className: 'fdesk-fine' }, 'Place binds to KalshiOrders.Confirm. An agent session cannot press it. Agents have no order tool.'),
  )
}

// ---- the desk ----------------------------------------------------------------------------------------------

function Desk({ shot, view, setView, onSave, armOpen, onArm, onArmClose, onSetup, onFill, onClose, onRefresh, selectedTicker, onSelect, ticket, setTicket }) {
  const market = pickMarket(shot, selectedTicker)
  const body = view === 'Research' ? h(Research, { shot, onRefresh })
    : view === 'Paper desk' ? h(PaperDesk, { shot, onSetup, onFill, onClose, ticket, setTicket, market })
    : view === 'Opening limits' ? h(Opening, { shot, onSave, armOpen, onArm, onArmClose })
    : view === 'Real ticket' ? h(RealTicket, { shot, ticket, market, setView })
    : h(Markets, { shot, market, onSelect, setView })
  return h('div', { className: 'kalshi-desk fdesk' },
    h('style', null, DESK_CSS),
    h(Header, { shot }),
    h(StatusLine, { shot, market }),
    h('nav', { className: 'fdesk-tabs', 'aria-label': 'Desk views' }, ...VIEWS.map(name =>
      h('button', { type: 'button', key: name, onClick: () => setView(name), 'aria-current': view === name ? 'page' : undefined }, name))),
    // a snapshot that could not be read is said on every tab; the last good snapshot, if any, stays underneath
    shot.read_error ? h('p', { className: 'kalshi-null fdesk-null kalshi-read-error', style: { padding: '6px 12px' } }, `The desk could not be read: ${shot.read_error}`) : null,
    h('div', { className: 'fdesk-body' }, body),
  )
}

function DeskPane({ store }) {
  const [shot, setShot] = useState(store.shot)
  const [view, setView] = useState('Markets')
  const [armOpen, setArmOpen] = useState(false)
  const [selectedTicker, setSelectedTicker] = useState(null)
  const [ticket, setTicket] = useState({ side: 'yes', contracts: 1, limit_cents: '' })
  useEffect(() => store.subscribe(setShot), [store])
  return h('div', { className: 'kalshi-pane', style: { height: '100%' } },
    h(Desk, {
      shot, view, setView, selectedTicker, onSelect: setSelectedTicker, ticket, setTicket,
      onSave: store.saveRule, armOpen, onArm: () => setArmOpen(true), onArmClose: () => setArmOpen(false),
      onSetup: store.setupPaper, onFill: store.addPaperFill, onClose: store.closePaper, onRefresh: store.refreshNow,
    }),
  )
}

// ctx.rest is the host door to /api/plugins/<id> (contrib/plugin.ts). A relative
// fetch never reaches the gateway inside the packaged Desktop. host.request is
// gateway JSON-RPC, not this plugin's HTTP routes.
function restPath(path) {
  return path.startsWith('/') ? path : `/${path}`
}

function hostRest(ctx, path, opts) {
  if (!ctx || typeof ctx.rest !== 'function') {
    throw new Error('kalshi desk has no host REST door (ctx.rest); a relative fetch does not reach the gateway')
  }
  return opts ? ctx.rest(restPath(path), opts) : ctx.rest(restPath(path))
}

export function mount(ctx, hooks) {
  const hostApi = hooks.host || host
  const store = {
    shot: { lag: LAG, ticket: { live_orders_enabled: null, live_message: 'kalshi.live_orders_enabled is NULL. Real orders are off.', api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' } },
    listeners: new Set(),
    subscribe(fn) {
      this.listeners.add(fn)
      return () => this.listeners.delete(fn)
    },
    publish(next) {
      this.shot = next
      for (const fn of this.listeners) fn(next)
    },
    async saveRule(form) {
      if (hooks.saveRule) return hooks.saveRule(form)
      const answer = await hostRest(ctx, '/opening/rule', {
        method: 'POST',
        body: {
          series: 'KXBTC15M',
          side: form.side,
          max_price_cents: Number(form.max_price_cents),
          contracts: Number(form.contracts),
          max_markets_per_day: Number(form.max_markets_per_day),
          daily_dollar_cap: Number(form.daily_dollar_cap),
          place_within_seconds: form.place_within_seconds === '' || form.place_within_seconds == null ? null : Number(form.place_within_seconds),
          enabled: form.enabled === true,
        },
      })
      await refresh()
      return answer
    },
    async setupPaper(form) {
      if (hooks.setupPaper) return hooks.setupPaper(form)
      const answer = await hostRest(ctx, '/paper/setup', { method: 'POST', body: form })
      // the write is done; a re-read that fails is a read error on the pane, not a failed setup
      await refresh()
      return answer
    },
    async addPaperFill(body) {
      if (hooks.addPaperFill) return hooks.addPaperFill(body)
      const answer = await hostRest(ctx, '/paper', { method: 'POST', body })
      // the next read applies the quote, so a limit at or above the ask shows its fill at once
      await refresh()
      return answer
    },
    async closePaper(id) {
      if (hooks.closePaper) return hooks.closePaper(id)
      const answer = await hostRest(ctx, '/paper/close', { method: 'POST', body: { id } })
      await refresh()
      return answer
    },
    refreshNow() {
      return refresh()
    },
  }
  async function refresh() {
    if (!hooks.visible()) return
    try {
      store.publish(await hooks.load())
    } catch (error) {
      // the GM's 404 of 12/1 was exactly this promise, rejected and unread: the pane stayed on its boot state
      store.publish({ ...store.shot, read_error: restReason(error) })
    }
    if (poll.follow) poll.follow()
  }
  const poll = startPolling({
    visible: hooks.visible,
    refresh,
    schedule: hooks.schedule,
    clear: hooks.clear,
    interval: () => pollIntervalMs(store.shot && store.shot.poll_seconds),
  })
  const paneId = `${PLUGIN_ID}:${PANE_ID}`
  if (hostApi && typeof hostApi.paneVisibility === 'function') {
    const atom = hostApi.paneVisibility(paneId)
    if (atom && typeof atom.subscribe === 'function') {
      atom.subscribe(() => {
        if (hooks.visible()) poll.arm()
        else poll.stop()
      })
    }
  }
  ctx.registerMany([{
    id: PANE_ID,
    area: PANES_AREA,
    title: 'Kalshi desk',
    data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '380px', minWidth: '320px' },
    render: () => h(DeskPane, { store }),
  }])
  if (ctx && typeof ctx.onDispose === 'function') ctx.onDispose(poll.stop)
  if (hooks.visible()) poll.arm()
  return { refresh, poll, paneId }
}

export default {
  id: PLUGIN_ID,
  name: 'Kalshi desk',
  description: 'Public KXBTC15M read, a local paper book, opening limits, and a locked real ticket. No live send.',
  register(ctx) {
    const visibleAtom = host && typeof host.paneVisibility === 'function'
      ? host.paneVisibility(`${PLUGIN_ID}:${PANE_ID}`)
      : null
    return mount(ctx, {
      host,
      visible: () => (visibleAtom ? visibleAtom.get() : true),
      load: () => hostRest(ctx, '/snapshot'),
      schedule: (fn, ms) => setInterval(fn, ms),
      clear: (id) => clearInterval(id),
    })
  },
}
