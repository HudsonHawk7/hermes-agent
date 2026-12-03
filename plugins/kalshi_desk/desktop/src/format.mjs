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

export function yesLine(market) {
  const result = String((market && market.result) || '').toLowerCase()
  if (result === 'yes') return 'Yes $1'
  if (result === 'no') return 'Yes 0¢'
  return market && market.yes_bid_cents != null ? `Yes ${market.yes_bid_cents}¢` : 'Yes —'
}

export function noLine(market) {
  const result = String((market && market.result) || '').toLowerCase()
  if (result === 'no') return 'No paid $1'
  if (result === 'yes') return 'No paid $0'
  return market && market.no_bid_cents != null ? `No ${market.no_bid_cents}¢` : 'No —'
}

export function shortTicker(ticker) {
  return String(ticker || '').replace(/^KXBTC15M-/, '')
}

// The dock has room for the window's clock and strike only ("1215-15"); the date rides wide.
export function dockTicker(ticker) {
  const short = shortTicker(ticker)
  const found = /^(\d{2}[A-Z]{3}\d{2})(\d{4}-.+)$/.exec(short)
  return found ? found[2] : short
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

// Why a paper row is where it is, in words, with its fee: the table's last column.
// A row booked before the desk charged fees says so, unless the whole book is before fees and its header says it.
export function whyText(row, dollars, { bookBeforeFees = false } = {}) {
  const text = whyWords(row, dollars)
  return row.before_fees && !bookBeforeFees ? `${text} · booked before fees` : text
}

function whyWords(row, dollars) {
  const filled = Number(row.filled || 0)
  const avg = filled > 0 && row.cost_cents != null ? Math.round(Number(row.cost_cents) / filled) : null
  const fee = `fee ${dollars(row.fee_cents || 0)}`
  if (row.status === 'closed') {
    const close = row.close || {}
    return `closed at the ${close.price_cents}¢ bid · ${fee}`
  }
  if (row.status === 'settled') {
    const won = row.result && row.side === row.result
    return filled > 0 ? `settled ${row.result} · paid ${won ? '$1' : '$0'} a contract · ${fee}` : `not filled · settled ${row.result}`
  }
  if (row.status === 'expired') {
    return filled > 0 ? `partly filled at ${avg}¢ · the rest died at close · ${fee}` : 'not filled · died at close'
  }
  if (filled > 0) {
    return `filled at ${avg}¢ · mark is the live ${row.mark_cents == null ? '—' : row.mark_cents + '¢'} bid · ${fee}`
  }
  return `resting at ${row.limit_cents}¢ · ask has not reached it`
}

export function rowPnlCents(row) {
  if (row.status === 'settled' || row.status === 'closed') return row.pnl_cents == null ? null : Number(row.pnl_cents)
  return row.unrealized_cents == null ? null : Number(row.unrealized_cents)
}

export function entryCents(row) {
  const filled = Number(row.filled || 0)
  if (filled > 0 && row.cost_cents != null) return Math.round(Number(row.cost_cents) / filled)
  return null
}

export function canClose(row) {
  return row.action === 'buy' && Number(row.filled || 0) > 0 && row.status !== 'settled' && row.status !== 'closed'
}

// The taker fee the schedule would charge, in whole cents rounded up, for the Real ticket's honest "you would pay".
export function feeEstimateCents(contracts, priceCents, rate) {
  if (rate == null || rate === '' || priceCents == null || priceCents === '') return null
  const count = Number(contracts)
  const price = Number(priceCents) / 100
  const fee = Number(rate)
  if (!Number.isFinite(count) || !Number.isFinite(price) || !Number.isFinite(fee) || count <= 0) return null
  return Math.max(0, Math.ceil(fee * count * price * (1 - price) * 100 - 1e-9))
}

export function openingLogBadge(result) {
  if (result === 'Filled') return 'yes'
  if (result === 'Partly filled') return 'part'
  if (result === 'Resting') return 'rest'
  return 'miss'
}
