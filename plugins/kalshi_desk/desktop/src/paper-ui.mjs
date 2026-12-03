// Pieces the Paper ticket and the Paper book share: the line of paper values in use with its Change form, and the
// Close button of a held row. Paper works out of the box on its starting values. Nothing here sends anything to
// Kalshi.
import { useEffect, useState } from 'react'
import { h } from './jsx.mjs'
import { dollars, restReason } from './pane.mjs'
import { red } from './ui.mjs'

function seedForm(defaults) {
  return {
    cash_usd: defaults.cash_usd ?? '',
    max_contracts: defaults.max_contracts ?? '',
    fee_rate: defaults.fee_rate ?? '',
  }
}

// The three paper values the desk runs on, in one line: each the saved setting, or its starting value when NULL.
// "Change" opens the form that saves them through Hermes's own config writer; a Hermes that cannot write settings
// from the desk gets no Change, and the line says so.
export function PaperInUse({ shot, onSetup }) {
  const [open, setOpen] = useState(false)
  const paper = (shot && shot.paper) || {}
  const inUse = paper.in_use || {}
  const setup = shot && shot.paper_setup
  const starting = Array.isArray(inUse.starting) ? inUse.starting : []
  const writable = Boolean(setup && setup.writable === true)
  const words = `Paper: ${dollars(paper.cash_cents)} cash · ${inUse.max_contracts ?? '—'} contracts max a fill · fee rate ${inUse.fee_rate ?? '—'}`
  const note = starting.length === 3 ? ' (starting values)' : starting.length ? ` (${starting.join(', ')} at the starting value)` : ''
  return h('div', { className: 'kd-paper-values' },
    h('p', { className: 'kd-inuse', 'data-inuse': 'paper' },
      h('span', null, `${words}${note}`),
      writable
        ? h('button', { type: 'button', className: 'kd-link kd-change', 'aria-expanded': open ? 'true' : 'false', onClick: () => setOpen(!open) }, open ? 'Cancel' : 'Change')
        : h('span', { className: 'fdesk-fine' }, 'This Hermes cannot write settings from the desk.')),
    open && writable ? h(PaperChange, { setup, onSetup, onDone: () => setOpen(false) }) : null)
}

// The Change form: the three values, shown as they are in use, saved together. Nothing here is a key or a live
// switch; a refusal is one red sentence and the form stays open.
export function PaperChange({ setup, onSetup, onDone }) {
  const defaults = (setup && setup.defaults) || {}
  const [form, setForm] = useState(() => seedForm(defaults))
  const [touched, setTouched] = useState(false)
  const [state, setState] = useState({ busy: false, error: null })
  useEffect(() => {
    if (!touched) setForm(seedForm(defaults))
  }, [touched, defaults.cash_usd, defaults.max_contracts, defaults.fee_rate])
  function field(name, value) {
    setTouched(true)
    setForm(current => ({ ...current, [name]: value }))
  }
  async function save() {
    setState({ busy: true, error: null })
    try {
      await onSetup({
        cash_usd: Number(form.cash_usd),
        max_contracts: Number(form.max_contracts),
        fee_rate: form.fee_rate === '' ? null : Number(form.fee_rate),
      })
      setState({ busy: false, error: null })
      onDone()
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('section', { className: 'kalshi-paper-setup' },
    h('div', { className: 'fdesk-form' },
      h('label', null, 'Starting cash, dollars',
        h('input', { type: 'number', min: 1, step: '0.01', value: form.cash_usd, onChange: event => field('cash_usd', event.target.value) })),
      h('label', null, 'Max contracts per paper fill',
        h('input', { type: 'number', min: 1, step: 1, value: form.max_contracts, onChange: event => field('max_contracts', event.target.value) })),
      h('label', null, 'Taker fee rate',
        h('input', { type: 'number', min: 0, max: 1, step: '0.0001', value: form.fee_rate, onChange: event => field('fee_rate', event.target.value) })),
      h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy, onClick: save }, state.busy ? 'Saving…' : 'Save paper values')),
    h('p', { className: 'fdesk-fine kalshi-fee-source' }, `The starting fee rate is the ${setup.fee_source}. A value left as it is is not written again.`),
    state.error ? red(state.error) : null,
  )
}

// A held row's Close: sells all of it at the book bid on paper. "Closing…" while the write runs; a refusal is one
// red sentence beside the button, and the next press clears it. `wait` (a sentence) turns it off while that
// market's book is stale, said under it.
export function CloseButton({ row, label, onClose, wait = null }) {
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
    h('button', { type: 'button', className: 'fdesk-btn', disabled: state.busy || wait != null, 'aria-label': label, onClick: close }, state.busy ? 'Closing…' : 'Close'),
    wait ? h('span', { className: 'kd-wait' }, wait) : null,
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error' }, state.error) : null)
}

// The paper book's state in one place: its fee rate (null when refused) and why there is none.
export function paperFacts(shot) {
  const paper = (shot && shot.paper) || {}
  return {
    paper,
    rate: paper.fee_error ? null : (paper.fee_rate ?? null),
    beforeFees: paper.before_fees === true,
    feeError: paper.fee_error || null,
    feeSetting: paper.fee_setting || 'kalshi.fee_rate',
    placements: Array.isArray(paper.placements) ? paper.placements : [],
  }
}
