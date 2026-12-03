import assert from 'node:assert/strict'
import { test } from 'node:test'

import { ackFor, continueOn, createDeck, createPlayer, judgeCue, routeSkips, STALL_HOLD_MS, THINKING_AFTER_MS } from '../src/queue.mjs'

const SEGMENTS = [
  { id: 'base-breathe-01', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 4000, state: 'ready', tags: {} },
  { id: 'base-sway-02', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 3500, state: 'ready', tags: {} },
  { id: 'spark-laugh-01', kind: 'spark', anchorIn: 'A0', anchorOut: 'A0', durationMs: 3000, state: 'ready', tags: { energy: 'high' } },
  { id: 'spark-wave-01', kind: 'spark', anchorIn: 'A0', anchorOut: 'A0', durationMs: 2600, state: 'ready', tags: { energy: 'low' } },
  { id: 'closer-lean-01', kind: 'closer', anchorIn: 'A0', anchorOut: 'A1', durationMs: 4200, state: 'ready', tags: {} },
  { id: 'closer-lean-back', kind: 'closer', anchorIn: 'A1', anchorOut: 'A0', durationMs: 3600, state: 'ready', tags: {} },
  { id: 'closer-smile-01', kind: 'closer', anchorIn: 'A1', anchorOut: 'A1', durationMs: 2800, state: 'missing', tags: {} }
]

const player = () => createPlayer({ segments: SEGMENTS, primaryAnchor: 'A0' })
const ready = id => SEGMENTS.find(s => s.id === id)?.state === 'ready'

test('the rest deck never plays the same clip twice in a row (AC 2)', () => {
  const deck = createDeck(['a', 'b', 'c'])
  const seen = Array.from({ length: 7 }, () => deck.next())
  assert.deepEqual(seen, ['a', 'b', 'c', 'a', 'b', 'c', 'a'])
  for (let i = 1; i < seen.length; i++) {
    assert.notEqual(seen[i], seen[i - 1])
  }
})

test('a single rest clip is the only thing that may repeat', () => {
  const deck = createDeck(['only'])
  assert.deepEqual([deck.next(), deck.next()], ['only', 'only'])
})

test('the rest rotation as the call screen really drives it: open → start, then onEnded → start at every hand-off (AC 2)', () => {
  const three = [
    { id: 'rest-a', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 4000, state: 'ready', tags: {} },
    { id: 'rest-b', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 4000, state: 'ready', tags: {} },
    { id: 'rest-c', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 4000, state: 'ready', tags: {} }
  ]
  const p = createPlayer({ segments: three, primaryAnchor: 'A0' })
  p.start(p.restFor(p.pose) || p.peekNext())
  const loafed = [p.playing]
  for (let i = 0; i < 6; i++) {
    const action = p.onEnded({ nextReady: () => true, now: i * 4000 })
    assert.equal(action.type, 'swap')
    assert.equal(action.id, 'rest-a', 'she loafs on the same rest clip until dwell is spent')
    p.start(action.id)
    loafed.push(p.playing)
  }
  const rotate = p.onEnded({ nextReady: () => true, now: 28000 })
  assert.equal(rotate.type, 'swap')
  p.start(rotate.id)
  assert.equal(p.playing, 'rest-b')
  assert.equal(loafed[0], 'rest-a')
})

test('the reported pose is where the PLAYING clip ends: a new route replaces the queue after the current clip (AC 22)', () => {
  const p = player()
  p.start('base-breathe-01')
  assert.equal(p.pose, 'A0')
  p.start('closer-lean-01')
  assert.equal(p.pose, 'A1', 'while Lean in (A0→A1) plays, anything queued must start on A1')
  p.enqueue(['closer-lean-back'])
  assert.equal(p.pose, 'A1', 'a queued Lean back (A1→A0) changes nothing: the next route still replaces the queue and starts on A1')
  p.drain()
  assert.equal(p.pose, 'A1')
  // JocastaNu's receipt: rest (A0) playing with [Lean in, Smile] queued — the next route starts from A0, not A1
  const q = player()
  q.start('base-breathe-01')
  q.enqueue(['closer-lean-01', 'closer-smile-01'])
  assert.equal(q.pose, 'A0')
  q.enqueue(['spark-laugh-01'])
  assert.deepEqual(q.onEnded({ nextReady: ready, now: 0 }), { type: 'swap', id: 'spark-laugh-01' }, 'the hand-off is A0 into A0: no jump')
  const fresh = player()
  assert.equal(fresh.pose, 'A0', 'before anything plays: the primary pose')
})

