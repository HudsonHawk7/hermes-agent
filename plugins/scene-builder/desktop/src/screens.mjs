import { useEffect } from 'react'
import { Badge, Button, ListRow, MessageTextContent, cn, useValue } from '@hermes/plugin-sdk'
import { h } from './jsx.mjs'
import { chooserView } from '../../../desktop_shared/companion-chooser.mjs'
import { $ui, HEAT_STOPS, KINDS, LET_HER, MAX_PARTS, PINNED_ID, RESULTS_MEDIA_PAGE, SCENE_GROUPS, currentRecipe, frameChoices, generateEnabled, lengthAt, lengthLine, mixIsPinned, sparkLine, whoLine } from './state.mjs'
import { DraftScreen, HistoryScreen, RulesScreen, STYLES_CSS, StyleTiles } from './styles-screens.mjs'
import { RefineScreen } from './refine-screens.mjs'

const GROUP_LABELS = { place: 'Place', outfit: 'Outfit', action: 'Action', camera: 'Camera', light: 'Light', mood: 'Mood' }

const CSS = `
.sb{font:13px/1.35 ui-sans-serif,system-ui,sans-serif;color:var(--ui-text,#e8e4dc);background:var(--ui-bg,#161410);height:100%;display:flex;flex-direction:column;overflow:hidden;padding:10px 12px 12px;gap:10px}
.sb-nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px}
.sb-tab{min-width:0;border:0;background:#241f18;color:#c9c2b6;padding:6px 2px;border-radius:8px;cursor:pointer;font-size:11px;white-space:nowrap}
.sb-results{display:flex;flex-direction:column;gap:6px;overflow:auto;min-height:0}
.sb-result{background:#241f18;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:6px}
.sb-result-media{min-width:0}
.sb-pills{display:flex;gap:6px;flex-wrap:wrap}
.sb-pill{background:#1c2a1c;color:#e8e4dc;border:0;border-radius:999px;padding:2px 8px;cursor:pointer;font-size:11px}
.sb-recipe-dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;font-size:12px;margin:0}
.sb-recipe-dl dt{color:#8a8478}
.sb-tab.sb-on,.sb-tile.sb-on,.sb-step.sb-on{background:#1c2a1c;color:#e8e4dc;box-shadow:0 0 0 2px var(--ui-success,#3dff8a),0 0 10px color-mix(in srgb,var(--ui-success,#3dff8a) 55%,transparent)}
.sb-screen{display:flex;flex-direction:column;gap:8px;overflow:hidden;min-height:0}
.sb-screen h2{margin:0;font-size:15px}
.sb-tile{min-width:0;border:0;background:#241f18;color:#c9c2b6;border-radius:10px;padding:0 0 6px;cursor:pointer;text-align:center}
.sb-hole{min-height:64px;display:flex;align-items:center;justify-content:center;background:#2a261f;color:#8a8478;border-radius:10px 10px 0 0;font-size:11px}
.sb-tile img{display:block;width:100%;height:64px;object-fit:cover;border-radius:10px 10px 0 0}
.sb-spark{padding:8px 10px;background:#241f18;border-radius:8px}
.sb-row{display:flex;gap:6px}
.sb-step{flex:1;border:0;background:#241f18;color:#c9c2b6;padding:8px;border-radius:8px;cursor:pointer}
.sb-field{display:flex;flex-direction:column;gap:2px;color:#8a8478}
.sb-field input{border:0;background:#241f18;color:#e8e4dc;padding:6px 8px;border-radius:6px}
.sb-recipe{display:flex;flex-direction:column;gap:4px;background:#241f18;padding:8px;border-radius:8px}
.sb-loras{display:flex;flex-direction:column;gap:4px;font-size:12px}
.sb-muted{color:#8a8478}
.sb-actions{display:flex;gap:8px}
.sb-send-status{color:#8a8478;font-size:12px;margin:6px 0 0}
.sb-send-status[data-send="sent"]{color:#9fd49a}
.sb-send-status.sb-error{color:#e08a7a}
.sb button[disabled]{opacity:.45;cursor:not-allowed}
.sb-primary{font:inherit;border:0;border-radius:8px;padding:7px 12px;cursor:pointer;background:#1c2a1c;color:#e8e4dc;box-shadow:0 0 0 1px var(--ui-success,#3dff8a)}
.sb-primary.sb-busy{opacity:.7}
.sb-scroll{overflow:auto}
.sb-group{display:flex;flex-direction:column;gap:5px;background:#1d1914;border-radius:8px;padding:6px 8px}
.sb-group-head{display:flex;justify-content:space-between;gap:8px;font-size:12px}
.sb-group-head>span:first-child{color:#c9c2b6;font-weight:600}
.sb-value{min-width:0;text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-chips{display:flex;gap:5px;flex-wrap:wrap}
.sb-chip{background:#241f18;color:#e8e4dc;border:0;border-radius:999px;padding:4px 9px;cursor:pointer;font-size:11px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-chip.sb-on{background:#1c2a1c;box-shadow:0 0 0 2px var(--ui-success,#3dff8a),0 0 10px color-mix(in srgb,var(--ui-success,#3dff8a) 55%,transparent)}
.sb-chip-her{border:1px dashed #6b655a;background:transparent}
.sb-chip-custom{border:1px solid #6b655a;background:transparent}
.sb-custom{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.sb-custom input{flex:1;min-width:120px;border:0;background:#241f18;color:#e8e4dc;padding:5px 8px;border-radius:6px}
.sb-faces{display:flex;gap:8px;flex-wrap:wrap;align-items:flex-start}
.sb-face{position:relative;color:#c9c2b6;display:flex;flex-direction:column;align-items:center;gap:3px;font-size:11px;width:56px}
.sb-face-hit{position:absolute;inset:0;border:0;background:transparent;color:inherit;cursor:pointer}
.sb-face img,.sb-face-hole{width:48px;height:48px;border-radius:50%;object-fit:cover;display:flex;align-items:center;justify-content:center;background:#2a261f;color:#8a8478;font-size:9px;text-align:center}
.sb-face.sb-on img,.sb-face.sb-on .sb-face-hole{box-shadow:0 0 0 2px var(--ui-success,#3dff8a),0 0 10px color-mix(in srgb,var(--ui-success,#3dff8a) 55%,transparent)}
.sb-face-name{max-width:56px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-stops{display:flex;justify-content:space-between;font-size:10px;color:#8a8478}
.sb-stops .sb-on{color:var(--ui-success,#3dff8a)}
.sb-parts{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:4px}
.sb-parts .sb-step{padding:5px 0;font-size:11px}
.sb-sheet{display:flex;flex-direction:column;gap:6px;background:#241f18;border-radius:8px;padding:8px;border:1px solid #6b655a}
.sb-tiny{font-size:11px;margin:0}
.sb-error{color:#e08a7a}
.sb input[type=range]{width:100%;accent-color:var(--ui-success,#3dff8a)}
` + STYLES_CSS

