// Built by build.mjs from src/ — do not edit; edit src/*.mjs and rebuild.
import { useEffect, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { Button, COMPOSER_AREAS, Input, ListRow, PANES_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, STATUSBAR_AREAS, SegmentedControl, Tip, atom, cn, host, pluginSettingsHref, useValue } from '@hermes/plugin-sdk'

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
async function openExistingCompanionChat(host, profile) {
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
async function pluginReady(host, spec) {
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

async function companionsReady(host, spec) {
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

async function gatePlugin(host, spec) {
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

// ---- words.mjs ----
// Every sentence the call screen shows, in one place. CALL_LABEL is the one constant the GM may rename (Q6).
const CALL_LABEL = 'Call with {girl}'
const PLUGIN_ID = 'avatar-map'
const SETTING_FOLDER = 'avatar_map.library_dir'
const SETTING_SELF_VIEW = 'avatar_map.self_view'
const SETTING_LIVE_LIPSYNC = 'avatar_map.live_lipsync'
const SETTING_PRIVATE = 'avatar_map.private_sets'
const SETTING_ANCHOR_MATCH = 'avatar_map.anchor_match_min'
const OFF_LINE = `Avatar map: off — set ${SETTING_FOLDER}`
// Hermes Desktop's microphone is the composer's own (use-mic-recorder.ts / use-voice-conversation.ts); no SDK door
// reads or flips it, so the call shows where it lives instead of a button that would only pretend.
const MIC_NOTE = 'Mic: the composer’s mic button'
const CAMERA_OFF = 'Camera off · only ever on this screen · Split and Small me need it'
const PRIVACY = 'Only on this screen. Never sent to her, never recorded.'
const RESTING_LOOP = 'resting loop'
const ON_THE_CALL = 'on the call'

// The off line: the folder when it is not set; any other reason as the plugin's door gave it.
function offLine(error) {
  if (!error || /is not set/.test(error)) {
    return OFF_LINE
  }
  return `Avatar map: off — ${error}`
}

function callLabel(girl) {
  return CALL_LABEL.replace('{girl}', girl || 'her')
}

function clock(ms) {
  const total = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(total / 60)
  const seconds = String(total % 60).padStart(2, '0')
  return `${minutes}:${seconds}`
}

function seconds(ms) {
  return `${(ms / 1000).toFixed(1)} s`
}

function endedLine(durationMs) {
  const total = Math.floor(durationMs / 1000)
  const minutes = Math.floor(total / 60)
  return `Call ended · ${minutes} min ${total % 60} s · she is back on her resting loop in the tile`
}

// ---- media.mjs ----
// What may be streamed through hermes-media:// and how a clip element is set up. Hermes streams audio and video
// only (apps/desktop/electron/media-protocol.ts:4-16; anything else is answered 415 at :130-132), so a pose
// still is never streamed: the blurred fill is a rest clip paused on its first frame, which IS the pose still by
// construction (DESIGN §5.7, §6).

const STREAMABLE_EXTENSIONS = new Set(['.avi', '.flac', '.m4a', '.mkv', '.mov', '.mp3', '.mp4', '.ogg', '.opus', '.wav', '.webm'])

function mediaUrl(path) {
  if (typeof path !== 'string' || !path) {
    return null
  }
  const dot = path.lastIndexOf('.')
  const extension = dot >= 0 ? path.slice(dot).toLowerCase() : ''
  if (!STREAMABLE_EXTENSIONS.has(extension)) {
    return null
  }
  return `hermes-media://stream/${encodeURIComponent(path)}`
}

// The first ready rest clip of the set: paused on frame 0 it shows the primary pose still.
function fillClip(set) {
  if (!set || !Array.isArray(set.segments)) {
    return null
  }
  return set.segments.find(segment => segment.kind === 'base' && segment.state === 'ready' && segment.anchorIn === set.primaryAnchor)
    ?? set.segments.find(segment => segment.kind === 'base' && segment.state === 'ready')
    ?? null
}

// Every clip element: muted unless the manifest says sfx (a voice track never plays), rate pinned at 1 (AC 14).
function elementSettings(clip) {
  return { muted: !(clip && clip.audio === 'sfx'), playbackRate: 1 }
}

// ---- camera.mjs ----
// Your camera on the call: only ever this element. No recorder, no canvas, no upload, no file. A stream that
// arrives after the view is gone is stopped at once, so cleanup can never leave the camera light on.

function attachCamera(mediaDevices, getElement, onError) {
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== 'function') {
    onError('this window has no camera access (navigator.mediaDevices is missing)')
    return () => {}
  }
  let stream = null
  let cancelled = false
  const stop = got => got && got.getTracks().forEach(track => track.stop())
  mediaDevices.getUserMedia({ video: true, audio: false }).then(got => {
    if (cancelled) {
      stop(got)
      return
    }
    stream = got
    const element = getElement()
    if (element) {
      element.srcObject = got
      Promise.resolve(element.play && element.play()).catch(error => {
        if (!cancelled) {
          onError(`the camera preview would not start: ${String(error && error.message || error)}`)
        }
      })
    }
  }).catch(error => {
    if (!cancelled) {
      onError(String(error && error.message || error))
    }
  })
  return () => {
    cancelled = true
    stop(stream)
    stream = null
  }
}

// ---- dwell.mjs ----
// Rest-clip loaf: keep the same rest clip on screen longer than one loop so she does not fidget.
// Same shape as the desktop pet's roam dwell (a few loops plus a short hold), in milliseconds.
const DWELL_LOOPS = 6
const DWELL_HOLD_MS = 2000

function dwellMs(clipMs) {
  const duration = Number(clipMs)
  if (!Number.isFinite(duration) || duration <= 0) {
    return DWELL_HOLD_MS
  }
  return duration * DWELL_LOOPS + DWELL_HOLD_MS
}

function stillDwelling(playedMs, clipMs) {
  return playedMs < dwellMs(clipMs)
}

// ---- look.mjs ----
// Looks (skins) on the call: Anime is the first library, never a default value.
// The dropdown never writes a look; the picker is the only writer. No pick → "Pick a look".
const PICK_A_LOOK = 'Pick a look'
const NO_CLIPS_YET = 'no clips yet: make a still pack in this look'
const LOOK_NAMES = { anime: 'Anime', call: 'Realistic' }

function lookName(id) {
  if (!id) return PICK_A_LOOK
  return LOOK_NAMES[id] || String(id)
}

function selectedLook(stored) {
  return typeof stored === 'string' && stored ? stored : null
}

function canPick(row) {
  return Boolean(row && row.id && row.ready)
}

function optionLabel(row) {
  if (!row) return PICK_A_LOOK
  return row.ready ? row.name : `${row.name} — ${row.reason || NO_CLIPS_YET}`
}

// ---- queue.mjs ----
// The player's mind, with no DOM in it: what plays, what is queued, what the next clip is, what happens at a
// hand-off, at a stall, at a barge-in, and whether a cue is still worth honouring. The screen asks it and obeys.


const STALL_HOLD_MS = 1500
const THINKING_AFTER_MS = 2000

// A no-repeat rotation: the clip that just played goes to the back, so every other one plays before it repeats.
function createDeck(ids) {
  const items = [...ids]
  return {
    get items() {
      return [...items]
    },
    peek() {
      return items[0] ?? null
    },
    next() {
      const id = items.shift()
      if (id === undefined) {
        return null
      }
      items.push(id)
      return id
    },
    // the clip that is playing now goes to the back, whoever picked it
    played(id) {
      const index = items.indexOf(id)
      if (index >= 0) {
        items.splice(index, 1)
        items.push(id)
      }
    }
  }
}

function createPlayer({ segments, primaryAnchor }) {
  const byId = new Map(segments.map(segment => [segment.id, segment]))
  const ready = id => byId.get(id)?.state === 'ready'
  const bases = segments.filter(segment => segment.kind === 'base' && segment.state === 'ready').map(s => s.id)
  const deck = createDeck(bases)
  const endPose = id => byId.get(id)?.anchorOut ?? null
  const player = {
    playing: null,
    queue: [],
    holdingSince: null,
    sparkThisTurn: false,
    restPlayedMs: 0,
    primaryAnchor,
    // the pose the NEXT route must start on: where the PLAYING clip ends, else the primary pose. Never the
    // queue tail: play_moves replaces the queue after the current clip, so a route validated from the tail would
    // hand off with a jump (and a valid one would be refused). The service validates against this pose.
    get pose() {
      return (player.playing && endPose(player.playing)) || primaryAnchor
    },
    segment(id) {
      return byId.get(id) ?? null
    },
    // the rest clip that starts on the pose she is on, next in the rotation
    restFor(pose) {
      const candidates = deck.items.filter(id => byId.get(id).anchorIn === pose)
      if (!candidates.length) {
        return null
      }
      const id = candidates[0]
      // keep the rotation honest: the one we hand out goes to the back
      while (deck.peek() !== id) {
        deck.next()
      }
      return deck.next()
    },
    peekNext() {
      if (player.queue.length) {
        return player.queue[0]
      }
      const pose = player.pose
      const candidates = deck.items.filter(id => byId.get(id).anchorIn === pose && id !== player.playing)
      return candidates[0] ?? deck.items.find(id => byId.get(id).anchorIn === pose) ?? null
    },
    // where the clips queued so far end: only the rest rotation after them starts there
    get tailPose() {
      const tail = player.queue.length ? player.queue[player.queue.length - 1] : player.playing
      return (tail && endPose(tail)) || primaryAnchor
    },
    start(id) {
      const was = player.playing
      player.playing = id
      player.holdingSince = null
      if (id !== was) {
        player.restPlayedMs = 0
        deck.played(id)
      }
      return id
    },
    // a route replaces the queue tail; both 'after_current' and 'now' wait for the current clip to end
    enqueue(route) {
      const accepted = route.filter(ready)
      player.queue = accepted
      return accepted
    },
    drain() {
      player.queue = []
    },
    // what to do when the current clip ends: swap to a ready next, or hold the last frame
    onEnded({ nextReady, now }) {
      const playing = player.segment(player.playing)
      if (playing && playing.kind === 'base' && player.queue.length === 0) {
        player.restPlayedMs += Number(playing.durationMs) || 0
        if (stillDwelling(player.restPlayedMs, playing.durationMs) && nextReady(player.playing)) {
          player.holdingSince = null
          return { type: 'swap', id: player.playing }
        }
        player.restPlayedMs = 0
      }
      const next = player.peekNext()
      if (next && nextReady(next)) {
        if (player.queue[0] === next) {
          player.queue.shift()
        }
        player.holdingSince = null
        return { type: 'swap', id: next }
      }
      player.holdingSince = player.holdingSince ?? now
      return { type: 'hold', id: next, until: player.holdingSince + STALL_HOLD_MS }
    },
    // after a hold ran out: drop the route and go to rest
    stallFallback() {
      player.queue = []
      player.holdingSince = null
      return player.restFor(player.pose) ?? player.restFor(primaryAnchor)
    },
    // one small move while she thinks, once per turn, never while a route is queued
    thinkingSpark({ busyForMs, enabled }) {
      if (!enabled || player.sparkThisTurn || player.queue.length || busyForMs < THINKING_AFTER_MS) {
        return null
      }
      const pose = player.pose
      const spark = segments.find(segment => segment.kind === 'spark' && segment.state === 'ready'
        && segment.anchorIn === pose && segment.anchorOut === pose && segment.tags?.energy === 'low')
        ?? segments.find(segment => segment.kind === 'spark' && segment.state === 'ready'
          && segment.anchorIn === pose && segment.anchorOut === pose)
      if (!spark) {
        return null
      }
      player.sparkThisTurn = true
      player.queue = [spark.id]
      return spark.id
    },
    newTurn() {
      player.sparkThisTurn = false
    }
  }
  return player
}

// switch_scene: the bridge clip (from the old set) keeps playing on a player built from the new set; when it
// ends, the new set's rest rotation takes over on the pose the bridge ends on.
function continueOn(previous, { segments, primaryAnchor }) {
  const bridge = previous.playing
  const bridgeSegment = previous.segment(bridge)
  const next = createPlayer({ segments: bridgeSegment && !segments.some(s => s.id === bridge) ? [...segments, bridgeSegment] : segments, primaryAnchor })
  next.playing = bridge
  next.sparkThisTurn = previous.sparkThisTurn
  return next
}

// A cue is honoured only while its deadline has not passed and it is addressed to a known action.
function judgeCue(cue, nowMs) {
  if (!cue || typeof cue !== 'object') {
    return { ok: false, reason: 'not a cue' }
  }
  if (typeof cue.expiresAt === 'number' && cue.expiresAt * 1000 < nowMs) {
    return { ok: false, reason: 'the cue expired before the call screen saw it' }
  }
  if (!['play', 'return'].includes(cue.action)) {
    return { ok: false, reason: `unknown cue action ${cue.action}` }
  }
  if (cue.action === 'play' && !Array.isArray(cue.route)) {
    return { ok: false, reason: 'a play cue needs a route' }
  }
  return { ok: true }
}

// What a play cue could not queue: the clips the screen itself would not take (not ready here) plus the ones the
// service already skipped (a file missing off disk, a pose that no longer fits). The strip names both, by clip
// name, so a skipped clip never becomes a silent jump. The service says why with `missing`; the reason text is only
// ever shown to her, never matched on, so rewording it on either side cannot reclassify a clip.
function routeSkips(cue, queued = []) {
  const route = Array.isArray(cue?.route) ? cue.route : []
  const skipped = Array.isArray(cue?.skipped) ? cue.skipped.filter(item => item && typeof item.id === 'string') : []
  const lost = route.filter(id => !queued.includes(id))
  const missing = [...new Set([...lost, ...skipped.filter(item => item.missing === true).map(item => item.id)])]
  const others = skipped.filter(item => item.missing !== true)
  return { missing, others }
}

// The answer the tool is waiting for, built from what the player really did. A play whose whole route was
// dropped is a refusal with the reason in clip NAMES (the sentence reaches the chat card, AC 18); the ids ride in
// their own field.
function ackFor(cue, player, { windowId, sceneSet, startsInMs, missing = [], skipped = [], nameOf = () => null }) {
  const base = { opId: cue.opId, window: windowId, sceneSet, playing: player.playing, pose: player.pose }
  const wordFor = id => nameOf(id) || player.segment(id)?.name || 'an unknown clip'
  if (cue.action === 'play' && !player.queue.length) {
    const route = cue.route || []
    const words = route.map(wordFor)
    const gone = new Set(missing)
    const setAside = new Map(skipped.map(item => [item.id, item.reason]))
    // nothing on the route could play: say why per clip. "not on disk" is said only of a clip that is gone; a
    // clip the service set aside is on disk and is named as set aside, never as missing.
    const error = route.every(id => gone.has(id))
      ? `none of the route is on disk: ${words.join(', ')}`
      : `none of the route could play: ${route.map((id, i) => `${words[i]}: ${gone.has(id) ? 'not on disk' : setAside.get(id) || 'set aside'}`).join(', ')}`
    return { ...base, ok: false, error, droppedIds: [...route] }
  }
  return {
    ...base,
    ok: true,
    queued: [...player.queue],
    dropped: [...missing],
    skipped: skipped.map(item => item.id),
    startsInMs,
    base: player.peekNext()
  }
}

function admit(clip, pose, outfit) {
  if (!clip || clip.state !== 'ready' || !clip.id) return { play: false, reason: 'not ready' }
  if (pose && clip.anchorIn && clip.anchorIn !== pose) return { play: false, reason: 'wrong pose' }
  const tags = clip.tags || {}
  const outfits = Array.isArray(tags.outfit) ? tags.outfit : []
  if (outfit && outfits.length && !outfits.includes(outfit)) return { play: false, reason: 'wrong outfit' }
  return { play: true, id: clip.id }
}

function append(player, clip) {
  const decision = admit(clip, null, null)
  if (!decision.play || !player || !Array.isArray(player.queue)) return decision
  if (!player.queue.includes(clip.id)) player.queue.push(clip.id)
  return { play: true, id: clip.id, queued: [...player.queue] }
}

// ---- layout.mjs ----
// Her picture follows the set's frame. A landscape set (desk call) fills the stage at its own ratio.
// A portrait set stays the 3:5 box this pane has always used. The layouts and what each needs.

const LAYOUTS = ['split', 'smallMe', 'justHer', 'full']
const NEEDS_CAMERA = new Set(['split', 'smallMe'])
const PIP_WIDTH = 110

function frameWord(size) {
  if (!Array.isArray(size) || size.length < 2 || !(size[0] > 0) || !(size[1] > 0)) return 'portrait'
  if (size[0] > size[1]) return 'landscape'
  if (size[0] === size[1]) return 'square'
  return 'portrait'
}

function videoFit(size) {
  return frameWord(size) === 'landscape' ? 'contain' : 'cover'
}

function fitPortrait(width, height) {
  const safeWidth = Math.max(0, width)
  const safeHeight = Math.max(0, height)
  const fittedHeight = Math.min(safeHeight, (safeWidth * 5) / 3)
  return { width: Math.round((fittedHeight * 3) / 5), height: Math.round(fittedHeight) }
}

// Fit a frame of `size` inside the stage without cropping. Portrait (and anything not landscape)
// keeps the old 3:5 box so a home call looks exactly as before.
function fitFrame(width, height, size) {
  if (frameWord(size) !== 'landscape') return fitPortrait(width, height)
  const safeWidth = Math.max(0, width)
  const safeHeight = Math.max(0, height)
  const ratio = size[0] / size[1]
  const fittedWidth = Math.min(safeWidth, safeHeight * ratio)
  const fittedHeight = fittedWidth / ratio
  return { width: Math.round(fittedWidth), height: Math.round(fittedHeight) }
}

// Camera off means her alone, big: a layout that needs the camera falls back to justHer.
function layoutFor(requested, cameraOn) {
  const wanted = LAYOUTS.includes(requested) ? requested : 'justHer'
  return !cameraOn && NEEDS_CAMERA.has(wanted) ? 'justHer' : wanted
}

function layoutAllowed(layout, cameraOn) {
  return cameraOn || !NEEDS_CAMERA.has(layout)
}

// The boxes on the stage for a layout, given the stage size (gap between the two split boxes is 6 px).
// `size` is the loaded set's [width, height]. Left out, every box stays the portrait 3:5 fit.
function stageBoxes(layout, stage, cameraOn, size) {
  const mode = layoutFor(layout, cameraOn)
  const inner = { width: Math.max(0, stage.width - 12), height: Math.max(0, stage.height - 12) }
  if (mode === 'split') {
    const her = fitFrame((inner.width - 6) / 2, inner.height, size)
    const me = fitPortrait((inner.width - 6) / 2, inner.height)
    return { mode, her, me }
  }
  const her = fitFrame(inner.width, inner.height, size)
  if (mode === 'smallMe') {
    return { mode, her, me: { width: PIP_WIDTH, height: Math.round((PIP_WIDTH * 5) / 3), pip: true } }
  }
  return { mode, her, me: null }
}

// ---- state.mjs ----
// What the call screen reports to the plugin's /state door, and how a report is read back.

const STALE_AFTER_MS = 15000

// Hermes's `voice.status` event carries the RECORDER's states and nothing else: `{state: "idle" |
// "listening" | "transcribing"}` (tui_gateway/methods_voice.py::_vr_on_status emits it; the contract doc at
// tui_gateway/contracts/events.py says "states come from the recorder"). There is never a `status` field, and
// `thinking` / `speaking` never arrive this way — those are the composer hook's own (ConversationStatus).
const RECORDER_LABELS = { idle: 'Idle', listening: 'Listening', transcribing: 'Transcribing' }

// Her turn's word comes from the gateway's message events instead (see `turnEventState`). `speaking` is a
// DECLARED GAP, "needs core": its only true source is the composer's ConversationStatus and the SDK has no door
// to it, so nothing sets it today. The word stays here so the door can turn it on without a second vocabulary.
const TURN_LABELS = { thinking: 'Thinking', speaking: 'Speaking' }

const VOICE_LABELS = { ...RECORDER_LABELS, ...TURN_LABELS }

function playerReport(player, { open, sceneSet, windowId, lastError, nowMs, playbackRate, remainingMs }) {
  return {
    open: Boolean(open),
    sceneSet: sceneSet ?? null,
    playing: open ? player.playing : null,
    queue: open ? [...player.queue] : [],
    pose: player.pose,
    base: open ? player.peekNext() : null,
    playbackRate: typeof playbackRate === 'number' ? playbackRate : null,
    remainingMs: typeof remainingMs === 'number' ? remainingMs : null,
    lastError: lastError ?? null,
    window: windowId,
    at: nowMs / 1000
  }
}

// A report older than STALE_AFTER_MS reads as closed: a renderer that died never gets to post open:false.
function isClosed(report, nowMs, staleAfterMs = STALE_AFTER_MS) {
  if (!report || report.open !== true) {
    return true
  }
  if (typeof report.at !== 'number') {
    return true
  }
  return nowMs - report.at * 1000 > staleAfterMs
}

function voiceLabel(status) {
  return Object.hasOwn(VOICE_LABELS, status) ? VOICE_LABELS[status] : 'Idle'
}

// The recorder's state out of a `voice.status` payload — `{state: string}` and nothing else. Answers null for a
// payload with no state, and null for a state this build does not know: the caller warns with the value it got
// rather than letting it read as Listening, which is indistinguishable from a dead voice (no-silent-fallbacks).
// Own keys only: `in` would answer true for `constructor` and hand back a function.
function recorderState(payload) {
  const raw = payload && payload.state
  const state = typeof raw === 'string' ? raw.trim().toLowerCase() : ''
  return state && Object.hasOwn(RECORDER_LABELS, state) ? state : null
}

// Her turn, out of the events the gateway really sends (tui_gateway/contracts/events.py: `message.start`,
// `message.delta`, `message.complete`, `voice.transcript`). `message.start` opens it, or a landed voice
// transcript does; the first streamed chunk or the turn's end closes it. A typed chat streams `message.delta`
// exactly like a spoken reply, which is why this reads as Thinking and NEVER as Speaking.
function turnEventState(type, payload) {
  if (type === 'message.start') {
    return 'thinking'
  }
  if (type === 'voice.transcript') {
    const text = payload && typeof payload.text === 'string' ? payload.text.trim() : ''
    return text && payload.typed !== true ? 'thinking' : null
  }
  if (type === 'message.delta' || type === 'message.complete') {
    return 'done'
  }
  return null
}

// The recorder says he is listening: a new turn of his words begins, so the once-per-turn spark resets.
function onRecorderState(player, state) {
  if (state === 'listening') {
    player.newTurn()
    return 'rest'
  }
  return null
}

// Her turn began: with nothing queued, the route she planned for this reply runs, else one spark. This is the
// beat DESIGN §5.5 used to hang off `voice.status → speaking`, an event Hermes never sends.
function onTurnStart(player, { plannedRoute, enqueue }) {
  if (player.queue.length) {
    return null
  }
  if (plannedRoute && plannedRoute.length) {
    enqueue(plannedRoute)
    return 'planned'
  }
  return 'spark'
}

// ---- strip.mjs ----
// The route strip under her picture: the chips in play order, and the pills that name what went wrong.

const INFO_PILL_MS = 6000

function stripItems({ playing, queue, next, names, seams = false }) {
  const ids = [playing, ...queue]
  if (!queue.length && next) {
    ids.push(next)
  }
  const items = []
  ids.filter(Boolean).forEach((id, index) => {
    if (index > 0 && seams) {
      items.push({ kind: 'seam', text: 'same pose' })
    }
    items.push({ kind: 'clip', id, name: names[id] ?? id, now: index === 0 })
  })
  return items
}

// The names the strip shows, looked up one by one so a clip from a set loaded earlier this call (the bridge after
// a switch) keeps its name instead of showing its id.
function stripNames({ playing, queue, next }, lookup) {
  const ids = [playing, ...(queue || []), next].filter(Boolean)
  return Object.fromEntries(ids.map(id => [id, lookup(id)]))
}

function createPills() {
  const pills = []
  let nextId = 1
  return {
    list() {
      return pills.map(pill => ({ ...pill }))
    },
    // an error stays until opened or dismissed; information fades after INFO_PILL_MS. The same words twice (a set
    // loaded again on the same call) refresh the pill that is already up instead of showing it beside itself.
    add(kind, text, detail, nowMs) {
      const same = pills.find(item => item.kind === kind && item.text === text)
      if (same) {
        same.detail = detail
        same.at = nowMs
        return same.id
      }
      const pill = { id: nextId++, kind, text, detail, at: nowMs, read: kind !== 'error' }
      pills.unshift(pill)
      return pill.id
    },
    expire(nowMs) {
      for (let index = pills.length - 1; index >= 0; index--) {
        if (pills[index].kind !== 'error' && nowMs - pills[index].at > INFO_PILL_MS) {
          pills.splice(index, 1)
        }
      }
    },
    open(id) {
      const pill = pills.find(item => item.id === id)
      if (pill) {
        pill.read = true
      }
      return pill?.detail ?? null
    },
    dismiss(id) {
      const index = pills.findIndex(item => item.id === id)
      if (index >= 0) {
        pills.splice(index, 1)
      }
    },
    unreadErrors() {
      return pills.filter(pill => pill.kind === 'error' && !pill.read).length
    }
  }
}

// ---- settings.mjs ----
// The Settings page's logic without the page: how a value reads, what the three-state control means, how a typed
// text becomes the value the plugin router checks, and what the Details panel lists.

const TRI = [
  { id: 'unset', label: 'Not set (off)' },
  { id: 'on', label: 'On' },
  { id: 'off', label: 'Off' }
]

function triFromValue(value) {
  return value === true ? 'on' : value === false ? 'off' : 'unset'
}

function valueFromTri(id) {
  return id === 'on' ? true : id === 'off' ? false : null
}

// The text in an input becomes the value sent to the router; an empty text means "not set".
function valueFromText(kind, text) {
  const trimmed = String(text ?? '').trim()
  if (!trimmed) {
    return null
  }
  if (kind === 'number') {
    return /^\d+$/.test(trimmed) ? Number(trimmed) : trimmed
  }
  if (kind === 'fraction') {
    return /^\d*\.?\d+$/.test(trimmed) ? Number(trimmed) : trimmed
  }
  if (kind === 'size') {
    const match = trimmed.match(/^(\d+)\s*[x×,\s]\s*(\d+)$/i)
    return match ? [Number(match[1]), Number(match[2])] : trimmed
  }
  return trimmed
}

function textFromValue(kind, value) {
  if (value === null || value === undefined) {
    return ''
  }
  if (kind === 'size' && Array.isArray(value)) {
    return `${value[0]} × ${value[1]}`
  }
  return String(value)
}

function notSetLine(row) {
  return row.set ? null : 'Not set — off'
}

// The receipt after Save, in proper words: what was written or unset, for which profile; nothing is "0 setting(s)".
function savedLine(answer, profile) {
  const changed = (answer.written || []).length + (answer.unset || []).length
  if (!changed) {
    return `Nothing to save for ${profile}`
  }
  return `Saved ${changed} setting${changed === 1 ? '' : 's'} for ${profile}`
}

// Her sets: how many clips are ready and whether the loop will visibly repeat.
function setHealth(library) {
  const sets = library.sceneSets || []
  const segments = library.segments || []
  return sets.map(set => {
    const mine = segments.filter(segment => segment.sceneSet === set.id)
    const rests = mine.filter(segment => segment.kind === 'base').length
    if (!mine.length) {
      return { id: set.id, name: set.name, text: '0 clips — Make this set', tone: 'warn' }
    }
    const clips = `${mine.length} clip${mine.length === 1 ? '' : 's'} ready`
    if (rests === 0) {
      return { id: set.id, name: set.name, text: `${clips} · no rest clip: she cannot rest here — make one`, tone: 'warn' }
    }
    if (rests === 1) {
      return { id: set.id, name: set.name, text: `${clips} · 1 rest clip: she will visibly repeat — make more`, tone: 'warn' }
    }
    return { id: set.id, name: set.name, text: `${clips} · ${rests} rest clips, so the loop does not visibly repeat`, tone: 'ok' }
  }).concat(Object.entries(library.problems || {}).map(([id, why]) => ({ id, name: id, text: `could not be read: ${why}`, tone: 'error' })))
}

// The Details panel: ids and facts for when something is wrong, never on the call itself. Every value is read,
// never assumed: the rate the element reports, whether the next clip's element really has it loaded, the
// manifest's audio for the clip that is playing.
function detailsRows(state, folderSet, { playingAudio = null, nextLoaded = null, playbackRate = null } = {}) {
  return [
    { id: 'playing', label: 'Playing', value: state.playing || '—' },
    { id: 'next', label: 'Next (already loaded)', value: state.next ? `${state.next} · ${nextLoaded === state.next ? 'loaded' : 'not loaded yet'}` : '—' },
    { id: 'queue', label: 'Queue', value: `${state.queue.length} queued`, opens: state.queue.length ? state.queue.join(' → ') : 'Nothing queued: resting loop, no repeat' },
    { id: 'voice', label: 'Her voice', value: state.voice },
    { id: 'speed', label: 'Speed', value: typeof playbackRate === 'number' ? `${playbackRate.toFixed(1)}x, pinned at 1.0x` : 'no clip element yet (pinned at 1.0x)' },
    { id: 'sound', label: 'Clip sound', value: playingAudio === 'sfx' ? 'sfx (this clip only)' : 'muted' },
    { id: 'folder', label: 'Clips folder', value: folderSet ? 'avatar_map.library_dir · set' : 'avatar_map.library_dir · not set', opens: 'settings' },
    { id: 'error', label: 'Last error', value: state.lastError || 'none' },
    { id: 'seams', label: 'Show seams', value: state.seams ? 'on' : 'off', toggles: 'seams', note: 'resets when the call ends' }
  ]
}

// ---- popup.mjs ----
// The save choice over a new clip. Pure state: the call screen wires this after the GM signs the mockup.
// The clip plays twice, then three buttons. There is no text field.

const PLAYS = 2

function saveLabel(words) {
  const phrase = _words(words)
  return `Save as "${phrase}"`
}

function openPopup(words, recipe) {
  const phrase = _words(words)
  if (typeof recipe !== 'string' || !recipe.trim()) {
    throw new Error('recipe must be the exact recipe line')
  }
  return { words: phrase, recipe: recipe.trim(), playsLeft: PLAYS, phase: 'playing', recipeOpen: false }
}

function notePlay(popup) {
  if (!popup || popup.phase === 'idle') {
    throw new Error('no clip is waiting')
  }
  if (popup.phase !== 'playing') {
    return popup
  }
  const playsLeft = popup.playsLeft - 1
  if (playsLeft > 0) {
    return { ...popup, playsLeft }
  }
  return { ...popup, playsLeft: 0, phase: 'choosing' }
}

function toggleRecipe(popup) {
  if (!popup || popup.phase !== 'choosing') {
    throw new Error('the recipe toggle is only on the choice')
  }
  return { ...popup, recipeOpen: !popup.recipeOpen }
}

function buttons(popup) {
  if (!popup || popup.phase !== 'choosing') {
    return []
  }
  return [
    { key: 'save', label: saveLabel(popup.words), action: 'approve', words: popup.words },
    { key: 'another', label: 'Make another', action: 'queue' },
    { key: 'discard', label: 'Discard', action: 'reject' },
  ]
}

function choose(popup, key) {
  const button = buttons(popup).find(item => item.key === key)
  if (!button) {
    throw new Error('that is not one of the three buttons')
  }
  return button
}

// A delivered make_move clip, and only that, may open the sheet. A pending clip from the job with no
// source, or a clip with no recipe, does not get a made-up sheet.
function nextOffer(state, segments) {
  if (!state || state.open !== true || state.savePopup) {
    return null
  }
  const seen = state.seenMoves || {}
  const clip = (Array.isArray(segments) ? segments : []).find(item =>
    item && item.state === 'pending' && item.file
    && item.tags && item.tags.source === 'make_move'
    && !seen[item.id])
  if (!clip) {
    return null
  }
  const tagged = typeof clip.tags.words === 'string' ? clip.tags.words.trim() : ''
  const named = typeof clip.name === 'string' ? clip.name.trim() : ''
  const words = tagged || named
  const recipe = typeof clip.recipe === 'string' ? clip.recipe.trim() : ''
  if (!words || !recipe) {
    return { error: `${clip.id}: a delivered move needs his words and the exact recipe`, seenId: clip.id }
  }
  const sceneSet = state.set && state.set.sceneSet
  if (typeof sceneSet !== 'string' || !sceneSet) {
    return { error: `${clip.id}: the call has no set to save into`, seenId: clip.id }
  }
  return {
    popup: { ...openPopup(words, recipe), segment: clip.id, sceneSet, file: clip.file, audio: clip.audio },
    seenId: clip.id,
  }
}

function _words(words) {
  if (typeof words !== 'string' || !words.trim()) {
    throw new Error('words must be what he said')
  }
  return words.trim()
}

// ---- popup-view.mjs ----
// The save sheet over her video. Matches the approved mockup: the new clip plays twice, then three
// buttons and a recipe line. No text field. Relative imports are dropped by build.mjs; media.mjs and
// popup.mjs are earlier in ORDER, so those names are in scope in the bundle.

const sheetButton = {
  height: '44px', borderRadius: '10px', border: '1px solid #3a3a42', background: '#1c1c22',
  color: '#f4f4f6', fontSize: '15px', fontWeight: 650,
}
const byKey = {
  save: { ...sheetButton, borderColor: '#3ddc84', background: '#143222', color: '#d8ffe8' },
  discard: { ...sheetButton, borderColor: '#e85d5d', background: '#2a1416', color: '#ffd6d6' },
  another: sheetButton,
}

function SaveOverlay({ popup, onEnded, onChoose, onToggle, onPlayFailed }) {
  const ref = useRef(null)
  const src = mediaUrl(popup && popup.file)
  const settings = elementSettings({ audio: popup && popup.audio })
  useEffect(() => {
    const element = ref.current
    if (!element || !popup || popup.phase !== 'playing' || !src) {
      return undefined
    }
    element.muted = settings.muted
    element.playbackRate = settings.playbackRate
    element.currentTime = 0
    const playing = element.play()
    if (playing && typeof playing.catch === 'function') {
      // a refused save-sheet clip is a visible pill, never a silent swallow (GM 12/1)
      playing.catch(error => { if (onPlayFailed) onPlayFailed(String(error && error.message || error)) })
    }
    return undefined
  }, [popup && popup.playsLeft, popup && popup.phase, src])
  if (!popup) {
    return null
  }
  const choosing = popup.phase === 'choosing'
  const choices = buttons(popup)
  return jsxs('div', {
    'data-testid': 'avatar-save-popup', 'data-popup-phase': popup.phase,
    className: 'absolute inset-0',
    children: [
      src ? jsx('video', {
        ref, src, playsInline: true, autoPlay: true, loop: false, muted: settings.muted,
        onEnded: () => { if (popup.phase === 'playing') onEnded() },
        'data-testid': 'avatar-save-video', className: 'absolute inset-0 h-full w-full object-cover',
      }) : jsx('p', {
        'data-testid': 'avatar-save-missing', className: 'absolute inset-x-3 top-1/2 text-center text-sm',
        style: { color: '#ffd6d6' }, children: 'That clip cannot play in the call.',
      }),
      choosing ? jsx('div', { 'data-testid': 'avatar-save-shade', className: 'absolute inset-0', style: { background: 'rgba(0,0,0,.45)' } }) : null,
      jsxs('div', {
        className: 'absolute inset-x-3 bottom-3 flex flex-col gap-2',
        children: [
          jsx('div', {
            'data-testid': 'avatar-save-plays', className: 'text-center text-xs', style: { color: '#ddd' },
            children: choosing ? 'Played twice' : `Playing ${PLAYS - popup.playsLeft + 1} of ${PLAYS}`,
          }),
          ...choices.map(choice => jsx('button', {
            type: 'button', 'data-testid': `avatar-save-${choice.key}`, 'data-action': choice.key,
            style: byKey[choice.key] || sheetButton, onClick: () => onChoose(choice.key),
            children: choice.label,
          }, choice.key)),
          choosing ? jsx('button', {
            type: 'button', 'data-testid': 'avatar-save-recipe-toggle',
            style: { alignSelf: 'center', background: 'transparent', border: 0, color: '#9ad7ff', fontSize: '13px' },
            onClick: onToggle, children: popup.recipeOpen ? 'Hide recipe' : 'Show recipe',
          }) : null,
          choosing && popup.recipeOpen ? jsx('div', {
            'data-testid': 'avatar-save-recipe', className: 'rounded-lg px-2.5 py-2 text-xs',
            style: { background: 'rgba(20,20,24,.92)', color: '#ddd', lineHeight: 1.4 },
            children: popup.recipe,
          }) : null,
        ],
      }),
    ],
  })
}

// ---- chips.mjs ----
// Call-screen chips. A ready keyword plays. Anything else is a new move, and the price line is shown before the render.

const HOLD = 'okay, hold on a sec'

function routeWords(text, chips) {
  const words = typeof text === 'string' ? text.trim() : ''
  if (!words) return { kind: 'ignore' }
  const list = Array.isArray(chips) ? chips : []
  const ready = list.find(chip => chip && chip.kind === 'ready' && same(chip.words, words))
  if (ready && ready.segmentId) return { kind: 'ready', chip: ready }
  return { kind: 'new', words }
}

function claimPhrase(held, words) {
  const key = String(words || '').trim().toLowerCase()
  if (!key || held.has(key)) return null
  held.add(key)
  return key
}

function releasePhrase(held, key) {
  if (key) held.delete(key)
}

function holdLine(line) {
  if (typeof line !== 'string' || !line.trim()) {
    throw new Error('the price line has to be shown before the render')
  }
  return `${HOLD} · ${line.trim()}`
}

// The price line is painted, then the render is posted. A hidden capture runs in
// another process, and an in-flight render blocks the page, so the post starts only
// after the line has been on screen long enough for that shot to return. This is the
// "hold on a sec" beat, not a stall of the render request (that times the client out).
const PRICE_ON_SCREEN_MS = 2000

function afterPricePaint(wait = defaultPaintWait) {
  return wait(PRICE_ON_SCREEN_MS)
}

function defaultPaintWait(ms) {
  return new Promise(resolve => {
    const beat = () => setTimeout(resolve, ms)
    const raf = globalThis.requestAnimationFrame
    if (typeof raf === 'function') {
      raf(() => raf(beat))
      return
    }
    beat()
  })
}

function same(left, right) {
  return String(left || '').trim().toLowerCase() === String(right || '').trim().toLowerCase()
}

// ---- graph.mjs ----
// Her moves, the logic half: the pose columns, the kind groups folded past six, the arrows a pose change draws
// through the gap, and the route builder that refuses a clip which does not start where the last one ended.
// Pure functions over the set the call screen already loads (/clips), so the page's rules are proven by
// `node --test` without a window. Nothing here stores anything: the route being built lives in memory while the
// page is open, and the only thing that is saved is a named route, on the set's own routes.json through /routes.
const FOLD_AT = 6

const KIND_ORDER = ['base', 'spark', 'closer', 'bridge', 'enter', 'exit']
const KIND_LABEL = {
  base: 'a rest',
  spark: 'a reaction',
  closer: 'a move that changes pose',
  bridge: 'a walk to another set',
  enter: 'an entrance',
  exit: 'an exit'
}

// the short names a group label and a fold row use (DESIGN §4: "Reactions (8) ▸ show all")
const KIND_TITLE = {
  base: 'Rest clips', spark: 'Reactions', closer: 'Moves', bridge: 'Walks', enter: 'Entrances', exit: 'Exits'
}

// geometry: a column per pose, a card per clip, a gap between columns that the arrows are routed through, and the
// clear band under the pose boxes (LANE_Y) that an arrow travels along when it has to cross other columns
const COL_W = 268
const PAD = 10
const HEAD_H = 56
const LANE_GAP = 12
const CARD_H = 58
const CARD_GAP = 10
const GROUP_GAP = 12
const FOLD_H = 30
const LABEL_H = 16

const LANE = HEAD_H + LANE_GAP / 2

function poseName(set, anchorId) {
  const anchor = set && set.anchors ? set.anchors[anchorId] : null
  return anchor && anchor.name ? anchor.name : String(anchorId)
}

// the primary pose first (the one she rests on), then the rest in the set's own order
function poseOrder(set) {
  const ids = Object.keys((set && set.anchors) || {})
  const primary = set && set.primaryAnchor
  return ids.includes(primary) ? [primary, ...ids.filter(id => id !== primary)] : ids
}

function foldKey(anchorId, kind) {
  return `${anchorId}|${kind}`
}

function clipRow(set, segment) {
  return {
    id: segment.id, name: segment.name, kind: segment.kind, state: segment.state,
    playable: segment.state === 'ready',
    loop: segment.anchorIn === segment.anchorOut,
    anchorIn: segment.anchorIn, anchorOut: segment.anchorOut,
    // the page draws the clip's own peak picture off this file, so the card has to carry it
    file: segment.file, durationMs: segment.durationMs, anchorMatch: segment.anchorMatch
  }
}

// One column per pose, the clips that START there grouped by kind in KIND_ORDER. A group past FOLD_AT folds to one
// row until it is opened (opened is a plain object keyed by foldKey); a folded group stays in place so the column
// keeps its shape. A pose with nothing in it is still a column: an arrow needs somewhere to land.
function poseColumns(set, opened = {}) {
  const segments = (set && set.segments) || []
  return poseOrder(set).map(anchorId => {
    const mine = segments.filter(segment => segment.anchorIn === anchorId)
    const groups = KIND_ORDER.filter(kind => mine.some(segment => segment.kind === kind)).map(kind => {
      const rows = mine.filter(segment => segment.kind === kind).map(segment => clipRow(set, segment))
        .sort((a, b) => String(a.name).localeCompare(String(b.name)))
      const key = foldKey(anchorId, kind)
      const folded = rows.length > FOLD_AT && !opened[key]
      return { kind, label: KIND_TITLE[kind], count: rows.length, foldKey: key, folded, clips: folded ? [] : rows }
    })
    return {
      anchorId, name: poseName(set, anchorId), still: set.anchors[anchorId].still,
      primary: anchorId === (set && set.primaryAnchor), clips: mine.length, empty: mine.length === 0, groups
    }
  })
}

// Where every card sits. Shared by graphSize, cardAt, labelAt and arrows so the picture and the paths never disagree.
function layout(columns) {
  const cards = new Map()
  const folds = new Map()
  const labels = new Map()
  columns.forEach((column, index) => {
    const x = index * COL_W + PAD
    const w = COL_W - 2 * PAD
    let y = HEAD_H + LANE_GAP
    for (const group of column.groups) {
      labels.set(group.foldKey, { key: group.foldKey, x, y, w, h: LABEL_H, anchorId: column.anchorId,
        kind: group.kind, count: group.count, text: `${group.label} · ${group.count}` })
      y += LABEL_H
      if (group.folded) {
        folds.set(group.foldKey, { key: group.foldKey, x, y, w, h: FOLD_H, anchorId: column.anchorId, label: group.label, count: group.count })
        y += FOLD_H + GROUP_GAP
        continue
      }
      for (const item of group.clips) {
        cards.set(item.id, { id: item.id, x, y, w, h: CARD_H, anchorId: column.anchorId, kind: group.kind })
        y += CARD_H + CARD_GAP
      }
      y += GROUP_GAP
    }
    column.head = { x, y: 0, w, h: HEAD_H }
    column.height = Math.max(y, HEAD_H + CARD_H)
  })
  return {
    cards, folds, labels,
    width: Math.max(columns.length * COL_W, COL_W),
    height: Math.max(0, ...columns.map(column => column.height))
  }
}

function graphSize(columns) {
  const laid = layout(columns)
  return { width: laid.width, height: laid.height }
}

function cardAt(columns, clipId) {
  return layout(columns).cards.get(clipId) || null
}

// where a folded group's one row sits, so the row and the cards can never be laid out by two different rules
function foldAt(columns, foldKey) {
  return layout(columns).folds.get(foldKey) || null
}

// where a group's label sits (DESIGN §4: "each group under a small label with its count")
function labelAt(columns, foldKey) {
  return layout(columns).labels.get(foldKey) || null
}

// The peak picture a card shows: the frame half way through the clip. /clips carries the length, not a still, so the
// page pauses the clip at its middle — which is what §11.7's "peak still" means, and what §5.7 already does for the
// call screen's blurred fill.
function peakSeconds(segment) {
  const ms = Number(segment && segment.durationMs)
  return Number.isFinite(ms) && ms > 0 ? ms / 2000 : 0
}

// A clip that ends on another pose draws an arrow from its card, out into the gap beside it, down (or up) to the
// clear band under the pose boxes, across that band, and into the bottom of the pose it lands on. Travelling along
// the band is what keeps the line off the cards of any column it crosses (DESIGN §4: "never across a card").
// A clip that ends where it started draws no arrow: its card carries the loop mark instead.
function arrows(set, columns) {
  const laid = layout(columns)
  const byPose = new Map(columns.map((column, index) => [column.anchorId, { index, head: column.head }]))
  const list = []
  columns.forEach((column, index) => {
    for (const group of column.groups) {
      for (const item of group.clips) {
        if (item.anchorOut === item.anchorIn) {
          continue
        }
        const card = laid.cards.get(item.id)
        const target = byPose.get(item.anchorOut)
        if (!card || !target) {
          continue
        }
        const forward = target.index > index
        const edgeX = forward ? card.x + card.w : card.x
        const gapX = forward ? edgeX + PAD / 2 : edgeX - PAD / 2
        const fromY = card.y + card.h / 2
        const toX = target.head.x + target.head.w / 2
        const toY = target.head.y + target.head.h
        list.push({
          from: item.id, to: item.anchorOut, targetPose: item.anchorOut, playable: item.playable,
          fromPt: { x: edgeX, y: fromY }, toPt: { x: toX, y: toY }, lane: LANE,
          d: `M${edgeX} ${fromY} H${gapX} V${LANE} H${toX} V${toY}`
        })
      }
    }
  })
  return list
}

// --- the route being built: in memory only, never a setting ---

function startRoute(set) {
  return { ids: [], pose: (set && set.primaryAnchor) || null }
}

function endPose(set, route) {
  return route && route.pose ? route.pose : (set && set.primaryAnchor) || null
}

function poseAfter(set, ids) {
  let pose = (set && set.primaryAnchor) || null
  for (const id of ids) {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    if (!segment) {
      return pose
    }
    pose = segment.anchorOut
  }
  return pose
}

const REFUSED = {
  missing: segment => `“${segment.id}” is missing: its clip file is gone, so it cannot play.`,
  rejected: segment => `“${segment.id}” was set aside: her last picture did not match the pose closely enough.`
}

// The one rule the whole page turns on: the next clip must start where the last one ended. A clip that does not is
// refused with the reason, in the set's own pose names, and never enters the route.
function appendClip(set, route, clipId) {
  const current = route || startRoute(set)
  if (!clipId) {
    return { ok: false, route: current, reason: 'no clip was given.' }
  }
  const segment = ((set && set.segments) || []).find(item => item.id === clipId)
  if (!segment) {
    return { ok: false, route: current, reason: `“${clipId}” is not in this set.` }
  }
  if (segment.state !== 'ready') {
    return { ok: false, route: current, reason: (REFUSED[segment.state] || REFUSED.missing)(segment) }
  }
  const pose = endPose(set, current)
  if (segment.anchorIn !== pose) {
    return { ok: false, route: current,
      reason: `“${segment.id}” starts on the ${poseName(set, segment.anchorIn)} pose; the next clip must start on the ${poseName(set, pose)} pose.` }
  }
  const ids = [...current.ids, segment.id]
  return { ok: true, route: { ids, pose: segment.anchorOut }, reason: null }
}

function undoRoute(set, route) {
  const ids = (route ? route.ids : []).slice(0, -1)
  return { ids, pose: poseAfter(set, ids) }
}

function clearRoute() {
  return { ids: [], pose: null }
}

function routeChips(set, route) {
  return ((route && route.ids) || []).map(id => {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    return segment
      ? { id, name: segment.name, kind: segment.kind, loop: segment.anchorIn === segment.anchorOut, playable: segment.state === 'ready' }
      : { id, name: id, kind: null, loop: false, playable: false }
  })
}

// Saving asks two questions: a name, and that the route ends on a rest clip (the set's own rule, mirrored here so
// the page can say it before a round trip; the server checks again and refuses).
function canSave(set, route, name) {
  const ids = (route && route.ids) || []
  const trimmed = (name || '').trim()
  if (!trimmed) {
    return { ok: false, reason: 'give the route a name first.' }
  }
  if (!ids.length) {
    return { ok: false, reason: 'the route has no clips yet.' }
  }
  const last = ((set && set.segments) || []).find(item => item.id === ids[ids.length - 1])
  if (!last || last.kind !== 'base') {
    return { ok: false, reason: `the route ends on the ${poseName(set, endPose(set, route))} pose; a route must end on a rest clip.` }
  }
  return { ok: true, name: trimmed, ids }
}

function savedRoute(set, route, name) {
  return { name: (name || '').trim(), ids: [...((route && route.ids) || [])] }
}

// What the server keeps is {name: [ids]}: loading one back must give the same clips in the same order, or say
// exactly what is wrong with it.
function loadSavedRoute(set, routes, name) {
  const ids = routes && Array.isArray(routes[name]) ? routes[name] : null
  if (!ids) {
    return { ok: false, reason: `no route named “${name}” is saved beside this set.` }
  }
  let pose = (set && set.primaryAnchor) || null
  for (const id of ids) {
    const segment = ((set && set.segments) || []).find(item => item.id === id)
    if (!segment) {
      return { ok: false, reason: `the saved route “${name}” names “${id}”, which this set does not have.` }
    }
    if (segment.anchorIn !== pose) {
      return { ok: false, reason: `the saved route “${name}” goes to “${id}” from the ${poseName(set, pose)} pose, but that clip starts on the ${poseName(set, segment.anchorIn)} pose.` }
    }
    pose = segment.anchorOut
  }
  return { ok: true, route: { ids: [...ids], pose } }
}

function emptySetLine(set) {
  return set && set.segments && set.segments.length === 0 ? `${set.name}: 0 clips` : null
}

function needsShade(width, boxWidth) {
  return Number.isFinite(boxWidth) && boxWidth > 0 && width > boxWidth + 2
}

function asideLine(segment, poseName, bar) {
  const name = segment && segment.name || 'This clip'
  if (!segment || segment.state === 'missing') {
    return `${name}: the file is missing. Rebuild the set or remove it from the list.`
  }
  const score = segment.anchorMatch == null || Number.isNaN(Number(segment.anchorMatch))
    ? 'unscored'
    : Number(segment.anchorMatch).toFixed(2)
  const pose = poseName || 'its'
  const barText = bar == null || Number.isNaN(Number(bar))
    ? 'avatar_map.anchor_match_min is not set'
    : `avatar_map.anchor_match_min ${Number(bar).toFixed(2)}`
  return `${name}: set aside when the set was built. Its last picture matched the "${pose}" pose at ${score}; the bar is ${barText}.`
}

function healthCounts(segments) {
  const list = segments || []
  return {
    ready: list.filter(segment => segment.state === 'ready').length,
    aside: list.filter(segment => segment.state === 'rejected').length,
    missing: list.filter(segment => segment.state === 'missing').length
  }
}

function poseStandIn(segments, anchorId) {
  return (segments || []).find(segment => segment && segment.state === 'ready' && segment.anchorIn === anchorId) || null
}

// ---- moves.mjs ----
// The Her moves page (/moves): every set, one column per pose, every clip grouped by kind under its pose, and the
// route being built beside them. The girl comes from the session she is focused on; the route takes no parameter
// (DESIGN §11.3). Everything here lives in memory while the page is open — the group fold is a plain map for this
// session only (§11.1) — and the one thing that is saved is a NAMED route, on the set's own routes.json through
// /routes, never a Hermes setting and never storage.
//
// Pictures without a still door: hermes-media:// streams audio and video only (media.mjs:1-4) and /clips carries no
// peak frame, so every picture here is a paused video. The pose box shows a ready clip that starts on that pose held
// at its first frame — which IS the pose still (§5.7) — and a card shows the clip held half way through, its peak
// (§11.7). A clip with no file, or one that was set aside, gets a dashed placeholder that says why, never a false
// picture.

const MOVES_EMPTY_NOTE = 'Nothing is built for this set yet. Making a set runs off the call, on her plan, with no local GPU — you see the quote first.'
const MOVES_MAKE_NOTE = 'Making a set runs off the call, so this button only says what is coming.'
const MOVES_SAVED_NOTE = 'A saved route is checked again when it is saved: every clip must start where the last one ended, and the route must end on a rest clip.'
const MOVES_NOTHING_TO_PLAY = 'there is nothing to play yet.'

const $moves = atom({
  setId: null, set: null, sets: [], routes: {}, opened: {}, route: { ids: [], pose: null }, name: '',
  girl: '', message: null, note: null, error: null, loading: false, saving: false, boxWidth: null, detail: null
})

const patchMoves = changes => $moves.set({ ...$moves.get(), ...changes })
const failure = error => String((error && error.message) || error)

// The one writer for the page. Every rule it applies is in graph.mjs, so what the page does and what the tests
// prove cannot drift apart.
function createMoves({ rest, navigate, play, girl }) {
  const state = () => $moves.get()
  const folds = {}

  async function load(setId = null) {
    patchMoves({ loading: true, error: null })
    try {
      const library = await rest('/library')
      const clips = await rest(setId ? `/clips?sceneSet=${encodeURIComponent(setId)}` : '/clips')
      const saved = await rest(`/routes?sceneSet=${encodeURIComponent(clips.sceneSet)}`)
      const opened = folds[clips.sceneSet] ? { ...folds[clips.sceneSet] } : {}
      patchMoves({ loading: false, error: null, sets: (library && library.sceneSets) || [], setId: clips.sceneSet,
        set: clips, routes: (saved && saved.routes) || {}, opened, route: startRoute(clips), name: '',
        message: null, note: null, detail: null, girl: (girl && girl()) || '' })
      return clips
    } catch (error) {
      patchMoves({ loading: false, error: failure(error) })
      return null
    }
  }

  return {
    load,
    select: setId => load(setId),
    fold: key => {
      const opened = { ...state().opened }
      if (opened[key]) {
        delete opened[key]
      } else {
        opened[key] = true
      }
      patchMoves({ opened })
      if (state().setId) {
        folds[state().setId] = { ...opened }
      }
      return { ok: true, opened }
    },
    add: clipId => {
      const { set, route } = state()
      if (!set) {
        return { ok: false, reason: 'no set is open yet.' }
      }
      const result = appendClip(set, route, clipId)
      patchMoves(result.ok ? { route: result.route, message: null } : { message: result.reason })
      return result
    },
    undo: () => {
      const route = undoRoute(state().set, state().route)
      patchMoves({ route, message: null })
      return { ok: true, route }
    },
    clear: () => {
      const route = clearRoute()
      patchMoves({ route, message: null })
      return { ok: true, route }
    },
    name: name => patchMoves({ name }),
    openSaved: name => {
      const { set, routes } = state()
      const loaded = loadSavedRoute(set, routes, name)
      patchMoves(loaded.ok ? { route: loaded.route, name, message: null, note: `Opened “${name}”.` }
        : { message: loaded.reason })
      return loaded
    },
    // saving is the only write the page makes: PUT the whole named map for this set, and show what came back
    save: async () => {
      const { set, route, name, routes } = state()
      const verdict = canSave(set, route, name)
      if (!verdict.ok) {
        patchMoves({ message: verdict.reason })
        return verdict
      }
      patchMoves({ saving: true, message: null })
      try {
        const answer = await rest('/routes', { method: 'PUT',
          body: { sceneSet: set.sceneSet, routes: { ...routes, [verdict.name]: verdict.ids } } })
        patchMoves({ saving: false, routes: (answer && answer.routes) || { ...routes, [verdict.name]: verdict.ids },
          note: `Saved “${verdict.name}”.` })
        return { ok: true, name: verdict.name, ids: verdict.ids }
      } catch (error) {
        patchMoves({ saving: false, error: failure(error) })
        return { ok: false, reason: failure(error) }
      }
    },
    play: async () => {
      const { route } = state()
      if (!route.ids.length) {
        patchMoves({ message: MOVES_NOTHING_TO_PLAY })
        return { ok: false }
      }
      await play(route.ids)
      navigate('/call')
      patchMoves({ message: null, note: 'Playing this route on the call.' })
      return { ok: true, ids: route.ids }
    },
    measure: width => patchMoves({ boxWidth: width }),
    inspect: id => {
      const set = state().set
      const segment = set && (set.segments || []).find(item => item.id === id)
      if (!segment) {
        return { ok: false, reason: 'that clip is not in this set.' }
      }
      patchMoves({ detail: id, message: null })
      return { ok: true, id, state: segment.state }
    },
    closeDetail: () => {
      patchMoves({ detail: null })
      return { ok: true }
    }
  }
}

// --- the page ---
//
// Children always ride in props (`children: [...]`), never as the third argument of jsx/jsxs: in react/jsx-runtime
// that argument is the KEY, so children passed there are dropped and the page renders empty.

function MovesPage({ actions }) {
  const state = useValue($moves)
  const box = useRef(null)
  useEffect(() => {
    if (!state.set && !state.loading && !state.error) {
      actions.moves.load(null)
    }
  }, [])
  useEffect(() => {
    const element = box.current
    if (!element || typeof ResizeObserver === 'undefined') {
      return
    }
    const observer = new ResizeObserver(entries => {
      if (entries[0]) {
        actions.moves.measure(entries[0].contentRect.width)
      }
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [state.set])

  if (state.error) {
    return jsxs('div', { 'data-testid': 'avatar-moves-error', className: 'flex flex-col gap-2 p-4 text-xs',
      style: { color: 'var(--ui-red)' }, children: [
      jsx('b', { children: 'Her moves could not read this profile’s library.' }),
      jsx('span', { 'data-testid': 'avatar-moves-error-text', children: state.error }),
      jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-retry',
        onClick: () => actions.moves.load(state.setId), children: 'Try again' })
    ] })
  }
  if (!state.set) {
    return jsx('p', { 'data-testid': 'avatar-moves-loading', className: 'p-4 text-xs text-(--ui-text-tertiary)',
      children: 'Reading her sets…' })
  }
  const columns = poseColumns(state.set, state.opened)
  return jsxs('div', { 'data-testid': 'avatar-moves-page', 'data-set': state.setId,
    className: 'flex h-full min-h-0 flex-col gap-2 p-2.5 text-xs', children: [
    jsx(MovesHeader, { state, actions }),
    jsx(MovesGraph, { state, actions, columns, box }),
    jsx(MovesLegend, {}),
    jsx(RouteEditor, { state, actions })
  ] })
}

function MovesHeader({ state, actions }) {
  const set = state.set
  const ready = set.segments.filter(segment => segment.state === 'ready').length
  const missing = set.segments.filter(segment => segment.state === 'missing').length
  const aside = set.segments.filter(segment => segment.state === 'rejected').length
  return jsxs('div', { 'data-testid': 'avatar-moves-header',
    className: 'flex flex-wrap items-center gap-1.5 border-b border-(--ui-stroke-tertiary) pb-2', children: [
    jsx('b', { 'data-testid': 'avatar-moves-title', className: 'text-sm text-foreground', children: 'Her moves' }),
    state.girl ? jsx('span', { 'data-testid': 'avatar-moves-girl', className: 'text-(--ui-text-tertiary)',
      children: `· ${state.girl}` }) : null,
    ...state.sets.map(item => jsx(Button, { size: 'sm', 'aria-pressed': item.id === set.sceneSet,
      variant: item.id === set.sceneSet ? 'secondary' : 'outline', 'data-testid': `avatar-moves-set-${item.id}`,
      onClick: () => actions.moves.select(item.id), children: item.name }, item.id)),
    jsx('span', { 'data-testid': 'avatar-moves-ready', 'data-count': ready,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: 'var(--ui-green)', color: 'var(--ui-green)' },
      children: `${ready} clip${ready === 1 ? '' : 's'} ready` }),
    jsx('span', { 'data-testid': 'avatar-moves-set-aside', 'data-count': aside,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: aside ? 'rgba(255,196,107,.6)' : 'var(--ui-stroke-tertiary)',
        color: aside ? 'var(--ui-yellow)' : 'var(--ui-text-tertiary)' },
      children: `${aside} set aside` }),
    jsx('span', { 'data-testid': 'avatar-moves-missing', 'data-count': missing,
      className: 'rounded-full border px-2 py-0.5 text-[0.7rem]',
      style: { borderColor: missing ? 'var(--ui-red)' : 'var(--ui-stroke-tertiary)',
        color: missing ? 'var(--ui-red)' : 'var(--ui-text-tertiary)' },
      children: `${missing} missing` }),
    jsx('span', { className: 'flex-1' }),
    jsx(Tip, { label: MOVES_MAKE_NOTE }, jsx('button', { type: 'button', 'data-testid': 'avatar-moves-make', disabled: true,
      className: 'inline-flex h-6 items-center rounded-full border px-2.5 text-[0.7rem] text-(--ui-text-tertiary)',
      children: 'Make this set' }))
  ] })
}

function MovesGraph({ state, actions, columns, box }) {
  const size = graphSize(columns)
  const paths = arrows(state.set, columns)
  const empty = emptySetLine(state.set)
  const shade = needsShade(size.width, state.boxWidth)
  return jsxs('div', { ref: box, 'data-testid': 'avatar-moves-graph-box',
    className: 'relative min-h-0 flex-1 overflow-auto rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-surface-1)', children: [
    jsxs('svg', { 'data-testid': 'avatar-moves-graph', viewBox: `0 0 ${size.width} ${size.height}`,
      width: size.width, height: size.height, role: 'img',
      'aria-label': 'Her clips, one column per pose, grouped by kind', children: [
      ...columns.map(column => jsxs('g', { 'data-testid': `avatar-moves-col-${column.anchorId}`,
        'data-pose': column.anchorId, 'data-clips': column.clips, children: [
        jsx('rect', { x: column.head.x, y: 0, width: column.head.w, height: column.head.h, rx: 6,
          fill: 'color-mix(in srgb, var(--ui-accent) 10%, var(--ui-surface-2))',
          stroke: 'var(--ui-accent)', 'stroke-width': column.primary ? 1.5 : 1 }),
        jsx(FramePicture, { src: poseStillSrc(state.set, column.anchorId), at: 'start', width: 36, height: 52,
          box: { x: column.head.x + 6, y: 2 }, testid: `avatar-moves-pose-picture-${column.anchorId}`,
          label: `${column.name} still`, placeholder: '—' }),
        jsx('text', { x: column.head.x + 52, y: 24, fill: 'var(--ui-text-secondary)', 'font-size': 11,
          children: column.name }),
        jsx('text', { x: column.head.x + 52, y: 40, fill: 'var(--ui-text-tertiary)', 'font-size': 10,
          children: column.clips ? `${column.clips} clip${column.clips === 1 ? '' : 's'} start here` : 'no clips start here yet' }),
        ...column.groups.map(group => jsxs('g', { 'data-group': group.foldKey, 'data-count': group.count, children: [
          jsx('text', { 'data-testid': `avatar-moves-label-${group.foldKey}`, x: column.head.x + 2,
            y: groupLabelY(columns, group.foldKey), fill: 'var(--ui-text-tertiary)', 'font-size': 9.5,
            style: { letterSpacing: '.05em' }, children: groupLabelText(group) }),
          ...(group.folded
            ? [jsx(FoldRow, { group, columns, actions }, group.foldKey)]
            : group.clips.map(item => jsx(MoveCard, { item, state, actions }, item.id)))
        ] }, group.foldKey))
      ] }, column.anchorId)),
      ...paths.map(path => jsx('path', { 'data-testid': `avatar-moves-arrow-${path.from}`, d: path.d, fill: 'none',
        stroke: path.playable ? 'var(--ui-text-tertiary)' : 'var(--ui-red)', 'stroke-width': 1, 'stroke-dasharray': '4 3' }, path.from))
    ] }),
    empty ? jsxs('div', { 'data-testid': 'avatar-moves-empty',
      className: 'absolute inset-0 grid place-content-center gap-2 p-4 text-center', children: [
      jsx('b', { children: `${empty} — Make this set` }),
      jsx('span', { className: 'max-w-md text-(--ui-text-tertiary)', children: MOVES_EMPTY_NOTE }),
      jsx('button', { type: 'button', 'data-testid': 'avatar-moves-empty-make', disabled: true,
        className: 'mx-auto inline-flex h-6 items-center rounded-full border px-2.5 text-[0.7rem] text-(--ui-text-tertiary)',
        children: 'Make this set' })
    ] }) : null,
    shade ? jsx('span', { 'data-testid': 'avatar-moves-shade', 'aria-hidden': true,
      className: 'pointer-events-none absolute right-0 top-0 grid h-full w-10 place-content-center text-[0.65rem] text-(--ui-text-tertiary)',
      style: { background: 'linear-gradient(to right, transparent, var(--ui-surface-1))' }, children: 'scroll →' }) : null,
    state.detail ? jsx(AsideDetail, { state, actions }) : null
  ] })
}

// a group's label, in the shape the mockup uses: REACTIONS · 3, one row above the group it belongs to
function groupLabelText(group) {
  return `${String(group.label).toUpperCase()} · ${group.count}`
}

function groupLabelY(columns, key) {
  const label = labelAt(columns, key)
  return label ? label.y + 12 : 0
}

// The one picture component on this page. `at` is a number of seconds, 'start' (nudged to 0.04, because frame 0 is
// often unpainted) or 'end'. Inside the SVG it has to ride in a foreignObject; beside the route it is a plain video.
// A clip with no picture gets a dashed placeholder that says why, never a black box.
function FramePicture({ src, at, width, height, label, placeholder, testid, box }) {
  const place = event => {
    const node = event && event.currentTarget
    if (!node) {
      return
    }
    const duration = Math.max(0, Number(node.duration) || 0)
    const last = Math.max(0, duration - 0.08)
    const wanted = at === 'end' ? last : at === 'start' ? 0.04 : Math.max(0.04, Number(at) || 0)
    try {
      node.currentTime = last ? Math.min(wanted, last) : wanted
    } catch {
      // a clip that refuses the seek still shows its own first frame; never throw out of the handler
    }
  }
  const body = src
    ? jsx('video', { 'data-testid': testid, src, muted: true, playsInline: true, preload: 'auto',
      'aria-label': label, onLoadedMetadata: place,
      style: { width, height, display: 'block', objectFit: 'cover', borderRadius: 4,
        border: '1px solid var(--ui-stroke-tertiary)', background: 'var(--ui-surface-2)' } })
    : jsx('div', { 'data-testid': testid, 'aria-label': label,
      style: { width, height, display: 'grid', placeItems: 'center', padding: 2, borderRadius: 4, fontSize: 8,
        lineHeight: 1.15, textAlign: 'center', overflow: 'hidden', color: 'var(--ui-text-tertiary)',
        border: '1px dashed var(--ui-stroke-tertiary)' },
      children: placeholder || '—' })
  return box
    ? jsx('foreignObject', { x: box.x, y: box.y, width, height, 'data-testid': `${testid}-box`, children: body })
    : body
}

// a ready clip that starts on this pose, held at its first frame, is that pose's still (DESIGN §5.7)
function poseStillSrc(set, anchorId) {
  const standIn = poseStandIn((set && set.segments) || [], anchorId)
  return standIn && standIn.state === 'ready' ? mediaUrl(standIn.file) : ''
}

function AsideDetail({ state, actions }) {
  const set = state.set
  const segment = (set.segments || []).find(item => item.id === state.detail)
  if (!segment) {
    return null
  }
  const pose = (set.anchors || {})[segment.anchorOut] || {}
  const standIn = poseStandIn(set.segments, segment.anchorOut)
  const lastSrc = segment.state === 'missing' ? '' : mediaUrl(segment.file)
  const stillSrc = standIn && standIn.state === 'ready' ? mediaUrl(standIn.file) : ''
  return jsxs('div', { 'data-testid': 'avatar-moves-detail',
    className: 'absolute bottom-2 left-2 right-12 z-10 flex gap-3 rounded-md border border-dashed p-2',
    style: { borderColor: 'var(--ui-stroke-secondary)', background: 'var(--ui-surface-1)' }, children: [
    jsxs('div', { className: 'min-w-0 flex-1', children: [
      jsx('div', { 'data-testid': 'avatar-moves-score', className: 'text-[0.7rem]',
        children: asideLine(segment, pose.name, set.anchorMatchMin) }),
      jsx('button', { type: 'button', 'data-testid': 'avatar-moves-detail-close', className: 'mt-1 underline',
        onClick: () => actions.moves.closeDetail(), children: 'Close' })
    ] }),
    jsxs('div', { children: [
      jsx('div', { className: 'text-[0.65rem] text-(--ui-text-tertiary)', children: 'Her last picture' }),
      jsx(FramePicture, { src: lastSrc, at: 'end', width: 72, height: 120, testid: 'avatar-moves-last-picture',
        label: lastSrc ? segment.name : 'file missing — her last picture is not on disk',
        placeholder: 'file missing — her last picture is not on disk' })
    ] }),
    jsxs('div', { children: [
      jsx('div', { className: 'text-[0.65rem] text-(--ui-text-tertiary)', children: pose.name ? `${pose.name} still` : 'Pose still' }),
      jsx(FramePicture, { src: stillSrc, at: 'start', width: 72, height: 120, testid: 'avatar-moves-pose-picture',
        label: stillSrc ? (pose.name || 'pose') : 'no ready clip starts on this pose, so the still cannot play here',
        placeholder: 'no ready clip starts on this pose, so the still cannot play here' })
    ] })
  ] })
}

function FoldRow({ group, columns, actions }) {
  const row = foldAt(columns, group.foldKey)
  if (!row) {
    return null
  }
  return jsxs('g', { 'data-testid': `avatar-moves-fold-${group.foldKey}`, role: 'button', tabIndex: 0, 'aria-expanded': 'false',
    'aria-label': `${group.label} (${group.count}) show all`, onClick: () => actions.moves.fold(group.foldKey), children: [
    jsx('rect', { x: row.x, y: row.y, width: row.w, height: row.h, rx: 6, fill: 'var(--ui-surface-2)',
      stroke: 'var(--ui-stroke-tertiary)' }),
    jsx('text', { x: row.x + 10, y: row.y + 19, fill: 'var(--ui-text-secondary)', 'font-size': 11,
      children: `${group.label} (${group.count}) ▸ show all` })
  ] })
}

function MoveCard({ item, state, actions }) {
  const card = cardAt(poseColumns(state.set, state.opened), item.id)
  if (!card) {
    return null
  }
  const next = item.playable && item.anchorIn === endPose(state.set, state.route)
  const seconds = (Math.max(0.1, (item.durationMs || 0) / 1000)).toFixed(1)
  const line = item.state === 'ready'
    ? `${seconds}s · ${poseName(state.set, item.anchorIn)} → ${poseName(state.set, item.anchorOut)}`
    : item.state === 'missing' ? 'missing: the clip file is gone'
      : `set aside: matched at ${item.anchorMatch == null ? 'unscored' : Number(item.anchorMatch).toFixed(2)}`
  const peak = item.state === 'ready' ? mediaUrl(item.file) : ''
  return jsxs('g', { 'data-testid': `avatar-moves-card-${item.id}`, 'data-pose': card.anchorId, 'data-kind': item.kind,
    'data-state': item.state, 'data-next': next ? '1' : '0', role: 'button', tabIndex: 0,
    'aria-label': `${item.name}, ${seconds} seconds, ${poseName(state.set, item.anchorIn)} to ${poseName(state.set, item.anchorOut)}`,
    onClick: () => (item.state === 'ready' ? actions.moves.add(item.id) : actions.moves.inspect(item.id)), children: [
    jsx('rect', { x: card.x, y: card.y, width: card.w, height: card.h, rx: 6, fill: 'var(--ui-surface-2)',
      stroke: next ? 'var(--ui-green)' : 'var(--ui-stroke-tertiary)', 'stroke-width': next ? 1.5 : 1,
      'stroke-dasharray': item.state === 'ready' ? undefined : '3 3' }),
    jsx(FramePicture, { src: peak, at: peakSeconds(item), width: 36, height: 52,
      box: { x: card.x + 6, y: card.y + 3 }, testid: `avatar-moves-peak-${item.id}`,
      label: `${item.name} peak, half way through`, placeholder: item.state === 'missing' ? 'gone' : 'aside' }),
    jsx('text', { x: card.x + 52, y: card.y + 22, fill: 'var(--ui-text-secondary)', 'font-size': 11, children: item.name }),
    jsx('text', { x: card.x + 52, y: card.y + 36, fill: 'var(--ui-text-tertiary)', 'font-size': 10, children: line }),
    item.loop ? jsx('text', { 'data-testid': `avatar-moves-loop-${item.id}`, x: card.x + card.w - 8, y: card.y + card.h - 6,
      'text-anchor': 'end', fill: 'var(--ui-text-tertiary)', 'font-size': 9.5,
      children: `↺ back to ${poseName(state.set, item.anchorOut)}` }) : null
  ] })
}

function MovesLegend() {
  const chip = (key, text, style) => jsx('span', {
    className: 'rounded-full border px-2 py-0.5 text-[0.65rem] text-(--ui-text-tertiary)',
    style: style || { borderColor: 'var(--ui-stroke-tertiary)' }, children: text }, key)
  return jsxs('div', { 'data-testid': 'avatar-moves-legend', className: 'flex flex-wrap gap-1.5', children: [
    chip('order', 'Rest clips → Reactions → Moves → Walks'),
    chip('ring', 'green ring = can come next', { borderColor: 'var(--ui-green)' }),
    chip('pose', 'gold box = a pose', { borderColor: 'var(--ui-accent)' }),
    chip('loop', '↺ = ends on the pose it began on'),
    chip('dashed', 'dashed card = set aside or missing')
  ] })
}

function RouteEditor({ state, actions }) {
  const chips = routeChips(state.set, state.route)
  const saved = Object.keys(state.routes || {})
  return jsxs('div', { 'data-testid': 'avatar-moves-editor',
    className: 'flex flex-wrap gap-3 border-t border-(--ui-stroke-tertiary) pt-2', children: [
    jsxs('div', { className: 'min-w-64 flex-1', children: [
      jsx('h5', { className: 'mb-1 text-(--ui-text-secondary)', children: 'Route being built' }),
      jsxs('div', { 'data-testid': 'avatar-moves-route', 'data-count': chips.length,
        className: 'flex min-h-6 flex-wrap gap-1', children: [
        chips.length
          ? chips.map((chip, index) => jsx('span', {
            'data-testid': `avatar-moves-chip-${index}`, 'data-loop': chip.loop ? '1' : '0', title: chip.name,
            className: 'inline-flex items-center gap-1 rounded-full border border-(--ui-stroke-tertiary) px-2 py-0.5 text-[0.7rem]',
            children: `${index + 1}. ${chip.name}${chip.loop ? ' ↺' : ''}` }, `${chip.id}-${index}`))
          : jsx('span', { 'data-testid': 'avatar-moves-route-empty', className: 'text-[0.7rem] text-(--ui-text-tertiary)',
            children: 'Tap a clip to start the route.' })
      ] }),
      jsx('div', { 'data-testid': 'avatar-moves-rule', className: 'mt-1 text-[0.7rem] text-(--ui-text-tertiary)',
        children: `Next clip must start where the last one ended: ${poseName(state.set, endPose(state.set, state.route))}.` }),
      state.message ? jsx('div', { 'data-testid': 'avatar-moves-message', role: 'alert',
        className: 'mt-1 text-[0.7rem]', style: { color: 'var(--ui-yellow)' }, children: state.message }) : null,
      state.note ? jsx('div', { 'data-testid': 'avatar-moves-note',
        className: 'mt-1 text-[0.7rem] text-(--ui-green)', children: state.note }) : null,
      jsxs('div', { className: 'mt-1.5 flex flex-wrap items-center gap-1.5', children: [
        jsx(Input, { 'data-testid': 'avatar-moves-name', value: state.name, placeholder: 'Name this route to save it',
          spellCheck: false, onChange: event => actions.moves.name(event.target.value) }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-undo', onClick: actions.moves.undo,
          children: 'Undo' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-clear', onClick: actions.moves.clear,
          children: 'Clear' }),
        jsx(Button, { size: 'sm', variant: 'secondary', 'data-testid': 'avatar-moves-save', disabled: state.saving,
          onClick: actions.moves.save, children: 'Save' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-moves-play', onClick: actions.moves.play,
          children: 'Play on the call' })
      ] })
    ] }),
    jsxs('div', { className: 'min-w-52', children: [
      jsx('h5', { className: 'mb-1 text-(--ui-text-secondary)', children: 'Saved routes' }),
      saved.length
        ? saved.map(name => jsx('button', { type: 'button', 'data-testid': `avatar-moves-saved-${name}`,
          className: 'block w-full truncate text-left font-mono text-[0.7rem] underline',
          onClick: () => actions.moves.openSaved(name),
          children: `${name} · ${(state.routes[name] || []).length} clips` }, name))
        : jsx('span', { 'data-testid': 'avatar-moves-saved-none', className: 'text-[0.7rem] text-(--ui-text-tertiary)',
          children: 'No route is saved beside this set yet.' }),
      jsx('p', { className: 'mt-1 text-[0.65rem] text-(--ui-text-tertiary)', children: MOVES_SAVED_NOTE })
    ] })
  ] })
}

// AC 42: the sidebar row this page is reached by, the shape the kanban plugin uses (ROUTES_AREA page + this row).
const MOVES_SIDEBAR = { id: 'moves', area: SIDEBAR_NAV_AREA, order: 40,
  data: { path: '/moves', label: 'Her moves', codicon: 'device-camera-video' } }

// ---- lipsync.mjs ----
// Canvas port of t_563ae245 speak() / viseme_jaw_teeth: jaw split + teeth in the gap, rest frames identity.
// Driven from host.voice.playback() RMS. Never a second player. Never ffmpeg. Never OpenCV at call time.

const DEMO_MOUTH = { x: 300, y: 500, w: 180, h: 120 }
const DEMO_SIZE = [768, 1280]

const TEETH = [236, 220, 208]
const TEETH_LINE = [176, 162, 150]
const GUM = [168, 90, 96]
const CAVITY = [70, 42, 52]

function amountFromEnvelope(envelope, nowMs, { liveLipsync = false, interrupted = false } = {}) {
  if (liveLipsync !== true) {
    return 0
  }
  if (interrupted) {
    return 0
  }
  if (!envelope) {
    return 0
  }
  const sample = currentRms(envelope, nowMs)
  if (!(sample > 0)) {
    return 0
  }
  return sample > 1 ? 1 : sample
}

function currentRms(envelope, nowMs) {
  const rms = envelope.rms
  if (typeof rms === 'number') {
    return Number.isFinite(rms) ? rms : 0
  }
  if (!Array.isArray(rms) || rms.length === 0) {
    return 0
  }
  if (rms.length === 1) {
    const only = Number(rms[0])
    return Number.isFinite(only) ? only : 0
  }
  const started = Number(envelope.startedAtMs)
  const now = Number(nowMs)
  if (!Number.isFinite(started) || !Number.isFinite(now) || now < started) {
    return 0
  }
  const fps = Number(envelope.fps)
  const rate = Number.isFinite(fps) && fps > 0 ? fps : 50
  const index = Math.floor((now - started) * rate / 1000)
  if (index < 0 || index >= rms.length) {
    return 0
  }
  const sample = Number(rms[index])
  return Number.isFinite(sample) ? sample : 0
}

function mouthBoxFor(clip, videoSize) {
  const native = clip && clip.mouthBox
  if (native && Number.isFinite(Number(native.x)) && Number.isFinite(Number(native.y))
      && Number(native.w) > 0 && Number(native.h) > 0) {
    return { x: Number(native.x), y: Number(native.y), w: Number(native.w), h: Number(native.h) }
  }
  const srcW = (videoSize && videoSize[0]) || DEMO_SIZE[0]
  const srcH = (videoSize && videoSize[1]) || DEMO_SIZE[1]
  return {
    x: DEMO_MOUTH.x * srcW / DEMO_SIZE[0],
    y: DEMO_MOUTH.y * srcH / DEMO_SIZE[1],
    w: DEMO_MOUTH.w * srcW / DEMO_SIZE[0],
    h: DEMO_MOUTH.h * srcH / DEMO_SIZE[1]
  }
}

function mapCoverBox(box, srcW, srcH, dstW, dstH, fit = 'cover') {
  if (!box || !(srcW > 0) || !(srcH > 0) || !(dstW > 0) || !(dstH > 0)) {
    return null
  }
  const scale = fit === 'contain'
    ? Math.min(dstW / srcW, dstH / srcH)
    : Math.max(dstW / srcW, dstH / srcH)
  const ox = (dstW - srcW * scale) / 2
  const oy = (dstH - srcH * scale) / 2
  return {
    x: Math.round(box.x * scale + ox),
    y: Math.round(box.y * scale + oy),
    w: Math.round(box.w * scale),
    h: Math.round(box.h * scale)
  }
}

function speakMouth(data, width, height, box, amount) {
  const out = new Uint8ClampedArray(data)
  if (!(amount > 0.04) || !box) {
    return out
  }
  const x0 = Math.max(0, Math.floor(box.x))
  const y0 = Math.max(0, Math.floor(box.y))
  const bw = Math.min(width - x0, Math.floor(box.w))
  const bh = Math.min(height - y0, Math.floor(box.h))
  if (bw < 4 || bh < 4) {
    return out
  }
  const crop = new Uint8ClampedArray(bw * bh * 4)
  for (let y = 0; y < bh; y++) {
    const src = ((y0 + y) * width + x0) * 4
    crop.set(data.subarray(src, src + bw * 4), y * bw * 4)
  }
  const split = Math.max(2, Math.round(bh * 0.45))
  const open = Math.min(0.62 * bh, Math.max(1, (28 + 58 * amount) * (bh / 120)))
  const up = Math.round(open * 0.55)
  const down = Math.round(open * 0.45)
  const upper = shiftRows(crop, bw, bh, -up)
  const lower = shiftRows(crop, bw, bh, down)
  const spoken = new Uint8ClampedArray(crop.length)
  spoken.set(upper.subarray(0, split * bw * 4), 0)
  spoken.set(lower.subarray(split * bw * 4), split * bw * 4)
  fillCavity(spoken, bw, bh, split, open)
  for (let y = 0; y < bh; y++) {
    const dst = ((y0 + y) * width + x0) * 4
    out.set(spoken.subarray(y * bw * 4, (y + 1) * bw * 4), dst)
  }
  return out
}

function shiftRows(src, width, height, dy) {
  const dst = new Uint8ClampedArray(src.length)
  const stride = width * 4
  for (let y = 0; y < height; y++) {
    let sy = y - dy
    if (sy < 0) sy = 0
    if (sy >= height) sy = height - 1
    dst.set(src.subarray(sy * stride, (sy + 1) * stride), y * stride)
  }
  return dst
}

function fillCavity(rgba, width, height, split, open) {
  const cx = width / 2
  const cy = split
  const rx = Math.max(2, width * 0.42)
  const ry = Math.max(2, open * 0.95)
  const teethTop = split - Math.max(1, Math.round(open * 0.22))
  const teethBot = split + Math.max(1, Math.round(open * 0.28))
  const gumTop = split - Math.max(2, Math.round(open * 0.48))
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const dx = (x - cx) / rx
      const dy = (y - cy) / ry
      if (dx * dx + dy * dy > 1) continue
      const i = (y * width + x) * 4
      let color = CAVITY
      if (y >= gumTop && y < teethTop) color = GUM
      else if (y >= teethTop && y <= teethBot) color = Math.abs(y - split) <= 1 ? TEETH_LINE : TEETH
      rgba[i] = color[0]
      rgba[i + 1] = color[1]
      rgba[i + 2] = color[2]
      rgba[i + 3] = 255
    }
  }
}

