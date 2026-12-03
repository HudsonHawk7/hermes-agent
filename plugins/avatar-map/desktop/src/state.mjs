// What the call screen reports to the plugin's /state door, and how a report is read back.

export const STALE_AFTER_MS = 15000

// Hermes's `voice.status` event carries the RECORDER's states and nothing else: `{state: "idle" |
// "listening" | "transcribing"}` (tui_gateway/methods_voice.py::_vr_on_status emits it; the contract doc at
// tui_gateway/contracts/events.py says "states come from the recorder"). There is never a `status` field, and
// `thinking` / `speaking` never arrive this way — those are the composer hook's own (ConversationStatus).
export const RECORDER_LABELS = { idle: 'Idle', listening: 'Listening', transcribing: 'Transcribing' }

// Her turn's word comes from the gateway's message events instead (see `turnEventState`). `speaking` is a
// DECLARED GAP, "needs core": its only true source is the composer's ConversationStatus and the SDK has no door
// to it, so nothing sets it today. The word stays here so the door can turn it on without a second vocabulary.
export const TURN_LABELS = { thinking: 'Thinking', speaking: 'Speaking' }

export const VOICE_LABELS = { ...RECORDER_LABELS, ...TURN_LABELS }

export function playerReport(player, { open, sceneSet, windowId, lastError, nowMs, playbackRate, remainingMs }) {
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
export function isClosed(report, nowMs, staleAfterMs = STALE_AFTER_MS) {
  if (!report || report.open !== true) {
    return true
  }
  if (typeof report.at !== 'number') {
    return true
  }
  return nowMs - report.at * 1000 > staleAfterMs
}

export function voiceLabel(status) {
  return Object.hasOwn(VOICE_LABELS, status) ? VOICE_LABELS[status] : 'Idle'
}

// The recorder's state out of a `voice.status` payload — `{state: string}` and nothing else. Answers null for a
// payload with no state, and null for a state this build does not know: the caller warns with the value it got
// rather than letting it read as Listening, which is indistinguishable from a dead voice (no-silent-fallbacks).
// Own keys only: `in` would answer true for `constructor` and hand back a function.
export function recorderState(payload) {
  const raw = payload && payload.state
  const state = typeof raw === 'string' ? raw.trim().toLowerCase() : ''
  return state && Object.hasOwn(RECORDER_LABELS, state) ? state : null
}

// Her turn, out of the events the gateway really sends (tui_gateway/contracts/events.py: `message.start`,
// `message.delta`, `message.complete`, `voice.transcript`). `message.start` opens it, or a landed voice
// transcript does; the first streamed chunk or the turn's end closes it. A typed chat streams `message.delta`
// exactly like a spoken reply, which is why this reads as Thinking and NEVER as Speaking.
export function turnEventState(type, payload) {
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
export function onRecorderState(player, state) {
  if (state === 'listening') {
    player.newTurn()
    return 'rest'
  }
  return null
}

// Her turn began: with nothing queued, the route she planned for this reply runs, else one spark. This is the
// beat DESIGN §5.5 used to hang off `voice.status → speaking`, an event Hermes never sends.
export function onTurnStart(player, { plannedRoute, enqueue }) {
  if (player.queue.length) {
    return null
  }
  if (plannedRoute && plannedRoute.length) {
    enqueue(plannedRoute)
    return 'planned'
  }
  return 'spark'
}