function Nav({ screen, onScreen }) {
  const tabs = [
    ['quick', 'Styles'],
    ['finetune', 'Fine-tune'],
    ['recipes', 'Recipes'],
    ['parts', 'Scene'],
    ['send', 'Send'],
    ['results', 'Results'],
  ]
  const tab = screen === 'rules' || screen === 'history' || screen === 'draft' ? 'quick' : screen
  return h('div', { className: 'sb-nav', role: 'tablist' },
    ...tabs.map(([id, label]) => h('button', {
      type: 'button',
      role: 'tab',
      className: cn('sb-tab', tab === id && 'sb-on'),
      'data-sb-tab': id,
      'aria-selected': tab === id,
      onClick: () => onScreen(id),
    }, label)))
}

function SparkBlock({ ui }) {
  return h('div', {
    className: 'sb-spark',
    'data-testid': 'sb-spark',
    'data-quote': ui.quoteStatus,
  }, sparkLine(ui))
}

function GenerateButton({ ui, onGenerate }) {
  const on = generateEnabled(ui)
  return h('button', {
    type: 'button',
    className: 'sb-primary',
    'data-testid': 'sb-generate',
    disabled: !on,
    onClick: on ? onGenerate : undefined,
  }, 'Generate')
}

function QuickScreen({ ui, actions }) {
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'quick' },
    StyleTiles(ui, actions))
}