test('a route is queued after the current clip and the hand-off swaps to it (AC 22, AC 1)', () => {
  const p = player()
  p.start('base-breathe-01')
  assert.deepEqual(p.enqueue(['spark-laugh-01', 'closer-lean-01', 'closer-lean-back', 'base-breathe-01']),
    ['spark-laugh-01', 'closer-lean-01', 'closer-lean-back', 'base-breathe-01'])
  assert.equal(p.peekNext(), 'spark-laugh-01')
  assert.deepEqual(p.onEnded({ nextReady: ready, now: 0 }), { type: 'swap', id: 'spark-laugh-01' })
  p.start('spark-laugh-01')
  assert.equal(p.playing, 'spark-laugh-01')
  assert.deepEqual(p.queue, ['closer-lean-01', 'closer-lean-back', 'base-breathe-01'])
})

test('now still waits for the current clip: enqueue never changes what is playing (AC 11)', () => {
  const p = player()
  p.start('base-breathe-01')
  p.enqueue(['spark-wave-01'])
  assert.equal(p.playing, 'base-breathe-01')
})

test('a missing clip in a route is dropped by id, never played (AC 25)', () => {
  const p = player()
  p.start('base-breathe-01')
  assert.deepEqual(p.enqueue(['closer-lean-01', 'closer-smile-01', 'closer-lean-back']),
    ['closer-lean-01', 'closer-lean-back'])
})

test('with nothing queued she loafs on the rest clip until dwell is spent, then rotates', () => {
  const p = player()
  p.start('base-breathe-01')
  assert.equal(p.peekNext(), 'base-sway-02')
  assert.deepEqual(p.onEnded({ nextReady: ready, now: 0 }), { type: 'swap', id: 'base-breathe-01' })
})

test('a stall holds the last frame, then after 1.5 s goes to rest and drops the route (AC 25)', () => {
  const p = player()
  p.start('base-breathe-01')
  p.enqueue(['spark-laugh-01', 'closer-lean-01'])
  const held = p.onEnded({ nextReady: () => false, now: 1000 })
  assert.deepEqual(held, { type: 'hold', id: 'spark-laugh-01', until: 1000 + STALL_HOLD_MS })
  assert.deepEqual(p.onEnded({ nextReady: () => false, now: 1200 }), held, 'the hold keeps its first deadline')
  const fallback = p.stallFallback()
  assert.ok(['base-breathe-01', 'base-sway-02'].includes(fallback))
  assert.deepEqual(p.queue, [])
})

test('a barge-in drains the queue after the current clip (AC 23)', () => {
  const p = player()
  p.start('spark-laugh-01')
  p.enqueue(['closer-lean-01', 'closer-lean-back'])
  p.drain()
  assert.deepEqual(p.queue, [])
  assert.equal(p.playing, 'spark-laugh-01', 'the current clip finishes')
  assert.equal(p.peekNext(), 'base-breathe-01')
})

test('one low-energy spark while she thinks, once per turn, never over a queued route', () => {
  const p = player()
  p.start('base-breathe-01')
  assert.equal(p.thinkingSpark({ busyForMs: THINKING_AFTER_MS - 1, enabled: true }), null)
  assert.equal(p.thinkingSpark({ busyForMs: THINKING_AFTER_MS, enabled: false }), null)
  assert.equal(p.thinkingSpark({ busyForMs: THINKING_AFTER_MS, enabled: true }), 'spark-wave-01')
  p.drain()
  assert.equal(p.thinkingSpark({ busyForMs: 9000, enabled: true }), null, 'never repeated this turn')
  p.newTurn()
  assert.equal(p.thinkingSpark({ busyForMs: 9000, enabled: true }), 'spark-wave-01')
  p.enqueue(['closer-lean-01'])
  p.newTurn()
  assert.equal(p.thinkingSpark({ busyForMs: 9000, enabled: true }), null, 'a queued route wins')
})

