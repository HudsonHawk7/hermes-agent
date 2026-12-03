import { atom } from '@hermes/plugin-sdk'

export const PLUGIN_ID = 'scene-builder'
export const PINNED_ID = 'judsons-h3-mix'
export const SCREENS = ['quick', 'rules', 'history', 'draft', 'finetune', 'recipes', 'parts', 'send', 'results', 'refine', 'notsetup']
export const LET_HER = 'let her pick'
export const SCENE_GROUPS = ['place', 'outfit', 'action', 'camera', 'light', 'mood']
export const KINDS = [
  { id: 'picture', label: 'Picture' },
  { id: 'video', label: 'Video' },
  { id: 'animate', label: 'Animate a picture' },
]
export const HEAT_STOPS = ['tame', 'warm', 'spicy', 'x']
export const MAX_PARTS = 12
export const RESULTS_MEDIA_PAGE = 10

export function initialState(girl = null) {
  return {
    screen: 'quick',
    setup: 'unknown',
    setupError: null,
    girl,
    lookId: 'his-mix',
    styles: [],
    stylesError: null,
    activeStyle: null,
    styleOff: null,
    styleId: null,
    styleDetail: null,
    styleEdit: null,
    styleSaveError: null,
    styleCustom: null,
    styleDraft: null,
    newStyleNote: null,
    recipes: [],
    recipeId: PINNED_ID,
    swatches: {},
    parts: 1,
    kind: 'video',
    seconds: null,
    clip: null,
    who: '',
    whoIds: [],
    whoLetHer: false,
    whoNewOpen: false, // the "Someone new…" chip opens the only text box on Who (one-touch rule)
    enableStatus: 'idle', // Not set up → Turn it on: idle | filing | filed | error
    enableError: null,
    enableCard: null,
    cast: [],
    castReason: null,
    place: '',
    outfit: '',
    action: '',
    camera: '',
    light: '',
    heat: null,
    frame: null,
    options: null,
    optionsError: null,
    custom: null,
    customBusy: false,
    saveOpen: false,
    saveName: '',
    saveStatus: 'idle',
    saveError: null,
    quoteStatus: 'idle',
    spark: null,
    quoteError: null,
    sendStatus: 'idle',
    sendError: null,
    sentTo: null,
    results: [],
    resultsVisible: RESULTS_MEDIA_PAGE,
    resultId: null,
    refineId: null,
    refineChips: {},
    refineTyped: '',
    refineChipGroup: 'mood',
    refineQuote: null,
    refineDraft: null,
    refineReceipt: null,
    refineError: null,
    glow: false,
  }
}

export const $ui = atom(initialState())

export function patch(partial) {
  $ui.set({ ...$ui.get(), ...partial })
}

export function recipesOf(body) {
  if (Array.isArray(body)) {
    return body
  }
  if (body && Array.isArray(body.recipes)) {
    return body.recipes
  }
  return []
}

export function currentRecipe(ui) {
  return (ui.recipes || []).find(row => row && row.id === ui.recipeId) || null
}

export function engineOf(ui) {
  const rec = currentRecipe(ui)
  return rec && rec.engine && typeof rec.engine === 'object' ? rec.engine : null
}

export function mixIsPinned(ui) {
  const rec = currentRecipe(ui)
  if (!rec) {
    return ui.recipeId === PINNED_ID
  }
  return Boolean(rec.pinned || rec.readOnly || rec.id === PINNED_ID)
}

export function generateEnabled(ui) {
  // Card: price not known yet holds Send. A quote that names a reason and no number is not a price.
  const spark = ui.spark || {}
  return ui.quoteStatus === 'ok' && spark.perPart != null && spark.total != null
}

export function engineForQuote(ui) {
  const engine = engineOf(ui)
  if (!engine) {
    return null
  }
  if (ui.kind === 'video') {
    const picked = lengthAt(ui)
    if (picked) {
      return { ...engine, seconds: picked.seconds, clipSeconds: picked.seconds, frames: picked.frames }
    }
    if (typeof ui.seconds === 'number') {
      return { ...engine, seconds: ui.seconds, clipSeconds: ui.seconds }
    }
  }
  return engine
}

export function frameChoices(ui) {
  const engine = engineOf(ui)
  const size = engine && engine.size && typeof engine.size === 'object' ? engine.size : {}
  return ['portrait', 'landscape']
    .filter(key => Array.isArray(size[key]) && size[key].length === 2)
    .map(key => ({ id: key, label: `${key} ${size[key][0]}×${size[key][1]}` }))
}