function FineTuneScreen({ ui, actions }) {
  const rec = currentRecipe(ui)
  const locked = mixIsPinned(ui)
  const loras = rec && rec.engine && Array.isArray(rec.engine.loras) ? rec.engine.loras : []
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'finetune' },
    h('h2', null, 'Fine-tune'),
    h('div', { className: 'sb-muted', 'data-testid': 'sb-model' }, rec && rec.engine ? rec.engine.model : 'no recipe'),
    locked ? h('p', { 'data-testid': 'sb-finetune-locked' }, 'His mix is pinned. There is no edit path.') : null,
    h('div', { className: 'sb-loras', 'data-testid': 'sb-finetune-loras' },
      ...loras.map(lora => locked
        ? h('div', { 'data-lora': lora.id }, `${lora.name || lora.id} · ${lora.strength}`)
        : h('label', { 'data-lora': lora.id },
            `${lora.id}`,
            h('input', {
              type: 'range', min: '0', max: '1', step: '0.1',
              value: String(lora.strength),
              onChange: event => actions.setLora(lora.id, event.target.value),
            })))),
    locked ? null : h('button', { type: 'button', 'data-testid': 'sb-add-lora', onClick: actions.addLora }, 'Add LoRA'))
}

function RecipesScreen({ ui, actions }) {
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'recipes' },
    h('h2', null, 'Recipes'),
    ...(ui.recipes || []).map(rec => {
      const locked = Boolean(rec.pinned || rec.readOnly || rec.id === PINNED_ID)
      const loras = rec.engine && Array.isArray(rec.engine.loras) ? rec.engine.loras : []
      return h('div', {
        className: cn('sb-recipe', rec.id === ui.recipeId && 'sb-on'),
        'data-recipe': rec.id,
        'data-pinned': rec.pinned ? 'true' : 'false',
        'data-readonly': locked ? 'true' : 'false',
        'data-testid': rec.id === PINNED_ID ? 'sb-pinned-mix' : `sb-recipe-${rec.id}`,
      },
        h('button', { type: 'button', onClick: () => actions.selectRecipe(rec.id) }, rec.name || rec.id),
        locked ? h(Badge, { label: 'pinned · read-only' }) : null,
        rec.id === PINNED_ID ? h('div', { className: 'sb-loras', 'data-testid': 'sb-pinned-loras' },
          ...loras.map(lora => h('div', { 'data-lora': lora.id }, `${lora.id} ${lora.strength}`))) : null)
    }))
}

function Chips({ ui, actions, group, label }) {
  const list = ui.options && Array.isArray(ui.options[group]) ? ui.options[group] : []
  const value = ui[group] || ''
  const custom = ui.custom && ui.custom.group === group ? ui.custom : null
  const extra = value && value !== LET_HER && !list.includes(value) ? [value] : []
  return h('div', { className: 'sb-group', 'data-testid': `sb-group-${group}`, 'data-value': value },
    h('div', { className: 'sb-group-head' },
      h('span', null, label),
      h('span', { className: 'sb-muted sb-value', 'data-testid': `sb-value-${group}` }, value || 'not set')),
    h('div', { className: 'sb-chips' },
      ...[...list, ...extra].map(item => h('button', {
        type: 'button',
        className: cn('sb-chip', value === item && 'sb-on'),
        'data-chip': item,
        onClick: () => actions.pick(group, item),
      }, item)),
      h('button', {
        type: 'button',
        className: cn('sb-chip sb-chip-her', value === LET_HER && 'sb-on'),
        'data-testid': `sb-her-${group}`,
        onClick: () => actions.letHerPick(group),
      }, 'Let her pick'),
      h('button', {
        type: 'button',
        className: cn('sb-chip sb-chip-custom', custom && 'sb-on'),
        'data-testid': `sb-custom-${group}`,
        onClick: () => actions.openCustom(group),
      }, 'Custom…')),
    ui.options == null && ui.optionsError
      ? h('p', { className: 'sb-muted sb-tiny', 'data-testid': `sb-options-error-${group}` }, `no chips: ${ui.optionsError}`)
      : null,
    custom
      ? h('div', { className: 'sb-custom', 'data-testid': `sb-custom-box-${group}` },
          h('input', {
            value: custom.text,
            placeholder: `new ${label.toLowerCase()}`,
            'data-testid': `sb-custom-input-${group}`,
            onChange: e => actions.typeCustom(e.target.value),
            onKeyDown: e => { if (e.key === 'Enter') { actions.addCustom() } },
          }),
          h('button', { type: 'button', 'data-testid': `sb-custom-add-${group}`, disabled: ui.customBusy, onClick: actions.addCustom }, 'Add'),
          custom.error ? h('span', { className: 'sb-error sb-tiny', 'data-testid': `sb-custom-error-${group}` }, custom.error) : null)
      : null)
}

