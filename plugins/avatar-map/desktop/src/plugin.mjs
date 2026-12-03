// The desktop half of the avatar map: the call page (/call), the "She's here" tile in the right dock, the Call
// pill in the composer and the statusbar pill. Hears her cues from the gateway, plays her clips gaplessly on
// two stacked <video> elements, answers each cue by op id through /ack, and reports to /state. Plain ESM with
// jsx() calls, bundled by build.mjs because Hermes imports a runtime plugin as one blob.
import { atom, Button, cn, COMPOSER_AREAS, host, Input, ListRow, PANES_AREA, pluginSettingsHref, ROUTES_AREA, SegmentedControl, STATUSBAR_AREAS, Tip, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'
import { routeWords, holdLine, claimPhrase, releasePhrase, afterPricePaint } from './chips.mjs'
import { append } from './queue.mjs'
import { LookSelect, PacksPage, PACKS_SIDEBAR, createPacks } from './packs.mjs'
import { ReviewPanel } from './review-view.mjs'
import { PICK_A_LOOK } from './look.mjs'
import { amountFromEnvelope, mouthBoxFor, paintLipsyncFrame } from './lipsync.mjs'
import { CANONICAL_CHAT_TITLE, chooserView, companionOwnerKey, gatePlugin, openExistingCompanionChat, readAtom, resolveScope, restProfile, waitForRestProfile } from '../../../desktop_shared/companion-chooser.mjs'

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