test('a cue past its deadline is refused, as is an unknown action or a play without a route', () => {
  const now = Date.now()
  assert.deepEqual(judgeCue({ opId: 'x', action: 'play', route: [], expiresAt: now / 1000 - 1 }, now),
    { ok: false, reason: 'the cue expired before the call screen saw it' })
  assert.equal(judgeCue({ opId: 'x', action: 'play', route: ['a'], expiresAt: now / 1000 + 8 }, now).ok, true)
  assert.equal(judgeCue({ opId: 'x', action: 'dance' }, now).ok, false)
  assert.equal(judgeCue({ opId: 'x', action: 'play' }, now).ok, false)
  assert.equal(judgeCue({ opId: 'x', action: 'return' }, now).ok, true)
  assert.equal(judgeCue(null, now).ok, false)
})

test('the ack says what the player really queued and which window answered', () => {
  const p = player()
  p.start('base-breathe-01')
  p.enqueue(['spark-laugh-01', 'base-breathe-01'])
  const ack = ackFor({ opId: 'op-1', action: 'play' }, p, { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 1200 })
  assert.equal(ack.opId, 'op-1')
  assert.equal(ack.ok, true)
  assert.deepEqual(ack.queued, ['spark-laugh-01', 'base-breathe-01'])
  assert.equal(ack.window, 'w-7')
  assert.equal(ack.sceneSet, 'kitchen-morning')
  assert.equal(ack.playing, 'base-breathe-01')
  assert.equal(ack.pose, 'A0')
})

test('a play cue whose whole route was dropped is refused with the reason, never "Played: 0 clips"', () => {
  const p = player()
  p.start('base-breathe-01')
  const queued = p.enqueue(['closer-smile-01', 'nowhere-01'])
  assert.deepEqual(queued, [])
  const nameOf = id => ({ 'closer-smile-01': 'Smile', 'spark-laugh-01': 'Laugh' })[id] ?? null
  const ack = ackFor({ opId: 'op-2', action: 'play', route: ['closer-smile-01', 'nowhere-01'] }, p,
    { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 100, missing: ['closer-smile-01', 'nowhere-01'], nameOf })
  assert.equal(ack.ok, false)
  assert.equal(ack.error, 'none of the route is on disk: Smile, an unknown clip', 'names in the sentence (AC 18)')
  assert.deepEqual(ack.droppedIds, ['closer-smile-01', 'nowhere-01'], 'the ids in their own field')
  assert.equal(ack.opId, 'op-2')
  const partial = ackFor({ opId: 'op-3', action: 'play', route: ['spark-laugh-01', 'nowhere-01'] }, (() => { const q = player(); q.start('base-breathe-01'); q.enqueue(['spark-laugh-01', 'nowhere-01']); return q })(),
    { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 100, missing: ['nowhere-01'] })
  assert.equal(partial.ok, true)
  assert.deepEqual(partial.queued, ['spark-laugh-01'])
  assert.deepEqual(partial.dropped, ['nowhere-01'])
  const back = ackFor({ opId: 'op-4', action: 'return' }, p, { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 0 })
  assert.equal(back.ok, true, 'a return with nothing queued is right')
})

test('a clip the service set aside is never called dropped: it is on disk, and the refusal says so', () => {
  const p = player()
  p.start('base-breathe-01')
  // the whole route was set aside at build (wrong pose): nothing queued, and neither clip is missing from disk
  const setAside = [{ id: 'closer-lean-01', reason: 'set aside at build (anchor match 0.35)', missing: false }]
  const refused = ackFor({ opId: 'op-5', action: 'play', route: ['closer-lean-01'] }, p,
    { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 100, missing: [], skipped: setAside, nameOf: id => 'Lean in' })
  assert.equal(refused.ok, false)
  assert.equal(refused.error, 'none of the route could play: Lean in: set aside at build (anchor match 0.35)')
  assert.doesNotMatch(refused.error, /not on disk/, 'a clip on disk is never called missing')
  // a partial route: the missing one is dropped, the set-aside one is only skipped
  const partial = player()
  partial.start('base-breathe-01')
  partial.enqueue(['spark-laugh-01'])
  const ack = ackFor({ opId: 'op-6', action: 'play', route: ['spark-laugh-01', 'closer-smile-01', 'closer-lean-01'] }, partial,
    { windowId: 'w-7', sceneSet: 'kitchen-morning', startsInMs: 100,
      missing: ['closer-smile-01'], skipped: [{ id: 'closer-lean-01', reason: 'set aside at build (anchor match 0.35)', missing: false }] })
  assert.equal(ack.ok, true)
  assert.deepEqual(ack.dropped, ['closer-smile-01'], 'dropped is the clip that is not on disk')
  assert.deepEqual(ack.skipped, ['closer-lean-01'], 'set aside rides in its own field')
})

