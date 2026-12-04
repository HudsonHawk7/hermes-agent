// The words and numbers the desk draws, kept apart from the views so each can be checked on its own. Times are in
// the timezone the snapshot names (the desk's, never the browser's); money is in whole cents from the ledger.

// The desk's own word for its zone: "CT" for America/Chicago, the way the snapshot label says it, so one screen
// never shows CT and CST side by side; any other zone gets Intl's short name.
export function zoneWord(timeZone, when) {
  if (!timeZone) return ''
  if (timeZone === 'America/Chicago') return 'CT'
  try {
    const part = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'short' }).formatToParts(when).find(item => item.type === 'timeZoneName')
    return part ? part.value : ''
  } catch {
    return ''
  }
}

export function clockLabel(iso, timeZone) {
  if (!iso) return '—'
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return '—'
  try {
    return new Intl.DateTimeFormat('en-US', { timeZone: timeZone || undefined, hour: 'numeric', minute: '2-digit' }).format(when)
  } catch {
    return when.toISOString().slice(11, 16) + ' UTC'
  }
}

export function timeLabel(iso, timeZone) {
  const clock = clockLabel(iso, timeZone)
  if (clock === '—') return clock
  const zone = zoneWord(timeZone, new Date(iso))
  return zone ? `${clock} ${zone}` : clock
}

export function isSettled(market) {
  const result = String((market && market.result) || '').toLowerCase()
  return result === 'yes' || result === 'no'
}

export function closesLabel(market, timeZone) {
  if (!market || !market.close_time) return 'close not in the quote'
  return `${isSettled(market) || market.status === 'settled' || market.status === 'closed' ? 'closed' : 'closes'} ${timeLabel(market.close_time, timeZone)}`
}

export function volumeText(fp) {
  if (fp == null || fp === '') return '—'
  const number = Number(fp)
  if (!Number.isFinite(number)) return String(fp)
  return Math.round(number).toLocaleString('en-US')
}

export function rowBadge(market) {
  const result = String((market && market.result) || '').toLowerCase()
  if (result === 'yes') return { kind: 'yes', label: 'YES' }
  if (result === 'no') return { kind: 'no', label: 'NO' }
  if (market && (market.status === 'settled' || market.status === 'closed')) return { kind: 'closed', label: 'Closed' }
  return { kind: 'open', label: 'Open' }
}

export function shortTicker(ticker) {
  return String(ticker || '').replace(/^KXBTC15M-/, '')
}

// A setting's own sentence, without the key the row above it already printed.
export function withoutKey(label, text) {
  const value = String(text || '')
  return value.startsWith(label) ? value.slice(label.length).replace(/^\s+/, '') : value
}

// The bars of this window's yes price, laid out for a 640 x 200 picture: even odds (50¢) splits cyan from red,
// the scale hugs the bars so a 23¢ window is as readable as a 59¢ one, and three ticks name the scale.
export function barGeometry(bars, timeZone, width = 640, height = 200) {
  const rows = (bars || []).filter(bar => bar && bar.yes_close_cents != null)
  const left = 48
  const top = 16
  const bottom = 160
  if (!rows.length) return { bars: [], ticks: [], width, height, empty: true }
  const values = rows.map(bar => Number(bar.yes_close_cents))
  let low = Math.max(0, Math.min(...values) - 10)
  let high = Math.min(100, Math.max(...values) + 10)
  if (high - low < 20) {
    const middle = (high + low) / 2
    low = Math.max(0, middle - 10)
    high = low + 20
    if (high > 100) {
      high = 100
      low = 80
    }
  }
  const span = high - low || 1
  const slot = (width - left - 24) / rows.length
  const barWidth = Math.max(6, Math.min(56, slot * 0.6))
  const y = cents => bottom - ((cents - low) / span) * (bottom - top)
  return {
    width,
    height,
    empty: false,
    ticks: [high, (high + low) / 2, low].map(cents => ({ y: y(cents), label: `${Math.round(cents)}¢` })),
    bars: rows.map((bar, index) => {
      const cents = Number(bar.yes_close_cents)
      const x = left + slot * index + (slot - barWidth) / 2
      return {
        x,
        y: y(cents),
        width: barWidth,
        height: Math.max(1, bottom - y(cents)),
        cents,
        up: cents >= 50,
        label: bar.end_period_ts ? `${clockLabel(new Date(Number(bar.end_period_ts) * 1000).toISOString(), timeZone)} · ${cents}¢` : `${cents}¢`,
      }
    }),
  }
}

