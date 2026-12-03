// Pieces the Paper ticket and the Paper book share: the settings door that turns paper trading on, and the Close
// button of a held row. Nothing here sends anything to Kalshi.
import { useEffect, useState } from 'react'
import { h } from './jsx.mjs'
import { restReason } from './pane.mjs'
import { readingLine, red } from './ui.mjs'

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
export function PaperSetup({ setup, onSetup }) {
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
    h('p', { className: 'fdesk-read' }, 'Turn on paper trading: a local book marked to the public quote. No money, no key, nothing is sent.'),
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

// A held row's Close: sells all of it at the live bid on paper. "Closing…" while the write runs; a refusal is one
// red sentence beside the button, and the next press clears it.
export function CloseButton({ row, label, onClose }) {
  const [state, setState] = useState({ busy: false, error: null })
  async function close() {
    setState({ busy: true, error: null })
    try {
      await onClose(row.id)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-close' },
    h('button', { type: 'button', className: 'fdesk-btn', disabled: state.busy, 'aria-label': label, onClick: close }, state.busy ? 'Closing…' : 'Close'),
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error' }, state.error) : null)
}

// The paper book's state in one place: on or off, its fee rate (null when NULL or refused), and why there is none.
export function paperFacts(shot) {
  const paper = (shot && shot.paper) || {}
  return {
    paper,
    on: paper.on === true,
    rate: paper.fee_error ? null : (paper.fee_rate ?? null),
    beforeFees: paper.before_fees === true,
    feeError: paper.fee_error || null,
    feeSetting: paper.fee_setting || 'kalshi.fee_rate',
    placements: Array.isArray(paper.placements) ? paper.placements : [],
  }
}
