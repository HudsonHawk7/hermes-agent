import { jsx, jsxs } from 'react/jsx-runtime'
import { PANES_AREA, host } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

// ---- pane.mjs ----
/** Pane model. Polls only while the pane is the visible tab. Never holds a key. */
const PLUGIN_ID = 'kalshi_desk'
const PANE_ID = 'desk'
const REFRESH_MS = 5000
const LAG = 'Public prices can lag the book by a few seconds. No key.'

function shouldPoll(visible) {
  return visible === true
}

function pollIntervalMs(pollSeconds) {
  if (pollSeconds == null || pollSeconds === '') return null
  const seconds = Number(pollSeconds)
  if (!Number.isFinite(seconds) || seconds <= 0) return null
  return Math.max(REFRESH_MS, Math.round(seconds * 1000))
}

function startPolling({ visible, refresh, schedule, clear, interval }) {
  let timer = null
  function stop() {
    if (timer != null) clear(timer)
    timer = null
  }
  function delay() {
    if (typeof interval !== 'function') return REFRESH_MS
    return interval()
  }
  function tick() {
    if (!shouldPoll(visible())) {
      stop()
      return
    }
    refresh()
  }
  function arm() {
    if (timer != null) return
    if (!shouldPoll(visible())) return
    refresh()
    const ms = delay()
    if (ms == null) return
    timer = schedule(tick, ms)
  }
  function follow() {
    if (timer != null) return
    if (!shouldPoll(visible())) return
    const ms = delay()
    if (ms == null) return
    timer = schedule(tick, ms)
  }
  return { arm, stop, follow, get timer() { return timer } }
}

function ticketModel(ticket) {
  const liveNull = ticket.live_orders_enabled == null
  return {
    locked: true,
    placeEnabled: false,
    liveRed: liveNull,
    liveText: ticket.live_message,
    keyLines: [
      `${ticket.api_key_setting} is ${ticket.api_key_id}`,
      `${ticket.private_key_setting} is ${ticket.private_key}`,
    ],
  }
}

function cents(value) {
  if (value == null) return '—'
  return `${value}¢`
}