function Who({ ui, actions }) {
  return h('div', { className: 'sb-group', 'data-testid': 'sb-who-group', 'data-value': whoLine(ui) },
    h('div', { className: 'sb-group-head' },
      h('span', null, 'Who'),
      h('span', { className: 'sb-muted sb-value', 'data-testid': 'sb-value-who' }, whoLine(ui) || 'not set')),
    h('div', { className: 'sb-faces' },
      ...(ui.cast || []).map(member => {
        const on = (ui.whoIds || []).includes(member.id)
        return h('div', {
          className: cn('sb-face', on && 'sb-on'),
          'data-who': member.id,
          'data-face': member.face ? 'yes' : 'no',
          title: member.face ? member.name : `${member.name} — no face yet`,
        },
          (ui.faces || {})[member.id]
            ? h('img', { src: ui.faces[member.id], alt: member.name })
            : h('span', { className: 'sb-face-hole' }, member.face ? 'face not shown' : 'no face'),
          h('span', { className: 'sb-face-name' }, member.name),
          // The tile's own onClick misses at 390: the click lands on the name/hole, not the button.
          // A full-tile control is what the tap actually hits.
          h('button', {
            type: 'button',
            className: 'sb-face-hit',
            'data-testid': 'sb-face-hit',
            'aria-label': member.name,
            onClick: event => {
              event.stopPropagation()
              actions.toggleWho(member.id)
            },
          }))
      }),
      h('button', {
        type: 'button',
        className: cn('sb-chip sb-chip-her', ui.whoLetHer && 'sb-on'),
        'data-testid': 'sb-her-who',
        onClick: () => actions.letHerPick('who'),
      }, 'Let her pick'),
      // The custom case: a name with no face. The box renders only after this chip is tapped (one-touch rule).
      h('button', {
        type: 'button',
        className: cn('sb-chip', (ui.whoNewOpen || ui.who) && 'sb-on'),
        'data-testid': 'sb-who-new',
        onClick: actions.toggleWhoNew,
      }, ui.who ? `Someone new: ${ui.who}` : 'Someone new…')),
    ui.castReason ? h('p', { className: 'sb-muted sb-tiny', 'data-testid': 'sb-cast-reason' }, ui.castReason) : null,
    ui.whoNewOpen
      ? h('label', { className: 'sb-field' }, 'Someone new',
          h('input', { value: ui.who, placeholder: 'name (no face travels with it)', 'data-testid': 'sb-who', onChange: e => actions.setField('who', e.target.value) }))
      : null)
}