// The taker fee of one order in whole cents, the way the backend books it (fees.py): rate × C × P × (1 − P) in
// centicents rounded up, then to whole cents rounded up once. Exact decimal arithmetic, so 10 at 60¢ is 17¢, never
// a float's 16.999. Null when the rate is NULL or not a plain decimal, or the order is not whole contracts at 0-100¢.
export function feeEstimateCents(contracts, priceCents, rate) {
  if (rate == null || rate === '' || priceCents == null || priceCents === '') return null
  const count = Number(contracts)
  const price = Number(priceCents)
  if (!Number.isInteger(count) || count <= 0 || !Number.isInteger(price) || price < 0 || price > 100) return null
  const found = /^(\d*)(?:\.(\d*))?$/.exec(String(rate).trim())
  if (!found || `${found[1]}${found[2] || ''}` === '') return null
  const digits = found[2] || ''
  const scale = 10n ** BigInt(digits.length)
  const raw = BigInt(`${found[1] || '0'}${digits}`) * BigInt(count) * BigInt(price) * BigInt(100 - price)
  const centicents = (raw + scale - 1n) / scale
  return Number((centicents + 99n) / 100n)
}

// What a paper buy needs to win to break even after its fee: the cents it pays per contract (price plus its share of
// the order's fee) out of the 100¢ a win pays. The fee is null when the rate is NULL: the rate is then before fees.
export function breakEven(priceCents, contracts, rate) {
  if (priceCents == null) return null
  const count = Number.isInteger(Number(contracts)) && Number(contracts) >= 1 ? Number(contracts) : 1
  const fee = rate == null || rate === '' ? null : feeEstimateCents(count, priceCents, rate)
  return { percent: (priceCents * count + (fee || 0)) / count, fee, count }
}

