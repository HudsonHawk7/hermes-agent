import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createPlayer } from '../src/queue.mjs'
import { isClosed, onRecorderState, onTurnStart, playerReport, recorderState, STALE_AFTER_MS, turnEventState, voiceLabel } from '../src/state.mjs'
import { createPills, INFO_PILL_MS, stripItems, stripNames } from '../src/strip.mjs'
import { callLabel, clock, endedLine, OFF_LINE, offLine } from '../src/words.mjs'

const SEGMENTS = [
  { id: 'base-breathe-01', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 4000, state: 'ready', tags: {} },
  { id: 'spark-laugh-01', kind: 'spark', anchorIn: 'A0', anchorOut: 'A0', durationMs: 3000, state: 'ready', tags: {} }
]

test('the report carries what plays, what is queued, the pose and the window; closed when the call is not open', () => {
  const p = createPlayer({ segments: SEGMENTS, primaryAnchor: 'A0' })
  p.start('base-breathe-01')
  p.enqueue(['spark-laugh-01'])
  const open = playerReport(p, { open: true, sceneSet: 'kitchen-morning', windowId: 'w-1', nowMs: 10_000, playbackRate: 1, remainingMs: 2500 })
  assert.equal(open.open, true)
  assert.equal(open.playing, 'base-breathe-01')
  assert.deepEqual(open.queue, ['spark-laugh-01'])
  assert.equal(open.window, 'w-1')
  assert.equal(open.at, 10)
  assert.equal(open.playbackRate, 1, 'the element’s real rate is reported (AC 14)')
  assert.equal(open.remainingMs, 2500)
  const unknownRate = playerReport(p, { open: true, sceneSet: 'kitchen-morning', windowId: 'w-1', nowMs: 10_000 })
  assert.equal(unknownRate.playbackRate, null, 'no element, no claim')
  assert.equal(unknownRate.remainingMs, null)
  const closed = playerReport(p, { open: false, sceneSet: 'kitchen-morning', windowId: 'w-1', nowMs: 10_000 })
  assert.equal(closed.open, false)
  assert.equal(closed.playing, null)
  assert.deepEqual(closed.queue, [])
})

test('a report older than the stale window reads as closed', () => {
  const fresh = { open: true, at: 100 }
  assert.equal(isClosed(fresh, 100_000 + STALE_AFTER_MS - 1), false)
  assert.equal(isClosed(fresh, 100_000 + STALE_AFTER_MS + 1), true)
  assert.equal(isClosed({ open: false, at: 100 }, 100_000), true)
  assert.equal(isClosed(null, 0), true)
  assert.equal(isClosed({ open: true }, 0), true, 'no timestamp, no trust')
})

test('a voice.status payload carries the recorder’s own states, and only those (AC 30)', () => {
  // `voice.status` is `{state}` from Hermes's recorder (methods_voice.py::_vr_on_status). There is no `status`
  // field and there is no `thinking` / `speaking`: those are the composer hook's own, with no SDK door.
  assert.equal(recorderState({ state: 'idle' }), 'idle')
  assert.equal(recorderState({ state: 'listening' }), 'listening')
  assert.equal(recorderState({ state: 'transcribing' }), 'transcribing')
  assert.equal(recorderState({ state: ' Listening ' }), 'listening', 'case and padding are read, not obeyed')
  assert.equal(recorderState({ status: 'thinking' }), null, 'a renamed field is not a door: no `status` alias')
  assert.equal(recorderState({ state: 'thinking' }), null, 'thinking never arrives on voice.status')
  assert.equal(recorderState({ state: 'speaking' }), null)
  assert.equal(recorderState({ state: 'constructor' }), null, 'own keys only: `in` would hand back a function')
  assert.equal(recorderState({ state: 'nonsense' }), null, 'an unknown state is null, never a silent Listening')
  assert.equal(recorderState({}), null)
  assert.equal(recorderState(null), null)
  assert.equal(recorderState({ state: 42 }), null)
  assert.deepEqual(['idle', 'listening', 'transcribing'].map(voiceLabel), ['Idle', 'Listening', 'Transcribing'],
    'the pill itself, one word per recorder state')
})

test('her turn is read from the gateway’s message events, never from voice.status (AC 30 Thinking)', () => {
  assert.equal(turnEventState('message.start', {}), 'thinking', 'her turn began')
  assert.equal(turnEventState('message.delta', { text: 'a chunk' }), 'done', 'her first streamed chunk')
  assert.equal(turnEventState('message.complete', { status: 'complete' }), 'done', 'the turn ended')
  // his words landing in a transcript also opens her turn — but not the typed stop-phrase frame
  assert.equal(turnEventState('voice.transcript', { text: 'hello there' }), 'thinking')
  assert.equal(turnEventState('voice.transcript', { text: 'stop' , stop_phrase: true }), 'thinking')
  assert.equal(turnEventState('voice.transcript', { stop_phrase: true, typed: true }), null)
  assert.equal(turnEventState('voice.transcript', { no_speech_limit: true }), null)
  assert.equal(turnEventState('voice.transcript', {}), null)
  assert.equal(turnEventState('voice.status', { state: 'speaking' }), null, 'voice.status never moves her turn')
})

