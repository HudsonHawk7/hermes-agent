// Built by build.mjs from src/ — do not edit; edit src/*.mjs and rebuild.
import { jsx, jsxs } from 'react/jsx-runtime'
import { Badge, Button, COMPOSER_AREAS, ListRow, MessageTextContent, PANES_AREA, atom, cn, host, pluginSettingsHref, useValue } from '@hermes/plugin-sdk'
import { useEffect } from 'react'

// ---- companion-chooser.mjs ----
// Shared by the call pane and the scene builder pane. A companion is a profile whose config sets an explicit
// companion.slug. Nothing else makes one: a bare avatar_map.library_dir is an agent or test setting. Names come from
// that config.
// REST scope is the focused chat's owner, the same profile the host's plugin REST door and the voice gate follow.
// host.state.profile is the gateway's home profile and is never the scope (GM 12/1: a companion's chat on a secondary
// route showed the home profile's name).

function restProfile(host) {
  try {
    const owner = host && host.state && host.state.focusedSessionOwner && host.state.focusedSessionOwner.get()
    return (owner && owner.profile) || null
  } catch {
    return null
  }
}

// The pane's profile is the focused owner. The focused session profile is the only fallback; the gateway home is never read.
function scopedProfile(host) {
  const owner = restProfile(host)
  if (owner) return owner
  try {
    const focused = host && host.state && host.state.focusedSessionProfile && host.state.focusedSessionProfile.get()
    return focused || null
  } catch {
    return null
  }
}

// newChat starts the gateway swap and returns before the profile atom moves.
// The name and the library must wait for that atom, or they come from two profiles.
function waitForRestProfile(host, profile, ms = 8000) {
  const atom = host && host.state && host.state.focusedSessionOwner
  if (!atom || typeof atom.get !== 'function') return Promise.resolve(false)
  const current = () => { const owner = atom.get(); return owner && owner.profile }
  if (current() === profile) return Promise.resolve(true)
  const listen = atom.subscribe || atom.listen
  if (typeof listen !== 'function') return Promise.resolve(false)
  return new Promise(resolve => {
    let off = () => {}
    const timer = setTimeout(() => { off(); resolve(false) }, ms)
    off = listen.call(atom, owner => {
      if (owner && owner.profile === profile) {
        clearTimeout(timer)
        off()
        resolve(true)
      }
    })
  })
}

const CANONICAL_CHAT_TITLE = 'Bot Chat'
// The roster's per-attempt budget for a Bot Mode open (sdk BOT_CHAT_SESSION_HYDRATION_TIMEOUT_MS): a cold bot
// backend has to start and paint durable history.
const BOT_CHAT_HYDRATION_MS = 60_000

// The registry row: the lineage root is titled Bot Chat (exact-lookup gateways report root_title; windowed
// listings only title).
function isCanonicalChat(row) {
  if (!row || !row.id) return false
  const rootTitle = String(row.root_title || '').trim()
  const title = String(row.title || '').trim()
  return rootTitle === CANONICAL_CHAT_TITLE || (!rootTitle && title === CANONICAL_CHAT_TITLE)
}

// Her ONE forever chat, found the way the Bots roster finds it: `session.list` on her profile with include_hidden
// (a bot's canonical chat is born hidden, so the visible listing never shows it) and the exact title. A gateway
// that ignores the title filter answers with its recency window, so only a row titled Bot Chat counts. A failed
// listing is an error for the caller to say, never "she has no chat" (the roster fails closed the same way).
// Only her Bot Chat is her chat: another session opened under her owner key would wear the Bot Chat tab without
// being it. Null = no Bot Chat (or a host without the RPC door); the caller says so and opens nothing.
async function findCompanionChat(host, profile) {
  if (typeof host.request !== 'function') return null
  let listed
  try {
    listed = await host.request('session.list', { profile, title: CANONICAL_CHAT_TITLE, limit: 50, include_hidden: true })
  } catch (error) {
    throw new Error(`could not list ${profile}'s chats: ${String(error && error.message || error)}`)
  }
  const rows = listed && Array.isArray(listed.sessions) ? listed.sessions : []
  return rows.find(isCanonicalChat) || null
}