export function percentText(value) {
  if (value == null || !Number.isFinite(value)) return '—'
  const rounded = Math.round(value * 10) / 10
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`
}

export function openingLogBadge(result) {
  if (result === 'Filled') return 'yes'
  if (result === 'Partly filled') return 'part'
  if (result === 'Resting') return 'rest'
  return 'miss'
}

// ---- live prices ---------------------------------------------------------------------------------------------

// Kalshi's dollar strings ('0.0420') in ten-thousandths of a dollar, so a tenth of a cent is never lost to a float.
export function unitsOf(text) {
  if (text == null || text === '') return null
  const value = Number(text)
  if (!Number.isFinite(value)) return null
  return Math.round(value * 10000)
}

// A price in cents with exactly the precision Kalshi gave: 4.2¢, 62¢, 99.5¢, 4.25¢.
export function priceText(units) {
  if (units == null || !Number.isFinite(units)) return '—'
  if (units % 100 === 0) return `${units / 100}¢`
  return `${(units / 100).toFixed(2).replace(/0$/, '')}¢`
}

export function deciCents(text) {
  return priceText(unitsOf(text))
}

// One side's bid or ask for a market row: the dollar string when Kalshi gave one, else the whole cents. A 0¢ or
// 100¢ quote is nobody on that side, said in words. A stale row still shows its last number (the widget dims it and
// says its age); only a row /live was asked for and has nothing at all for is "no fresh quote".
export const NO_FRESH_QUOTE = 'no fresh quote'

// A row /live priced (`quote_source` book or list) with nothing on a side is an empty side of the book: "no ask",
// never a dash. A dash is left only for a row nothing has priced yet, a table filler.
export function quoteWord(row, side, kind) {
  if (!row) return '—'
  if (row.missing) return NO_FRESH_QUOTE
  const units = unitsOf(row[`${side}_${kind}_dollars`])
  if (units != null) return units <= 0 || units >= 10000 ? `no ${kind}` : priceText(units)
  const cents = row[`${side}_${kind}_cents`]
  if (cents == null) return row.quote_source ? `no ${kind}` : '—'
  const value = Number(cents)
  return value <= 0 || value >= 100 ? `no ${kind}` : `${value}¢`
}

// The Market card and the ticket never show a bare dash: what quoteWord leaves as one is said in words.
export const NOT_QUOTED = 'not quoted yet'

export function quoteSaid(row, side, kind) {
  const word = quoteWord(row, side, kind)
  return word === '—' ? NOT_QUOTED : word
}

// One side's bid and ask for the card's line, each in words when it has no price: "bid 62¢ · ask 63¢",
// "no bid · ask 63¢", "no bid · no ask".
export function quoteLine(row, side) {
  if (quoteSaid(row, side, 'bid') === NOT_QUOTED && quoteSaid(row, side, 'ask') === NOT_QUOTED) return NOT_QUOTED
  return ['bid', 'ask'].map(kind => {
    const word = quoteSaid(row, side, kind)
    return /\d¢$/.test(word) ? `${kind} ${word}` : word
  }).join(' · ')
}

// The same quote for a line that names it itself ("bid 62¢ · ask 63¢"): a price, or a dash when there is none.
export function quotePrice(row, side, kind) {
  const word = quoteWord(row, side, kind)
  return word === `no ${kind}` || word === NO_FRESH_QUOTE ? '—' : word
}

export function sizeText(size) {
  const value = Number(size)
  if (!Number.isFinite(value)) return '—'
  return value.toLocaleString('en-US', { maximumFractionDigits: 2 })
}

// The book for one side, from /live's bids (best first, [cents, dollars, size]). That side's asks are the other
// side's bids: a NO bid at 37¢ is a YES ask at 63¢. Asks come back lowest first, bids highest first, each with its
// running total from the best price out and the /live key its size flashes under.
export function ladder(book, side, depth = 10) {
  const own = side === 'no' ? 'no_bids' : 'yes_bids'
  const other = side === 'no' ? 'yes_bids' : 'no_bids'
  const read = (levels, flip, source) => (Array.isArray(levels) ? levels : [])
    .map(level => {
      const raw = unitsOf(level && level[1])
      if (raw == null) return null
      const units = flip ? 10000 - raw : raw
      return { units, dollars: (units / 10000).toFixed(4), price: priceText(units), size: Number(level[2]), key: `book:${source}:${level[1]}` }
    })
    .filter(level => level && level.units > 0 && level.units < 10000)
  const total = rows => {
    let run = 0
    return rows.map(row => {
      run += Number.isFinite(row.size) ? row.size : 0
      return { ...row, total: Math.round(run * 100) / 100 }
    })
  }
  const bids = total(read(book && book[own], false, own).sort((a, b) => b.units - a.units).slice(0, depth)).map(row => ({ ...row, kind: 'bid' }))
  const asks = total(read(book && book[other], true, other).sort((a, b) => a.units - b.units).slice(0, depth)).map(row => ({ ...row, kind: 'ask' }))
  const spread = bids.length && asks.length ? asks[0].units - bids[0].units : null
  return { bids, asks, spread }
}

// The whole-cent limit a ladder level sets on the paper ticket: an ask rounds up so the limit reaches it, a bid
// rounds down so it never pays above it. Outside 1-99 there is no limit to set.
export function levelLimitCents(level) {
  if (!level || level.units == null) return null
  const cents = level.kind === 'ask' ? Math.ceil(level.units / 100) : Math.floor(level.units / 100)
  return cents >= 1 && cents <= 99 ? cents : null
}

// ---- markets ---------------------------------------------------------------------------------------------------

export function marketName(row) {
  if (!row) return '—'
  return row.yes_sub_title || row.title || row.ticker
}

// The price a strike sits at: the floor, the middle of a range, or the cap of a below-strike.
export function strikeOf(row) {
  if (!row) return null
  const floor = row.line == null || row.line === '' ? null : Number(row.line)
  const cap = row.cap == null || row.cap === '' ? null : Number(row.cap)
  if (Number.isFinite(floor) && Number.isFinite(cap)) return (floor + cap) / 2
  if (Number.isFinite(floor)) return floor
  if (Number.isFinite(cap)) return cap
  return null
}

function rankByStrike(list, spot) {
  const target = spot == null || spot === '' ? NaN : Number(spot)
  if (!Number.isFinite(target)) return null
  return list.map((row, index) => {
    const strike = strikeOf(row)
    return { index, gap: strike == null ? Infinity : Math.abs(strike - target) }
  }).sort((a, b) => a.gap - b.gap || a.index - b.index)
}

// A series with hundreds of strikes shows the `size` nearest the spot, still in strike order; `hidden` says how
// many "show all" brings back. With no spot the first `size` rows show. The row named `keep` (the selected market)
// is always in the window: it takes the place of the farthest row.
export function strikeWindow(rows, spot, size = 12, keep = null) {
  const list = Array.isArray(rows) ? rows : []
  if (list.length <= size) return { rows: list, hidden: 0 }
  const ranked = rankByStrike(list, spot)
  const order = ranked ? ranked.map(item => item.index) : list.map((_, index) => index)
  const kept = order.slice(0, size)
  const wanted = keep ? list.findIndex(row => row && row.ticker === keep) : -1
  if (wanted >= 0 && !kept.includes(wanted)) kept[kept.length - 1] = wanted
  const chosen = new Set(kept)
  return { rows: list.filter((_, index) => chosen.has(index)), hidden: list.length - size }
}

// The market a list of one event's strikes opens on: the strike nearest the spot. A list of windows that close at
// different times (a 15-minute series) opens on its first, the one closing soonest.
export function openingTicker(rows, spot) {
  const list = Array.isArray(rows) ? rows.filter(row => row && row.ticker) : []
  if (!list.length) return null
  const oneEvent = list.length > 1 && list.every(row => row.close_time && row.close_time === list[0].close_time)
  const ranked = oneEvent ? rankByStrike(list, spot) : null
  if (ranked && ranked[0].gap !== Infinity) return list[ranked[0].index].ticker
  return list[0].ticker
}

// What a market pays on, from its floor and cap, for the head's words and the chart's lines alike.
export function strikeLines(market) {
  const floor = market ? numberOr(market.line) : null
  const cap = market ? numberOr(market.cap) : null
  if (floor != null && cap != null) return { kind: 'range', floor, cap, lines: [floor, cap] }
  if (floor == null && cap == null) return { kind: null, floor, cap, lines: [] }
  const below = floor == null || market.strike_type === 'less' || market.strike_type === 'less_or_equal'
  return { kind: below ? 'below' : 'above', floor, cap, lines: [floor ?? cap] }
}

function numberOr(value) {
  if (value == null || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

// ---- plain words for a market ----------------------------------------------------------------------------------

// A strike in dollars, with cents only when it has them. Kalshi writes the $100 strikes as $x99.99 ("above
// 52,699.99" is "at least $52,700"), so a .99 edge is said as the round dollar it means.
export function strikeText(value) {
  const number = numberOr(value)
  if (number == null) return null
  let cents = Math.round(number * 100)
  if (Math.abs(cents) % 100 === 99) cents += 1
  const whole = cents % 100 === 0
  return `$${(cents / 100).toLocaleString('en-US', { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 2 })}`
}

function zoneParts(ms, timeZone) {
  const parts = {}
  try {
    for (const part of new Intl.DateTimeFormat('en-US', { timeZone: timeZone || undefined, year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true }).formatToParts(new Date(ms))) {
      parts[part.type] = part.value
    }
  } catch {
    return null
  }
  return parts
}

// The desk's calendar day for a moment, as the ledger's day buckets name it: '2026-12-03'.
export function dayKey(ms, timeZone) {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: timeZone || undefined, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms))
  } catch {
    return new Date(ms).toISOString().slice(0, 10)
  }
}

function timeOf(value) {
  if (value == null || value === '') return null
  const ms = typeof value === 'number' ? value : Date.parse(value)
  return Number.isFinite(ms) ? ms : null
}

// "10 AM", "9:30 AM", and the date after it when the moment is not on the desk's today: "4 PM on Dec 4".
export function shortClock(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return '—'
  const clock = `${parts.hour}${parts.minute === '00' ? '' : `:${parts.minute}`} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${clock} on ${parts.month} ${parts.day}`
}

// A fill's time to the second, with the date when it is not today: "9:30:41 AM" or "Dec 2, 9:30:41 AM".
export function secondsClock(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return '—'
  const clock = `${parts.hour}:${parts.minute}:${parts.second} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${parts.month} ${parts.day}, ${clock}`
}

// A resting paper order's expiration: "until the market closes at 12:00 PM", with the date when it is not today.
export function untilCloseWords(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return 'until the market closes'
  const clock = `until the market closes at ${parts.hour}:${parts.minute} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${clock} on ${parts.month} ${parts.day}`
}

// How long until a close, to the second: "4:07", "1:04:07"; null once it has passed or when there is no close.
export function timeLeft(closeValue, now) {
  const close = timeOf(closeValue)
  if (close == null || now == null) return null
  const left = Math.floor((close - now) / 1000)
  if (left < 0) return null
  const hours = Math.floor(left / 3600)
  const minutes = Math.floor((left % 3600) / 60)
  const seconds = String(left % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`
}

