import { h, cn } from './jsx.mjs'

export const STYLES_CSS = `
.sb-styles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin-top:6px}
.sb-styles .sb-tile{min-width:0}
.sb-styles .sb-on{border-color:var(--ui-success,#3dff8a);box-shadow:0 0 0 1px var(--ui-success,#3dff8a)}
.sb-styles .sb-draft{border-color:#e0a84a;box-shadow:0 0 0 1px #e0a84a}
.sb-rule{display:flex;align-items:center;gap:6px;margin:2px 0}
.sb-rule span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-chips{display:flex;flex-wrap:wrap;gap:4px;margin:4px 0}
.sb-hist{display:flex;align-items:center;justify-content:space-between;gap:6px;margin:4px 0}
.sb-diff{font-family:ui-monospace,monospace;margin:1px 0}
.sb-chip.sb-picked{box-shadow:0 0 0 1px #e0a84a}
`

function ruleRow(text, onRemove, attrs) {
  return h('div', { className: 'sb-rule', ...attrs },
    h('span', null, text),
    h('button', { type: 'button', 'aria-label': 'Remove ' + text, onClick: onRemove }, '×'))
}

export function StyleTiles(ui, act) {
  const tiles = Array.isArray(ui.styles) ? ui.styles : []
  return h('div', null,
    h('h2', null, 'Styles'),
    ui.styleOff ? h('p', { className: 'sb-off', 'data-testid': 'sb-style-off' }, 'Not set up — ' + ui.styleOff) : null,
    ui.stylesError ? h('p', { className: 'sb-err', 'data-testid': 'sb-styles-error' }, ui.stylesError) : null,
    ui.stylesError ? null : h('div', { className: 'sb-styles', 'data-testid': 'sb-styles' },
      ...tiles.map(tile => h('button', {
        type: 'button',
        className: cn('sb-tile', tile.active && 'sb-on', tile.status === 'draft' && 'sb-draft'),
        'data-style': tile.id,
        'data-status': tile.status,
        'data-active': tile.active ? 'true' : 'false',
        'data-version': tile.version,
        'data-revision': tile.revision,
        onClick: () => tile.status === 'saved' ? act.activateStyle(tile.id) : act.openDraft(tile),
      }, h('b', null, tile.name || tile.id), h('small', null, tile.status === 'draft' ? 'draft' : 'v' + tile.version))),
      h('button', { type: 'button', className: 'sb-tile', 'data-testid': 'sb-new-style', onClick: () => act.newStyleTile() }, '+ New style')),
    ui.newStyleNote ? h('p', { 'data-testid': 'sb-new-style-note' }, ui.newStyleNote) : null,
    ui.styleSaveError && ui.screen !== 'rules' && ui.screen !== 'history' ? h('p', { className: 'sb-err', 'data-testid': 'sb-style-save-error' }, ui.styleSaveError) : null,
    h('div', { className: 'sb-row' },
      h('button', { type: 'button', 'data-testid': 'sb-open-rules', onClick: () => act.openRules(ui.activeStyle) }, 'Rules'),
      h('button', { type: 'button', 'data-testid': 'sb-open-history', onClick: () => act.openHistory(ui.activeStyle) }, 'History'),
      ui.activeStyle ? h('button', { type: 'button', 'data-testid': 'sb-style-off-button', onClick: () => act.turnStyleOff() }, 'Turn style off') : null))
}