function readAtom(atom) {
  try {
    return atom && typeof atom.get === 'function' ? atom.get() : null
  } catch {
    return null
  }
}

// The Bots roster's workspace owner key for her row: `bot:<connection>::<profile>` for a registry (source-scoped)
// row, which is every row on a v2 Desktop, and the legacy `bot:<profile>` when the window reports no connection.
// She is reached over the same connection as the chat on screen (her REST and voice go there too).
function companionOwnerKey(host, profile) {
  const state = host && host.state
  const owner = readAtom(state && state.focusedSessionOwner)
  const connectionId = (owner && owner.connectionId) || readAtom(state && state.connectionId) || null
  return connectionId ? `bot:${connectionId}::${profile}` : `bot:${profile}`
}

// Opens her EXISTING chat the way a roster row click does: a Bot Mode open under her owner key, so the host dials
// HER gateway for the session, keeps the window's chrome on the launch profile, and the tab is her Bot Chat. It
// never creates a chat and never calls newChat (which switches the whole app's profile). Returns the opened
// session id, or false when she has none; a refused open rejects, and the pane says why.
export async function openExistingCompanionChat(host, profile) {
  if (!host || !profile || typeof host.openSession !== 'function') return false
  const found = await findCompanionChat(host, profile)
  if (!found) return false
  const id = String(found.resolved_id || found.id)
  await host.openSession(id, {
    profile,
    intent: 'in-place',
    awaitHydration: true,
    forceResume: true,
    hydrationTimeoutMs: BOT_CHAT_HYDRATION_MS,
    keepAllProfilesScope: true,
    retryHydrationTimeoutOnce: true,
    workspaceMode: 'bots',
    workspaceOwnerKey: companionOwnerKey(host, profile),
    tabTitle: CANONICAL_CHAT_TITLE,
  })
  return id
}

function needsChooser(config) {
  if (!config || typeof config !== 'object') {
    return true
  }
  const companion = config.companion
  return !(companion && typeof companion.slug === 'string' && companion.slug.trim())
}

function displayName(config, profile) {
  const companion = config && config.companion
  if (companion && typeof companion.slug === 'string' && companion.slug.trim()) {
    return companion.slug.trim()
  }
  return profile
}

function isFixturePath(dir) {
  return /(?:^|[\/])tests[\/]fixtures(?:[\/]|$)/i.test(String(dir || ''))
}

function companionChoices(rows) {
  return rows
    .filter(row => row && row.config && !needsChooser(row.config))
    .map(row => ({ profile: row.profile, name: displayName(row.config, row.profile) }))
}

// The chooser is built from the SDK's own Button and ListRow (passed in as `ui`), like the rest of the pane, and sits
// in the tile's own frame (same margin and type as the tile) so the pane does not change scale between its states.
// It says whose chat this is first, so a single row reads as a choice and not as a confirmation. Each row shows the
// companion name, and the profile under it so two profiles that share a companion slug can be told apart.
function chooserView(jsx, { choices, onPick, testLibrary, profile, ui }) {
  const { Button, ListRow } = ui || {}
  const rows = (choices || []).map(choice => {
    const label = choice.name || choice.profile
    const pick = () => onPick(choice.profile)
    const row = ListRow
      ? jsx(ListRow, {
        title: label,
        hint: choice.profile,
        action: Button ? jsx(Button, { size: 'sm', variant: 'outline', onClick: pick, children: 'Use this' }) : null,
        'data-testid': 'companion-choice',
        'data-profile': choice.profile,
      })
      : jsx('div', { 'data-testid': 'companion-choice', 'data-profile': choice.profile, children: label })
    return row
  })
  return jsx('div', {
    'data-testid': 'companion-chooser',
    'data-profile': profile || '',
    className: 'm-2.5 flex flex-col gap-2 text-xs text-(--ui-text-secondary)',
    children: [
      testLibrary ? jsx('span', { 'data-testid': 'test-library', children: 'Test library' }) : null,
      jsx('p', { 'data-testid': 'companion-chooser-owner', className: 'text-foreground', children: profile
        ? `This is ${profile}'s chat. It has no companion to show here.`
        : 'This chat has no companion to show here.' }),
      jsx('p', { className: 'text-foreground', children: 'Pick who this pane is for.' }),
      ...rows,
    ],
  })
}