function assetWord(row, series) {
  const code = String(row.ticker || '').split('-')[0]
  const named = (Array.isArray(series) ? series : []).find(item => item && item.ticker === code && item.label)
  if (named) return String(named.label).trim().split(/\s+/)[0]
  const title = String(row.title || '').trim()
  return title ? title.split(/\s+/)[0] : code
}

// A market in plain words, from its strikes and close: "BTC above $53,056.10 at 9:30 AM (15 min)",
// "BTC above $52,700 at 10 AM", "BTC between $52,700 and $52,800 at 10 AM". The asset is the first word of the
// series' label (the kalshi.series setting), else of the market's title. Times are in the snapshot's zone.
export function marketWords(row, { timeZone, now, series } = {}) {
  if (!row) return '—'
  const strikes = strikeLines(row)
  // no strike in the row (a market the desk only knows by its ticker): Kalshi's own words, never a guessed line
  if (strikes.kind == null) return marketName(row)
  const asset = assetWord(row, series)
  let what
  if (strikes.kind === 'range') what = `${asset} between ${strikeText(strikes.floor)} and ${strikeText(strikes.cap)}`
  else if (strikes.kind === 'above') what = `${asset} above ${strikeText(strikes.floor)}`
  else what = `${asset} below ${strikeText(strikes.cap ?? strikes.floor)}`
  const opened = timeOf(row.open_time)
  const closes = timeOf(row.close_time)
  const minutes = opened != null && closes != null ? Math.round((closes - opened) / 60000) : null
  const when = closes == null ? '' : ` at ${shortClock(closes, timeZone, now)}`
  return `${what}${when}${minutes != null && minutes > 0 && minutes < 60 ? ` (${minutes} min)` : ''}`
}

