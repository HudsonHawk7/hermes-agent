import { COMPOSER_AREAS, PANES_AREA, host, pluginSettingsHref } from '@hermes/plugin-sdk'
import { h } from './jsx.mjs'
import { ComposerButton, SceneBuilderPane } from './screens.mjs'
import { $ui, HEAT_STOPS, KINDS, LET_HER, MAX_PARTS, PINNED_ID, PLUGIN_ID, RESULTS_MEDIA_PAGE, SCENE_GROUPS, SCREENS, currentRecipe, engineForQuote, engineOf, frameChoices, generateEnabled, mixIsPinned, nearestLength, patch, quoteBody, reasonOf, recipesOf, scenePayload } from './state.mjs'
import { loadStyles, styleActions } from './styles-actions.mjs'
import { refineActions } from './refine-actions.mjs'
import { gatePlugin, openExistingCompanionChat, resolveScope, restProfile, waitForRestProfile } from '../../../desktop_shared/companion-chooser.mjs'

function girlName() {
  const scoped = restProfile(host)
  const named = $ui.get().girlName
  if (scoped && named) return named
  if (scoped) return scoped
  try {
    return host.state.focusedSessionProfile.get() || null
  } catch {
    return null
  }
}

function focusedSessionId() {
  try {
    return host.state.focusedSessionId.get() || null
  } catch {
    return null
  }
}

// Type the card into the focused chat's composer and submit it. Resolves true only when the host took it.
async function submitToComposer(message) {
  const sessionId = focusedSessionId()
  if (!sessionId || !host.composer || typeof host.composer.submit !== 'function') {
    return false
  }
  try {
    return Boolean(await host.composer.submit(sessionId, message))
  } catch {
    return false
  }
}

function restPath(path) {
  return path.startsWith('/') ? path : `/${path}`
}

async function loadRecipes(ctx) {
  const body = await ctx.rest(restPath('/recipes'))
  const recipes = recipesOf(body)
  const hasPinned = recipes.some(row => row && row.id === PINNED_ID)
  const next = {
    setup: 'ok',
    setupError: null,
    recipes,
    recipeId: hasPinned ? PINNED_ID : (recipes[0] && recipes[0].id) || PINNED_ID,
    girl: girlName(),
  }
  if ($ui.get().screen === 'notsetup') {
    next.screen = 'quick'
  }
  patch(next)
}

async function loadSwatches(ctx) {
  try {
    const body = await ctx.rest(restPath('/swatches'))
    const map = body && body.swatches && typeof body.swatches === 'object' ? body.swatches : null
    if (map) {
      const clean = {}
      for (const [key, value] of Object.entries(map)) {
        if (typeof value === 'string' && value.trim()) {
          clean[key] = value.trim()
        }
      }
      patch({ swatches: clean })
    }
  } catch {
    // Slice 3 owns the store. Until it lands, tiles stay "no swatch yet" — never a fake image.
  }
}

async function loadResults(ctx) {
  try {
    const body = await ctx.rest(restPath('/results'))
    const rows = body && Array.isArray(body.results) ? body.results : []
    patch({ results: rows, resultsVisible: RESULTS_MEDIA_PAGE })
  } catch {
    patch({ results: [], resultsVisible: RESULTS_MEDIA_PAGE })
  }
}

// The one-touch chips. A missing catalog is the server's named reason (the file), never an invented list.
async function loadOptions(ctx) {
  try {
    const body = await ctx.rest(restPath('/options'))
    const groups = body && body.groups && typeof body.groups === 'object' ? body.groups : null
    if (!groups) {
      patch({ options: null, optionsError: 'the options catalog came back without groups' })
      return
    }
    const clean = {}
    for (const group of SCENE_GROUPS) {
      clean[group] = Array.isArray(groups[group]) ? groups[group].filter(item => typeof item === 'string' && item.trim()) : []
    }
    patch({ options: clean, optionsError: null })
  } catch (error) {
    patch({ options: null, optionsError: reasonOf(error) })
  }
}