function paintLipsyncFrame(canvas, video, { amount, box, fit = 'cover' } = {}) {
  if (!canvas || typeof canvas.getContext !== 'function') return 0
  const ctx = canvas.getContext('2d')
  if (!ctx) return 0
  const dstW = canvas.width
  const dstH = canvas.height
  if (!(dstW > 0) || !(dstH > 0)) return 0
  ctx.clearRect(0, 0, dstW, dstH)
  const level = amount > 0.04 ? amount : 0
  if (!level || !box) return 0
  const srcW = (video && video.videoWidth) || dstW
  const srcH = (video && video.videoHeight) || dstH
  const mapped = mapCoverBox(box, srcW, srcH, dstW, dstH, fit)
  if (!mapped || mapped.w < 4 || mapped.h < 4) return 0
  // Never sample the playing <video>. hermes-media streams taint a file:// canvas,
  // and a read-then-catch used to wipe the mouth every frame (AC 44). Rest stays
  // identity (clear overlay). Open paints speak() into generated pixels.
  const spoken = speakMouth(
    new Uint8ClampedArray(mapped.w * mapped.h * 4),
    mapped.w,
    mapped.h,
    { x: 0, y: 0, w: mapped.w, h: mapped.h },
    level,
  )
  const img = typeof ImageData === 'function'
    ? new ImageData(spoken, mapped.w, mapped.h)
    : { data: spoken, width: mapped.w, height: mapped.h }
  try {
    ctx.putImageData(img, mapped.x, mapped.y)
  } catch {
    return 0
  }
  return level
}