export function castMember(ui, id) {
  return (ui.cast || []).find(member => member && member.id === id) || null
}

export function whoLine(ui) {
  if (ui.whoLetHer) {
    return LET_HER
  }
  const names = (ui.whoIds || []).map(id => {
    const member = castMember(ui, id)
    if (!member) {
      return id
    }
    return member.face ? member.name : `${member.name} (no face yet)`
  })
  const guest = String(ui.who || '').trim()
  if (guest) {
    names.push(names.length ? `${guest} (someone new)` : guest)
  }
  return names.join(' + ')
}

export function nearestLength(durations, seconds) {
  const list = Array.isArray(durations) ? durations : []
  if (!list.length) {
    return null
  }
  const want = typeof seconds === 'number' ? seconds : list[0].seconds
  return list.reduce((best, item) => (Math.abs(item.seconds - want) < Math.abs(best.seconds - want) ? item : best), list[0])
}

// The words a failed call shows on screen. The Electron door wraps the server's answer as
// "Error invoking remote method 'hermes:api': Error: 503: {"error":"…","field":"…"}"; the pane shows
// only the server's own `error` line (Critiquo FAIL on PR 228 @ c84d779: Not set up printed that blob).
export function reasonOf(error) {
  let text = String(error && error.message != null ? error.message : (error == null ? '' : error)).trim()
  text = text.replace(/^Error invoking remote method '[^']*':\s*/i, '')
  text = text.replace(/^(?:Error:\s*)+/i, '').replace(/^\d{3}:\s*/, '')
  const brace = text.indexOf('{')
  if (brace >= 0) {
    try {
      const parsed = JSON.parse(text.slice(brace))
      if (parsed && typeof parsed.error === 'string' && parsed.error.trim()) {
        return parsed.error.trim()
      }
    } catch {
      // not JSON: the text itself is the reason
    }
  }
  return text || 'the backend did not answer'
}

// The one body both POST /quote and POST /send carry for pricing. Quote reads only `refs`, so Send
// must post the same refs the quote did or an i2v card the pane already priced is typed into her
// chat as "spark: unknown (no estimate)" (JocastaNu FAIL on PR 228 @ c84d779).
export function quoteBody(ui, recKind) {
  return {
    engine: engineForQuote(ui),
    parts: ui.parts,
    kind: ui.kind || recKind || 'video',
    refs: ui.whoIds || [],
    frame: ui.frame,
  }
}

export function scenePayload(ui) {
  return {
    who: whoLine(ui),
    whoIds: ui.whoIds || [],
    place: ui.place,
    action: ui.action,
    wardrobe: ui.outfit,
    camera: ui.camera,
    light: ui.light,
    heat: ui.heat,
    frame: ui.frame,
    seconds: ui.kind === 'video' ? (lengthAt(ui) || {}).seconds ?? ui.seconds : null,
  }
}

export function lengthLine(ui) {
  if (ui.kind !== 'video') {
    return null
  }
  const clip = ui.clip
  if (!clip || !Array.isArray(clip.durations)) {
    return clip && clip.reason ? `Length: ${clip.reason}` : 'Length: waiting for the model’s limits'
  }
  const picked = lengthAt(ui)
  if (!picked) {
    return `Length: ${ui.seconds == null ? 'not picked' : `${ui.seconds} s is not a length this model delivers`}`
  }
  return `Length: ${picked.seconds} s (${picked.frames} frames at ${clip.fps} fps)`
}

export function lengthAt(ui) {
  const list = ui.clip && Array.isArray(ui.clip.durations) ? ui.clip.durations : []
  if (!list.length) {
    return null
  }
  const index = list.findIndex(item => item.seconds === ui.seconds)
  return index < 0 ? list[0] : list[index]
}

export function sparkLine(ui) {
  if (ui.quoteStatus === 'idle') {
    return 'Spark: waiting for quote'
  }
  if (ui.quoteStatus === 'loading') {
    return 'Spark: quoting…'
  }
  if (ui.quoteStatus === 'error') {
    return `Spark: ${ui.quoteError || 'quote failed'}`
  }
  const spark = ui.spark || {}
  const unit = spark.unit || 'Spark'
  if (spark.coveredByPlan) {
    return 'Spark: covered by plan'
  }
  if (spark.perPart == null || spark.total == null) {
    return `Spark: no estimate${spark.reason ? ` (${spark.reason})` : ''}`
  }
  const source = spark.source === 'measured' ? 'measured' : (spark.source ? 'CLI estimate' : null)
  return `${spark.perPart} ${unit} each · ${spark.total} total${source ? ` · ${source}` : ''}`
}