function resolveScope(host, rest) {
  return readScope(host, rest)
}

function readSetting(config, dotted) {
  let cur = config
  for (const part of String(dotted || '').split('.')) {
    if (!cur || typeof cur !== 'object') return ''
    cur = cur[part]
  }
  return typeof cur === 'string' ? cur.trim() : ''
}

function pluginEnabled(listed, plugin) {
  const plugins = listed && Array.isArray(listed.plugins) ? listed.plugins : []
  return plugins.some(row => row && (row.key === plugin || row.name === plugin) && row.status === 'enabled')
}

const DISPLAY_KEY = 'companion.slug'

function directValue(answer) {
  if (typeof answer === 'string') return answer.trim()
  if (!answer || typeof answer !== 'object' || answer.error) return null
  if (!Object.prototype.hasOwnProperty.call(answer, 'value')) return null
  if (answer.value == null) return ''
  return typeof answer.value === 'string' ? answer.value.trim() : String(answer.value).trim()
}

function nest(config, key, value) {
  if (!key || !value) return
  const parts = String(key).split('.')
  let cur = config
  for (let i = 0; i < parts.length - 1; i++) {
    const part = parts[i]
    if (!cur[part] || typeof cur[part] !== 'object') cur[part] = {}
    cur = cur[part]
  }
  cur[parts[parts.length - 1]] = value
}

// config.get 'full' is a projection with no plugin block. The installed gateway
// also refuses a dotted key. An answered empty value stays empty. Only a refusal
// falls back to the raw profile config, which is not that projection.
async function readRaw(profile, key) {
  const desktop = globalThis.hermesDesktop
  if (!desktop || typeof desktop.api !== 'function') return ''
  try {
    const body = await desktop.api({ path: '/api/config', profile, priority: 'foreground' })
    return readSetting(body, key)
  } catch {
    return ''
  }
}

async function readExact(host, profile, key) {
  let answer
  try {
    answer = await host.request('config.get', { key, profile })
  } catch {
    return readRaw(profile, key)
  }
  if (answer && answer.error) return readRaw(profile, key)
  const direct = directValue(answer)
  if (direct !== null) return direct
  if (answer && answer.config && typeof answer.config === 'object') return readSetting(answer.config, key)
  return ''
}

// Ask the Desktop host. A missing plugin is a normal state, not a 404 from the plugin API.
export async function pluginReady(host, spec) {
  const profile = (spec && spec.profile) || scopedProfile(host)
  const plugin = spec && spec.plugin
  const setting = spec && spec.setting
  if (!profile || !plugin || !setting || !host || typeof host.request !== 'function') {
    return { ready: false, profile: profile || null, config: {} }
  }
  try {
    const listed = await host.request('plugins.manage', { action: 'list', profile })
    if (!pluginEnabled(listed, plugin)) return { ready: false, profile, config: {} }
    const settingValue = await readExact(host, profile, setting)
    const slug = await readExact(host, profile, DISPLAY_KEY)
    const config = {}
    nest(config, DISPLAY_KEY, slug)
    nest(config, setting, settingValue)
    return { ready: Boolean(settingValue), profile, config }
  } catch {
    return { ready: false, profile, config: {} }
  }
}

export async function companionsReady(host, spec) {
  if (!host || !host.profiles || typeof host.profiles.list !== 'function') return []
  let listed
  try {
    listed = await host.profiles.list()
  } catch {
    return []
  }
  const choices = []
  for (const row of (listed && listed.profiles) || []) {
    const name = typeof row === 'string' ? row : row && (row.name || row.profile)
    if (!name) continue
    const setup = await pluginReady(host, { plugin: spec.plugin, setting: spec.setting, profile: name })
    if (!setup.ready) continue
    choices.push({ profile: name, name: displayName(setup.config, name) })
  }
  return choices
}

function notReadyLine(label, choices) {
  const names = (choices || []).map(choice => choice && choice.name).filter(Boolean)
  if (names.length) return `${label} is on ${names.join(', ')}.`
  return `${label} is not set up on this profile.`
}

export async function gatePlugin(host, spec) {
  const setup = await pluginReady(host, spec)
  if (setup.ready) return { ready: true, choices: [], line: '' }
  const choices = await companionsReady(host, spec)
  return { ready: false, choices, line: notReadyLine(spec && spec.label, choices) }
}