// ---- packs.mjs ----
// Still packs page (/packs) and the one Look dropdown used on the call, on Make a pack, on the pack list,
// and on Use this one. A look with no ready clips is listed, disabled, with its reason. The call never
// writes a look; picking one is the only write.

const $packs = atom({ looks: [], look: null, packs: [], name: '', filter: null, setId: '', message: null, error: null })

const patchPacks = changes => $packs.set({ ...$packs.get(), ...changes })

function LookSelect({ looks, picked, onPick, testId = 'avatar-look', requireReady = true }) {
  const [open, setOpen] = useState(false)
  const rows = Array.isArray(looks) ? looks : []
  const selected = rows.find(row => row.id === picked)
  const label = selected ? selected.name : PICK_A_LOOK
  const red = !selectedLook(picked)
  return jsxs('div', { className: 'relative inline-block', 'data-testid': testId, children: [
    jsx('button', {
      type: 'button', 'data-testid': `${testId}-button`, 'aria-haspopup': 'listbox', 'aria-expanded': open,
      className: `rounded-full border px-2.5 py-1 text-xs ${red ? 'border-red-500 text-red-600' : 'border-(--ui-stroke-secondary)'}`,
      onClick: () => setOpen(!open), children: label
    }),
    open ? jsx('div', {
      role: 'listbox', 'data-testid': `${testId}-menu`,
      className: 'absolute z-30 mt-1 min-w-56 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg) py-1 shadow',
      children: rows.map(row => {
        const blocked = requireReady && !row.ready
        return jsx('button', {
          type: 'button', role: 'option', 'data-testid': `${testId}-option-${row.id}`,
          'aria-disabled': blocked, disabled: blocked,
          title: row.ready ? row.name : (row.reason || NO_CLIPS_YET),
          className: `block w-full px-3 py-1.5 text-left text-xs ${blocked ? 'cursor-not-allowed opacity-50' : ''}`,
          onClick: () => { if (blocked) return; onPick(row.id); setOpen(false) },
          children: optionLabel(row)
        }, row.id)
      })
    }) : null
  ] })
}