function LengthSlider({ ui, actions }) {
  if (ui.kind !== 'video') {
    return null
  }
  const clip = ui.clip
  const list = clip && Array.isArray(clip.durations) ? clip.durations : []
  const index = Math.max(0, list.findIndex(item => item.seconds === ui.seconds))
  const shown = lengthAt(ui)
  return h('div', { className: 'sb-group', 'data-testid': 'sb-length' },
    h('div', { className: 'sb-group-head' },
      h('span', null, 'Length'),
      h('span', { className: 'sb-muted sb-value', 'data-testid': 'sb-value-length' }, lengthLine(ui).replace(/^Length: /, ''))),
    list.length
      ? h('input', {
          type: 'range', min: '0', max: String(list.length - 1), step: '1',
          value: String(index),
          'data-seconds': shown ? String(shown.seconds) : '',
          'data-testid': 'sb-length-slider',
          onChange: e => { const item = list[Number(e.target.value)]; if (item) { actions.setSeconds(item.seconds) } },
        })
      : h('p', { className: 'sb-muted sb-tiny' }, 'The lengths come from the model’s own limits once the quote has run.'))
}

function SceneScreen({ ui, actions }) {
  const frames = frameChoices(ui)
  const heatIndex = HEAT_STOPS.indexOf(ui.heat)
  return h('div', { className: 'sb-screen sb-scroll', 'data-sb-screen': 'parts' },
    h('h2', null, 'Scene'),
    h('div', { className: 'sb-row', 'data-testid': 'sb-kind' },
      ...KINDS.map(kind => h('button', {
        type: 'button',
        className: cn('sb-step', ui.kind === kind.id && 'sb-on'),
        'data-kind': kind.id,
        onClick: () => actions.setKind(kind.id),
      }, kind.label))),
    h(LengthSlider, { ui, actions }),
    h(Who, { ui, actions }),
    ...SCENE_GROUPS.map(group => h(Chips, { ui, actions, group, label: GROUP_LABELS[group] })),
    h('div', { className: 'sb-group', 'data-testid': 'sb-heat', 'data-value': ui.heat || '' },
      h('div', { className: 'sb-group-head' },
        h('span', null, 'Heat'),
        h('span', { className: 'sb-muted sb-value', 'data-testid': 'sb-value-heat' }, ui.heat || 'not set')),
      h('input', {
        type: 'range', min: '0', max: String(HEAT_STOPS.length - 1), step: '1',
        value: String(heatIndex < 0 ? 0 : heatIndex),
        'data-testid': 'sb-heat-slider',
        onChange: e => actions.setHeat(e.target.value),
      }),
      h('div', { className: 'sb-stops' }, ...HEAT_STOPS.map(stop => h('span', { className: cn(ui.heat === stop && 'sb-on') }, stop)))),
    h('div', { className: 'sb-group', 'data-testid': 'sb-frame', 'data-value': ui.frame || '' },
      h('div', { className: 'sb-group-head' },
        h('span', null, 'Frame'),
        h('span', { className: 'sb-muted sb-value', 'data-testid': 'sb-value-frame' }, ui.frame ? (frames.find(f => f.id === ui.frame) || {}).label || ui.frame : 'not set')),
      h('div', { className: 'sb-chips' },
        ...(frames.length ? frames : []).map(choice => h('button', {
          type: 'button',
          className: cn('sb-chip', ui.frame === choice.id && 'sb-on'),
          'data-frame': choice.id,
          onClick: () => actions.setFrame(choice.id),
        }, choice.label)),
        frames.length ? null : h('span', { className: 'sb-muted sb-tiny' }, 'the recipe engine names no sizes'))),
    h('div', { className: 'sb-group', 'data-testid': 'sb-parts-group' },
      h('div', { className: 'sb-group-head' }, h('span', null, 'Parts'), h('span', { className: 'sb-muted sb-value' }, String(ui.parts))),
      h('div', { className: 'sb-parts', 'data-testid': 'sb-parts' },
        ...Array.from({ length: MAX_PARTS }, (_, i) => i + 1).map(n => h('button', {
          type: 'button',
          className: cn('sb-step', ui.parts === n && 'sb-on'),
          'data-parts': String(n),
          onClick: () => actions.setParts(n),
        }, String(n))))),
    h('div', { className: 'sb-actions' },
      h('button', { type: 'button', 'data-testid': 'sb-save-open', onClick: () => actions.openSave(!ui.saveOpen) }, 'Save as recipe…'),
      ui.saveStatus === 'saved' ? h('span', { className: 'sb-muted', 'data-testid': 'sb-save-status' }, 'saved') : null),
    ui.saveOpen
      ? h('div', { className: 'sb-sheet', 'data-testid': 'sb-save-sheet' },
          h('label', { className: 'sb-field' }, 'Name',
            h('input', { value: ui.saveName, 'data-testid': 'sb-save-name', onChange: e => actions.typeSaveName(e.target.value) })),
          h('p', { className: 'sb-muted sb-tiny' }, 'Saves the scene and the engine as a new recipe. His mix stays pinned.'),
          h('div', { className: 'sb-actions' },
            h('button', { type: 'button', 'data-testid': 'sb-save', disabled: ui.saveStatus === 'saving', onClick: actions.saveRecipe }, 'Save'),
            h('button', { type: 'button', onClick: () => actions.openSave(false) }, 'Cancel')),
          ui.saveStatus === 'error' ? h('p', { className: 'sb-error', 'data-testid': 'sb-save-error' }, ui.saveError) : null)
      : null)
}

