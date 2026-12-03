// Call-screen chips. A ready keyword plays. Anything else is a new move, and the price line is shown before the render.

export const HOLD = 'okay, hold on a sec'

export function routeWords(text, chips) {
  const words = typeof text === 'string' ? text.trim() : ''
  if (!words) return { kind: 'ignore' }
  const list = Array.isArray(chips) ? chips : []
  const ready = list.find(chip => chip && chip.kind === 'ready' && same(chip.words, words))
  if (ready && ready.segmentId) return { kind: 'ready', chip: ready }
  return { kind: 'new', words }
}

export function claimPhrase(held, words) {
  const key = String(words || '').trim().toLowerCase()
  if (!key || held.has(key)) return null
  held.add(key)
  return key
}

export function releasePhrase(held, key) {
  if (key) held.delete(key)
}

export function holdLine(line) {
  if (typeof line !== 'string' || !line.trim()) {
    throw new Error('the price line has to be shown before the render')
  }
  return `${HOLD} · ${line.trim()}`
}

// The price line is painted, then the render is posted. A hidden capture runs in
// another process, and an in-flight render blocks the page, so the post starts only
// after the line has been on screen long enough for that shot to return. This is the
// "hold on a sec" beat, not a stall of the render request (that times the client out).
export const PRICE_ON_SCREEN_MS = 2000

export function afterPricePaint(wait = defaultPaintWait) {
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