function createPacks({ rest, girl }) {
  async function refresh() {
    const state = $packs.get()
    const looks = await rest('/looks')
    const query = state.filter ? `?look=${encodeURIComponent(state.filter)}` : ''
    const listed = await rest(`/packs${query}`)
    patchPacks({ looks: looks.looks || [], packs: listed.packs || [], error: null })
    return looks
  }
  return {
    refresh,
    setLook: look => { patchPacks({ look }); return refresh() },
    setFilter: look => { patchPacks({ filter: look }); return refresh() },
    setName: name => patchPacks({ name }),
    setSetId: setId => patchPacks({ setId }),
    async make() {
      const state = $packs.get()
      if (!state.look) {
        patchPacks({ error: PICK_A_LOOK })
        return
      }
      try {
        await rest('/packs', { method: 'POST', body: { look: state.look, name: state.name } })
        patchPacks({ name: '', message: 'pack made', error: null })
        await refresh()
      } catch (error) {
        patchPacks({ error: String(error && error.message || error) })
      }
    },
    async useThis(packId, stillId) {
      const state = $packs.get()
      if (!state.look) {
        patchPacks({ error: PICK_A_LOOK })
        return
      }
      if (!state.setId) {
        patchPacks({ error: 'a scene set is required' })
        return
      }
      try {
        await rest('/packs/anchor', { method: 'POST', body: { look: state.look, pack: packId, still: stillId, sceneSet: state.setId } })
        patchPacks({ message: 'anchor set', error: null })
      } catch (error) {
        patchPacks({ error: String(error && error.message || error) })
      }
    },
    girl
  }
}