function NotSetupScreen({ ui, actions }) {
  const girl = ui.girl || 'this'
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'notsetup' },
    h('h2', null, 'Not set up'),
    h('p', { 'data-testid': 'sb-notsetup-line' },
      `the scene-builder backend plugin on the ${girl} profile`),
    ui.setupError ? h('p', { className: 'sb-muted', 'data-testid': 'sb-notsetup-reason' }, ui.setupError) : null,
    h('div', { className: 'sb-row' },
      // One tap files the enable card for Architect (the restart is a locked step); the pane then
      // re-checks every 10 s and switches by itself (STORY S7, Q5 A).
      h('button', {
        type: 'button',
        className: cn('sb-primary', ui.enableStatus === 'filing' && 'sb-busy'),
        'data-testid': 'sb-turn-on',
        disabled: ui.enableStatus === 'filing',
        onClick: actions.turnOn,
      }, `Turn it on for ${girl}`),
      h('button', { type: 'button', className: 'sb-chip', 'data-testid': 'sb-check-again', onClick: actions.checkAgain }, 'Check again')),
    ui.enableStatus === 'filed'
      ? h('p', { className: 'sb-muted sb-tiny', 'data-testid': 'sb-turn-on-status' },
          `Card filed for Architect${ui.enableCard && ui.enableCard.id ? ` (${ui.enableCard.id})` : ''}. Checking again every 10 s; this pane switches on by itself.`)
      : null,
    ui.enableStatus === 'error'
      ? h('p', { className: 'sb-muted sb-tiny', 'data-testid': 'sb-turn-on-status' },
          `Could not file the card: ${ui.enableError}. Still checking every 10 s.`)
      : null)
}

const RESULT_FIELDS = ['model', 'prompt', 'negativePrompt', 'seed', 'size', 'fps', 'duration', 'audio']

function fieldText(value) {
  if (value == null || value === '') {
    return 'not set'
  }
  if (typeof value === 'object') {
    return JSON.stringify(value)
  }
  return String(value)
}

function suffixOf(value) {
  const text = String(value || '')
  const slash = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'))
  const base = slash >= 0 ? text.slice(slash + 1) : text
  const dot = base.lastIndexOf('.')
  return dot >= 0 ? base.slice(dot).toLowerCase() : ''
}

const MEDIA_EXTS = new Set(['.mp4', '.webm', '.mov', '.mkv', '.png', '.jpg', '.jpeg', '.webp'])

function isReceiptOnly(row) {
  return suffixOf(row && row.name) === '.json' || suffixOf(row && row.path) === '.json'
}