function scopeFromRoster(roster, profile) {
  const rows = Object.entries(roster || {}).map(([name, config]) => ({ profile: name, config: config || {} }))
  const mine = rows.find(row => row.profile === profile)
  const config = mine ? mine.config : {}
  const avatar = config.avatar_map || {}
  const dir = typeof avatar.library_dir === 'string' ? avatar.library_dir : ''
  return {
    profile,
    name: displayName(config, profile),
    choose: needsChooser(config),
    choices: companionChoices(rows),
    testLibrary: isFixturePath(dir),
  }
}

// The roster comes from GET /companions. That route reads each profile config on disk.
// host.profiles.list() does not carry companion config, and host.requestProfile is a gateway call.
async function readScope(host, rest) {
  const profile = restProfile(host)
  if (!profile || typeof rest !== 'function') return null
  let scope
  try {
    scope = await rest('/companions')
  } catch {
    return null
  }
  if (!scope || scope.profile !== profile || !Array.isArray(scope.choices)) return null
  return scope
}

// ---- jsx.mjs ----
// jsx children live in props (Holocron #5056). Never pass children as jsx()'s third argument.

function h(type, props, ...kids) {
  const p = props ? { ...props } : {}
  if (kids.length === 1) {
    p.children = kids[0]
  } else if (kids.length > 1) {
    p.children = kids
  }
  return (Array.isArray(p.children) ? jsxs : jsx)(type, p)
}

// ---- state.mjs ----
const PLUGIN_ID = 'scene-builder'
const PINNED_ID = 'judsons-h3-mix'
const SCREENS = ['quick', 'rules', 'history', 'draft', 'finetune', 'recipes', 'parts', 'send', 'results', 'refine', 'notsetup']
const LET_HER = 'let her pick'
const SCENE_GROUPS = ['place', 'outfit', 'action', 'camera', 'light', 'mood']
const KINDS = [
  { id: 'picture', label: 'Picture' },
  { id: 'video', label: 'Video' },
  { id: 'animate', label: 'Animate a picture' },
]
const HEAT_STOPS = ['tame', 'warm', 'spicy', 'x']
const MAX_PARTS = 12
const RESULTS_MEDIA_PAGE = 10