function PacksPage({ actions }) {
  const state = useValue($packs)
  const filtered = state.filter ? (state.packs || []).filter(pack => pack.look === state.filter) : (state.packs || [])
  return jsxs('div', { 'data-testid': 'avatar-packs', className: 'flex h-full flex-col gap-3 p-3 text-sm', children: [
    jsxs('div', { className: 'flex flex-wrap items-center gap-2', children: [
      jsx('b', { children: 'Still packs' }),
      jsx(LookSelect, { looks: state.looks, picked: state.look, onPick: look => actions.packs.setLook(look), testId: 'avatar-packs-look', requireReady: false }),
      jsx(Input, { value: state.name || '', placeholder: 'pack name', 'data-testid': 'avatar-packs-name',
        onChange: event => actions.packs.setName(event.target.value) }),
      jsx(Button, { size: 'sm', 'data-testid': 'avatar-packs-make', onClick: () => actions.packs.make(), children: 'Make a pack' })
    ] }),
    jsxs('div', { className: 'flex flex-wrap items-center gap-2', children: [
      jsx('span', { className: 'text-xs text-(--ui-text-tertiary)', children: 'Show' }),
      jsx(LookSelect, { looks: state.looks, picked: state.filter, onPick: look => actions.packs.setFilter(look), testId: 'avatar-packs-filter', requireReady: false }),
      jsx(Input, { value: state.setId || '', placeholder: 'scene set for Use this one', 'data-testid': 'avatar-packs-set',
        onChange: event => actions.packs.setSetId(event.target.value) })
    ] }),
    state.error ? jsx('p', { 'data-testid': 'avatar-packs-error', className: 'text-xs text-red-600', children: state.error }) : null,
    state.message ? jsx('p', { 'data-testid': 'avatar-packs-message', className: 'text-xs', children: state.message }) : null,
    jsx('div', { className: 'min-h-0 flex-1 overflow-auto', children: filtered.map(pack => jsxs('div', {
      'data-testid': `avatar-pack-${pack.id}`, className: 'mb-3 rounded-md border border-(--ui-stroke-tertiary) p-2',
      children: [
        jsxs('div', { className: 'mb-1 flex items-baseline gap-2', children: [
          jsx('b', { children: pack.name }),
          jsx('span', { 'data-testid': `avatar-pack-look-${pack.id}`, className: 'text-xs text-(--ui-text-tertiary)', children: pack.look ? lookName(pack.look) : 'no look' })
        ] }),
        (pack.stills || []).map(still => jsxs('div', { className: 'flex items-center gap-2 text-xs', children: [
          jsx('span', { children: still.name || still.id }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': `avatar-pack-use-${pack.id}-${still.id}`,
            onClick: () => actions.packs.useThis(pack.id, still.id), children: 'Use this one' })
        ] }, still.id))
      ]
    }, pack.id)) })
  ] })
}

const PACKS_SIDEBAR = { id: 'packs', area: SIDEBAR_NAV_AREA, order: 41,
  data: { path: '/packs', label: 'Still packs', codicon: 'file-media' } }

// ---- review-panel.mjs ----
// Bulk review of the open set's pending clips. The pane calls the existing
// /segments/approve and /segments/reject routes once per selected clip, in the
// set's own order. Nothing here writes a manifest. A failed clip stays selected.

function outfitOf(segment) {
  const tags = segment && segment.tags
  const outfit = tags && typeof tags === 'object' ? tags.outfit : null
  if (Array.isArray(outfit)) {
    return outfit.filter(item => typeof item === 'string' && item.trim()).join(', ')
  }
  if (typeof outfit === 'string' && outfit.trim()) {
    return outfit.trim()
  }
  return ''
}

function pendingRows(set) {
  if (!set || !Array.isArray(set.segments)) {
    return []
  }
  return set.segments.filter(segment => segment && segment.state === 'pending' && typeof segment.id === 'string' && segment.id).map(segment => {
    const tags = segment.tags && typeof segment.tags === 'object' ? segment.tags : {}
    const spoken = typeof tags.words === 'string' ? tags.words.trim() : ''
    const name = typeof segment.name === 'string' && segment.name.trim() ? segment.name.trim() : segment.id
    return {
      id: segment.id,
      kind: typeof segment.kind === 'string' ? segment.kind : '',
      outfit: outfitOf(segment),
      file: typeof segment.file === 'string' ? segment.file : '',
      name,
      // The approve route refuses empty words. Keep his words when the clip has them; otherwise the clip's own name.
      words: spoken || name,
    }
  })
}

function selectNone() {
  return []
}

function selectAll(rows) {
  return rows.map(row => row.id)
}

function toggle(selected, id) {
  const next = new Set(selected)
  if (next.has(id)) {
    next.delete(id)
  } else {
    next.add(id)
  }
  return [...next]
}

function progressLine(done, total, verb) {
  const word = verb === 'reject' ? 'rejected' : 'approved'
  return `${done} of ${total} ${word}`
}

async function runSelected({ rows, selected, verb, post, onStep }) {
  if (verb !== 'approve' && verb !== 'reject') {
    throw new Error(`verb must be approve or reject, not ${verb}`)
  }
  const chosen = new Set(selected)
  const order = rows.filter(row => chosen.has(row.id))
  if (order.length === 0) {
    return { selected: [], errors: {}, done: 0, total: 0, verb, steps: [], line: 'Nothing is selected.' }
  }
  const errors = {}
  const kept = []
  const steps = []
  let done = 0
  for (const row of order) {
    try {
      const answer = await post(verb, row)
      if (answer && answer.ok === false) {
        throw new Error(answer.error || 'the route refused')
      }
      done += 1
      const step = { id: row.id, ok: true, done, total: order.length, line: progressLine(done, order.length, verb) }
      steps.push(step)
      if (onStep) {
        onStep(step)
      }
    } catch (error) {
      const message = String(error && error.message || error)
      errors[row.id] = message
      kept.push(row.id)
      const step = { id: row.id, ok: false, error: message, done, total: order.length, line: progressLine(done, order.length, verb) }
      steps.push(step)
      if (onStep) {
        onStep(step)
      }
    }
  }
  return { selected: kept, errors, done, total: order.length, verb, steps, line: progressLine(done, order.length, verb) }
}

// ---- review-view.mjs ----
// The Review panel in the avatar-map pane. Lists the open set's pending clips.
// Each row plays muted and looped. Nothing is selected until he checks a box.
// Relative imports are dropped by build.mjs; media.mjs and review-panel.mjs are earlier in ORDER.

function ReviewPanel({ set, post, onDone }) {
  const rows = pendingRows(set)
  const setId = set && set.sceneSet
  const [selected, setSelected] = useState(selectNone())
  const [errors, setErrors] = useState({})
  const [line, setLine] = useState('')
  const [running, setRunning] = useState(false)
  useEffect(() => {
    setSelected(selectNone())
    setErrors({})
    setLine('')
  }, [setId])
  if (!set || rows.length === 0) {
    return null
  }
  const run = async verb => {
    if (running) {
      return
    }
    setRunning(true)
    setErrors({})
    try {
      const result = await runSelected({
        rows, selected, verb, post,
        onStep: step => setLine(step.line),
      })
      setSelected(result.selected)
      setErrors(result.errors)
      setLine(result.line)
      if (result.done > 0 && onDone) {
        await onDone()
      }
    } finally {
      setRunning(false)
    }
  }
  return jsxs('section', {
    'data-testid': 'avatar-review',
    className: 'flex flex-col gap-2 rounded-lg border border-(--ui-stroke-tertiary) p-2',
    children: [
      jsx('b', { children: 'Review' }),
      jsx('span', { className: 'text-(--ui-text-tertiary)', children: `${rows.length} pending` }),
      jsxs('div', { className: 'flex flex-wrap gap-1', children: [
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-all', disabled: running, onClick: () => setSelected(selectAll(rows)), children: 'Select all' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-none', disabled: running, onClick: () => setSelected(selectNone()), children: 'Select none' }),
      ] }),
      jsx('div', { className: 'flex max-h-80 flex-col gap-2 overflow-y-auto', children: rows.map(row => {
        const src = mediaUrl(row.file)
        const checked = selected.includes(row.id)
        return jsxs('label', {
          'data-testid': `avatar-review-row-${row.id}`,
          className: 'flex items-start gap-2',
          children: [
            jsx('input', {
              type: 'checkbox',
              'data-testid': `avatar-review-check-${row.id}`,
              checked, disabled: running,
              onChange: () => setSelected(current => toggle(current, row.id)),
            }),
            src
              ? jsx('video', {
                'data-testid': `avatar-review-player-${row.id}`,
                src, muted: true, loop: true, autoPlay: true, playsInline: true,
                style: { width: '72px', height: '96px', objectFit: 'cover', background: '#000' },
              })
              : jsx('span', {
                'data-testid': `avatar-review-player-${row.id}`,
                className: 'flex items-center justify-center border border-dashed text-[0.65rem]',
                style: { width: '72px', height: '96px' },
                children: 'no picture',
              }),
            jsxs('span', { className: 'flex min-w-0 flex-1 flex-col gap-0.5', children: [
              jsx('span', { className: 'truncate font-mono', children: row.id }),
              jsx('span', { children: `${row.kind || 'unknown kind'} · ${row.outfit || 'no outfit'}` }),
              errors[row.id] ? jsx('span', { 'data-testid': `avatar-review-error-${row.id}`, style: { color: 'var(--ui-red)' }, children: errors[row.id] }) : null,
            ] }),
          ],
        }, row.id)
      }) }),
      line ? jsx('span', { 'data-testid': 'avatar-review-progress', children: line }) : null,
      jsxs('div', { className: 'flex flex-wrap gap-1', children: [
        jsx(Button, { size: 'sm', 'data-testid': 'avatar-review-approve', disabled: running, onClick: () => run('approve'), children: 'Approve selected' }),
        jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-review-reject', disabled: running, onClick: () => run('reject'), children: 'Reject selected' }),
      ] }),
    ],
  })
}

// ---- plugin.mjs ----
// The desktop half of the avatar map: the call page (/call), the "She's here" tile in the right dock, the Call
// pill in the composer and the statusbar pill. Hears her cues from the gateway, plays her clips gaplessly on
// two stacked <video> elements, answers each cue by op id through /ack, and reports to /state. Plain ESM with
// jsx() calls, bundled by build.mjs because Hermes imports a runtime plugin as one blob.

const WINDOW_ID = (globalThis.crypto && globalThis.crypto.randomUUID) ? globalThis.crypto.randomUUID() : `w-${Math.random().toString(16).slice(2)}`
const STATE_EVERY_MS = 5000
const CUE_EVENT = `plugin.${PLUGIN_ID}.cue`
const NOT_READY_MS = 2500

// one atom holds everything the screens read; `patch` is the only writer
const $call = atom({
  off: null, offError: null, quiet: null, girl: '', girlName: '', profile: null, choose: false, choices: [], testLibrary: false, set: null, look: null, looks: [], pendingLook: null, open: false, startedAt: 0, endedLine: null, returnTo: null, returnOwner: null,
  layout: 'justHer', voice: 'listening', cameraOn: false, thinkingSpark: false, liveLipsync: false, interrupted: false, setVisible: true, playing: null, queue: [], next: null,
  pose: null, pillsVersion: 0, unread: 0, lastError: null, seams: false, clipProblems: {}, problems: {}, hiddenProblems: 0,
  savePopup: null, seenMoves: {}, chips: [], hold: null, quoteError: null
})
let player = null
let plannedRoute = null
let pendingSet = null
const pills = createPills()
const knownNames = {}
const knownSets = {}
let lastVoice = 'listening'   // the recorder's last known state; the pill returns to it when her turn ends
let herTurn = false           // her turn is running: the pill reads Thinking (AC 30), from gateway turn events
const unknownRecorderStates = new Set()
let busySince = null
let stateReportFailing = false
let statePillId = null
const STATE_PILL = 'could not report its state'

function patch(changes) {
  $call.set({ ...$call.get(), ...changes })
}

function clipById(id) {
  const set = $call.get().set
  return set ? set.segments.find(segment => segment.id === id) ?? null : null
}

// a name from the loaded set, else from any set loaded this session (a bridge keeps its name after a switch)
function clipName(id) {
  return clipById(id)?.name ?? knownNames[id] ?? id
}

function syncFromPlayer() {
  if (!player) {
    return
  }
  patch({ playing: player.playing, queue: [...player.queue], next: player.peekNext(), pose: player.pose })
}

function addPill(kind, text, detail) {
  pills.add(kind, text, detail, Date.now())
  patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors(),
    lastError: kind === 'error' ? text : $call.get().lastError })
}

// Her turn began (AC 30 Thinking). With nothing queued her planned route runs, else one spark — the beat DESIGN
// §5.5 used to hang off `voice.status → speaking`, which Hermes never sends.
function herTurnStarted() {
  herTurn = true
  patch({ voice: 'thinking' })
  if (!player || !$call.get().open) {
    return
  }
  const outcome = onTurnStart(player, { plannedRoute, enqueue: route => player.enqueue(route) })
  if (outcome === 'planned') {
    plannedRoute = null
  }
  if (outcome === 'spark') {
    player.thinkingSpark({ busyForMs: THINKING_AFTER_MS, enabled: $call.get().thinkingSpark })
  }
  syncFromPlayer()
}

// Her turn ended (first streamed chunk, the turn's end, a barge-in or the end of the call): back to the recorder's
// last known state, which is the only other thing the pill may honestly read.
function composerSpeaking() {
  try {
    const snapshot = host.voice && host.voice.conversation && host.voice.conversation()
    return Boolean(snapshot && snapshot.status === 'speaking')
  } catch {
    return false
  }
}

function playbackEnvelope() {
  try {
    return host.voice && typeof host.voice.playback === 'function' ? host.voice.playback() : null
  } catch {
    return null
  }
}

function applySpeakingLight() {
  if (composerSpeaking()) {
    herTurn = false
    patch({ voice: 'speaking', interrupted: false })
    return
  }
  if ($call.get().voice === 'speaking') {
    patch({ voice: herTurn ? 'thinking' : lastVoice })
  }
}

function herTurnEnded() {
  if (!herTurn) {
    return
  }
  herTurn = false
  patch({ voice: composerSpeaking() ? 'speaking' : lastVoice })
}

// A recorder state this build does not know: one warn pill naming the value it got, never a silent Listening.
function warnedRecorderState(payload) {
  const raw = payload && payload.state
  const value = typeof raw === 'string' && raw.trim() ? raw.trim() : String(raw)
  if (unknownRecorderStates.has(value)) {
    return
  }
  unknownRecorderStates.add(value)
  addPill('warn', `her voice said "${value}"`,
    `voice.status sent state ${JSON.stringify(value)}; this build knows idle, listening and transcribing. ` +
    'Her picture keeps the last state it knew instead of reading as Listening.')
}