export function usdText(value) {
  if (value == null || value === '') return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  const text = `$${Math.abs(number).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
  return number < 0 ? `−${text}` : text
}

export function clockSeconds(ms, timeZone) {
  if (ms == null || !Number.isFinite(Number(ms))) return '—'
  const when = new Date(Number(ms))
  try {
    const clock = new Intl.DateTimeFormat('en-US', { timeZone: timeZone || undefined, hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(when)
    const zone = zoneWord(timeZone, when)
    return zone ? `${clock} ${zone}` : clock
  } catch {
    return `${when.toISOString().slice(11, 19)} UTC`
  }
}

// A stale price's age as the desk says it beside the dimmed number: "4 s old", or "old" when the age is not known.
export function oldWords(ms) {
  return ms == null ? 'old' : `${Math.round(Math.max(0, Number(ms)) / 1000)} s old`
}

export function ageSeconds(ms) {
  return (Math.max(0, Number(ms)) / 1000).toFixed(1)
}

// Where a market row's prices came from, for the line under them: the order book and how old it is, or Kalshi's
// listed quote, which trails the book in a fast market. Null for a row /live has not priced.
export function sourceWords(row, ageMs) {
  if (!row || row.missing) return null
  if (row.quote_source === 'book') return `from the order book, ${ageMs == null ? '—' : ageSeconds(ageMs)} s old`
  if (row.quote_source === 'list') return 'Kalshi\'s listed quote (can trail the book by seconds)'
  return null
}

// The measured gap between Kalshi's listed ask and the book's (feed.kalshi.list_lag), as a sentence when either
// side is 2¢ or more apart; null when they agree or there is no gap to measure.
export const LAG_SAYS_C = 2

export function lagWords(lag) {
  const gaps = [lag && lag.yes_ask_gap_c, lag && lag.no_ask_gap_c]
    .filter(value => value != null && Number.isFinite(Number(value)))
    .map(value => Math.abs(Number(value)))
  const widest = gaps.length ? Math.max(...gaps) : 0
  return widest >= LAG_SAYS_C ? `Kalshi's listed quote is ${widest}¢ behind this book` : null
}