function initialState(girl = null) {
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

const $ui = atom(initialState())

function patch(partial) {
  $ui.set({ ...$ui.get(), ...partial })
}

function recipesOf(body) {
  if (Array.isArray(body)) {
    return body
  }
  if (body && Array.isArray(body.recipes)) {
    return body.recipes
  }
  return []
}

function currentRecipe(ui) {
  return (ui.recipes || []).find(row => row && row.id === ui.recipeId) || null
}

function engineOf(ui) {
  const rec = currentRecipe(ui)
  return rec && rec.engine && typeof rec.engine === 'object' ? rec.engine : null
}

function mixIsPinned(ui) {
  const rec = currentRecipe(ui)
  if (!rec) {
    return ui.recipeId === PINNED_ID
  }
  return Boolean(rec.pinned || rec.readOnly || rec.id === PINNED_ID)
}

function generateEnabled(ui) {
  // Card: price not known yet holds Send. A quote that names a reason and no number is not a price.
  const spark = ui.spark || {}
  return ui.quoteStatus === 'ok' && spark.perPart != null && spark.total != null
}

function engineForQuote(ui) {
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

function frameChoices(ui) {
  const engine = engineOf(ui)
  const size = engine && engine.size && typeof engine.size === 'object' ? engine.size : {}
  return ['portrait', 'landscape']
    .filter(key => Array.isArray(size[key]) && size[key].length === 2)
    .map(key => ({ id: key, label: `${key} ${size[key][0]}×${size[key][1]}` }))
}

function castMember(ui, id) {
  return (ui.cast || []).find(member => member && member.id === id) || null
}

function whoLine(ui) {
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

function nearestLength(durations, seconds) {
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
function reasonOf(error) {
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
function quoteBody(ui, recKind) {
  return {
    engine: engineForQuote(ui),
    parts: ui.parts,
    kind: ui.kind || recKind || 'video',
    refs: ui.whoIds || [],
    frame: ui.frame,
  }
}

function scenePayload(ui) {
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

function lengthLine(ui) {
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

function lengthAt(ui) {
  const list = ui.clip && Array.isArray(ui.clip.durations) ? ui.clip.durations : []
  if (!list.length) {
    return null
  }
  const index = list.findIndex(item => item.seconds === ui.seconds)
  return index < 0 ? list[0] : list[index]
}

function sparkLine(ui) {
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

// ---- styles-screens.mjs ----
const STYLES_CSS = `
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

function StyleTiles(ui, act) {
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

function RulesScreen({ ui, act }) {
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

function HistoryScreen({ ui, act }) {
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

function DraftScreen({ ui, act }) {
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

// ---- refine-screens.mjs ----
const REFINE_GROUPS = [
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

function RefineScreen({ ui, actions }) {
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

// ---- screens.mjs ----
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

function SceneBuilderPane({ actions }) {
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

function ComposerButton({ actions }) {
  return h('button', {
    type: 'button',
    title: 'Scene builder',
    'data-testid': 'sb-composer',
    onClick: actions.openPane,
  }, 'Scene')
}

// ---- styles-actions.mjs ----
function linesOf(edit) {
  return {
    always: (edit.always || []).filter(row => row && typeof row.text === 'string').map(row => ({
      text: row.text,
      source: row.source || null,
    })),
    avoid: (edit.avoid || []).filter(item => typeof item === 'string'),
    refuseWords: (edit.refuseWords || []).filter(item => typeof item === 'string'),
  }
}

export async function loadStyles(ctx, { patch, restPath, reasonOf }) {
  try {
    const body = await ctx.rest(restPath('/styles'))
    if (!body || !Array.isArray(body.styles)) {
      patch({ stylesError: (body && body.error) || 'styles came back without a list', styles: [] })
      return
    }
    patch({
      styles: body.styles,
      stylesError: body.error || null,
      activeStyle: body.activeStyle ?? null,
      styleOff: body.off || null,
    })
  } catch (err) {
    patch({ stylesError: reasonOf(err), styles: [] })
  }
}

function styleActions(ctx, { patch, restPath, reasonOf, getUi, submitToComposer }) {
  function edit() {
    return linesOf((getUi() || {}).styleEdit || {})
  }

  async function openDetail(id, screen) {
    if (!id) {
      patch({ styleSaveError: 'Pick a saved style first', screen: 'quick' })
      return
    }
    try {
      const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(id)))
      const current = (body && body.current) || {}
      patch({
        screen,
        styleId: id,
        styleDetail: body,
        styleEdit: linesOf(current),
        styleSaveError: null,
        styleCustom: null,
        newStyleNote: null,
      })
    } catch (err) {
      patch({ styleSaveError: reasonOf(err), screen: 'quick' })
    }
  }

  async function writeActive(id) {
    try {
      const body = await ctx.rest(restPath('/active-style'), { method: 'POST', body: { id } })
      patch({
        activeStyle: body && 'activeStyle' in body ? body.activeStyle : id,
        styleOff: (body && body.off) || null,
        stylesError: null,
        newStyleNote: null,
      })
      await loadStyles(ctx, { patch, restPath, reasonOf })
    } catch (err) {
      patch({ stylesError: reasonOf(err) })
    }
  }

  return {
    loadStyles: () => loadStyles(ctx, { patch, restPath, reasonOf }),
    openRules: id => openDetail(id, 'rules'),
    openHistory: id => openDetail(id, 'history'),
    activateStyle: id => writeActive(id),
    turnStyleOff: () => writeActive(null),
    backToStyles() {
      patch({ screen: 'quick', styleCustom: null, styleSaveError: null })
    },
    newStyleTile() {
      patch({
        screen: 'draft',
        styleId: null,
        newStyleNote: null,
        styleSaveError: null,
        styleDraft: { notes: '', name: '', takes: [], diff: [], feedback: [] },
      })
    },
    async openDraft(tile) {
      const id = tile && tile.id
      const name = (tile && tile.name) || 'That draft'
      if (!id) {
        patch({ styleSaveError: 'That draft has no id', screen: 'quick' })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(id)))
        const draft = (body && body.draft) || {}
        patch({
          screen: 'draft',
          styleId: id,
          newStyleNote: null,
          styleSaveError: null,
          styleDraft: {
            id,
            name: draft.name || name,
            revision: draft.revision || tile.revision || null,
            notes: '',
            diff: [],
            takes: draft.takes || [],
            feedback: draft.feedback || [],
            look: draft.look || tile.look || null,
          },
        })
      } catch (err) {
        patch({ styleSaveError: reasonOf(err), screen: 'quick' })
      }
    },
    typeDraftName(text) {
      const draft = (getUi() || {}).styleDraft || {}
      patch({ styleDraft: { ...draft, name: text, error: null } })
    },
    typeDraftNotes(text) {
      const draft = (getUi() || {}).styleDraft || {}
      patch({ styleDraft: { ...draft, notes: text, error: null } })
    },
    async makeDraft() {
      const ui = getUi() || {}
      const draft = ui.styleDraft || {}
      const notes = typeof draft.notes === 'string' ? draft.notes.trim() : ''
      if (!notes) {
        patch({ styleDraft: { ...draft, error: 'Type the notes first' } })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/drafts'), {
          method: 'POST',
          body: { notes, name: draft.name || undefined, id: draft.id || undefined },
        })
        const diff = Array.isArray(body && body.diff) ? body.diff : []
        const next = {
          ...draft,
          id: body.id,
          name: body.name || draft.name,
          revision: body.revision,
          diff,
          look: body.look,
          error: null,
          savedVersion: null,
        }
        patch({ styleDraft: next, styleId: body.id })
        const message = [next.name || next.id, ...diff, 'Saved style unchanged until Save.'].filter(Boolean).join('\n')
        const delivered = typeof submitToComposer === 'function' ? await submitToComposer(message) : false
        if (!delivered) {
          patch({ styleDraft: { ...next, chatError: 'the diff is on the pane; her chat has no open composer' } })
        }
        await loadStyles(ctx, { patch, restPath, reasonOf })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async quoteTake(kind, again) {
      const draft = (getUi() || {}).styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      const takes = draft.takes || []
      if (kind === 'clip' && !takes.some(row => row.kind === 'still')) {
        patch({ styleDraft: { ...draft, error: 'Quote the still first' } })
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/takes'), {
          method: 'POST',
          body: { kind, again: Boolean(again), revision: draft.revision },
        })
        patch({
          styleDraft: {
            ...draft,
            sparkLine: body.sparkLine,
            capOff: body.cap && body.cap.off,
            takes: takes.concat([{ take: body.take, kind: body.kind, sparkLine: body.sparkLine, again: Boolean(body.again) }]),
            error: null,
            styleUnchanged: body.again === true ? true : draft.styleUnchanged,
          },
        })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    againTake() {
      const draft = (getUi() || {}).styleDraft || {}
      const last = (draft.takes || [])[draft.takes.length - 1]
      if (!last) {
        patch({ styleDraft: { ...draft, error: 'Quote the still first' } })
        return
      }
      return this.quoteTake(last.kind, true)
    },
    async postFeedback(clips, extra) {
      const draft = (getUi() || {}).styleDraft || {}
      const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/feedback'), {
        method: 'POST',
        body: { revision: draft.revision, clips },
      })
      patch({
        styleDraft: {
          ...draft,
          ...extra,
          feedback: body.feedback || clips,
          styleUnchanged: body.styleUnchanged === true,
          error: null,
        },
      })
    },
    async thumb(clip, which) {
      const draft = (getUi() || {}).styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      const clips = (draft.feedback || []).filter(row => row.clip !== clip)
      clips.push({ clip, thumb: which, chips: [] })
      try {
        await this.postFeedback(clips, { thumbClip: which === 'down' ? clip : null })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async addAvoid(text) {
      const draft = (getUi() || {}).styleDraft || {}
      const clip = draft.thumbClip
      if (!clip) {
        return
      }
      const clips = (draft.feedback || []).map(row => ({ ...row, chips: [...(row.chips || [])] }))
      const row = clips.find(item => item.clip === clip)
      if (!row) {
        clips.push({ clip, thumb: 'down', chips: [text] })
      } else if (!row.chips.includes(text)) {
        row.chips.push(text)
      }
      try {
        await this.postFeedback(clips, { thumbClip: clip })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    async sendMyNotes() {
      const draft = (getUi() || {}).styleDraft || {}
      const notes = typeof draft.notes === 'string' ? draft.notes.trim() : ''
      if (!notes) {
        patch({ styleDraft: { ...draft, error: 'Type the notes first' } })
        return
      }
      const delivered = typeof submitToComposer === 'function' ? await submitToComposer(notes) : false
      if (!delivered) {
        patch({ styleDraft: { ...draft, chatError: 'her chat has no open composer' } })
        return
      }
      patch({ styleDraft: { ...draft, chatError: null, sentNotes: true, error: null } })
    },
    async saveDraft() {
      const ui = getUi() || {}
      const draft = ui.styleDraft || {}
      if (!draft.id || !draft.revision) {
        patch({ styleDraft: { ...draft, error: 'Make the draft first' } })
        return
      }
      if (draft.savedVersion) {
        return
      }
      try {
        const body = await ctx.rest(restPath('/styles/' + encodeURIComponent(draft.id) + '/save'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', fromRevision: draft.revision },
        })
        const saved = { ...draft, savedVersion: body.version, error: null }
        patch({ styleDraft: saved })
        const line = 'Saved as v' + body.version + '. Not on until you tap the tile.'
        const delivered = typeof submitToComposer === 'function' ? await submitToComposer(line) : false
        if (!delivered) {
          patch({ styleDraft: { ...saved, chatError: 'Saved on the pane; her chat has no open composer' } })
        }
        await loadStyles(ctx, { patch, restPath, reasonOf })
      } catch (err) {
        patch({ styleDraft: { ...draft, error: reasonOf(err) } })
      }
    },
    removeRule(kind, index) {
      const next = edit()
      const list = next[kind]
      if (!Array.isArray(list) || index < 0 || index >= list.length) {
        return
      }
      next[kind] = list.filter((_, i) => i !== index)
      patch({ styleEdit: next, styleSaveError: null })
    },
    addChip(text) {
      const next = edit()
      if (next.always.some(row => row.text === text)) {
        return
      }
      next.always = next.always.concat([{ text, source: 'action' }])
      patch({ styleEdit: next, styleSaveError: null })
    },
    openStyleCustom(target) {
      const known = target === 'avoid' || target === 'refuseWords' ? target : 'always'
      const cur = (getUi() || {}).styleCustom
      patch({ styleCustom: { target: known, text: cur && cur.target === known ? cur.text : '', error: null } })
    },
    typeStyleCustom(text) {
      const cur = (getUi() || {}).styleCustom || { target: 'always' }
      patch({ styleCustom: { target: cur.target, text, error: null } })
    },
    addCustomRule() {
      const cur = (getUi() || {}).styleCustom
      const text = cur && typeof cur.text === 'string' ? cur.text.trim() : ''
      if (!text) {
        patch({ styleCustom: { ...(cur || { target: 'always' }), error: 'Type a line first' } })
        return
      }
      const next = edit()
      const target = cur.target === 'avoid' || cur.target === 'refuseWords' ? cur.target : 'always'
      if (target === 'always') {
        next.always = next.always.concat([{ text, source: 'custom' }])
      } else {
        next[target] = next[target].concat([text])
      }
      patch({ styleEdit: next, styleCustom: null, styleSaveError: null })
    },
    async saveStyleVersion() {
      const ui = getUi() || {}
      if (!ui.styleId) {
        patch({ styleSaveError: 'Pick a saved style first' })
        return
      }
      const next = edit()
      try {
        await ctx.rest(restPath('/styles/' + encodeURIComponent(ui.styleId) + '/versions'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', always: next.always, avoid: next.avoid, refuseWords: next.refuseWords },
        })
        await openDetail(ui.styleId, 'rules')
      } catch (err) {
        patch({ styleSaveError: reasonOf(err) })
      }
    },
    async goBackVersion(version) {
      const ui = getUi() || {}
      if (!ui.styleId) {
        patch({ styleSaveError: 'Pick a saved style first' })
        return
      }
      try {
        await ctx.rest(restPath('/styles/' + encodeURIComponent(ui.styleId) + '/versions'), {
          method: 'POST',
          body: { savedBy: ui.girl || 'gm', fromVersion: version },
        })
        await openDetail(ui.styleId, 'history')
      } catch (err) {
        patch({ styleSaveError: reasonOf(err) })
      }
    },
  }
}

// ---- refine-actions.mjs ----
const CLIP_SECONDS = 5

function requestBody(ui, kind, confirmed) {
  return {
    kind,
    resultId: ui.refineId,
    chips: ui.refineChips || {},
    typed: ui.refineTyped || '',
    seconds: CLIP_SECONDS,
    confirmed: Boolean(confirmed),
    engine: ui.refineEngine || undefined,
  }
}

function refineActions(ctx, { patch, restPath, reasonOf, getUi }) {
  return {
    openRefine(id) {
      patch({
        screen: 'refine',
        refineId: id,
        refineChips: {},
        refineTyped: '',
        refineChipGroup: 'mood',
        refineQuote: null,
        refineDraft: null,
        refineReceipt: null,
        refineError: null,
        glow: true,
      })
    },
    closeRefine() {
      patch({ screen: 'results', refineId: null, refineQuote: null, refineError: null })
    },
    pickRefine(group, label) {
      if (group === 'doing' || !label) {
        return
      }
      const chips = { ...(getUi().refineChips || {}) }
      if (chips[group] === label) {
        delete chips[group]
      } else {
        chips[group] = label
      }
      patch({ refineChips: chips, refineQuote: null })
    },
    setRefineTyped(text) {
      patch({ refineTyped: text == null ? '' : String(text), refineQuote: null })
    },
    setRefineChipGroup(group) {
      if (group === 'doing') {
        return
      }
      patch({ refineChipGroup: group })
    },
    async addRefineChip() {
      const ui = getUi()
      const label = (ui.refineTyped || '').trim()
      const group = ui.refineChipGroup || 'mood'
      if (!label || group === 'doing') {
        patch({ refineError: 'Type a word, then add it as a chip.' })
        return
      }
      try {
        const res = await ctx.rest(restPath('/options'), { method: 'POST', body: { group, label } })
        const list = res && Array.isArray(res.options) ? res.options : [...((ui.options && ui.options[group]) || []), label]
        patch({
          options: { ...(ui.options || {}), [group]: list },
          refineChips: { ...(ui.refineChips || {}), [group]: label },
          refineTyped: '',
          refineError: null,
        })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
    async refine(kind) {
      const ui = getUi()
      const priced = ui.refineQuote && ui.refineQuote.spark && ui.refineQuote.spark.total != null && !ui.refineQuote.spark.reason
      if (kind === 'clip' && !priced) {
        try {
          const res = await ctx.rest(restPath('/refine'), { method: 'POST', body: requestBody(ui, 'clip', false) })
          patch({ refineQuote: res && res.quote ? res.quote : null, refineReceipt: null, refineError: res && res.quote ? null : 'No price came back.' })
        } catch (error) {
          patch({ refineError: reasonOf(error), refineQuote: null })
        }
        return
      }
      try {
        const res = await ctx.rest(restPath('/refine'), { method: 'POST', body: requestBody(ui, kind, kind === 'clip') })
        patch({
          refineReceipt: res && res.receipt ? res.receipt : null,
          refineQuote: res && res.quote ? res.quote : ui.refineQuote,
          refineError: res && res.wrote ? null : (res && res.quote && res.quote.spark && res.quote.spark.reason) || 'Nothing was written.',
        })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
    confirmClip() {
      return this.refine('clip')
    },
    async alwaysDo() {
      const ui = getUi()
      const line = (ui.refineTyped || '').trim() || Object.values(ui.refineChips || {}).find(Boolean)
      if (!line) {
        patch({ refineError: 'Type the line to always do.' })
        return
      }
      try {
        const res = await ctx.rest(restPath('/refine/always'), { method: 'POST', body: { line, resultId: ui.refineId } })
        patch({ refineDraft: res, refineError: res && res.saved === false ? null : 'The draft was not marked unsaved.' })
      } catch (error) {
        patch({ refineError: reasonOf(error) })
      }
    },
  }
}

// ---- plugin.mjs ----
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
