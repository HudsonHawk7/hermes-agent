// Rest-clip loaf: keep the same rest clip on screen longer than one loop so she does not fidget.
// Same shape as the desktop pet's roam dwell (a few loops plus a short hold), in milliseconds.
export const DWELL_LOOPS = 6
export const DWELL_HOLD_MS = 2000

export function dwellMs(clipMs) {
  const duration = Number(clipMs)
  if (!Number.isFinite(duration) || duration <= 0) {
    return DWELL_HOLD_MS
  }
  return duration * DWELL_LOOPS + DWELL_HOLD_MS
}

export function stillDwelling(playedMs, clipMs) {
  return playedMs < dwellMs(clipMs)
}