// Who: the roster with each member's lowest-n face. No face is named on the chip, never drawn.
async function loadCast(ctx) {
  try {
    const body = await ctx.rest(restPath('/cast'))
    const cast = body && Array.isArray(body.cast) ? body.cast.filter(member => member && typeof member.id === 'string') : []
    patch({ cast, castReason: body && typeof body.reason === 'string' ? body.reason : null })
  } catch (error) {
    patch({ cast: [], castReason: reasonOf(error) })
  }
}

// The real Desktop door JSON.parses every body, so the face is JSON {media, base64}, not a raw PNG.
function faceDataUrl(body) {
  if (!body || typeof body !== 'object' || typeof body.base64 !== 'string' || !body.base64) {
    return null
  }
  const media = typeof body.media === 'string' && body.media.startsWith('image/') ? body.media : 'image/png'
  return `data:${media};base64,${body.base64}`
}

// The pane document is file://, so an <img src="/api/..."> resolves to file:///C:/api/... and every tile
// reads "face not shown". The face bytes come through the same ctx.rest door as the rest of the pane.
async function loadFaces(ctx) {
  const cast = $ui.get().cast || []
  const faces = { ...($ui.get().faces || {}) }
  await Promise.all(cast.filter(member => member.face && !faces[member.id]).map(async member => {
    try {
      const body = await ctx.rest(restPath(`/cast/${encodeURIComponent(member.id)}/face`))
      const url = faceDataUrl(body)
      if (url) {
        faces[member.id] = url
      }
    } catch {
      faces[member.id] = null
    }
  }))
  patch({ faces })
}

// Probe r1 P2: the length slider was dead until a quote ran. The grid comes from GET /limits for the
// recipe's engine model as soon as the recipe is known, so the slider is live before any quote.
// Never fatal: a failed read puts the reason on the Length line (clip.reason), never a guessed list.
async function loadLimits(ctx) {
  const ui = $ui.get()
  const engine = engineOf(ui)
  const model = engine && typeof engine.model === 'string' ? engine.model : ''
  if (!model) {
    patch({ clip: { reason: 'the recipe names no engine model' } })
    return
  }
  if (ui.clip && ui.clip.model === model && Array.isArray(ui.clip.durations) && ui.clip.durations.length) {
    return // already have this model's grid (from an earlier read or a quote)
  }
  try {
    const body = await ctx.rest(restPath(`/limits?model=${encodeURIComponent(model)}`))
    const list = body && Array.isArray(body.durations) ? body.durations : []
    if (!list.length) {
      patch({ clip: { model, reason: (body && body.reason) || 'the model reported no clip lengths' } })
      return
    }
    const next = { clip: { ...body, model, delivered: null } }
    const picked = $ui.get().seconds
    // The recipe's own length snaps to the nearest length the model delivers, same rule as the quote.
    const nearest = nearestLength(list, typeof picked === 'number' ? picked : Number(engine.seconds))
    if (nearest) {
      next.seconds = nearest.seconds
      next.clip.delivered = nearest
    }
    patch(next)
  } catch (error) {
    patch({ clip: { model, reason: reasonOf(error) } })
  }
}

async function boot(ctx) {
  const gate = await gatePlugin(host, { plugin: PLUGIN_ID, setting: 'scene_builder.recipes_root', label: 'Scene builder' })
  if (!gate.ready) {
    const profile = restProfile(host)
    patch({
      screen: gate.choices.length ? 'choose' : 'quiet',
      choices: gate.choices,
      quietLine: gate.line,
      setup: 'choose',
      setupError: null,
      profile,
      girl: profile,
      girlName: profile,
    })
    return
  }
  const scope = await resolveScope(host, path => ctx.rest(path))
  if (scope && scope.choose) {
    patch({ screen: 'choose', choices: scope.choices, testLibrary: scope.testLibrary, girl: scope.name, girlName: scope.name, profile: scope.profile, setup: 'choose' })
    return
  }
  if (scope) {
    patch({ girl: scope.name, girlName: scope.name, profile: scope.profile, testLibrary: scope.testLibrary })
  } else {
    patch({ girl: girlName() })
  }
  try {
    await loadRecipes(ctx)
    await loadSwatches(ctx)
    await loadResults(ctx)
    await loadOptions(ctx)
    await loadCast(ctx)
    await loadFaces(ctx)
    await loadLimits(ctx)
    await loadStyles(ctx, { patch, restPath, reasonOf })
    // A missing catalog is Not set up (the file is named), not Scene with raw 503 JSON on every row.
    // Faces and the length grid still load, so the reason is the only thing missing.
    if ($ui.get().options == null) {
      patch({ setup: 'missing', setupError: $ui.get().optionsError || 'the options catalog is missing', girl: girlName(), screen: 'notsetup' })
    }
    if (scope && !$ui.get().testLibrary) {
      try {
        const kind = await ctx.rest(restPath('/library-kind'))
        if (kind && kind.fixture) patch({ testLibrary: true })
      } catch {
        // the label is extra; a missing route is not Not set up
      }
    }
  } catch (error) {
    patch({ setup: 'missing', setupError: reasonOf(error), girl: girlName(), screen: 'notsetup' })
  }
}

