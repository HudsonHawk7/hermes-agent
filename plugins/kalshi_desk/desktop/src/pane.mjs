/** Pane model. Polls only while the pane is the visible tab. Never holds a key. */
export const PLUGIN_ID = 'kalshi_desk'
export const PANE_ID = 'desk'
export const REFRESH_MS = 5000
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

export function startPolling({ visible, refresh, schedule, clear, interval }) {
  let timer = null
  function stop() {
    if (timer != null) clear(timer)
    timer = null
  }
  function delay() {
    if (typeof interval !== 'function') return REFRESH_MS
    return interval()
  }
  function tick() {
    if (!shouldPoll(visible())) {
      stop()
      return
    }
    refresh()
  }
  function arm() {
    if (timer != null) return
    if (!shouldPoll(visible())) return
    refresh()
    const ms = delay()
    if (ms == null) return
    timer = schedule(tick, ms)
  }
  function follow() {
    if (timer != null) return
    if (!shouldPoll(visible())) return
    const ms = delay()
    if (ms == null) return
    timer = schedule(tick, ms)
  }
  return { arm, stop, follow, get timer() { return timer } }
}

export function ticketModel(ticket) {
  const liveNull = ticket.live_orders_enabled == null
  return {
    locked: true,
    placeEnabled: false,
    liveRed: liveNull,
    liveText: ticket.live_message,
    keyLines: [
      `${ticket.api_key_setting} is ${ticket.api_key_id}`,
      `${ticket.private_key_setting} is ${ticket.private_key}`,
    ],
  }
}

export function cents(value) {
  if (value == null) return '—'
  return `${value}¢`
}

export function dollars(centsValue) {
  if (centsValue == null) return '—'
  const whole = Math.abs(Number(centsValue))
  const text = `$${Math.floor(whole / 100)}.${String(whole % 100).padStart(2, '0')}`
  return Number(centsValue) < 0 ? `−${text}` : text
}

export function signed(centsValue) {
  if (centsValue == null) return '—'
  const amount = Number(centsValue)
  if (amount > 0) return `+${dollars(amount)}`
  return dollars(amount)
}

// One paper row in words: what was asked, what filled and at what price, the fee, then the P&L or the mark.
export function placementLine(row) {
  const filled = Number(row.filled || 0)
  const avg = filled > 0 && row.cost_cents != null ? Math.round(Number(row.cost_cents) / filled) : null
  const head = `${row.ticker} ${row.side} ${row.action || 'buy'} ${row.contracts} at ${row.limit_cents}¢ limit`
  const fill = `filled ${filled}/${row.contracts}${avg == null ? '' : ` at ${avg}¢`}`
  const fee = `fee ${dollars(row.fee_cents || 0)}`
  const tail = row.status === 'settled'
    ? `P&L ${signed(row.pnl_cents)}`
    : `mark ${cents(row.mark_cents)} · open ${signed(row.unrealized_cents)}`
  return `${head} · ${fill} · ${fee} · ${tail}`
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
// Kalshi prints 0¢ (and the other side 100¢) when nobody is offering: that is no ask, not a price.
export function askFor(market, side) {
  if (!market) return null
  const value = side === 'no' ? market.no_ask_cents : market.yes_ask_cents
  if (value == null) return null
  const ask = Number(value)
  return ask >= 1 && ask <= 99 ? ask : null
}

// A bid or ask in words: a real price in cents, or "no ask" / "no bid" when the book has none on that side.
export function priceWord(value, kind) {
  if (value == null) return `no ${kind}`
  const price = Number(value)
  if (!Number.isFinite(price) || price <= 0 || price >= 100) return `no ${kind}`
  return `${price}¢`
}

// ctx.rest rejects with "<status>: <json body>"; the body's detail is the sentence the desk wrote for the GM.
export function restReason(error) {
  const message = error && error.message ? String(error.message) : String(error)
  const colon = message.indexOf(':')
  if (colon > 0) {
    try {
      const parsed = JSON.parse(message.slice(colon + 1).trim())
      if (parsed && typeof parsed.detail === 'string') return parsed.detail
    } catch {
      // not a JSON body: the message itself is the reason
    }
  }
  return message
}

export function lineText(market) {
  if (!market || market.line == null) return 'line not in the quote'
  return `$${Number(market.line).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}
