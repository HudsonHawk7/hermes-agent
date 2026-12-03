import { h } from './jsx.mjs'

export const REFINE_GROUPS = [
  ['place', 'Setting'],
  ['outfit', 'Outfit'],
  ['action', 'Doing'],
  ['mood', 'Mood'],
]

function chipRow(ui, actions, group, label) {
  const list = ui.options && Array.isArray(ui.options[group]) ? ui.options[group] : []
  const value = (ui.refineChips && ui.refineChips[group]) || ''
  return h('div', { className: 'sb-group', 'data-testid': `sb-group-${group}`, 'data-value': value },
    h('div', { className: 'sb-group-head' },
      h('span', null, label),
      h('span', { className: 'sb-muted sb-value' }, value || 'not set')),
    h('div', { className: 'sb-chips' },
      ...list.map(item => h('button', {
        type: 'button',
        className: value === item ? 'sb-chip sb-on' : 'sb-chip',
        'data-chip': item,
        onClick: () => actions.pickRefine(group, item),
      }, item))))
}

export function RefineScreen({ ui, actions }) {
  const row = (ui.results || []).find(item => item && item.id === ui.refineId) || null
  const quote = ui.refineQuote || null
  const spark = quote && quote.spark ? quote.spark : null
  const priced = spark && spark.total != null && !spark.reason
  return h('div', { 'data-sb-screen': 'refine', 'data-testid': 'sb-refine', className: 'sb-sheet' },
    h('button', { type: 'button', 'data-testid': 'sb-refine-back', onClick: () => actions.closeRefine() }, 'Back'),
    h('h2', null, 'Refine'),
    row
      ? h('p', { 'data-testid': 'sb-refine-source' }, row.name)
      : h('p', { 'data-testid': 'sb-refine-missing' }, 'That result is not in this list.'),
    ...REFINE_GROUPS.map(([group, label]) => chipRow(ui, actions, group, label)),
    h('label', { className: 'sb-group' },
      'Type your own',
      h('input', {
        'data-testid': 'sb-refine-typed',
        value: ui.refineTyped || '',
        onChange: event => actions.setRefineTyped(event && event.target ? event.target.value : ''),
      }),
      h('select', {
        'data-testid': 'sb-refine-chip-group',
        value: ui.refineChipGroup || 'mood',
        onChange: event => actions.setRefineChipGroup(event && event.target ? event.target.value : 'mood'),
      }, ...REFINE_GROUPS.map(([group, label]) => h('option', { value: group }, label))),
      h('button', { type: 'button', 'data-testid': 'sb-refine-add-chip', onClick: () => actions.addRefineChip() }, 'Add as chip')),
    h('div', { className: 'sb-chips' },
      h('button', { type: 'button', 'data-testid': 'sb-refine-edit', onClick: () => actions.refine('edit') }, 'Edit this picture'),
      h('button', { type: 'button', 'data-testid': 'sb-refine-again', onClick: () => actions.refine('again') }, 'Again'),
      h('button', { type: 'button', 'data-testid': 'sb-refine-clip', onClick: () => actions.refine('clip') }, 'Make it a clip · 5 s')),
    h('p', { className: 'sb-muted', 'data-testid': 'sb-refine-price-first' }, 'Price first. A clip is not sent until you confirm the price.'),
    spark && spark.reason
      ? h('p', { 'data-testid': 'sb-refine-hold' }, spark.reason)
      : null,
    priced
      ? h('p', { 'data-testid': 'sb-refine-price' }, `${spark.total} ${spark.unit || 'premiumSpark'}`)
      : null,
    priced
      ? h('button', { type: 'button', 'data-testid': 'sb-refine-confirm', onClick: () => actions.confirmClip() }, 'Confirm clip')
      : null,
    ui.refineDraft
      ? h('p', { 'data-testid': 'sb-refine-draft' }, `draft r${ui.refineDraft.revision}, not saved`)
      : null,
    ui.refineReceipt
      ? h('p', { 'data-testid': 'sb-refine-receipt' }, `wrote ${ui.refineReceipt}`)
      : null,
    ui.refineError
      ? h('p', { 'data-testid': 'sb-refine-error' }, ui.refineError)
      : null,
    h('button', { type: 'button', 'data-testid': 'sb-refine-always', onClick: () => actions.alwaysDo() }, 'Always do this'))
}