// Not set up → "Turn it on": re-probe every 10 s until the backend answers, then boot() switches the
// screen by itself (STORY S7 / DESIGN §1e). One timer per pane; cleared on dispose and once set up.
const RECHECK_MS = 10_000
let recheckTimer = null
function stopRecheck() {
  if (recheckTimer) {
    clearInterval(recheckTimer)
    recheckTimer = null
  }
}
function startRecheck(ctx) {
  stopRecheck()
  recheckTimer = setInterval(async () => {
    await boot(ctx)
    if ($ui.get().setup === 'ok') {
      stopRecheck()
    }
  }, RECHECK_MS)
  if (ctx && typeof ctx.onDispose === 'function') {
    ctx.onDispose(stopRecheck)
  }
}

// The enable card for Architect: the profile, the exact install command and the model the focused
// session runs. Filed through the Desktop's own gateway RPC door (host.request), never ctx.rest —
// that namespace is the backend that is missing. The RPC method name is the one the Desktop's own
// Kanban board uses; a rejected call is shown on the screen with the reason, never swallowed.
const ENABLE_CARD_RPC = 'kanban.create'
function enableCardFor(girl, model) {
  const profile = girl || 'the focused profile'
  return {
    title: `Turn on scene-builder for ${profile}`,
    assignee: 'architect',
    body: [
      `The GM tapped "Turn it on for ${profile}" in the Scene Builder pane.`,
      `Install the package on that profile and restart its gateway (locked step, Architect's hands):`,
      `python Tools/hermes-force-media/install.py --destination <hermes-home>/plugins --profile ${profile} --apply`,
      `Model on the focused session: ${model || 'not reported by the Desktop'}.`,
      'The pane re-checks every 10 s and switches to Styles by itself once /recipes answers.',
    ].join('\n'),
  }
}
async function fileEnableCard() {
  if (!host || typeof host.request !== 'function') {
    throw new Error('this Desktop has no gateway RPC door (host.request); file the card by hand')
  }
  let model = null
  try {
    model = host.state && host.state.model && typeof host.state.model.get === 'function' ? host.state.model.get() : null
  } catch {
    model = null
  }
  return host.request(ENABLE_CARD_RPC, enableCardFor(girlName(), model))
}

// A new recipe may run a different model: drop the old grid and picked length, then read the new grid.
function engineChanged(ctx) {
  const ui = $ui.get()
  const engine = engineOf(ui)
  const model = engine && typeof engine.model === 'string' ? engine.model : ''
  if (ui.clip && ui.clip.model === model && Array.isArray(ui.clip.durations)) {
    return
  }
  patch({ clip: null, seconds: null })
  loadLimits(ctx)
}

function resetQuote() {
  patch({ quoteStatus: 'idle', spark: null, quoteError: null })
}