function mediaDirective(path) {
  if (typeof path !== 'string' || !path || /[\r\n]/.test(path) || (path.includes('"') && path.includes("'"))) {
    return null
  }
  if (path.includes('"')) {
    return `MEDIA:'${path}'`
  }
  if (/[\s'`]/.test(path)) {
    return `MEDIA:"${path}"`
  }
  return `MEDIA:${path}`
}

function ResultMedia({ row, showMedia }) {
  if (isReceiptOnly(row)) {
    return h('p', { className: 'sb-muted', 'data-testid': 'sb-no-file' }, 'no file yet')
  }
  if (!showMedia) {
    return null
  }
  const path = typeof row.path === 'string' ? row.path : ''
  if (!MEDIA_EXTS.has(suffixOf(path))) {
    return null
  }
  const text = mediaDirective(path)
  if (!text) {
    return null
  }
  return h('div', {
    className: 'sb-result-media',
    'data-testid': 'sb-result-media',
    onClick: event => {
      if (event && event.stopPropagation) {
        event.stopPropagation()
      }
    },
  }, h(MessageTextContent, { text }))
}

function RecipeDetail(recipe) {
  const loras = Array.isArray(recipe.loras) ? recipe.loras : []
  return h('dl', { className: 'sb-recipe-dl', 'data-testid': 'sb-result-recipe' },
    h('dt', null, 'model'),
    h('dd', { 'data-field': 'model' }, fieldText(recipe.model)),
    h('dt', null, 'loras'),
    h('dd', { 'data-field': 'loras', 'data-testid': 'sb-result-loras' },
      ...loras.map((lora, i) => h('div', {
        'data-lora-index': String(i),
        'data-lora': lora.id,
      }, `${lora.id} ${lora.strength}${lora.trigger != null && lora.trigger !== '' ? ` ${lora.trigger}` : ''}`))),
    ...RESULT_FIELDS.filter(key => key !== 'model').flatMap(key => [
      h('dt', null, key),
      h('dd', { 'data-field': key }, fieldText(recipe[key])),
    ]))
}

function ResultRow({ row, open, actions, showMedia }) {
  const missing = Boolean(row.recipeMissing) || !row.recipe
  const recipe = row.recipe
  const loras = recipe && Array.isArray(recipe.loras) ? recipe.loras : []
  const openRow = event => {
    if (event && event.stopPropagation) {
      event.stopPropagation()
    }
    actions.openResult(row.id)
  }
  return h('div', {
    className: 'sb-result',
    'data-testid': 'sb-result-row',
    'data-result': row.id,
    'data-open': open ? 'true' : 'false',
    onClick: () => actions.openResult(row.id),
  },
    h(ResultMedia, { row, showMedia }),
    h('strong', null, row.name),
    h('div', { className: 'sb-pills' },
      h('button', {
        type: 'button',
        className: 'sb-pill',
        'data-testid': 'sb-result-count',
        onClick: openRow,
      }, missing ? 'recipe missing' : `${loras.length} LoRAs`),
      recipe && recipe.audio != null
        ? h('button', {
          type: 'button',
          className: 'sb-pill',
          'data-testid': 'sb-result-audio-pill',
          onClick: openRow,
        }, `audio ${recipe.audio}`)
        : null,
      h('button', {
        type: 'button',
        className: 'sb-pill',
        'data-testid': `sb-refine-${row.id}`,
        onClick: event => {
          if (event && event.stopPropagation) event.stopPropagation()
          actions.openRefine(row.id)
        },
      }, 'Refine')),
    open
      ? (missing
        ? h('p', { className: 'sb-muted', 'data-testid': 'sb-recipe-missing' }, 'recipe missing')
        : RecipeDetail(recipe))
      : null)
}

function ResultsScreen({ ui, actions }) {
  const rows = ui.results || []
  const shown = ui.resultsVisible ?? RESULTS_MEDIA_PAGE
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'results' },
    h('h2', null, 'Results'),
    h('p', { className: 'sb-muted' }, 'Newest first. A count or pill opens the recipe as sent.'),
    rows.length === 0
      ? h('p', { className: 'sb-muted', 'data-testid': 'sb-results-empty' }, 'no results yet')
      : h('div', { className: 'sb-results', 'data-testid': 'sb-results' },
        ...rows.map((row, index) => h(ResultRow, {
          row,
          open: ui.resultId === row.id,
          actions,
          showMedia: index < shown,
        })),
        rows.length > shown
          ? h('button', {
            type: 'button',
            className: 'sb-pill',
            'data-testid': 'sb-results-more',
            onClick: event => {
              if (event && event.stopPropagation) {
                event.stopPropagation()
              }
              actions.showMoreResults()
            },
          }, 'Show more')
          : null))
}