export default {
  id: PLUGIN_ID,
  name: 'Avatar map',
  description: 'Her clips on a call: the call page, the tile, the Call button and the cue player.',
  register(ctx) {
    // The scope is the focused chat's owner. With no owner the pane says so once and reads nothing for a guessed profile
    // (GM 12/1: never fall back silently to whichever profile the app happens to be on).
    const girl = () => {
      const scoped = restProfile(host)
      const named = $call.get().girlName
      if (scoped && named) return named
      if (scoped) return scoped
      return null
    }

    // The chat a call starts from, when the window is in Bot Mode: her profile and the roster's owner key, so End call
    // re-opens it the way the pick opens it (a plain open retitles her tab "Bot Chat" and drops the workspace owner).
    // Null outside Bot Mode and on a Desktop without the workspace atom, where End call keeps the plain open.
    function botModeOwner() {
      const profile = restProfile(host)
      return readAtom(host.state && host.state.workspaceMode) === 'bots' && profile
        ? { profile, key: companionOwnerKey(host, profile) }
        : null
    }

    function returnToChat(returnTo, owner) {
      if (!returnTo || typeof host.openSession !== 'function') {
        host.navigate(NEW_CHAT_PATH)
        return
      }
      const opened = owner
        ? host.openSession(returnTo, { profile: owner.profile, intent: 'in-place', keepAllProfilesScope: true, workspaceMode: 'bots', workspaceOwnerKey: owner.key, tabTitle: CANONICAL_CHAT_TITLE })
        : host.openSession(returnTo)
      opened.catch(() => host.navigate(NEW_CHAT_PATH))
    }

    // loads a set; while a call is open (a scene switch) the player continues on the new set instead of restarting
    async function loadSet(sceneSet = null, { keepCall = false } = {}) {
      try {
        const look = $call.get().look
        const query = []
        if (sceneSet) query.push(`sceneSet=${encodeURIComponent(sceneSet)}`)
        if (look) query.push(`look=${encodeURIComponent(look)}`)
        const data = await ctx.rest(query.length ? `/clips?${query.join('&')}` : '/clips')
        const segments = data.segments
        segments.forEach(s => { knownNames[s.id] = s.name })
        knownSets[data.sceneSet] = data.name
        player = keepCall && player ? continueOn(player, { segments, primaryAnchor: data.primaryAnchor })
          : createPlayer({ segments, primaryAnchor: data.primaryAnchor })
        const setAside = segments.filter(s => s.state === 'rejected')
        patch({ off: false, offError: null, set: data, girl: girl(), testLibrary: Boolean(data.fixture) || Boolean($call.get().testLibrary), cameraOn: Boolean(data.settings && data.settings.self_view),
          thinkingSpark: Boolean(data.settings && data.settings.thinking_spark),
          liveLipsync: Boolean(data.settings && data.settings.live_lipsync), interrupted: false, setVisible: true,
          problems: data.problems || {}, hiddenProblems: data.hiddenProblems || 0,
          clipProblems: Object.fromEntries(segments.filter(s => s.state === 'missing')
            .map(s => [s.id, `the clip file is gone: ${s.file.split(/[\\/]/).pop()}`])) })
        if (setAside.length) {
          addPill('warn', `${setAside.length} clip${setAside.length > 1 ? 's' : ''} set aside: ${setAside.map(s => s.name).join(', ')}`,
            `Their last picture did not match the pose closely enough (${SETTING_ANCHOR_MATCH}); they never play. Her moves shows each score.`)
        }
        syncFromPlayer()
      } catch (error) {
        const message = String(error && error.message || error)
        patch({ off: true, offError: message, set: null, girl: girl() })
      }
    }

    async function loadLooks() {
      try {
        const data = await ctx.rest('/looks')
        patch({ looks: data.looks || [], look: data.picked || null, girl: girl() })
      } catch (error) {
        patch({ looks: [], look: null, girl: girl(), off: true, offError: String(error && error.message || error) })
      }
    }

    // The pane re-scopes on every owner change, and the reads are async: only the newest scope may write, or a slow
    // answer for the previous chat lands on top of the current one (the pane then shows the wrong bot's state).
    let scopeGeneration = 0
    async function bootScope() {
      const generation = ++scopeGeneration
      const current = () => generation === scopeGeneration
      const owner = restProfile(host)
      // A chat with no owner has no companion to read. Say so once and stop; never read a guessed profile (GM 12/1).
      if (!owner) {
        addPill('error', 'no chat owner yet',
          'This window does not know which bot owns the chat it is on, so the call screen has nothing to read. Open the bot chat you want, then try again.')
        patch({ choose: false, choices: [], set: null, off: false, offError: null, quiet: null })
        return false
      }
      // Another bot's chat: the last call's closing line belonged to the previous one.
      if (owner !== $call.get().profile) patch({ endedLine: null })
      // Review mounts only after a set loads, so this gate covers that pane too.
      const gate = await gatePlugin(host, { plugin: PLUGIN_ID, setting: SETTING_FOLDER, label: 'Avatar map' })
      if (!current()) return false
      if (!gate.ready) {
        patch({ choose: gate.choices.length > 0, choices: gate.choices, quiet: gate.line, off: false, offError: null, set: null, profile: owner, girl: owner, girlName: '' })
        return false
      }
      patch({ quiet: null })
      const scope = await resolveScope(host, path => ctx.rest(path))
      if (!current()) return false
      if (scope) {
        patch({ choose: scope.choose, choices: scope.choices, testLibrary: scope.testLibrary, girlName: scope.name, profile: scope.profile, girl: scope.name })
        if (scope.choose) {
          patch({ off: false, set: null })
          return true
        }
      }
      await loadLooks()
      if (!current()) return false
      if ($call.get().look) await loadSet()
      return current()
    }

    // the report, and what comes back with it: the two flags and whether the set is still hers to see
    async function postState(open) {
      if (!player) {
        return
      }
      const state = $call.get()
      // A hopeful report carries lastError null while a report is already failing, so a success
      // cannot write the pill text after the pill has cleared.
      const hopeful = playerReport(player, { open, sceneSet: state.set && state.set.sceneSet,
        windowId: WINDOW_ID, lastError: stateReportFailing ? null : state.lastError, nowMs: Date.now(),
        playbackRate: activeRate(), remainingMs: remainingMs() })
      let lastErr
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const answer = await ctx.rest('/state', { method: 'POST', body: hopeful })
          const wasFailing = stateReportFailing
          stateReportFailing = false
          if (statePillId != null || wasFailing) {
            if (statePillId != null) {
              pills.dismiss(statePillId)
            }
            statePillId = null
            patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors(), lastError: null })
          }
          if (answer && answer.settings) {
            const changes = { cameraOn: Boolean(answer.settings.self_view), thinkingSpark: Boolean(answer.settings.thinking_spark),
              liveLipsync: Boolean(answer.settings.live_lipsync) }
            if (!changes.cameraOn && state.cameraOn) {
              changes.layout = layoutFor(state.layout, false)
            }
            if (answer.setVisible === false && state.setVisible) {
              addPill('warn', 'this set is now private', `Her tools cannot see ${state.set ? state.set.name : 'this set'} while ${SETTING_PRIVATE} is off; the call goes on, her cues will not.`)
              changes.setVisible = false
            }
            if (answer.setVisible !== false) {
              changes.setVisible = true
            }
            patch(changes)
          }
          return
        } catch (error) {
          lastErr = error
        }
      }
      // Cause: POST /state goes through Electron hermes:api. The JSON keep-alive agent reuses a
      // socket the gateway already closed. The next write dies with read ECONNRESET. POST is not
      // retried once the body was sent (apps/desktop/electron/api-transport.ts shouldRetryRequest:
      // a non-idempotent verb is not retried after bodySent). Receipt: Probe proof
      // S:/ForceProof/t_24c1d2eb/pr203/659d5e38 s3-error-pill-opened.png detail
      // Error invoking remote method hermes:api: Error: read ECONNRESET.
      // That can still happen. The failed report never reached the store, so this follow-up carries
      // the pill text. If it lands, moves_status lastError is set while the pill is up. If it also
      // fails, the pill stays and the next tick retries. No silent skip.
      const detail = String(lastErr && lastErr.message || lastErr || 'POST /state failed')
      stateReportFailing = true
      if (statePillId == null) {
        statePillId = pills.add('error', STATE_PILL, detail, Date.now())
      }
      patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors(), lastError: STATE_PILL })
      const failed = playerReport(player, { open, sceneSet: state.set && state.set.sceneSet,
        windowId: WINDOW_ID, lastError: STATE_PILL, nowMs: Date.now(), playbackRate: activeRate(),
        remainingMs: remainingMs() })
      try {
        await ctx.rest('/state', { method: 'POST', body: failed })
      } catch {
        // the pill is already up; the next tick posts this failure record again
      }
    }

    async function ack(cue, extra = {}) {
      const { missing = [], skipped = [], ...rest } = extra
      const answer = { ...ackFor(cue, player, { windowId: WINDOW_ID, sceneSet: $call.get().set && $call.get().set.sceneSet,
        startsInMs: rest.startsInMs, missing, skipped,
        nameOf: id => clipById(id)?.name ?? knownNames[id] ?? null }), ...rest }
      if (answer.ok === false) {
        addPill('error', 'her cue could not be played', answer.error)
      }
      try {
        await ctx.rest('/ack', { method: 'POST', body: answer })
      } catch (error) {
        addPill('error', 'her last cue could not be answered', String(error && error.message || error))
      }
    }

    function activeElement() {
      return typeof document === 'undefined' ? null : document.querySelector('[data-avatar-map-active="true"]')
    }

    function remainingMs() {
      const element = activeElement()
      if (!element || !element.duration) {
        return 0
      }
      return Math.max(0, Math.round((element.duration - element.currentTime) * 1000))
    }

    function activeRate() {
      const element = activeElement()
      return element && typeof element.playbackRate === 'number' ? element.playbackRate : undefined
    }

    // the hidden element holds the NEXT clip; it counts as loaded once it can play through
    function loadedNext() {
      const hidden = typeof document === 'undefined' ? null : document.querySelector('[data-avatar-map-active="false"]')
      return hidden && hidden.readyState >= 3 ? hidden.getAttribute('data-clip') : null
    }

    // the cue: only the window that owns the open call answers; a stale or unknown cue is dropped with a pill
    ctx.onEvent(CUE_EVENT, event => {
      const cue = event.payload || {}
      const state = $call.get()
      if (!state.open || !player) {
        return
      }
      const verdict = judgeCue(cue, Date.now())
      if (!verdict.ok) {
        addPill('warn', 'a cue was dropped', verdict.reason)
        return
      }
      if (cue.action === 'play') {
        const queued = player.enqueue(cue.route)
        const { missing, others } = routeSkips(cue, queued)
        if (missing.length) {
          addPill('error', `clip missing: ${missing.map(clipName).join(', ')}`,
            `${missing.join(', ')}: not on disk under ${SETTING_FOLDER}; the route plays without ${missing.length === 1 ? 'it' : 'them'}.`)
        }
        if (others.length) {
          addPill('warn', `${others.length} clip${others.length === 1 ? '' : 's'} skipped`,
            `${others.map(item => `${clipName(item.id)}: ${item.reason}`).join('; ')}. The route plays without ${others.length === 1 ? 'it' : 'them'}.`)
        }
        // a switch: the route's last clip is a bridge into another set; that set is loaded when the bridge starts
        pendingSet = queued.length && cue.sceneSet && state.set && cue.sceneSet !== state.set.sceneSet ? cue.sceneSet : null
        syncFromPlayer()
        ack(cue, { startsInMs: remainingMs(), missing, skipped: others })
      } else {
        player.drain()
        pendingSet = null
        syncFromPlayer()
        ack(cue, { startsInMs: remainingMs(), base: player.peekNext() })
      }
      postState(true)
    })

    // AC 30 Thinking, from the events the gateway really sends: her turn opens on `message.start` (or a landed
    // voice transcript) and closes on her first streamed chunk or the turn's end. `host.state.busy` already
    // covers a bare model turn; these events are the turn's own edges, and they are the only real door to
    // "Thinking". Speaking is host.voice.subscribe status === 'speaking' (AC 30). Typed chat never fakes it.
    for (const type of ['message.start', 'message.delta', 'message.complete']) {
      ctx.onEvent(type, event => {
        const step = turnEventState(type, event.payload)
        if (step === 'thinking') {
          herTurnStarted()
        } else if (step === 'done') {
          herTurnEnded()
        }
      })
    }

    // the spoken stop word ends the call the way Hermes ends the voice chat: the current clip finishes, then End;
    // his words landing in a transcript is also the moment her turn can start (Thinking, above)
    let speakWords = async () => {}
    ctx.onEvent('voice.transcript', event => {
      const payload = event.payload || {}
      if (payload.stop_phrase === true && player && $call.get().open) {
        player.drain()
        syncFromPlayer()
        actions.end()
        return
      }
      const text = typeof payload.text === 'string' ? payload.text : payload.transcript
      if (text && $call.get().open) speakWords(text)
      if (turnEventState('voice.transcript', payload) === 'thinking') {
        herTurnStarted()
      }
    })

    // the recorder's own states, and only those: idle, listening, transcribing (state.mjs::recorderState)
    ctx.onEvent('voice.status', event => {
      const state = recorderState(event.payload)
      if (!state) {
        warnedRecorderState(event.payload)
        return
      }
      lastVoice = state
      patch({ voice: herTurn ? 'thinking' : state })
      if (!player || !$call.get().open) {
        return
      }
      onRecorderState(player, state)
      syncFromPlayer()
    })

    ctx.onEvent('voice.interrupted', () => {
      herTurnEnded()
      patch({ interrupted: true })
      if (player && $call.get().open) {
        player.drain()
        syncFromPlayer()
      }
    })
    if (host.voice && typeof host.voice.subscribe === 'function') {
      try {
        host.voice.subscribe(change => {
          const status = change && change.snapshot && change.snapshot.status
          if (status === 'speaking') {
            herTurn = false
            patch({ voice: 'speaking', interrupted: false })
            return
          }
          if ($call.get().voice === 'speaking') {
            patch({ voice: herTurn ? 'thinking' : lastVoice })
          }
        })
        applySpeakingLight()
      } catch {
        // older Hermes: no speaking door
      }
    }

    let clipPollFailing = false
    function offerMoves(segments) {
      const offer = nextOffer($call.get(), segments)
      if (!offer) {
        return
      }
      if (offer.error) {
        patch({ seenMoves: { ...$call.get().seenMoves, [offer.seenId]: true } })
        addPill('error', 'a new move arrived without a recipe', offer.error)
        return
      }
      patch({ savePopup: offer.popup })
    }
    function noticeDelivery() {
      const state = $call.get()
      if (!state.open || !state.set || !state.set.sceneSet) {
        return Promise.resolve()
      }
      return ctx.rest(`/clips?sceneSet=${encodeURIComponent(state.set.sceneSet)}`).then(data => {
        clipPollFailing = false
        if (data && Array.isArray(data.segments)) {
          offerMoves(data.segments)
        }
      }).catch(error => {
        if (!clipPollFailing) {
          clipPollFailing = true
          addPill('error', 'could not check for a new move', String(error.message || error))
        }
      })
    }
    async function postChoice(path, body) {
      const answer = await ctx.rest(path, { method: 'POST', body })
      if (answer && answer.ok === false) {
        throw new Error(answer.error || 'the call screen got no')
      }
      return answer
    }
    function rememberChoice(segmentId) {
      patch({ savePopup: null, seenMoves: { ...$call.get().seenMoves, [segmentId]: true } })
    }

    ctx.setInterval(() => {
      pills.expire(Date.now())
      patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors() })
      const state = $call.get()
      if (state.open) {
        postState(true)
        noticeDelivery()
        refreshChips()
        const busy = host.state.busy.get()
        busySince = busy ? (busySince ?? Date.now()) : null
        if (busy && player) {
          const spark = player.thinkingSpark({ busyForMs: Date.now() - busySince, enabled: state.thinkingSpark })
          if (spark) {
            syncFromPlayer()
          }
        }
      }
    }, STATE_EVERY_MS)

    // Her moves: its own writer over the same library. Reads /library, /clips, /routes; the only write is a named
    // route (PUT /routes). "Play on the call" hands the route to the same player the gateway cues use.
    async function playOnCall(ids) {
      if (!player) {
        return { ok: false }
      }
      if (!$call.get().open) {
        await actions.open()
      }
      const queued = player.enqueue(ids)
      syncFromPlayer()
      postState(true)
      return { ok: true, queued }
    }

    const moves = createMoves({ rest: (path, opts) => ctx.rest(path, opts), navigate: path => host.navigate(path),
      play: ids => playOnCall(ids), girl: () => $call.get().girl })

    const actions = {
      // Open the bot's EXISTING chat, the way a roster row click does. host.newChat would create a fresh chat AND switch
      // the whole app's profile, so it is never called here. No existing chat is a visible pill.
      pickCompanion: async (profile) => {
        let existing
        try {
          existing = await openExistingCompanionChat(host, profile)
        } catch (error) {
          // the host refused or superseded the open: say so (pill + console for the support bundle), never fall
          // back to another profile
          const detail = String(error && error.message || error)
          console.error(`[avatar-map] could not open ${profile}'s chat: ${detail}`)
          addPill('error', `could not open ${profile}'s chat`, detail)
          return
        }
        if (!existing) {
          console.error(`[avatar-map] no chat for ${profile} yet: nothing was opened`)
          addPill('error', `no chat for ${profile} yet`,
            `Open ${profile} from the bot roster once, then press the companion again. Nothing was created.`)
          return
        }
        if (await waitForRestProfile(host, profile)) {
          if (await bootScope()) packs.refresh()
          return
        }
        // a stuck pick says so: the call screen cannot reach her clips until the chat is hers
        addPill('error', `switching to ${profile} did not finish`,
          `The chat for ${profile} opened but this window's REST profile never became ${profile}, so the call screen cannot reach her clips. Open her chat, then press Call.`)
      },
      open: async () => {
        if ($call.get().quiet) return
        await loadLooks()
        if ($call.get().off && !($call.get().looks || []).length) {
          host.navigate(pluginSettingsHref(PLUGIN_ID))
          return
        }
        if (!$call.get().look) {
          const returnTo = host.state.focusedStoredSessionId ? host.state.focusedStoredSessionId.get() : null
          patch({ open: true, startedAt: Date.now(), endedLine: null, lastError: null, returnTo, returnOwner: botModeOwner(), set: null, setVisible: false,
            layout: layoutFor('justHer', $call.get().cameraOn) })
          host.navigate('/call')
          return
        }
        await loadSet()
        if ($call.get().off || !player) {
          host.navigate(pluginSettingsHref(PLUGIN_ID))
          return
        }
        const rest = player.restFor(player.pose) || player.peekNext()
        player.start(rest)
        player.newTurn()
        herTurnEnded()
        pendingSet = null
        // the chat the call came from, so End call returns there (AC 34)
        const returnTo = host.state.focusedStoredSessionId ? host.state.focusedStoredSessionId.get() : null
        patch({ open: true, startedAt: Date.now(), endedLine: null, lastError: null, returnTo, returnOwner: botModeOwner(), setVisible: true,
          layout: layoutFor('justHer', $call.get().cameraOn) })
        syncFromPlayer()
        offerMoves($call.get().set && $call.get().set.segments)
        postState(true)
        host.navigate('/call')
      },
      end: () => {
        const state = $call.get()
        if (!state.open) {
          return
        }
        const duration = Date.now() - state.startedAt
        player && player.drain()
        herTurnEnded()
        pendingSet = null
        patch({ open: false, endedLine: endedLine(duration), seams: false, savePopup: null })
        postState(false)
        returnToChat(state.returnTo, state.returnOwner)
      },
      backToRest: () => {
        player && player.drain()
        syncFromPlayer()
        postState(true)
      },
      setLayout: layout => patch({ layout: layoutFor(layout, $call.get().cameraOn) }),
      setLook: async look => {
        const row = ($call.get().looks || []).find(item => item.id === look)
        if (row && !row.ready) {
          addPill('warn', row.name, row.reason || 'no clips yet: make a still pack in this look')
          return
        }
        const call = $call.get()
        if (call.open && player && call.set && call.look && call.look !== look) {
          try {
            await ctx.rest('/look', { method: 'PUT', body: { look, sceneSet: call.set.sceneSet } })
            patch({ pendingLook: look })
            addPill('warn', `switching to ${row ? row.name : look} after this clip`, 'The current clip finishes, then her rest loop in that look starts on this set.')
          } catch (error) {
            addPill('error', String(error && error.message || error), 'Stay in this look; the other look does not have this set.')
          }
          return
        }
        await actions.commitLook(look)
      },
      commitLook: async (look, sceneSet = null) => {
        await ctx.rest('/look', { method: 'PUT', body: { look } })
        patch({ look, pendingLook: null })
        await loadLooks()
        patch({ look })
        const sameSet = sceneSet || ($call.get().set && $call.get().set.sceneSet) || null
        await loadSet(sameSet)
        if ($call.get().open && player) {
          const rest = player.restFor(player.pose) || player.peekNext()
          if (rest) player.start(rest)
          player.newTurn && player.newTurn()
          syncFromPlayer()
          postState(true)
        }
      },
      toggleSeams: () => patch({ seams: !$call.get().seams }),
      onSwap: id => {
        const seamPose = player.segment(id)?.anchorIn ?? player.pose
        player.start(id)
        syncFromPlayer()
        if ($call.get().seams) {
          patch({ seamFlash: { pose: seamPose, at: Date.now() } })
        }
        // the bridge into another set has started: continue on that set
        if (pendingSet && !player.queue.length) {
          const target = pendingSet
          pendingSet = null
          loadSet(target, { keepCall: true }).then(() => postState(true))
        }
      },
      onStall: next => {
        addPill('warn', `loading ${clipName(next)}…`,
          'The next clip was not ready when this one ended. Her last picture is held, and after 1.5 s a rest clip plays instead.')
        patch({ lastError: `${clipName(next)} was not ready at the hand-off; her last picture was held` })
      },
      onClipError: (id, detail) => {
        addPill('error', `her clip could not play: ${clipName(id)}`, detail)
      },
      // the stage asks what to do when the current clip ends; the plugin owns the player and the bookkeeping
      ended: ({ ready, now }) => {
        if (!player) {
          return { type: 'hold', id: null, until: now }
        }
        const pending = $call.get().pendingLook
        if (pending) {
          const sceneSet = $call.get().set && $call.get().set.sceneSet
          patch({ pendingLook: null })
          const done = actions.commitLook(pending, sceneSet)
          return { type: 'look', id: pending, done }
        }
        const action = player.onEnded({ nextReady: ready, now })
        if (action.type === 'swap') {
          actions.onSwap(action.id)
        }
        return action
      },
      onStallFallback: () => {
        // a stalled bridge: the walk is dropped with the queue, so the target set must not be loaded on the rest
        // clip that follows (that would be a pose jump without the walk)
        if (pendingSet) {
          const set = $call.get().set
          addPill('warn', `the walk to ${knownSets[pendingSet] || pendingSet} stalled; staying in ${set ? set.name : 'this set'}`,
            'The bridge clip was not ready at the hand-off. She rests here; ask her to switch again.')
          pendingSet = null
        }
        const id = player.stallFallback()
        syncFromPlayer()
        return id
      },
      pills: () => pills.list(),
      liveFacts: () => ({ playbackRate: activeRate() ?? null, nextLoaded: loadedNext() }),
      clipName,
      moves,
      stripNames: () => stripNames($call.get(), clipName),
      pillOpen: id => {
        const detail = pills.open(id)
        patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors() })
        return detail
      },
      pillDismiss: id => {
        pills.dismiss(id)
        patch({ pillsVersion: $call.get().pillsVersion + 1, unread: pills.unreadErrors() })
      },
      settings: () => host.navigate(pluginSettingsHref(PLUGIN_ID)),
      reload: () => loadSet(),
      reviewPost: async (verb, row) => {
        const sceneSet = $call.get().set && $call.get().set.sceneSet
        if (!sceneSet) {
          throw new Error('no set is open')
        }
        if (verb === 'reject') {
          await postChoice('/segments/reject', { sceneSet, segment: row.id })
          return
        }
        if (verb !== 'approve') {
          throw new Error(`verb must be approve or reject, not ${verb}`)
        }
        await postChoice('/segments/approve', { sceneSet, segment: row.id, words: row.words })
      },
      reviewDone: () => {
        const state = $call.get()
        return loadSet(state.set && state.set.sceneSet, { keepCall: Boolean(state.open) })
      },
      settingsLoad: async () => {
        const settings = await ctx.rest('/settings')
        const library = await ctx.rest('/library').catch(error => ({ error: String(error && error.message || error) }))
        return { settings, library }
      },
      // a save mid-call must not drop the queue: the set is reloaded only when the folder changed
      settingsSave: async values => {
        const answer = await ctx.rest('/settings', { method: 'PUT', body: { values } })
        if (SETTING_FOLDER in values || !player || !$call.get().open) {
          await loadSet()
        } else {
          await postState(true)
        }
        return answer
      },
      noticeDelivery,
      popupEnded: () => {
        const popup = $call.get().savePopup
        if (!popup || popup.phase !== 'playing') {
          return
        }
        patch({ savePopup: notePlay(popup) })
      },
      popupToggle: () => {
        const popup = $call.get().savePopup
        if (!popup || popup.phase !== 'choosing') {
          return
        }
        patch({ savePopup: toggleRecipe(popup) })
      },
      popupChoose: async key => {
        const popup = $call.get().savePopup
        if (!popup || popup.phase !== 'choosing') {
          return
        }
        let button
        try {
          button = choose(popup, key)
        } catch (error) {
          addPill('error', 'that is not one of the three buttons', String(error.message || error))
          return
        }
        try {
          if (button.key === 'save') {
            await postChoice('/segments/approve', { sceneSet: popup.sceneSet, segment: popup.segment, words: popup.words })
            rememberChoice(popup.segment)
            await loadSet(popup.sceneSet, { keepCall: true })
            refreshChips()
            return
          }
          if (button.key === 'discard') {
            await postChoice('/segments/reject', { sceneSet: popup.sceneSet, segment: popup.segment })
            rememberChoice(popup.segment)
            await loadSet(popup.sceneSet, { keepCall: true })
            return
          }
          if (button.key === 'another') {
            const pose = $call.get().pose
            const answer = await postChoice('/moves/queue', { words: popup.words, fromPose: pose, sceneSet: popup.sceneSet })
            rememberChoice(popup.segment)
            addPill('warn', answer.context || 'okay, hold on a sec', 'A new take is queued. The job renders it.')
          }
        } catch (error) {
          addPill('error', 'that choice did not land', String(error.message || error))
        }
      },
      playChip(chip) {
        if (!player || !chip || !chip.segmentId) return
        const clip = player.segment(chip.segmentId)
        const decision = append(player, clip)
        if (!decision.play) {
          addPill('error', 'that clip is not ready', decision.reason || 'not ready')
          return
        }
        syncFromPlayer()
      },
      async newMove(words) {
        const phrase = typeof words === 'string' ? words.trim() : ''
        if (!phrase) return
        await speakWords(phrase)
      },
      clearQueue() {
        if (!player) return
        player.drain()
        syncFromPlayer()
      },
    }

    const rendering = new Set()
    speakWords = async (text) => {
      const call = $call.get()
      if (!call.open) return
      const decision = routeWords(text, call.chips)
      if (decision.kind === 'ready') {
        actions.playChip(decision.chip)
        return
      }
      if (decision.kind !== 'new') return
      const claimed = claimPhrase(rendering, decision.words)
      if (!claimed) return
      try {
        const quote = await ctx.rest('/moves/quote', { method: 'GET' })
        if (quote && quote.ok === false) {
          throw new Error(quote.error || 'the call screen got no')
        }
        const shown = quote.line
        patch({ hold: holdLine(shown), quoteError: null })
        await afterPricePaint()
        await postChoice('/moves/render', { words: decision.words, shown, sceneSet: call.set && call.set.sceneSet })
        await noticeDelivery()
      } catch (error) {
        patch({ hold: null, quoteError: String(error.message || error) })
        addPill('error', 'that move was not rendered', String(error.message || error))
      } finally {
        releasePhrase(rendering, claimed)
      }
    }

    function refreshChips() {
      ctx.rest('/moves/chips', { method: 'GET' }).then(data => {
        if (data && data.ok && Array.isArray(data.chips)) patch({ chips: data.chips })
      }).catch(() => {})
    }

    if (typeof ctx.registerSettingsPage === 'function') {
      ctx.registerSettingsPage({ id: 'avatar-map', title: 'Avatar map', icon: 'device-camera-video', order: 50,
        render: () => jsx(SettingsPage, { actions }) })
    } else {
      addPill('warn', 'this Hermes has no plugin settings pages', `Set the avatar_map.* keys with hermes config set; the page needs ctx.registerSettingsPage.`)
    }

    ctx.registerMany([
      { id: 'call', area: ROUTES_AREA, data: { path: '/call' }, render: () => jsx(CallPage, { actions, onMoves: () => host.navigate('/moves') }) },
      { id: 'moves', area: ROUTES_AREA, data: { path: '/moves' }, render: () => jsx(MovesPage, { actions }) },
      // AC 42: the sidebar row that reaches the page (the kanban pattern: a page route beside a nav row)
      MOVES_SIDEBAR,
      { id: 'packs', area: ROUTES_AREA, data: { path: '/packs' }, render: () => jsx(PacksPage, { actions }) },
      PACKS_SIDEBAR,
      { id: 'tile', area: PANES_AREA, title: "She's here",
        data: { placement: 'right', collapsible: true, dock: { pane: 'workspace', pos: 'right' }, width: '280px', minWidth: '220px' },
        render: () => jsx(Tile, { actions }) },
      { id: 'call', area: COMPOSER_AREAS.actions, order: 10, render: () => jsx(ComposerCall, { actions }) },
      { id: 'moves', area: STATUSBAR_AREAS.right, order: 81, render: () => jsx(StatusPill, { actions }) }
    ])

    const packs = createPacks({ rest: (path, opts) => ctx.rest(path, opts), girl })
    actions.packs = packs
    bootScope().then(ready => { if (ready) packs.refresh() })
    // The pane follows the bot the GM is on, live: a chat switch re-scopes it (GM 12/1 design rule). Unsubscribed on dispose.
    // The host's owner atom hands out a fresh object on every session-list change, so only a different owner re-scopes;
    // re-scoping the same owner mid-call reloads the set and restarts her player.
    const ownerIdentity = owner => (owner && owner.profile ? `${owner.connectionId || ''}::${owner.profile}` : '')
    let scopedOwner = ownerIdentity(readAtom(host.state && host.state.focusedSessionOwner))
    const offOwner = host.state && host.state.focusedSessionOwner && typeof host.state.focusedSessionOwner.subscribe === 'function'
      ? host.state.focusedSessionOwner.subscribe(owner => {
        const next = ownerIdentity(owner)
        if (next === scopedOwner) return
        scopedOwner = next
        bootScope().then(ready => { if (ready) packs.refresh() })
      })
      : null
    ctx.onDispose(() => {
      if (typeof offOwner === 'function') offOwner()
      if ($call.get().open) {
        postState(false)
      }
    })
  }
}