export default {
  id: PLUGIN_ID,
  name: 'Scene builder',
  description: 'Scene pane: styles, recipes, parts, quote, send, results.',
  register(ctx) {
    const actions = {
      pickCompanion: async (profile) => {
        // Open the bot's existing chat, never newChat (it switches the whole app profile). A missing chat or
        // a stuck switch is shown in the pane, never a silent return.
        let opened
        try {
          opened = await openExistingCompanionChat(host, profile)
        } catch (error) {
          patch({ pickError: `Could not open ${profile}'s chat: ${String(error && error.message || error)}` })
          return
        }
        if (!opened) {
          patch({ pickError: `No chat for ${profile} yet. Open ${profile} from the bot roster once, then press the companion again. Nothing was created.` })
          return
        }
        if (!await waitForRestProfile(host, profile)) {
          patch({ pickError: `The chat for ${profile} opened but this window's REST profile never became ${profile}. Open her chat, then try again.` })
          return
        }
        patch({ pickError: null })
        await boot(ctx)
      },
      ...styleActions(ctx, { patch, restPath, reasonOf, getUi: () => $ui.get(), submitToComposer }),
      ...refineActions(ctx, { patch, restPath, reasonOf, getUi: () => $ui.get() }),
      snapshot: () => $ui.get(),
      setScreen: screen => {
        if (!SCREENS.includes(screen)) {
          return
        }
        patch({ screen, glow: screen !== 'notsetup' })
      },
      selectRecipe: recipeId => {
        const rec = ($ui.get().recipes || []).find(row => row && row.id === recipeId)
        if (!rec) {
          return
        }
        patch({ recipeId, lookId: rec.id === PINNED_ID ? 'his-mix' : (rec.lookId || $ui.get().lookId) })
        resetQuote()
        engineChanged(ctx)
      },
      setParts: parts => {
        const n = Number(parts)
        if (!Number.isInteger(n) || n < 1 || n > MAX_PARTS) {
          return
        }
        patch({ parts: n })
        resetQuote()
      },
      setField: (name, value) => {
        if (!['who', 'place', 'outfit', 'action', 'camera', 'light'].includes(name)) {
          return
        }
        patch({ [name]: String(value ?? '') })
      },
      setKind: kind => {
        if (!KINDS.some(item => item.id === kind)) {
          return
        }
        patch({ kind })
        resetQuote()
        if (kind === 'video') {
          loadLimits(ctx)
        }
      },
      // "Someone new…" is the one text box on Who; it only renders after this chip is tapped.
      toggleWhoNew: () => {
        const ui = $ui.get()
        patch({ whoNewOpen: !ui.whoNewOpen })
      },
      setSeconds: seconds => {
        const n = Number(seconds)
        if (!Number.isFinite(n) || n <= 0) {
          return
        }
        patch({ seconds: Math.round(n * 100) / 100 })
        resetQuote()
      },
      // One tap on a chip picks it; the same chip again clears it. "Let her pick" is a value, not a blank.
      pick: (group, label) => {
        if (!SCENE_GROUPS.includes(group)) {
          return
        }
        const text = String(label ?? '').trim()
        const cur = $ui.get()[group]
        patch({ [group]: cur === text ? '' : text, custom: null })
      },
      letHerPick: group => {
        if (group === 'who') {
          patch({ whoLetHer: !$ui.get().whoLetHer })
          return
        }
        if (!SCENE_GROUPS.includes(group)) {
          return
        }
        const cur = $ui.get()[group]
        patch({ [group]: cur === LET_HER ? '' : LET_HER, custom: null })
      },
      toggleWho: id => {
        const ui = $ui.get()
        if (!(ui.cast || []).some(member => member.id === id)) {
          return
        }
        const on = ui.whoIds.includes(id)
        const whoIds = on ? ui.whoIds.filter(item => item !== id) : [...ui.whoIds, id]
        patch({ whoIds, whoLetHer: false, quoteStatus: 'idle', spark: null, quoteError: null })
      },
      // The thumb could not load in this window (the face stays named on the chip, never drawn from elsewhere).
      faceFailed: id => {
        patch({ faceBroken: { ...($ui.get().faceBroken || {}), [id]: true } })
      },
      openCustom: group => {
        if (!SCENE_GROUPS.includes(group)) {
          return
        }
        const cur = $ui.get().custom
        patch({ custom: cur && cur.group === group ? null : { group, text: '', error: null } })
      },
      typeCustom: text => {
        const cur = $ui.get().custom
        if (cur) {
          patch({ custom: { ...cur, text: String(text ?? ''), error: null } })
        }
      },
      // Custom… lands in the catalog through POST /options, so the next tap finds it. Then it is picked.
      addCustom: async () => {
        const ui = $ui.get()
        const cur = ui.custom
        if (!cur || ui.customBusy) {
          return
        }
        const label = String(cur.text || '').replace(/\s+/g, ' ').trim()
        if (!label) {
          patch({ custom: { ...cur, error: 'type something first' } })
          return
        }
        patch({ customBusy: true })
        try {
          const body = await ctx.rest(restPath('/options'), { method: 'POST', body: { group: cur.group, label } })
          const list = body && Array.isArray(body.options) ? body.options : [...(ui.options && ui.options[cur.group] || []), label]
          const picked = body && typeof body.label === 'string' ? body.label : label
          patch({
            options: { ...(ui.options || {}), [cur.group]: list },
            [cur.group]: picked,
            custom: null,
            customBusy: false,
          })
        } catch (error) {
          patch({ customBusy: false, custom: { ...cur, error: reasonOf(error) } })
        }
      },
      setHeat: index => {
        const n = Number(index)
        if (!Number.isInteger(n) || n < 0 || n >= HEAT_STOPS.length) {
          return
        }
        patch({ heat: HEAT_STOPS[n] })
      },
      setFrame: frame => {
        if (!frameChoices($ui.get()).some(choice => choice.id === frame)) {
          return
        }
        patch({ frame: $ui.get().frame === frame ? null : frame })
      },
      openSave: open => {
        patch({ saveOpen: Boolean(open), saveStatus: 'idle', saveError: null })
      },
      typeSaveName: text => {
        patch({ saveName: String(text ?? '') })
      },
      // Save = a new recipe (scene + engine) under its own id. The pinned mix is never overwritten.
      saveRecipe: async () => {
        const ui = $ui.get()
        const engine = engineOf(ui)
        const name = String(ui.saveName || '').trim()
        if (!name) {
          patch({ saveStatus: 'error', saveError: 'give it a name' })
          return
        }
        if (!engine) {
          patch({ saveStatus: 'error', saveError: 'pick a recipe first' })
          return
        }
        const id = `${name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'scene'}-${Date.now().toString(36)}`
        patch({ saveStatus: 'saving', saveError: null })
        try {
          const body = await ctx.rest(restPath('/recipes'), {
            method: 'POST',
            body: { id, name, kind: ui.kind, lookId: ui.lookId, engine: engineForQuote(ui), scene: scenePayload(ui), savedBy: 'scene-builder' },
          })
          const saved = body && body.id ? body : { id, name, kind: ui.kind, lookId: ui.lookId, engine }
          patch({ recipes: [...(ui.recipes || []), saved], recipeId: saved.id, saveStatus: 'saved', saveOpen: false, saveName: '' })
        } catch (error) {
          patch({ saveStatus: 'error', saveError: reasonOf(error) })
        }
      },
      setLora: (id, strength) => {
        if (mixIsPinned($ui.get())) {
          return
        }
        const ui = $ui.get()
        const rec = currentRecipe(ui)
        if (!rec || !rec.engine) {
          return
        }
        const loras = (rec.engine.loras || []).map(lora => lora.id === id
          ? { ...lora, strength: Number(strength) }
          : lora)
        const recipes = ui.recipes.map(row => row.id === rec.id
          ? { ...row, engine: { ...row.engine, loras } }
          : row)
        patch({ recipes })
        resetQuote()
      },
      addLora: () => {
        if (mixIsPinned($ui.get())) {
          return
        }
      },
      checkAgain: () => boot(ctx),
      stopRecheck,
      turnOn: async () => {
        patch({ enableStatus: 'filing', enableError: null, enableCard: null })
        try {
          const card = await fileEnableCard()
          patch({ enableStatus: 'filed', enableCard: card && typeof card === 'object' ? card : { id: String(card || '') } })
        } catch (error) {
          patch({ enableStatus: 'error', enableError: reasonOf(error) })
        }
        startRecheck(ctx)
      },
      openResult: id => {
        const cur = $ui.get().resultId
        patch({ resultId: cur === id ? null : id })
      },
      showMoreResults: () => {
        const shown = $ui.get().resultsVisible ?? RESULTS_MEDIA_PAGE
        patch({ resultsVisible: shown + RESULTS_MEDIA_PAGE })
      },
      openPane: () => {
        patch({ glow: true, screen: $ui.get().setup === 'missing' ? 'notsetup' : 'quick' })
      },
      settings: () => host.navigate(pluginSettingsHref(PLUGIN_ID)),
      quote: async () => {
        const ui = $ui.get()
        const engine = engineForQuote(ui)
        if (!engine) {
          patch({ quoteStatus: 'error', quoteError: 'pick a recipe first', spark: null })
          return
        }
        patch({ quoteStatus: 'loading', spark: null, quoteError: null })
        try {
          const body = await ctx.rest(restPath('/quote'), {
            method: 'POST',
            body: quoteBody(ui, recKind(ui)),
          })
          // The quote's clip wins when it has one (it carries the delivered frames); a quote without one
          // keeps the grid GET /limits already gave the slider.
          const clip = body && body.clip && typeof body.clip === 'object' ? { model: engine.model, ...body.clip } : $ui.get().clip
          const next = { quoteStatus: 'ok', spark: body && body.spark ? body.spark : body, quoteError: null, clip }
          const list = clip && Array.isArray(clip.durations) ? clip.durations : []
          const picked = $ui.get().seconds
          if (list.length && typeof picked !== 'number') {
            // First quote: the recipe's own length is snapped to the nearest length the model delivers.
            const nearest = nearestLength(list, Number(engine.seconds))
            if (nearest) {
              next.seconds = nearest.seconds
              next.clip = { ...clip, delivered: nearest }
            }
          } else if (list.length && !clip.delivered) {
            next.clip = { ...clip, delivered: list.find(item => item.seconds === picked) || null }
          }
          patch(next)
        } catch (error) {
          patch({ quoteStatus: 'error', spark: null, quoteError: reasonOf(error) })
        }
      },
      generate: async () => {
        const ui = $ui.get()
        if (!generateEnabled(ui)) {
          return
        }
        const girl = girlName() || ui.girl
        if (!girl) {
          patch({ sendStatus: 'error', sendError: 'no focused profile', sentTo: null })
          return
        }
        patch({ sendStatus: 'sending', sendError: null, sentTo: null })
        let sent
        try {
          sent = await ctx.rest(restPath('/send'), {
            method: 'POST',
            body: {
              // The same pricing body the quote posted (engine, parts, kind, refs, frame): Send must
              // never price a card differently from the number the pane just showed.
              ...quoteBody(ui, recKind(ui)),
              sendTo: girl,
              focusedProfile: girl,
              ...scenePayload(ui),
              lookId: ui.lookId,
            },
          })
        } catch (error) {
          patch({ sendStatus: 'error', sendError: reasonOf(error), sentTo: null })
          return
        }
        const message = sent && typeof sent.message === 'string' ? sent.message : ''
        if (!message) {
          patch({ sendStatus: 'error', sendError: 'the card came back without a message', sentTo: null })
          return
        }
        // The chat must not have moved while the card was being made; then type it into her composer.
        const now = girlName()
        if (now && now !== girl) {
          patch({ sendStatus: 'error', sendError: `the chat changed to ${now} while the card was being made; open ${girl}’s chat and send again`, sentTo: null })
          return
        }
        const delivered = await submitToComposer(message)
        if (!delivered) {
          patch({ sendStatus: 'error', sendError: `the card is ready but ${girl}’s chat has no open composer; open her chat and send again`, sentTo: null })
          return
        }
        patch({ sendStatus: 'sent', sendError: null, sentTo: girl })
        await loadResults(ctx)
      },
    }

    ctx.registerMany([
      {
        id: PLUGIN_ID,
        area: PANES_AREA,
        title: 'Scene builder',
        data: {
          placement: 'right',
          collapsible: true,
          dock: { pane: 'workspace', pos: 'right' },
          width: '320px',
          minWidth: '260px',
        },
        render: () => h(SceneBuilderPane, { actions }),
      },
      {
        id: PLUGIN_ID,
        area: COMPOSER_AREAS.actions,
        order: 20,
        render: () => h(ComposerButton, { actions }),
      },
    ])

    boot(ctx)
  },
}

function recKind(ui) {
  const rec = currentRecipe(ui)
  return (rec && rec.kind) || 'video'
}
