// The player's mind, with no DOM in it: what plays, what is queued, what the next clip is, what happens at a
// hand-off, at a stall, at a barge-in, and whether a cue is still worth honouring. The screen asks it and obeys.

import { stillDwelling } from './dwell.mjs'

export const STALL_HOLD_MS = 1500
export const THINKING_AFTER_MS = 2000

// A no-repeat rotation: the clip that just played goes to the back, so every other one plays before it repeats.
export function createDeck(ids) {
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

export function createPlayer({ segments, primaryAnchor }) {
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
export function continueOn(previous, { segments, primaryAnchor }) {
  const bridge = previous.playing
  const bridgeSegment = previous.segment(bridge)
  const next = createPlayer({ segments: bridgeSegment && !segments.some(s => s.id === bridge) ? [...segments, bridgeSegment] : segments, primaryAnchor })
  next.playing = bridge
  next.sparkThisTurn = previous.sparkThisTurn
  return next
}

// A cue is honoured only while its deadline has not passed and it is addressed to a known action.
export function judgeCue(cue, nowMs) {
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
export function routeSkips(cue, queued = []) {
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
export function ackFor(cue, player, { windowId, sceneSet, startsInMs, missing = [], skipped = [], nameOf = () => null }) {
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

export function admit(clip, pose, outfit) {
  if (!clip || clip.state !== 'ready' || !clip.id) return { play: false, reason: 'not ready' }
  if (pose && clip.anchorIn && clip.anchorIn !== pose) return { play: false, reason: 'wrong pose' }
  const tags = clip.tags || {}
  const outfits = Array.isArray(tags.outfit) ? tags.outfit : []
  if (outfit && outfits.length && !outfits.includes(outfit)) return { play: false, reason: 'wrong outfit' }
  return { play: true, id: clip.id }
}

export function append(player, clip) {
  const decision = admit(clip, null, null)
  if (!decision.play || !player || !Array.isArray(player.queue)) return decision
  if (!player.queue.includes(clip.id)) player.queue.push(clip.id)
  return { play: true, id: clip.id, queued: [...player.queue] }
}
