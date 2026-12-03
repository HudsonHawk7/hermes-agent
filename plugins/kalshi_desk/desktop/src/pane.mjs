/** Pane model. Polls only while the pane is the visible tab. Never holds a key. */
export const PLUGIN_ID = 'kalshi_desk'
export const PANE_ID = 'desk'
export const REFRESH_MS = 5000
export const LIVE_MS = 1000
export const MARKETS_MS = 30000
export const STALE_MS = 3000
export const LAG = 'Public prices can lag the book by a few seconds. No key.'

export function shouldPoll(visible) {
  return visible === true
}

export function pollIntervalMs(pollSeconds) {
  if (pollSeconds == null || pollSeconds === '') return null
  const seconds = Number(pollSeconds)
  if (!Number.isFinite(seconds) || seconds <= 0) return null
  return Math.max(REFRESH_MS, Math.round(seconds * 1000))
}

// The snapshot's own timer: the bot's kalshi.poll_seconds when set, else the backend's default, so a bot with no
// setting still refreshes. A desk never read, or whose last read failed, retries every 5 s whatever it said before.
// The 1 s quotes ride /live and never wait on this.
export function snapshotIntervalMs(shot) {
  if (!shot || !shot.snapshot_time || shot.read_error) return REFRESH_MS
  return pollIntervalMs(shot.poll_seconds) ?? pollIntervalMs(shot.poll_default_seconds)
}

// arm() reads now and keeps a timer while the pane is visible; a second arm() is a no-op, so the host's
// visibility callback and the mount can both arm without a double read. follow() re-reads the interval: a changed
// one replaces the timer, a null one ends it.
export function startPolling({ visible, refresh, schedule, clear, interval }) {
  let timer = null
  let armedMs = null
  let armed = false
  function drop() {
    if (timer != null) clear(timer)
    timer = null
    armedMs = null
  }
  function stop() {
    armed = false
    drop()
  }
  function delay() {
    if (typeof interval !== 'function') return REFRESH_MS
    return interval()
  }
  // a tick already queued when its timer was cleared reads nothing
  function tick() {
    if (!armed) return
    if (!shouldPoll(visible())) {
      stop()
      return
    }
    refresh()
  }
  function follow() {
    if (!armed || !shouldPoll(visible())) return
    const ms = delay()
    if (timer != null && ms === armedMs) return
    drop()
    if (ms == null) return
    armedMs = ms
    timer = schedule(tick, ms)
  }
  function arm() {
    if (armed) return
    if (!shouldPoll(visible())) return
    armed = true
    refresh()
    follow()
  }
  return { arm, stop, follow, get timer() { return timer }, get armed() { return armed } }
}

export function dollars(centsValue) {
  if (centsValue == null) return '—'
  const whole = Math.abs(Number(centsValue))
  const text = `$${Math.floor(whole / 100).toLocaleString('en-US')}.${String(whole % 100).padStart(2, '0')}`
  return Number(centsValue) < 0 ? `−${text}` : text
}

export function signed(centsValue) {
  if (centsValue == null) return '—'
  const amount = Number(centsValue)
  if (amount > 0) return `+${dollars(amount)}`
  return dollars(amount)
}

// What the desk did about settlement on this read, in words: a market it could not read is an error line, a
// market past its close with no result yet is a waiting line. Nothing is dropped.
export function activityLines(activity) {
  const lines = []
  for (const item of (activity && activity.errors) || []) {
    lines.push({ kind: 'error', text: `Could not read ${item.ticker} to settle it: ${item.error}` })
  }
  const waiting = (activity && activity.waiting) || []
  if (waiting.length) {
    lines.push({ kind: 'waiting', text: `Waiting on a result for ${waiting.join(', ')}.` })
  }
  return lines
}

// The paper ticket's starting limit: the ask of the side on the selected market, or blank when the quote has none.
// Kalshi prints 0¢ (and the other side 100¢) when nobody is offering: that is no ask, not a price. A tenth-of-a-cent
// ask ('0.0420') rounds UP to the whole cent a paper buy pays, so the limit always reaches the real ask.
export function askFor(market, side) {
  if (!market) return null
  const text = side === 'no' ? market.no_ask_dollars : market.yes_ask_dollars
  if (text != null && text !== '') {
    const units = Math.round(Number(text) * 10000)
    if (!Number.isFinite(units) || units <= 0 || units >= 10000) return null
    const ask = Math.ceil(units / 100)
    return ask >= 1 && ask <= 99 ? ask : null
  }
  const value = side === 'no' ? market.no_ask_cents : market.yes_ask_cents
  if (value == null) return null
  const ask = Number(value)
  return ask >= 1 && ask <= 99 ? ask : null
}

// The one reading of a failed backend call, for every widget and both hosts. Desktop's ctx.rest rejects with
// "<status>: <body>", and Electron's IPC puts "Error invoking remote method 'hermes:api': Error: " in front of it;
// the web dashboard's fetchJSON rejects with the body's detail already as its message. What reaches the screen is
// the sentence the backend wrote (a FastAPI detail string, or the msgs of a detail list), never the wrapping.
const IPC_PREFIX = /^Error invoking remote method '[^']*':\s*/
const ERROR_PREFIX = /^(?:[A-Z]\w*)?Error:\s*/
const STATUS_BODY = /^(\d{3}):\s*([\s\S]*)$/

function stripWrapping(message) {
  let text = message.trim()
  for (let round = 0; round < 4; round += 1) {
    const next = text.replace(IPC_PREFIX, '').replace(ERROR_PREFIX, '').trim()
    if (next === text) break
    text = next
  }
  return text
}

function detailWords(detail) {
  if (typeof detail === 'string') return detail.trim() || null
  if (Array.isArray(detail)) {
    const parts = detail
      .map(item => (typeof item === 'string' ? item : item && typeof item === 'object' && typeof item.msg === 'string' ? item.msg : null))
      .filter(text => text && text.trim())
    return parts.length ? parts.join('; ') : null
  }
  if (detail && typeof detail === 'object' && typeof detail.message === 'string') return detail.message.trim() || null
  return null
}

function bodyWords(body) {
  const text = body.trim()
  if (!text) return null
  if (text.startsWith('{') || text.startsWith('[')) {
    try {
      const parsed = JSON.parse(text)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        for (const key of ['detail', 'message', 'error']) {
          const words = detailWords(parsed[key])
          if (words) return words
        }
      }
    } catch {
      // a body cut short is not JSON; it is said below as text
    }
    return null
  }
  if (text.startsWith('<')) return null
  return text
}

export function restReason(error) {
  const raw = error && typeof error === 'object' && 'message' in error ? String(error.message ?? '') : String(error ?? '')
  const text = stripWrapping(raw)
  const found = STATUS_BODY.exec(text)
  if (!found) return text || 'The desk did not answer, and said nothing about why.'
  return bodyWords(found[2]) || `The desk answered ${found[1]} without saying why.`
}
