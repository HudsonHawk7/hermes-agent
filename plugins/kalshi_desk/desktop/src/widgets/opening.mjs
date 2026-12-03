// Opening limits: the paper rule placed at each KXBTC15M open, its log, and the live arm, which stays locked.
import { useState } from 'react'
import { h } from '../jsx.mjs'
import { dollars, restReason, signed } from '../pane.mjs'
import { openingLogBadge, shortTicker, timeLabel, withoutKey } from '../format.mjs'
import { fact, hasSnapshot, kpi, marketLabel, readingLine, red, setrow, tone } from '../ui.mjs'
import { registerWidget } from '../registry.mjs'
import { tickerName } from '../store.mjs'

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

function Opening({ shot, nameOf, onSave, armOpen, onArm, onArmClose }) {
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
        h('div', { className: 'fdesk-static' }, 'Series', h('span', { className: 'fdesk-static-value' }, 'KXBTC15M'), h('span', { className: 'fdesk-src' }, 'Fixed · the only series this rule reads')),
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
        h('p', { className: 'fdesk-read' }, armLine(form)),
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
            row.ticker
              ? h('td', { className: 'kd-mcell', title: row.ticker }, ...marketLabel(nameOf(row.ticker), row.ticker, shortTicker(row.ticker)))
              : h('td', null, '—'),
            h('td', null, row.placed ? timeLabel(row.placed, shot.timezone) : '—'),
            h('td', null, h('span', { className: `fdesk-badge ${openingLogBadge(row.result)}` }, row.result), row.reason ? ` ${row.reason}` : ''),
            h('td', null, row.fill),
            h('td', { className: tone(row.pnl_cents) }, row.pnl_cents == null ? '—' : signed(row.pnl_cents)))))))
        : h('p', { className: 'fdesk-fine' }, 'No opening rows in this ledger.'),
      h('p', { className: 'fdesk-fine' }, `${day && day.placed
        ? `Today ${day.filled_contracts || 0}/${day.placed_contracts || 0} filled · P&L ${day.pnl_cents == null ? '—' : signed(day.pnl_cents)} ${day.before_fees ? 'before' : 'after'} fees · fees ${dollars(day.fees_cents || 0)}.`
        : 'No opening order today; a paper fill from the Paper ticket is not one.'} Not a receipt. One order per market. A restart must not place a second. Unfilled size dies at that close.`)),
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

// The rule form seeds itself from the snapshot once, so it waits for the first read and starts over for another
// bot's desk rather than carry one bot's rule into the next.
function OpeningWidget({ state, store }) {
  const [armOpen, setArmOpen] = useState(false)
  if (!hasSnapshot(state.shot)) return readingLine()
  return h(Opening, { key: state.shot.owner || 'desk', shot: state.shot, nameOf: ticker => tickerName(state, store.now(), ticker), onSave: store.saveRule, armOpen, onArm: () => setArmOpen(true), onArmClose: () => setArmOpen(false) })
}

registerWidget({ id: 'opening', title: 'Opening limits', defaultOn: false, span: 12, dock: null, render: OpeningWidget })