const NEW_CHAT_PATH = '/'

// ---------- the gapless A/B player ----------

function GaplessStage({ actions, state, box }) {
  const refA = useRef(null)
  const refB = useRef(null)
  const overlayRef = useRef(null)
  const [active, setActive] = useState('A')
  const activeRef = useRef('A')
  const holdRef = useRef(null)

  const sources = state.set ? Object.fromEntries(state.set.segments.map(s => [s.id, s])) : {}

  const applySettings = (element, clip) => {
    const settings = elementSettings(clip)
    element.muted = settings.muted
    element.playbackRate = settings.playbackRate
  }

  const nextFile = sources[state.next] && sources[state.next].file
  const playingFile = sources[state.playing] && sources[state.playing].file

  // the hidden element always holds the NEXT clip, paused on frame 0
  useEffect(() => {
    const hidden = activeRef.current === 'A' ? refB.current : refA.current
    const next = state.next
    if (!hidden || !next || !sources[next] || sources[next].state !== 'ready') {
      return
    }
    const file = sources[next].file
    if (hidden.getAttribute('data-clip') === next && hidden.getAttribute('data-file') === file) {
      return
    }
    hidden.setAttribute('data-clip', next)
    hidden.setAttribute('data-file', file)
    applySettings(hidden, sources[next])
    hidden.src = mediaUrl(file)
    hidden.load()
  }, [state.next, state.playing, state.look, active, nextFile])

  useEffect(() => {
    const visible = activeRef.current === 'A' ? refA.current : refB.current
    const clip = sources[state.playing]
    const file = clip && clip.file
    if (!visible || !clip) {
      return
    }
    if (visible.getAttribute('data-clip') === state.playing && visible.getAttribute('data-file') === file) {
      return
    }
    visible.setAttribute('data-clip', state.playing)
    visible.setAttribute('data-file', file)
    applySettings(visible, clip)
    visible.src = mediaUrl(clip.file)
    // a refused play() is a visible pill, never a silent swallow (GM 12/1: no picture, no sound, nothing said)
    playClip(visible, state.playing, 'the clip would not start')
  }, [state.playing, state.look, playingFile])

  // the call left the page: no hold timer may fire into a stage that is gone
  useEffect(() => () => clearTimeout(holdRef.current), [])

  useEffect(() => {
    const canvas = overlayRef.current
    if (!canvas) {
      return undefined
    }
    let frame = 0
    const tick = () => {
      const visible = activeRef.current === 'A' ? refA.current : refB.current
      const call = $call.get()
      const clipId = (visible && visible.getAttribute('data-clip')) || call.playing
      const clip = (call.set && call.set.segments || []).find(row => row.id === clipId)
      // Wall clock, not the rAF timestamp: host.voice.playback().startedAtMs is Date.now().
      const amount = amountFromEnvelope(playbackEnvelope(), Date.now(), {
        liveLipsync: call.liveLipsync === true,
        interrupted: call.interrupted === true,
      })
      const width = canvas.clientWidth || (box && box.width) || 0
      const height = canvas.clientHeight || (box && box.height) || 0
      if (width > 0 && height > 0 && (canvas.width !== width || canvas.height !== height)) {
        canvas.width = width
        canvas.height = height
      }
      paintLipsyncFrame(canvas, visible, {
        amount,
        box: mouthBoxFor(clip, call.set && call.set.size),
        fit: videoFit(call.set && call.set.size),
      })
      canvas.setAttribute('data-lipsync', amount > 0.04 ? 'open' : 'closed')
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [box && box.width, box && box.height])

  // the element side of a hand-off; the player side already happened in actions.ended
  // A refused play() is never swallowed: it becomes a visible pill through the clip-error action (GM 12/1).
  function playClip(element, clipId, why) {
    let started
    try {
      started = element.play()
    } catch (error) {
      actions.onClipError(clipId, `${why}: ${String(error && error.message || error)}`)
      return
    }
    if (started && typeof started.catch === 'function') {
      started.catch(error => actions.onClipError(clipId, `${why}: ${String(error && error.message || error)}`))
    }
  }

  function showSwap(hiddenName, hidden) {
    hidden.playbackRate = 1
    playClip(hidden, hidden.getAttribute('data-clip'), 'the next clip would not start')
    activeRef.current = hiddenName
    setActive(hiddenName)
  }

  function onEnded() {
    if (!player) {
      return
    }
    const hiddenName = activeRef.current === 'A' ? 'B' : 'A'
    const hidden = hiddenName === 'A' ? refA.current : refB.current
    const ready = id => Boolean(hidden) && hidden.getAttribute('data-clip') === id && hidden.readyState >= 3
    const action = actions.ended({ ready, now: Date.now() })
    if (action.type === 'swap') {
      showSwap(hiddenName, hidden)
      return
    }
    if (action.type === 'look') {
      return
    }
    // hold the last frame (the element stays on its final frame); the hold ends early when the next clip becomes
    // ready (onCanPlayThrough below), else after STALL_HOLD_MS a rest clip takes over
    actions.onStall(action.id)
    clearTimeout(holdRef.current)
    holdRef.current = setTimeout(() => {
      holdRef.current = null
      const fallback = actions.onStallFallback()
      if (!fallback) {
        return
      }
      const visible = activeRef.current === 'A' ? refA.current : refB.current
      if (!visible) {
        return
      }
      visible.setAttribute('data-clip', fallback)
      applySettings(visible, sources[fallback])
      visible.src = mediaUrl(sources[fallback].file)
      playClip(visible, fallback, 'the rest clip would not start')
      actions.onSwap(fallback)
    }, Math.max(0, action.until - Date.now()))
  }

  function onCanPlayThrough(event) {
    if (!holdRef.current || !player) {
      return
    }
    const hiddenName = activeRef.current === 'A' ? 'B' : 'A'
    const hidden = hiddenName === 'A' ? refA.current : refB.current
    if (event.currentTarget !== hidden) {
      return
    }
    const action = actions.ended({ ready: id => hidden.getAttribute('data-clip') === id, now: Date.now() })
    if (action.type === 'swap') {
      clearTimeout(holdRef.current)
      holdRef.current = null
      showSwap(hiddenName, hidden)
    }
  }

  const onError = event => {
    const element = event.currentTarget
    const id = element.getAttribute('data-clip')
    const media = element.error
    actions.onClipError(id, `${id}: ${media && media.message ? media.message : `media error ${media ? media.code : '?'}`} (${element.currentSrc || element.src})`)
  }

  const shape = frameWord(state.set && state.set.size)
  const fit = videoFit(state.set && state.set.size)
  const video = (name, ref) => jsx('video', {
    ref, playsInline: true, preload: 'auto', muted: true, onEnded, onError, onCanPlayThrough,
    'data-testid': `avatar-video-${name}`, 'data-avatar-map-active': active === name ? 'true' : 'false',
    className: cn('absolute inset-0 h-full w-full', fit === 'contain' ? 'object-contain' : 'object-cover', active === name ? 'visible' : 'invisible')
  })
  const ring = { listening: '0 0 0 2px color-mix(in srgb, var(--ui-accent) 45%, transparent)',
    thinking: '0 0 0 3px color-mix(in srgb, var(--ui-accent) 70%, transparent), 0 0 16px color-mix(in srgb, var(--ui-accent) 35%, transparent)',
    speaking: '0 0 0 2px color-mix(in srgb, var(--ui-green) 70%, transparent), 0 0 18px color-mix(in srgb, var(--ui-green) 35%, transparent)' }
  const herStyle = { width: box.width, height: box.height, boxShadow: ring[state.voice] || ring.listening }
  if (shape === 'landscape') {
    const size = state.set && state.set.size
    herStyle.aspectRatio = `${size[0]} / ${size[1]}`
  }
  return jsxs('div', {
    'data-testid': 'avatar-her', 'data-voice': state.voice, 'data-playing': state.playing || '',
    'data-live-lipsync': state.liveLipsync ? 'on' : 'off', 'data-lipsync-interrupted': state.interrupted ? 'true' : 'false',
    'data-aspect': shape, 'data-fit': fit,
    className: 'relative shrink-0 overflow-hidden rounded-lg bg-black',
    style: herStyle,
    children: [
      video('A', refA), video('B', refB),
      jsx('canvas', { ref: overlayRef, 'data-testid': 'avatar-lipsync', 'data-lipsync': 'closed',
        className: 'pointer-events-none absolute inset-0 h-full w-full' }),
      jsx('span', { className: 'absolute left-2 top-2 rounded px-1.5 py-0.5 text-[0.65rem] uppercase tracking-wider text-foreground',
        style: { background: 'color-mix(in srgb, var(--ui-bg-chrome) 70%, transparent)' }, children: state.girl }),
      state.unread > 0 ? jsx('span', { 'data-testid': 'avatar-error-dot', title: 'An error is waiting on the strip below',
        className: 'absolute right-2 top-2 size-3 rounded-full', style: { background: 'var(--ui-red)' } }) : null,
      state.seams && state.seamFlash && Date.now() - state.seamFlash.at < 700 ? jsxs('div', {
        'data-testid': 'avatar-seam', className: 'pointer-events-none absolute inset-0',
        children: [jsx('div', { className: 'absolute inset-x-0 top-1/2 h-0.5', style: { background: 'var(--ui-yellow)' } }),
          jsx('span', { className: 'absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-[140%] rounded border px-2 py-0.5 text-[0.7rem]',
            style: { borderColor: 'var(--ui-yellow)', color: 'var(--ui-yellow)', background: 'var(--ui-bg-chrome)' },
            children: `seam · ${state.set.anchors[state.seamFlash.pose]?.name || state.seamFlash.pose} pose` })] }) : null,
      jsxs('span', { 'data-testid': 'avatar-voice', className: 'absolute bottom-3 left-2 flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[0.7rem] text-foreground',
        style: { background: 'color-mix(in srgb, var(--ui-bg-chrome) 70%, transparent)' },
        children: [jsx('span', { 'aria-hidden': true, children: state.voice === 'speaking' ? '●' : '○' }), voiceLabel(state.voice)] }),
      state.savePopup ? jsx(SaveOverlay, {
        popup: state.savePopup, onEnded: actions.popupEnded, onChoose: actions.popupChoose, onToggle: actions.popupToggle,
        onPlayFailed: detail => actions.onClipError(state.savePopup && state.savePopup.file, detail),
      }) : null,
    ]
  })
}

function SelfView({ state, box, actions }) {
  const ref = useRef(null)
  useEffect(() => {
    if (!state.cameraOn || !box) {
      return undefined
    }
    // only ever this element: no recorder, no canvas, no upload, no file; a late stream is stopped (camera.mjs)
    return attachCamera(typeof navigator === 'undefined' ? null : navigator.mediaDevices, () => ref.current, actions.onCameraError)
  }, [state.cameraOn, Boolean(box)])
  if (!box) {
    return null
  }
  return jsxs('div', {
    'data-testid': 'avatar-me', className: cn('relative overflow-hidden rounded-lg bg-black', box.pip && 'absolute bottom-3 right-3 z-10'),
    style: { width: box.width, height: box.height },
    children: [
      jsx('video', { ref, muted: true, playsInline: true, className: 'absolute inset-0 h-full w-full object-cover' }),
      jsx('span', { className: 'absolute inset-x-0 bottom-0 px-2 py-1 text-center text-[0.6rem] text-(--ui-text-tertiary)',
        style: { background: 'color-mix(in srgb, var(--ui-bg-chrome) 70%, transparent)' }, children: PRIVACY })
    ]
  })
}

function Strip({ state, actions }) {
  const [detail, setDetail] = useState(null)
  const names = stripNames(state, clipName)
  const items = stripItems({ playing: state.playing, queue: state.queue, next: state.next, names, seams: state.seams })
  const list = pills.list()
  return jsxs('div', {
    'data-testid': 'avatar-strip', className: 'flex min-h-11 flex-wrap items-center gap-2 border-t border-(--ui-stroke-tertiary) px-2.5 py-1.5',
    children: [
      jsx('span', { className: 'text-[0.65rem] uppercase tracking-wider text-(--ui-text-tertiary)',
        children: `Her route · ${state.queue.length ? 'her route is playing' : RESTING_LOOP}` }),
      jsx('div', { className: 'flex min-w-0 flex-1 gap-1.5 overflow-x-auto', children: items.map((item, index) =>
        item.kind === 'seam'
          ? jsx('span', { className: 'shrink-0 rounded-full border px-1 text-[0.65rem]', style: { borderColor: 'var(--ui-yellow)', color: 'var(--ui-yellow)' }, children: 'same pose' }, `seam-${index}`)
          : jsx('span', { 'data-testid': item.now ? 'avatar-chip-now' : 'avatar-chip', title: item.name,
            className: cn('shrink-0 rounded-full border px-2.5 py-1 text-xs text-foreground', item.now && 'ring-2'),
            style: { borderColor: item.now ? 'var(--ui-green)' : 'var(--ui-stroke-secondary)', background: 'var(--ui-bg-elevated)' },
            children: item.name }, `${item.id}-${index}`)) }),
      jsx('div', { 'data-testid': 'avatar-pills', className: 'flex flex-wrap gap-1.5', children: list.map(pill =>
        jsxs('button', { type: 'button', 'data-testid': `avatar-pill-${pill.kind}`, 'data-unread': pill.read ? 'false' : 'true',
          className: 'inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[0.7rem]',
          style: pill.kind === 'error' ? { borderColor: 'var(--ui-red)', color: 'var(--ui-red)' } : { borderColor: 'var(--ui-yellow)', color: 'var(--ui-yellow)' },
          onClick: () => setDetail(actions.pillOpen(pill.id)),
          children: [pill.text, pill.kind === 'error' ? jsx('span', { role: 'button', 'aria-label': 'dismiss', className: 'ml-1 font-bold',
            onClick: event => { event.stopPropagation(); actions.pillDismiss(pill.id); setDetail(null) }, children: '×' }) : null] }, pill.id)) }),
      detail ? jsx('div', { 'data-testid': 'avatar-pill-detail', className: 'w-full rounded-md border border-(--ui-stroke-tertiary) px-2.5 py-2 text-xs text-(--ui-text-secondary)', children: detail }) : null
    ]
  })
}

function ChipRow({ state, actions }) {
  const chips = Array.isArray(state.chips) ? state.chips : []
  return jsxs('div', {
    'data-testid': 'call-chips',
    className: 'flex flex-wrap items-center gap-1.5 border-t border-(--ui-stroke-tertiary) px-2.5 py-2',
    children: [
      ...chips.map(chip => jsx('button', {
        type: 'button', 'data-kind': chip.kind, 'data-testid': `call-chip-${chip.kind}`,
        className: chip.kind === 'ready'
          ? 'rounded-full border border-emerald-500/60 bg-emerald-500/15 px-2.5 py-1 text-xs'
          : 'rounded-full border border-(--ui-stroke-secondary) px-2.5 py-1 text-xs',
        onClick: () => chip.kind === 'ready' ? actions.playChip(chip) : actions.newMove(chip.words),
        children: `${chip.words} · ${chip.kind === 'ready' ? 'Ready now' : 'New move'}`
      }, chip.words)),
      jsxs('form', {
        className: 'flex gap-1.5',
        onSubmit: event => {
          event.preventDefault()
          const words = new FormData(event.currentTarget).get('words')
          actions.newMove(words)
          event.currentTarget.reset()
        },
        children: [
          jsx('input', { name: 'words', 'aria-label': 'New move words', className: 'rounded border border-(--ui-stroke-secondary) bg-transparent px-2 py-1 text-xs' }),
          jsx('button', { type: 'submit', className: 'rounded-full border border-(--ui-stroke-secondary) px-2.5 py-1 text-xs', children: 'New move' })
        ]
      }),
      state.hold ? jsx('p', { 'data-testid': 'hold-line', className: 'text-xs text-(--ui-text-secondary)', children: state.hold }) : null,
      state.quoteError ? jsx('p', { 'data-testid': 'quote-error', className: 'text-xs text-red-400', children: state.quoteError }) : null,
      (state.queue || []).length ? jsx('button', {
        type: 'button', 'data-testid': 'up-next-clear',
        className: 'rounded-full border border-(--ui-stroke-secondary) px-2.5 py-1 text-xs',
        onClick: () => actions.clearQueue(),
        children: `Up next ${(state.queue || []).length} · Clear`
      }) : null
    ]
  })
}

function CallPage({ actions, onMoves }) {
  const state = useValue($call)
  const stageRef = useRef(null)
  const [stage, setStage] = useState({ width: 0, height: 0 })
  const [now, setNow] = useState(Date.now())
  const [details, setDetails] = useState(false)
  useEffect(() => {
    const element = stageRef.current
    if (!element) {
      return undefined
    }
    const observer = new ResizeObserver(() => setStage({ width: element.clientWidth, height: element.clientHeight }))
    observer.observe(element)
    setStage({ width: element.clientWidth, height: element.clientHeight })
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => { observer.disconnect(); clearInterval(tick) }
  }, [])
  if (!state.open) {
    return jsxs('div', { 'data-testid': 'avatar-call-closed', className: 'flex h-full flex-col items-center justify-center gap-2 text-(--ui-text-tertiary)',
      children: [jsx('span', { children: state.endedLine || 'No call is open.' }),
        jsx(Button, { size: 'sm', variant: 'outline', onClick: actions.open, children: callLabel(state.girl) })] })
  }
  const boxes = stageBoxes(state.layout, stage, state.cameraOn, state.set && state.set.size)
  // the fill: a rest clip paused on its first frame (the pose still; a PNG cannot stream through hermes-media://)
  const fill = fillClip(state.set)
  const layoutButton = (id, label) => jsx(Button, {
    size: 'sm', variant: state.layout === id ? 'secondary' : 'outline', disabled: !layoutAllowed(id, state.cameraOn),
    'data-testid': `avatar-layout-${id}`, 'aria-pressed': state.layout === id, title: layoutAllowed(id, state.cameraOn) ? '' : `Needs your camera — Settings (${SETTING_SELF_VIEW})`,
    onClick: () => actions.setLayout(id), children: label
  })
  return jsxs('div', {
    'data-testid': 'avatar-call', className: cn('grid h-full', details ? 'grid-rows-[auto_minmax(0,1fr)_auto_auto_auto_auto]' : 'grid-rows-[auto_minmax(0,1fr)_auto_auto_auto]'),
    children: [
      jsxs('div', { className: 'flex flex-wrap items-center gap-2 border-b border-(--ui-stroke-tertiary) px-2.5 py-1.5 text-xs text-(--ui-text-secondary)',
        children: [jsx('b', { className: 'text-foreground', children: callLabel(state.girl) }),
          jsx('span', { children: `· ${state.set ? state.set.name : (state.look ? '' : PICK_A_LOOK)}` }),
          jsx(LookSelect, { looks: state.looks, picked: state.look, onPick: look => actions.setLook(look), testId: 'avatar-look' }),
          jsx('span', { 'data-testid': 'avatar-clock', className: 'tabular-nums', children: clock(now - state.startedAt) }),
          jsx('span', { className: 'flex-1' }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-end', onClick: actions.end, children: 'End call' })] }),
      jsxs('div', { ref: stageRef, 'data-testid': 'avatar-stage', 'data-layout': boxes.mode, className: 'relative flex min-h-0 items-center justify-center gap-1.5 overflow-hidden bg-black p-1.5',
        children: [
          fill ? jsx('video', { 'aria-hidden': true, 'data-testid': 'avatar-fill', src: mediaUrl(fill.file), muted: true, preload: 'auto', playsInline: true,
            // a video that is never played can keep its first, unpainted frame in Electron: nudge one seek into the
            // opening still so the fill really is her pose colour instead of the stage's black
            onLoadedMetadata: event => { const element = event.currentTarget; try { element.currentTime = 0.04 } catch { /* a refused seek only leaves frame 0 */ } },
            className: 'pointer-events-none absolute -inset-16 h-[calc(100%+8rem)] w-[calc(100%+8rem)] object-cover',
            style: { filter: 'blur(40px) brightness(.45)' } }) : null,
          jsx(GaplessStage, { actions, state, box: boxes.her }),
          jsx(SelfView, { state, box: boxes.me, actions: { onCameraError: message => addPill('error', 'your camera could not start', message) } })
        ] }),
      jsx(ChipRow, { state, actions }),
      jsxs('div', { className: 'flex flex-wrap items-center gap-1.5 border-t border-(--ui-stroke-tertiary) px-2.5 py-2',
        children: [jsx(LookSelect, { looks: state.looks, picked: state.look, onPick: look => actions.setLook(look), testId: 'avatar-look-layout' }),
          layoutButton('split', 'Split'), layoutButton('smallMe', 'Small me'), layoutButton('justHer', 'Just her'), layoutButton('full', 'Full screen'),
          state.cameraOn ? null : jsxs('span', { 'data-testid': 'avatar-camera-off', className: 'inline-flex items-center gap-1.5 rounded-full border border-(--ui-stroke-secondary) px-2.5 py-0.5 text-[0.7rem] text-(--ui-text-tertiary)',
            children: [CAMERA_OFF, ' — ', jsx('button', { type: 'button', className: 'underline', onClick: actions.settings, children: 'Settings' })] }),
          jsx('span', { className: 'flex-1' }),
          jsx('span', { 'data-testid': 'avatar-mic-note', className: 'text-[0.7rem] text-(--ui-text-tertiary)', children: MIC_NOTE }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-call-moves', onClick: onMoves, children: 'Her moves' }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-back-to-rest', onClick: actions.backToRest, children: 'Back to rest' }),
          jsx(Button, { size: 'sm', variant: details ? 'secondary' : 'outline', 'data-testid': 'avatar-details-toggle', 'aria-pressed': details,
            onClick: () => setDetails(!details), children: 'Details' })] }),
      jsx(Strip, { state, actions }),
      details ? jsx(Details, { actions, state }) : null
    ]
  })
}

// Details: closed by default; the ids and facts for when something is wrong. Queue count opens its list, the folder
// row opens Settings, Show seams is a toggle with no setting key (it resets with the call, see actions.end).
function Details({ actions, state }) {
  const [openRow, setOpenRow] = useState(null)
  // the stage's own elements are the truth for playback and the next clip; the state copies can be stale
  const live = actions.liveFacts()
  const rows = detailsRows(state, Boolean(state.set), { playingAudio: clipById(state.playing)?.audio ?? null,
    nextLoaded: live.nextLoaded, playbackRate: live.playbackRate })
  return jsx('div', { 'data-testid': 'avatar-details', className: 'grid gap-1 border-t border-(--ui-stroke-tertiary) px-2.5 py-2 text-xs',
    children: rows.map(row => jsxs('div', { className: 'flex flex-wrap items-baseline gap-x-3 gap-y-1', 'data-testid': `avatar-detail-${row.id}`,
      children: [
        jsx('span', { className: 'w-36 shrink-0 text-(--ui-text-tertiary)', children: row.label }),
        row.toggles
          ? jsx(Button, { size: 'sm', variant: state.seams ? 'secondary' : 'outline', 'data-testid': 'avatar-seams', 'aria-pressed': state.seams,
              onClick: actions.toggleSeams, children: `Show seams · ${row.value}` })
          : row.opens === 'settings'
            ? jsx('button', { type: 'button', className: 'font-mono underline', onClick: actions.settings, children: row.value })
            : row.opens
              ? jsx('button', { type: 'button', className: 'underline', 'aria-expanded': openRow === row.id,
                  onClick: () => setOpenRow(openRow === row.id ? null : row.id), children: row.value })
              : jsx('span', { className: cn('font-mono', row.id === 'error' && row.value !== 'none' && 'text-(--ui-red)'), children: row.value }),
        row.note ? jsx('span', { className: 'text-(--ui-text-tertiary)', children: row.note }) : null,
        openRow === row.id && row.opens !== 'settings'
          ? jsx('div', { 'data-testid': `avatar-detail-${row.id}-open`, className: 'w-full font-mono text-(--ui-text-secondary)', children: row.opens }) : null
      ] }, row.id)) })
}

// ---------- Settings ▸ Plugins ▸ Avatar map ----------

const TEXT_HINTS = {
  'avatar_map.library_dir': 'A folder you type, for example <video_gen.sogni.output_dir>/avatar-map. Nothing is filled in for you.',
  'avatar_map.fps': 'Not set: a set cannot be built.',
  'avatar_map.size': 'Not set: a set cannot be built. Width × height, for example 768 × 1280.',
  'avatar_map.anchor_match_min': 'Not set: nothing is set aside; every clip shows a warning instead. A number from 0 to 1.',
  [SETTING_LIVE_LIPSYNC]: 'Jaw and teeth on her mouth while she speaks. Off until you turn it on. The ring can still say Speaking.'
}

function SettingsPage({ actions }) {
  const [page, setPage] = useState({ status: 'loading', profile: null, writable: false, rows: [], library: null, error: null })
  const [draft, setDraft] = useState({})
  const [saving, setSaving] = useState({ busy: false, error: null, saved: null })
  const load = async () => {
    try {
      const { settings, library } = await actions.settingsLoad()
      setPage({ status: 'ready', profile: settings.profile, profileNote: settings.profileNote || null, writable: settings.writable, rows: settings.settings, library, error: null })
      setDraft({})
    } catch (error) {
      setPage({ status: 'error', profile: null, writable: false, rows: [], library: null, error: String(error && error.message || error) })
    }
  }
  useEffect(() => { load() }, [])
  const save = async () => {
    setSaving({ busy: true, error: null, saved: null })
    try {
      const answer = await actions.settingsSave(draft)
      setSaving({ busy: false, error: null, saved: savedLine(answer, page.profile) })
      await load()
    } catch (error) {
      setSaving({ busy: false, error: String(error && error.message || error), saved: null })
    }
  }
  if (page.status === 'loading') {
    return jsx('p', { 'data-testid': 'avatar-settings-loading', className: 'text-xs text-(--ui-text-tertiary)', children: 'Reading this profile’s settings…' })
  }
  if (page.status === 'error') {
    return jsxs('div', { 'data-testid': 'avatar-settings-error', className: 'grid gap-2 text-xs', style: { color: 'var(--ui-red)' },
      children: [jsx('span', { children: `The avatar map could not read this profile’s settings: ${page.error}` }),
        jsx(Button, { size: 'sm', variant: 'outline', onClick: load, children: 'Try again' })] })
  }
  const current = row => (row.key in draft ? draft[row.key] : row.value)
  const row = r => {
    const value = current(r)
    const unset = value === null || value === undefined || value === ''
    // SegmentedControl keeps only its own props, so the test id rides on a wrapper
    const control = r.type === 'bool'
      ? jsx('span', { 'data-testid': `avatar-setting-${r.key}`, 'data-value': triFromValue(value),
          children: jsx(SegmentedControl, { options: TRI, value: triFromValue(value), onChange: id => setDraft({ ...draft, [r.key]: valueFromTri(id) }) }) })
      : jsx(Input, { value: textFromValue(r.type, value), placeholder: 'Not set', spellCheck: false,
          className: cn('font-mono', unset && 'border-red-500/50'), 'data-testid': `avatar-setting-${r.key}`,
          onChange: event => setDraft({ ...draft, [r.key]: valueFromText(r.type, event.target.value) }) })
    const red = notSetLine({ set: !unset })
    return jsx(ListRow, { title: r.label, hint: r.key, action: control,
      description: jsxs('span', { children: [
        red ? jsx('span', { 'data-testid': `avatar-setting-${r.key}-unset`, className: 'font-medium', style: { color: 'var(--ui-red)' }, children: red }) : null,
        red && TEXT_HINTS[r.key] ? ' ' : null,
        TEXT_HINTS[r.key] ? jsx('span', { children: TEXT_HINTS[r.key] }) : null
      ] }) }, r.key)
  }
  const health = page.library && !page.library.error ? setHealth(page.library) : []
  return jsxs('div', { 'data-testid': 'avatar-settings', className: 'grid gap-3',
    children: [
      jsx('h2', { className: 'text-sm font-medium', children: `Avatar map · ${page.profile}` }),
      jsxs('p', { 'data-testid': 'avatar-settings-applies', className: 'text-xs text-(--ui-text-tertiary)',
        children: ['Applies to ', jsx('b', { children: page.profile }), ' — these keys live in that profile’s config.yaml; to edit another girl’s, switch profile in Hermes.'] }),
      page.profileNote ? jsx('p', { 'data-testid': 'avatar-settings-profile-note', className: 'text-xs', style: { color: 'var(--ui-yellow)' },
        children: `The profile is ${page.profileNote}.` }) : null,
      page.writable ? null : jsx('p', { 'data-testid': 'avatar-settings-readonly', className: 'text-xs', style: { color: 'var(--ui-red)' },
        children: 'This profile’s settings cannot be written from here; use hermes config set.' }),
      jsx('div', { className: 'divide-y divide-(--ui-stroke-tertiary)', children: page.rows.map(row) }),
      jsxs('div', { className: 'flex flex-wrap items-center gap-2',
        children: [jsx(Button, { size: 'sm', 'data-testid': 'avatar-settings-save', disabled: saving.busy || !page.writable || !Object.keys(draft).length, onClick: save,
          children: saving.busy ? 'Saving…' : `Save for ${page.profile}` }),
          saving.error ? jsx('span', { 'data-testid': 'avatar-settings-save-error', className: 'text-xs', style: { color: 'var(--ui-red)' }, children: saving.error }) : null,
          saving.saved ? jsx('span', { 'data-testid': 'avatar-settings-saved', className: 'text-xs text-(--ui-text-tertiary)', children: saving.saved }) : null] }),
      jsxs('div', { 'data-testid': 'avatar-settings-sets', className: 'grid gap-1 text-xs',
        children: [jsx('h3', { className: 'text-sm font-medium', children: 'Her sets' }),
          page.library && page.library.error
            ? jsx('span', { style: { color: 'var(--ui-red)' }, children: page.library.error })
            : health.length
              ? health.map(set => jsxs('span', { 'data-testid': `avatar-set-health-${set.id}`, 'data-tone': set.tone,
                  style: set.tone === 'ok' ? undefined : { color: set.tone === 'error' ? 'var(--ui-red)' : 'var(--ui-yellow)' },
                  children: [jsx('b', { children: set.name }), `: ${set.text}`] }, set.id))
              : jsx('span', { className: 'text-(--ui-text-tertiary)', children: 'No sets yet.' })] })
    ] })
}

// ---------- the tile, the composer pill, the statusbar pill ----------

function Tile({ actions }) {
  const state = useValue($call)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setTick(value => value + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  if (state.choose) {
    return chooserView(jsx, { choices: state.choices, onPick: actions.pickCompanion, testLibrary: state.testLibrary, profile: state.profile, ui: { Button, ListRow } })
  }
  if (state.quiet) {
    return jsx('p', { 'data-testid': 'avatar-tile-quiet', className: 'm-2.5 text-xs text-(--ui-text-tertiary)', children: state.quiet })
  }
  if (state.off) {
    return jsxs('div', { 'data-testid': 'avatar-tile-off', className: 'm-2.5 flex flex-col gap-2 rounded-lg border p-2.5 text-xs', style: { borderColor: 'var(--ui-red)', color: 'var(--ui-red)' },
      children: [jsx('b', { children: 'Avatar map: off' }),
        jsx('span', { 'data-testid': 'avatar-tile-off-reason', children: offLine(state.offError) === OFF_LINE ? `Set ${SETTING_FOLDER} to turn it on.` : state.offError }),
        jsx(Button, { size: 'sm', variant: 'outline', onClick: actions.settings, children: 'Open Settings' }),
        jsx(Button, { size: 'sm', variant: 'outline', onClick: actions.reload, children: 'Try again' })] })
  }
  const review = state.set
    ? jsx(ReviewPanel, { set: state.set, post: actions.reviewPost, onDone: actions.reviewDone })
    : null
  if (state.open) {
    return jsxs('div', { className: 'm-2.5 flex flex-col gap-2', children: [
      jsxs('div', { 'data-testid': 'avatar-tile-on-call', className: 'flex items-center gap-2 rounded-md border border-(--ui-stroke-secondary) px-2 py-1.5 text-xs text-foreground',
        children: [jsx('span', { className: 'size-1.5 rounded-full', style: { background: 'var(--ui-green)' } }),
          jsx('span', { children: `${ON_THE_CALL[0].toUpperCase()}${ON_THE_CALL.slice(1)} · ${clock(Date.now() - state.startedAt)}` }),
          jsx('span', { className: 'flex-1' }),
          jsx(Button, { size: 'sm', variant: 'outline', 'data-testid': 'avatar-tile-back', onClick: () => host.navigate('/call'), children: 'Back to call' })] }),
      review,
    ] })
  }
  const rest = state.set ? state.set.segments.find(s => s.kind === 'base' && s.state === 'ready') : null
  const problems = Object.keys(state.clipProblems)
  return jsxs('div', { 'data-testid': 'avatar-tile', className: 'm-2.5 flex flex-col gap-2 text-xs text-(--ui-text-secondary)',
    children: [
      state.testLibrary ? jsx('span', { 'data-testid': 'test-library', children: 'Test library' }) : null,
      jsx('span', { 'data-testid': 'companion-name', 'data-profile': state.profile || '', children: state.girlName || state.girl }),
      rest ? jsx('video', { 'data-testid': 'avatar-tile-video', src: mediaUrl(rest.file), muted: true, loop: true, autoPlay: true, playsInline: true,
        className: 'aspect-[3/5] w-full rounded-lg border border-(--ui-stroke-tertiary) bg-black object-cover' })
        : jsx('span', { children: 'No rest clip is ready yet.' }),
      jsxs('div', { className: 'flex items-center justify-between gap-2', children: [
        jsx('span', { children: rest ? `${rest.name} · ${seconds(rest.durationMs)} · ${RESTING_LOOP}` : RESTING_LOOP }),
        jsx(Button, { size: 'sm', 'data-testid': 'avatar-tile-call', onClick: actions.open, children: 'Call' })] }),
      state.endedLine ? jsx('span', { 'data-testid': 'avatar-ended', className: 'text-(--ui-text-tertiary)', children: state.endedLine }) : null,
      problems.length ? jsx('span', { 'data-testid': 'avatar-tile-problems', style: { color: 'var(--ui-yellow)' },
        children: `${problems.length} clip${problems.length > 1 ? 's' : ''} missing: ${problems.map(clipName).join(', ')}` }) : null,
      Object.keys(state.problems).length ? jsx('span', { 'data-testid': 'avatar-tile-set-problems', style: { color: 'var(--ui-yellow)' },
        children: `${Object.keys(state.problems).length} set${Object.keys(state.problems).length > 1 ? 's' : ''} could not be read: ${Object.keys(state.problems).join(', ')}` }) : null,
      state.hiddenProblems ? jsx('span', { 'data-testid': 'avatar-tile-hidden-problems', style: { color: 'var(--ui-yellow)' },
        children: `${state.hiddenProblems} set${state.hiddenProblems > 1 ? 's' : ''} could not be read (named once ${SETTING_PRIVATE} is on)` }) : null,
      review,
    ] })
}

// the counts the pill's tooltip carries; the pill itself opens the page (AC 42)
function countLine(set) {
  if (!set) {
    return ''
  }
  const count = state => set.segments.filter(s => s.state === state).length
  const rests = set.segments.filter(s => s.kind === 'base' && s.state === 'ready').length
  return `${set.name}: ${count('ready')} ready · ${rests} rest · ${count('missing')} missing · ${count('rejected')} set aside`
}

function ComposerCall({ actions }) {
  const state = useValue($call)
  if (state.quiet) {
    // one line in a cramped composer: the whole sentence is the tooltip
    return jsx('span', { 'data-testid': 'avatar-composer-quiet', title: state.quiet,
      className: 'inline-block h-6 max-w-[9rem] truncate rounded-full border px-2.5 text-[0.7rem] leading-[1.375rem] text-(--ui-text-tertiary)', children: state.quiet })
  }
  if (state.off) {
    return jsx(Tip, { label: offLine(state.offError) === OFF_LINE ? `Set ${SETTING_FOLDER} in Settings ▸ Plugins ▸ Avatar map` : state.offError, children:
      jsx('button', { type: 'button', 'data-testid': 'avatar-composer-off', onClick: actions.settings,
        className: 'inline-flex h-6 items-center rounded-full border px-2.5 text-[0.7rem]', style: { borderColor: 'var(--ui-red)', color: 'var(--ui-red)' }, children: offLine(state.offError) }) })
  }
  return jsx(Tip, { label: callLabel(state.girl), children:
    jsx('button', { type: 'button', 'data-testid': 'avatar-composer-call', onClick: state.open ? () => host.navigate('/call') : actions.open,
      className: 'inline-flex h-6 items-center gap-1 rounded-full border px-2.5 text-xs font-semibold text-foreground',
      style: { borderColor: 'var(--ui-accent)', background: 'color-mix(in srgb, var(--ui-accent) 14%, transparent)' }, children: state.open ? 'Back to call' : 'Call' }) })
}

function StatusPill({ actions }) {
  const state = useValue($call)
  const ready = state.set ? state.set.segments.filter(s => s.state === 'ready').length : 0
  const pillClass = 'inline-flex h-full items-center gap-1 px-1.5 text-[0.6875rem] text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
  // another bot's chat: nothing to report, so no dangling label in the statusbar
  if (state.quiet) {
    return null
  }
  if (state.off || state.open) {
    return jsx('button', { type: 'button', 'data-testid': 'avatar-statusbar', onClick: state.off ? actions.settings : () => host.navigate('/call'),
      className: pillClass, title: state.off ? offLine(state.offError) : 'Back to the call',
      children: state.off ? 'Avatar map: off' : `On a call · ${clock(Date.now() - state.startedAt)}` })
  }
  // AC 42: the count pill opens Her moves itself — no popover between the click and the page
  return jsx('button', { type: 'button', 'data-testid': 'avatar-statusbar', onClick: () => host.navigate('/moves'),
    className: pillClass, title: countLine(state.set) ? `Her moves — ${countLine(state.set)}` : 'Her moves',
    children: `Her moves · ${ready} ready` })
}