test('switch_scene really switches: the bridge plays from the old set, then the new set takes over on its own pose', () => {
  const kitchen = [
    ...SEGMENTS,
    { id: 'bridge-to-couch', kind: 'bridge', anchorIn: 'A0', anchorOut: 'C0', durationMs: 5000, state: 'ready', tags: {} }
  ]
  const couch = [
    { id: 'couch-rest-01', kind: 'base', anchorIn: 'C0', anchorOut: 'C0', durationMs: 4000, state: 'ready', tags: {} },
    { id: 'couch-rest-02', kind: 'base', anchorIn: 'C0', anchorOut: 'C0', durationMs: 4000, state: 'ready', tags: {} }
  ]
  const p = createPlayer({ segments: kitchen, primaryAnchor: 'A0' })
  p.start('base-breathe-01')
  assert.deepEqual(p.enqueue(['bridge-to-couch']), ['bridge-to-couch'])
  assert.equal(p.pose, 'A0', 'the bridge is queued, not playing: the next route still starts where rest ends')
  const swap = p.onEnded({ nextReady: () => true, now: 0 })
  assert.deepEqual(swap, { type: 'swap', id: 'bridge-to-couch' })
  p.start(swap.id)
  // the bridge is playing (actions.onSwap): the screen loads the couch set and continues on it
  const next = continueOn(p, { segments: couch, primaryAnchor: 'C0' })
  assert.equal(next.playing, 'bridge-to-couch', 'the bridge keeps playing on the new player')
  assert.equal(next.pose, 'C0')
  assert.equal(next.peekNext(), 'couch-rest-01')
  assert.deepEqual(next.onEnded({ nextReady: () => true, now: 5000 }), { type: 'swap', id: 'couch-rest-01' })
})

test('routeSkips classifies by the missing flag, from both sides of the wire', () => {
  const cue = {
    route: ['closer-lean-01', 'closer-lean-back'],
    skipped: [
      { id: 'closer-smile-01', reason: 'file missing', missing: true },
      { id: 'closer-hair-tuck', reason: 'anchor match 0.35', missing: false }
    ]
  }
  // the screen could not take one of its own (not ready here) and the service had already dropped two
  const { missing, others } = routeSkips({ ...cue, route: ['closer-lean-01', 'closer-lean-back', 'gone-01'] },
    ['closer-lean-01', 'closer-lean-back'])
  assert.deepEqual(missing, ['gone-01', 'closer-smile-01'], 'a missing file is named first, from either side')
  assert.deepEqual(others, [{ id: 'closer-hair-tuck', reason: 'anchor match 0.35', missing: false }])
})

test('routeSkips reads the missing flag, never the wording of the reason', () => {
  // the same words on both entries: only the flag decides, so a reason reworded on either side cannot quietly
  // demote a missing file to a warning (or promote a non-missing skip to an error)
  const { missing, others } = routeSkips({
    route: ['closer-lean-01', 'closer-lean-back'],
    skipped: [
      { id: 'closer-smile-01', reason: 'file missing', missing: true },
      { id: 'closer-hair-tuck', reason: 'file missing', missing: false }
    ]
  }, ['closer-lean-01', 'closer-lean-back'])
  assert.deepEqual(missing, ['closer-smile-01'])
  assert.deepEqual(others.map(item => item.id), ['closer-hair-tuck'])
})

test('routeSkips says nothing when the whole route was queued', () => {
  const cue = { route: ['spark-wave-01', 'base-breathe-01'] }
  assert.deepEqual(routeSkips(cue, ['spark-wave-01', 'base-breathe-01']), { missing: [], others: [] })
  assert.deepEqual(routeSkips({}, []), { missing: [], others: [] }, 'a cue with no skipped list is not a crash')
})