// A line chart laid out at the width it is drawn: points are {t: ms, v: number}. Each line (the strike, or both
// edges of a range) joins the scale when it is near the data; far off, it is named at the edge it lies beyond
// instead of flattening the curve. Marks ({t, v, label}: the owner's fills) join the scale and sit on the curve's
// clock.
export function lineGeometry(points, { width = 560, height = 200, lines = [], marks = [], minSpan = 1 } = {}) {
  const rows = (points || []).filter(point => point && Number.isFinite(point.t) && Number.isFinite(point.v))
  if (!rows.length) return { empty: true, width, height }
  const pad = { l: 72, r: 92, t: 16, b: 26 }
  const dots = (marks || []).filter(mark => mark && Number.isFinite(mark.t) && Number.isFinite(mark.v))
  const values = [...rows.map(point => point.v), ...dots.map(mark => mark.v)]
  let lo = Math.min(...values)
  let hi = Math.max(...values)
  const reach = Math.max(hi - lo, minSpan) * 3
  const targets = (lines || []).map(numberOr).filter(value => value != null)
  const nearOf = value => value >= lo - reach && value <= hi + reach
  for (const value of targets) {
    if (!nearOf(value)) continue
    lo = Math.min(lo, value)
    hi = Math.max(hi, value)
  }
  if (hi - lo < minSpan) {
    const middle = (hi + lo) / 2
    lo = middle - minSpan / 2
    hi = middle + minSpan / 2
  }
  const room = (hi - lo) * 0.12
  lo -= room
  hi += room
  const t0 = rows[0].t
  const t1 = rows[rows.length - 1].t
  const right = width - pad.r
  const x = t => (t1 === t0 ? right : pad.l + ((Math.min(Math.max(t, t0), t1) - t0) / (t1 - t0)) * (right - pad.l))
  const y = v => pad.t + ((hi - v) / (hi - lo)) * (height - pad.t - pad.b)
  const path = rows.map((point, index) => `${index ? 'L' : 'M'}${x(point.t).toFixed(1)} ${y(point.v).toFixed(1)}`).join(' ')
  const floor = (height - pad.b).toFixed(1)
  const last = rows[rows.length - 1]
  return {
    empty: false,
    width,
    height,
    pad,
    path,
    area: `${path} L${x(last.t).toFixed(1)} ${floor} L${x(t0).toFixed(1)} ${floor} Z`,
    dot: { x: x(last.t), y: y(last.v), v: last.v },
    lines: targets.map(value => (nearOf(value)
      ? { value, y: y(value), off: null }
      : { value, y: null, off: value > hi ? 'above' : 'below' })),
    marks: dots.filter(mark => mark.t >= t0 && mark.t <= t1).map(mark => ({ ...mark, x: x(mark.t), y: y(mark.v) })),
    ticks: [hi - room, lo + room].map(v => ({ v, y: y(v) })),
    first: t0,
    last: t1,
  }
}

// ---- the paper book, tab by tab --------------------------------------------------------------------------------

const DONE = new Set(['settled', 'closed'])

// A buy row's contracts still held: filled less what resting sells have sold of it.
export function heldCount(row) {
  return Math.max(0, Number(row.filled || 0) - Number(row.sold || 0))
}

// What the held contracts cost: the row's cost less the share the sells took with them.
export function heldCost(row) {
  return Number(row.cost_cents || 0) - Number(row.sold_cost_cents || 0)
}