function sendLine(ui) {
  if (ui.sendStatus === 'sending') {
    return 'sending…'
  }
  if (ui.sendStatus === 'sent') {
    return `sent to ${ui.sentTo || ui.girl || 'her'}`
  }
  if (ui.sendStatus === 'error') {
    return `not sent: ${ui.sendError || 'unknown'}`
  }
  return ui.girl ? `Generate types the card into ${ui.girl}’s chat.` : 'Open her chat first.'
}

function SendScreen({ ui, actions }) {
  const rec = currentRecipe(ui)
  const length = lengthLine(ui)
  return h('div', { className: 'sb-screen', 'data-sb-screen': 'send', 'data-sb-flow': '3' },
    h('h2', null, 'Send'),
    h('p', { className: 'sb-muted' }, rec ? rec.name : 'no recipe'),
    h('p', { className: 'sb-muted sb-tiny', 'data-testid': 'sb-send-scene' },
      `${ui.kind === 'picture' ? 'Picture' : 'Video'} · ${ui.parts} part${ui.parts === 1 ? '' : 's'}${whoLine(ui) ? ` · ${whoLine(ui)}` : ''}`),
    length ? h('p', { className: 'sb-muted sb-tiny', 'data-testid': 'sb-send-length' }, length) : null,
    h(SparkBlock, { ui }),
    h('div', { className: 'sb-actions' },
      h(GenerateButton, { ui, onGenerate: actions.generate })),
    h('p', { className: cn('sb-send-status', ui.sendStatus === 'error' && 'sb-error'), 'data-testid': 'sb-send-status', 'data-send': ui.sendStatus }, sendLine(ui)))
}

export function SceneBuilderPane({ actions }) {
  const ui = useValue($ui)
  useEffect(() => {
    if (ui.screen === 'send' && ui.quoteStatus === 'idle') {
      actions.quote()
    }
  }, [ui.screen, ui.quoteStatus, ui.recipeId, ui.parts])
  if (ui.screen === 'choose') {
    return chooserView(h, { choices: ui.choices, onPick: actions.pickCompanion, testLibrary: ui.testLibrary, profile: ui.profile, name: ui.girl, ui: { Button, ListRow } })
  }
  if (ui.screen === 'quiet') {
    return h('p', { 'data-testid': 'sb-quiet-line', children: ui.quietLine })
  }
  const screen = ui.screen
  return h('div', { className: cn('sb', ui.glow && 'sb-glow'), 'data-testid': 'sb-root', 'data-sb-active': screen },
    h('style', null, CSS),
    ui.testLibrary ? h('span', { 'data-testid': 'test-library' }, 'Test library') : null,
    screen === 'notsetup' ? null : h(Nav, { screen, onScreen: actions.setScreen }),
    screen === 'quick' ? h(QuickScreen, { ui, actions }) : null,
    screen === 'rules' ? h(RulesScreen, { ui, act: actions }) : null,
    screen === 'history' ? h(HistoryScreen, { ui, act: actions }) : null,
    screen === 'draft' ? h(DraftScreen, { ui, act: actions }) : null,
    screen === 'finetune' ? h(FineTuneScreen, { ui, actions }) : null,
    screen === 'recipes' ? h(RecipesScreen, { ui, actions }) : null,
    screen === 'parts' ? h(SceneScreen, { ui, actions }) : null,
    screen === 'notsetup' ? h(NotSetupScreen, { ui, actions }) : null,
    screen === 'send' ? h(SendScreen, { ui, actions }) : null,
    screen === 'results' ? h(ResultsScreen, { ui, actions }) : null,
    screen === 'refine' ? h(RefineScreen, { ui, actions }) : null)
}

export function ComposerButton({ actions }) {
  return h('button', {
    type: 'button',
    title: 'Scene builder',
    'data-testid': 'sb-composer',
    onClick: actions.openPane,
  }, 'Scene')
}