test('her state on her picture (AC 30)', () => {
  assert.equal(voiceLabel('listening'), 'Listening')
  assert.equal(voiceLabel('thinking'), 'Thinking')
  assert.equal(voiceLabel('speaking'), 'Speaking', 'the word stays for the core door that will set it')
  assert.equal(voiceLabel('transcribing'), 'Transcribing')
  assert.equal(voiceLabel('whatever'), 'Idle', 'an unknown word never reads as Listening')
  assert.equal(voiceLabel('constructor'), 'Idle', 'a prototype key is not a label')
})

test('her turn with nothing queued runs the planned route, else one spark; listening starts a new turn', () => {
  const p = createPlayer({ segments: SEGMENTS, primaryAnchor: 'A0' })
  p.start('base-breathe-01')
  const queued = []
  assert.equal(onTurnStart(p, { plannedRoute: ['spark-laugh-01'], enqueue: r => queued.push(...r) }), 'planned')
  assert.deepEqual(queued, ['spark-laugh-01'])
  assert.equal(onTurnStart(p, { plannedRoute: null, enqueue: () => {} }), 'spark')
  p.enqueue(['spark-laugh-01'])
  assert.equal(onTurnStart(p, { plannedRoute: ['spark-laugh-01'], enqueue: () => {} }), null, 'a queued route is left alone')
  assert.equal(onRecorderState(p, 'listening'), 'rest')
  assert.equal(onRecorderState(p, 'transcribing'), null, 'transcribing is her words being written, not a new turn')
})

test('the strip shows the current clip lit, the queue, and the next rest clip when nothing is queued', () => {
  const names = { 'base-breathe-01': 'Breathe', 'spark-laugh-01': 'Laugh', 'base-sway-02': 'Sway' }
  assert.deepEqual(stripItems({ playing: 'base-breathe-01', queue: [], next: 'base-sway-02', names }), [
    { kind: 'clip', id: 'base-breathe-01', name: 'Breathe', now: true },
    { kind: 'clip', id: 'base-sway-02', name: 'Sway', now: false }
  ])
  const withSeams = stripItems({ playing: 'base-breathe-01', queue: ['spark-laugh-01'], next: null, names, seams: true })
  assert.deepEqual(withSeams.map(item => item.kind), ['clip', 'seam', 'clip'])
  // after a switch the bridge is not in the loaded set: its name comes from whatever set loaded it
  const lookup = id => ({ 'bridge-to-couch': 'To the couch', 'couch-rest-01': 'Settle' })[id] ?? id
  assert.deepEqual(stripNames({ playing: 'bridge-to-couch', queue: [], next: 'couch-rest-01' }, lookup),
    { 'bridge-to-couch': 'To the couch', 'couch-rest-01': 'Settle' })
})

test('error pills stay until opened or dismissed; information pills fade after 6 s (AC 17, AC 33)', () => {
  const pills = createPills()
  const error = pills.add('error', 'clip missing: Smile', 'The file is gone', 0)
  const info = pills.add('warn', 'loading Sway…', 'Not ready yet', 0)
  assert.equal(pills.unreadErrors(), 1)
  pills.expire(INFO_PILL_MS + 1)
  assert.deepEqual(pills.list().map(p => p.id), [error], 'the information pill faded, the error stayed')
  pills.expire(60 * 60 * 1000)
  assert.equal(pills.list().length, 1, 'an error never fades on its own')
  assert.equal(pills.open(error), 'The file is gone')
  assert.equal(pills.unreadErrors(), 0, 'opening the pill clears the dot')
  pills.dismiss(error)
  assert.deepEqual(pills.list(), [])
  assert.equal(info > error, true)
})

test('words: the call label is one constant, the clock and the ended line read plainly', () => {
  assert.equal(callLabel('Solara'), 'Call with Solara')
  assert.equal(callLabel(''), 'Call with her')
  assert.equal(clock(252_000), '4:12')
  assert.equal(clock(0), '0:00')
  assert.equal(endedLine(252_000), 'Call ended · 4 min 12 s · she is back on her resting loop in the tile')
  assert.equal(OFF_LINE, 'Avatar map: off — set avatar_map.library_dir')
  assert.equal(offLine(null), OFF_LINE)
  assert.equal(offLine('avatar_map.library_dir is not set'), OFF_LINE)
  assert.equal(offLine('avatar_map.library_dir: D:\\clips is not a folder'), 'Avatar map: off — avatar_map.library_dir: D:\\clips is not a folder',
    'any other reason is shown as it is, never hidden behind "set the folder"')
})