export function RulesScreen({ ui, act }) {
  const edit = ui.styleEdit || { always: [], avoid: [], refuseWords: [] }
  const current = ui.styleDetail && ui.styleDetail.current
  const version = current && current.version
  const name = (current && current.name) || ui.styleId || 'Style'
  const chips = ((ui.options && ui.options.action) || []).filter(text => !edit.always.some(row => row.text === text))
  const custom = ui.styleCustom
  return h('div', { 'data-sb-screen': 'rules' },
    h('h2', null, 'Rules'),
    h('p', { 'data-testid': 'sb-rules-title' }, name + (version ? ' v' + version : '')),
    ui.styleSaveError ? h('p', { className: 'sb-err', 'data-testid': 'sb-style-save-error' }, ui.styleSaveError) : null,
    h('h3', null, 'Always'),
    ...edit.always.map((row, index) => ruleRow(row.text, () => act.removeRule('always', index), {
      'data-rule-kind': 'always', 'data-rule-index': String(index),
    })),
    h('h3', null, 'Kept out'),
    ...edit.avoid.map((text, index) => ruleRow(text, () => act.removeRule('avoid', index), {
      'data-rule-kind': 'avoid', 'data-rule-index': String(index),
    })),
    h('h3', null, 'Refused'),
    ...edit.refuseWords.map((text, index) => ruleRow(text, () => act.removeRule('refuseWords', index), {
      'data-rule-kind': 'refuse', 'data-rule-index': String(index),
    })),
    h('div', { className: 'sb-chips', 'data-testid': 'sb-action-chips' },
      ...chips.map(text => h('button', {
        type: 'button', className: 'sb-chip', 'data-add-chip': text, onClick: () => act.addChip(text),
      }, text))),
    h('button', { type: 'button', 'data-testid': 'sb-style-custom', onClick: () => act.openStyleCustom(custom && custom.target || 'always') }, 'Custom…'),
    custom ? h('div', null,
      h('button', { type: 'button', 'data-custom-target': 'always', onClick: () => act.openStyleCustom('always') }, 'Always'),
      h('button', { type: 'button', 'data-custom-target': 'avoid', onClick: () => act.openStyleCustom('avoid') }, 'Kept out'),
      h('button', { type: 'button', 'data-custom-target': 'refuseWords', onClick: () => act.openStyleCustom('refuseWords') }, 'Refused'),
      h('input', {
        'data-testid': 'sb-style-custom-text',
        value: custom.text || '',
        onInput: event => act.typeStyleCustom(event.target.value),
      }),
      h('button', { type: 'button', 'data-testid': 'sb-style-custom-add', onClick: () => act.addCustomRule() }, 'Add'),
      custom.error ? h('p', { className: 'sb-err', 'data-testid': 'sb-style-custom-error' }, custom.error) : null) : null,
    h('div', { className: 'sb-row' },
      h('button', { type: 'button', 'data-testid': 'sb-style-save', onClick: () => act.saveStyleVersion() }, version ? 'Save as v' + (version + 1) : 'Save'),
      h('button', { type: 'button', 'data-testid': 'sb-style-back', onClick: () => act.backToStyles() }, 'Back'),
      h('button', { type: 'button', 'data-testid': 'sb-style-history', onClick: () => act.openHistory(ui.styleId) }, 'History')))
}

export function HistoryScreen({ ui, act }) {
  const versions = (ui.styleDetail && ui.styleDetail.versions) || []
  const latest = versions.length ? versions[versions.length - 1].version : null
  return h('div', { 'data-sb-screen': 'history' },
    h('h2', null, 'History'),
    h('p', null, 'Go back writes a new version. The old one stays.'),
    ...versions.map(row => h('div', { className: 'sb-hist', 'data-version': String(row.version) },
      h('span', null, 'v' + row.version + (row.savedBy ? ' · ' + row.savedBy : '')),
      row.version === latest
        ? h('span', { 'data-testid': 'sb-history-current' }, 'current')
        : h('button', {
          type: 'button',
          'data-testid': 'sb-go-back',
          'data-version': String(row.version),
          onClick: () => act.goBackVersion(row.version),
        }, 'Go back'))),
    ui.styleSaveError ? h('p', { className: 'sb-err', 'data-testid': 'sb-style-save-error' }, ui.styleSaveError) : null,
    h('button', { type: 'button', 'data-testid': 'sb-style-back', onClick: () => act.backToStyles() }, 'Back'))
}

const AVOID = ['plastic', 'slow', 'blur', 'stiff']