// Contracts held now: bought, at least partly filled, not yet settled, closed or sold away.
export function heldRows(placements) {
  return (placements || []).filter(row => row && row.action === 'buy' && heldCount(row) > 0 && !DONE.has(row.status))
}

// Limits still resting: open rows with contracts not yet filled.
export function restingRows(placements) {
  return (placements || []).filter(row => row && row.status === 'open' && Number(row.filled || 0) < Number(row.contracts || 0))
}

export function resultWord(row) {
  if (row.status === 'settled') return row.result && row.result === row.side ? 'won' : 'lost'
  if (row.status === 'closed') return 'closed early'
  return 'open'
}

// What a row paid per contract, to the hundredth of a cent when its fills were at different prices.
export function averagePrice(row) {
  const filled = Number(row.filled || 0)
  if (filled <= 0 || row.cost_cents == null) return null
  return priceText(Math.round((Number(row.cost_cents) * 100) / filled))
}

// The live bid of a side in whole cents, rounded down the way a paper close sells; null when nobody bids.
export function bidCents(quote, side) {
  if (!quote || quote.missing) return null
  const units = unitsOf(quote[`${side}_bid_dollars`])
  if (units != null) return units <= 0 || units >= 10000 ? null : Math.floor(units / 100)
  const cents = quote[`${side}_bid_cents`]
  return cents == null || cents <= 0 || cents >= 100 ? null : Number(cents)
}

// A held row's open P&L marked to the live bid when there is one, else to the mark of the last desk read.
export function openPnl(row, quote) {
  const bid = bidCents(quote, row.side)
  if (bid != null) return { cents: bid * heldCount(row) - heldCost(row), mark: bid, live: true }
  if (row.unrealized_cents == null) return { cents: null, mark: row.mark_cents ?? null, live: false }
  return { cents: Number(row.unrealized_cents), mark: row.mark_cents ?? null, live: false }
}

function firstFillAt(row) {
  const fills = Array.isArray(row.fills) ? row.fills : []
  return fills.length && fills[0] && fills[0].at ? fills[0].at : row.opened_at || null
}

// Fills history: one line per paper buy that filled, newest first, with how it ended and its P&L after fees
// (open rows marked by `quoteOf(ticker)`, the live quote when the desk has one).
export function fillHistory(placements, quoteOf = () => null) {
  return (placements || [])
    .filter(row => row && Number(row.filled || 0) > 0)
    .map(row => {
      const result = resultWord(row)
      const pnl = result === 'open' ? openPnl(row, quoteOf(row.ticker)).cents : (row.pnl_cents == null ? null : Number(row.pnl_cents))
      return { row, at: firstFillAt(row), contracts: Number(row.filled), price: averagePrice(row), fills: (row.fills || []).length, fee: row.fee_cents == null ? null : Number(row.fee_cents), result, pnl }
    })
    .sort(newestFirst)
}

function newestFirst(a, b) {
  return (timeOf(b.at) ?? 0) - (timeOf(a.at) ?? 0)
}

// Every paper trade's fee, newest first: each buy fill and each close, in centicents as booked.
export function feeTrades(placements) {
  const out = []
  for (const row of placements || []) {
    if (!row) continue
    for (const fill of Array.isArray(row.fills) ? row.fills : []) {
      if (fill) out.push({ row, kind: 'buy', at: fill.at || null, contracts: Number(fill.contracts || 0), price: Number(fill.price_cents), centicents: fill.fee_centicents ?? null })
    }
    if (row.close) out.push({ row, kind: 'close', at: row.close.at || null, contracts: Number(row.close.contracts || 0), price: Number(row.close.price_cents), centicents: row.close.fee_centicents ?? null })
  }
  return out.sort(newestFirst)
}

// Centicents as cents, to the hundredth: 1680 -> "16.8¢", 175 -> "1.75¢".
export function centicentsText(centicents) {
  if (centicents == null || !Number.isFinite(Number(centicents))) return '—'
  const cents = Number(centicents) / 100
  return `${Number.isInteger(cents) ? cents : cents.toFixed(2).replace(/0$/, '')}¢`
}