function lineText(market) {
  if (!market || market.line == null) return 'line not in the quote'
  return `$${Number(market.line).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

// ---- jsx.mjs ----
// jsx children live in props (Holocron #5056). Never pass children as jsx()'s third argument.
// React 19 reads key only as that third argument, so pull it out of props.

function h(type, props, ...kids) {
  const p = { ...(props || {}) }
  const key = p.key
  delete p.key
  if (kids.length === 1) p.children = kids[0]
  else if (kids.length > 1) p.children = kids
  return kids.length > 1 ? jsxs(type, p, key) : jsx(type, p, key)
}

// ---- plugin.mjs ----
const VIEWS = ['Markets', 'Research', 'Paper', 'Opening limits', 'Ticket']

function nullLine(setting, message) {
  return h('p', { className: 'kalshi-null' }, message || `${setting} is NULL`)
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
    return 'kalshi.opening_place_within_seconds is NULL. Do not place. The 5 in the shot is a sample, not a default.'
  }
  return `kalshi.opening_place_within_seconds is ${rule.place_within_seconds}. Named setting, not a hardcoded 5.`
}

function Markets({ shot }) {
  const market = shot.selected
  if (!market) return h('p', null, 'No open market in this read.')
  return h('section', { className: 'kalshi-markets' },
    h('p', { className: 'kalshi-series' }, shot.series),
    h('h2', null, market.title || market.ticker),
    h('p', null, market.ticker),
    h('p', { className: 'kalshi-line' }, `Line ${lineText(market)} · spot ${shot.spot ? '$' + shot.spot : (shot.spot_error || 'spot not in this read')}`),
    h('p', null, `Yes ${cents(market.yes_bid_cents)} / ${cents(market.yes_ask_cents)} · No ${cents(market.no_bid_cents)} / ${cents(market.no_ask_cents)}`),
    h('p', null, `Close ${market.close_time || '—'} · volume ${market.volume_fp || '—'}`),
    h('p', { className: 'kalshi-lag' }, `${shot.snapshot_label || shot.snapshot_time}. ${shot.lag || LAG}`),
    h('p', { className: shot.poll_seconds == null ? 'kalshi-null' : 'kalshi-poll' }, shot.poll_seconds == null
      ? `${shot.poll_setting || 'kalshi.poll_seconds'} is NULL. No poll. Markets stay stale.`
      : `Refresh every ${shot.poll_seconds}s, and not faster than 5s.`),
    h('ul', { className: 'kalshi-settled' }, ...(shot.settled || []).map(row =>
      h('li', { key: row.ticker }, `${row.ticker} ${row.result || '—'}`))),
  )
}

function Research({ shot }) {
  const bars = shot.bars || []
  return h('section', null,
    h('p', { className: 'kalshi-read' }, shot.read),
    h('p', null, `${bars.length} one-minute bar${bars.length === 1 ? '' : 's'} returned. No older bars.`),
    h('ul', null, ...bars.map((bar, index) => h('li', { key: bar.end_period_ts || index }, cents(bar.yes_close_cents)))),
  )
}

function Paper({ shot }) {
  const paper = shot.paper || {}
  if (!paper.on) return nullLine(paper.setting, paper.message)
  return h('section', null,
    h('p', null, paper.not),
    h('p', null, `Paper cash ${paper.cash_cents}¢. Book ${paper.book}.`),
    h('ul', null, ...(paper.placements || []).map(row =>
      h('li', { key: row.id }, `${row.ticker} ${row.side} ${row.limit_cents}¢ ${row.outcome} ${row.filled}/${row.contracts}`))),
  )
}

function Opening({ shot, onSave, onArm }) {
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
    enabled: rule.on === true,
  })
  function field(name, value) {
    setForm(current => ({ ...current, [name]: value }))
  }
  return h('section', { className: 'kalshi-opening' },
    h('p', { className: 'kalshi-kicker' }, 'OPENING LIMITS · YOU SET THIS · AN AGENT CANNOT'),
    h('p', null, 'Series KXBTC15M · fixed'),
    h('label', null, 'Side',
      h('select', { value: form.side, onChange: event => field('side', event.target.value) },
        h('option', { value: 'yes' }, 'YES'),
        h('option', { value: 'no' }, 'NO'))),
    h('label', null, 'Max price, cents',
      h('input', { type: 'number', min: 1, max: 99, value: form.max_price_cents, onChange: event => field('max_price_cents', event.target.value) })),
    h('label', null, 'Contracts per market',
      h('input', { type: 'number', min: 1, value: form.contracts, onChange: event => field('contracts', event.target.value) })),
    h('label', null, 'Max markets per day',
      h('input', { type: 'number', min: 1, value: form.max_markets_per_day, onChange: event => field('max_markets_per_day', event.target.value) })),
    h('label', null, 'Daily dollar cap',
      h('input', { type: 'number', min: 0, step: '0.01', value: form.daily_dollar_cap, onChange: event => field('daily_dollar_cap', event.target.value) })),
    h('p', { className: rule.on ? 'kalshi-on' : 'kalshi-null' }, openingEnabledLine(rule)),
    h('p', null, 'The On in the design shot is a sample, not this build.'),
    h('p', { className: rule.place_within_seconds == null ? 'kalshi-null' : null }, openingWithinLine(rule)),
    h('label', null, 'Paper rule',
      h('input', { type: 'checkbox', checked: form.enabled, onChange: event => field('enabled', event.target.checked) }),
      form.enabled ? ' On' : ' Off'),
    h('button', { type: 'button', onClick: () => onSave && onSave({ ...form, series: 'KXBTC15M' }) }, 'Save rule'),
    h('p', { className: 'kalshi-null' }, live.message || 'kalshi.opening_live_armed is NULL. Paper only.'),
    h('section', { className: 'kalshi-arm-lock' },
      h('p', null, 'LIVE ARM · LATER CARD · LOCKED'),
      h('button', { type: 'button', onClick: () => onArm && onArm() }, 'Arm live'),
      h('p', null, 'Off · opening_live_armed is NULL'),
      h('button', { type: 'button', disabled: true, 'aria-disabled': 'true' }, 'Place — locked')),
    h('p', null, 'An agent cannot arm this, size it, or time it. No tool can arm, size, or time this rule.'),
    h('p', null, 'One order per market. A restart must not place a second. Unfilled size dies at that close.'),
    h('p', null, day
      ? `Today ${day.filled_contracts || 0}/${day.placed_contracts || 0} filled · P&L ${day.pnl || '—'} before fees. Not a receipt.`
      : 'No paper day yet. Not a receipt.'),
    log.length
      ? h('ul', { className: 'kalshi-opening-log' }, ...log.map((row, index) =>
        h('li', { key: `${row.ticker || 'skip'}-${index}` }, `${row.placed || '—'} ${row.ticker || ''} ${row.result} ${row.fill}${row.reason ? ' ' + row.reason : ''}`)))
      : h('p', null, 'No opening rows in this ledger.'),
  )
}

function ArmConfirm({ rule, onClose }) {
  const side = (rule.side || '—').toUpperCase()
  const count = rule.contracts ?? '—'
  const limit = rule.max_price_cents == null ? '—' : `${rule.max_price_cents}¢`
  const cap = rule.daily_dollar_cap == null ? '—' : `$${rule.daily_dollar_cap}`
  return h('section', { className: 'kalshi-arm-confirm', role: 'dialog' },
    h('p', null, 'Arm live · locked. A later card only. v1 does not send.'),
    h('p', null, 'Ticker: each new KXBTC15M at its open'),
    h('p', null, `Side: ${side}`),
    h('p', null, `Count: ${count}`),
    h('p', null, `Limit: ${limit}`),
    h('p', null, `Max daily dollars: ${cap}`),
    h('p', { className: 'kalshi-null' }, 'kalshi.opening_live_armed stays NULL.'),
    h('button', { type: 'button', disabled: true, 'aria-disabled': 'true' }, 'Off · opening_live_armed is NULL'),
    h('button', { type: 'button', onClick: onClose }, 'Close'),
  )
}

function Ticket({ shot }) {
  const model = ticketModel(shot.ticket || {})
  return h('section', { className: 'kalshi-ticket' },
    h('p', { className: model.liveRed ? 'kalshi-live-red' : 'kalshi-live' }, model.liveText),
    ...model.keyLines.map(line => h('p', { key: line }, line)),
    h('button', { type: 'button', disabled: true, 'aria-disabled': 'true' }, 'Place real order — locked'),
  )
}

function Desk({ shot, view, setView, onSave, onArm }) {
  const body = view === 'Research' ? h(Research, { shot })
    : view === 'Paper' ? h(Paper, { shot })
    : view === 'Opening limits' ? h(Opening, { shot, onSave, onArm })
    : view === 'Ticket' ? h(Ticket, { shot })
    : h(Markets, { shot })
  return h('div', { className: 'kalshi-desk' },
    h('style', null, '.kalshi-live-red{color:#e23b3b;font-weight:600}.kalshi-null{color:#e23b3b}'),
    h('nav', null, ...VIEWS.map(name =>
      h('button', { type: 'button', key: name, onClick: () => setView(name), 'aria-current': view === name ? 'page' : undefined }, name))),
    body,
  )
}

function DeskPane({ store }) {
  const [shot, setShot] = useState(store.shot)
  const [view, setView] = useState('Markets')
  const [armOpen, setArmOpen] = useState(false)
  useEffect(() => store.subscribe(setShot), [store])
  return h('div', null,
    h(Desk, { shot, view, setView, onSave: store.saveRule, onArm: () => setArmOpen(true) }),
    armOpen ? h(ArmConfirm, { rule: (shot.opening && shot.opening.rule) || {}, onClose: () => setArmOpen(false) }) : null,
  )
}

function mount(ctx, hooks) {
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
      const response = await fetch('/api/plugins/kalshi_desk/opening/rule', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          series: 'KXBTC15M',
          side: form.side,
          max_price_cents: Number(form.max_price_cents),
          contracts: Number(form.contracts),
          max_markets_per_day: Number(form.max_markets_per_day),
          daily_dollar_cap: Number(form.daily_dollar_cap),
          enabled: form.enabled === true,
        }),
      })
      if (!response.ok) throw new Error(await response.text())
      return response.json()
    },
  }
  async function refresh() {
    if (!hooks.visible()) return
    store.publish(await hooks.load())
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
    data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '360px' },
    render: () => h(DeskPane, { store }),
  }])
  if (ctx && typeof ctx.onDispose === 'function') ctx.onDispose(poll.stop)
  if (hooks.visible()) poll.arm()
  return { refresh, poll, paneId }
}

export default {
  id: PLUGIN_ID,
  setup(ctx) {
    const visibleAtom = host && typeof host.paneVisibility === 'function'
      ? host.paneVisibility(`${PLUGIN_ID}:${PANE_ID}`)
      : null
    return mount(ctx, {
      host,
      visible: () => (visibleAtom ? visibleAtom.get() : true),
      load: async () => {
        const response = await fetch('/api/plugins/kalshi_desk/snapshot')
        if (!response.ok) throw new Error('kalshi snapshot failed')
        return response.json()
      },
      schedule: (fn, ms) => setInterval(fn, ms),
      clear: (id) => clearInterval(id),
    })
  },
}