export function DraftScreen({ ui, act }) {
  const draft = ui.styleDraft || {}
  const takes = Array.isArray(draft.takes) ? draft.takes : []
  const hasStill = takes.some(row => row.kind === 'still')
  const clips = takes.filter(row => row.kind === 'clip')
  const feedback = Array.isArray(draft.feedback) ? draft.feedback : []
  const picked = new Set(feedback.flatMap(row => (Array.isArray(row.chips) ? row.chips : [])))
  return h('div', { 'data-sb-screen': 'draft' },
    h('h2', null, draft.id ? (draft.name || draft.id) : 'New style'),
    draft.savedVersion ? null : h('p', { 'data-testid': 'sb-draft-status' },
      draft.id ? (draft.name || draft.id) + ' is a draft, not a version.' : 'Nothing was written yet.'),
    draft.id && !draft.savedVersion ? h('p', { 'data-testid': 'sb-draft-unsaved' }, 'Nothing saved.') : null,
    draft.id && ui.activeStyle !== draft.id ? h('p', { 'data-testid': 'sb-draft-not-on' }, 'Not on.') : null,
    draft.error ? h('p', { className: 'sb-err', 'data-testid': 'sb-draft-error' }, draft.error) : null,
    h('input', {
      'data-testid': 'sb-draft-name',
      value: draft.name || '',
      placeholder: 'Name',
      onInput: event => act.typeDraftName(event.target.value),
    }),
    h('textarea', {
      'data-testid': 'sb-draft-notes',
      value: draft.notes || '',
      placeholder: 'Notes for her',
      onInput: event => act.typeDraftNotes(event.target.value),
    }, draft.notes || ''),
    h('button', { type: 'button', 'data-testid': 'sb-draft-make', onClick: () => act.makeDraft() },
      draft.revision ? 'Teach' : 'Make the draft'),
    h('div', { 'data-testid': 'sb-draft-diff' },
      ...(draft.diff || []).map((line, index) => h('p', { className: 'sb-diff', 'data-diff-index': String(index) }, line))),
    draft.chatError ? h('p', { 'data-testid': 'sb-draft-chat' }, draft.chatError) : null,
    h('p', { 'data-testid': 'sb-still-first' }, 'One still first. Stopping there spends nothing more.'),
    draft.revision ? h('button', { type: 'button', 'data-testid': 'sb-quote-still', onClick: () => act.quoteTake('still', false) }, 'Quote the still') : null,
    hasStill ? h('button', { type: 'button', 'data-testid': 'sb-quote-clip', onClick: () => act.quoteTake('clip', false) }, 'Quote a test clip') : null,
    takes.length ? h('button', { type: 'button', 'data-testid': 'sb-again', onClick: () => act.againTake() }, 'Again') : null,
    draft.sparkLine ? h('p', { 'data-testid': 'sb-draft-spark' }, draft.sparkLine) : null,
    draft.capOff ? h('p', { 'data-testid': 'sb-draft-cap' }, draft.capOff) : null,
    ...clips.map(row => h('div', { 'data-take': String(row.take) },
      h('span', null, 'clip ' + row.take),
      h('button', { type: 'button', 'data-testid': 'sb-thumb-up', 'data-clip': String(row.take), onClick: () => act.thumb(row.take, 'up') }, 'Up'),
      h('button', { type: 'button', 'data-testid': 'sb-thumb-down', 'data-clip': String(row.take), onClick: () => act.thumb(row.take, 'down') }, 'Down'))),
    draft.thumbClip ? h('div', { className: 'sb-chips', 'data-testid': 'sb-avoid-chips' },
      ...AVOID.map(text => h('button', {
        type: 'button',
        className: picked.has(text) ? 'sb-chip sb-picked' : 'sb-chip',
        'data-avoid': text,
        'data-picked': picked.has(text) ? 'true' : 'false',
        onClick: () => act.addAvoid(text),
      }, text))) : null,
    ...feedback.filter(row => Array.isArray(row.chips) && row.chips.length).map(row => h('p', {
      'data-testid': 'sb-draft-feedback',
      'data-clip': String(row.clip),
    }, 'feedback clip ' + row.clip + ': ' + row.chips.join(', '))),
    draft.styleUnchanged ? h('p', { 'data-testid': 'sb-style-unchanged' }, 'The style file was not edited.') : null,
    draft.revision ? h('button', { type: 'button', 'data-testid': 'sb-send-notes', onClick: () => act.sendMyNotes() }, 'Send my notes') : null,
    draft.revision && !draft.savedVersion ? h('button', { type: 'button', 'data-testid': 'sb-draft-save', onClick: () => act.saveDraft() }, 'Save') : null,
    draft.savedVersion ? h('p', { 'data-testid': 'sb-draft-saved' }, 'Saved as v' + draft.savedVersion + '. Not on until you tap the tile.') : null,
    h('button', { type: 'button', 'data-testid': 'sb-style-back', onClick: () => act.backToStyles() }, 'Back'))
}
