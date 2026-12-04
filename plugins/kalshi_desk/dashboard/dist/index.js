// Kalshi desk, web dashboard page. Built by plugins/kalshi_desk/desktop/build.mjs from desktop/src; do not edit.
(function () {
'use strict'
const SDK = window.__HERMES_PLUGIN_SDK__
if (!SDK || !SDK.React) throw new Error('kalshi desk: this dashboard gives plugins no __HERMES_PLUGIN_SDK__.React')
const React = SDK.React
const { useEffect, useState, useRef, useId } = React
function jsx(type, props, key) {
  const { children, ...rest } = props
  if (key !== undefined) rest.key = key
  return children === undefined ? React.createElement(type, rest) : React.createElement(type, rest, children)
}
function jsxs(type, props, key) {
  const { children, ...rest } = props
  if (key !== undefined) rest.key = key
  return React.createElement(type, rest, ...children)
}

// ---- desk-theme.mjs ----
// One stylesheet for the HermesForce desk panes (the Kalshi desk now, the Banking Clan desk next), drawn from
// The approved mockups (kalshi-desk-mockup/kalshi-desk.html, banking-clan-mockup/banking-clan.html) on the
// Desktop host's own theme tokens (--ui-*), so a desk follows the GM's light or dark theme and never carries a
// palette of its own. Dock-first: one column at the 380 px dock, the mockup's two columns from 640 px of pane
// width up (a container query on the desk root, not the window; the host caps a side zone near 675 px on an
// 1800 px window, so the two columns arrive well inside what the GM can drag). The mockup's tokens map as: bg/chrome → the
// host surface, card → --ui-bg-card, elevated → --ui-bg-elevated, stroke → --ui-stroke-secondary, text..text4 →
// --ui-text-primary..quaternary, cyan/green/red/amber → --ui-cyan/green/red/yellow.
const DESK_CSS = `
.fdesk{container-type:inline-size;container-name:fdesk;height:100%;overflow:auto;scrollbar-gutter:stable;color:var(--ui-text-primary);font-size:13px;line-height:1.4;box-sizing:border-box}
.fdesk *,.fdesk *::before,.fdesk *::after{box-sizing:border-box}
.fdesk button,.fdesk input,.fdesk select{font:inherit;color:inherit}
.fdesk button{cursor:pointer}
.fdesk button:disabled{cursor:not-allowed}
.fdesk p{margin:0}
.fdesk-top{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 12px 0}
.fdesk-top h1{font-size:15px;font-weight:600;margin:0}
.fdesk-tag{font-size:11px;padding:2px 8px;border-radius:99px;border:1px solid var(--ui-stroke-secondary);color:var(--ui-text-tertiary);white-space:nowrap}
.fdesk-tag.paper{color:var(--ui-green);border-color:color-mix(in srgb,var(--ui-green) 45%,transparent);background:color-mix(in srgb,var(--ui-green) 12%,transparent)}
.fdesk-tag.off{color:var(--ui-red);border-color:color-mix(in srgb,var(--ui-red) 45%,transparent);background:color-mix(in srgb,var(--ui-red) 10%,transparent)}
.fdesk-status{display:flex;flex-direction:column;gap:2px;padding:6px 12px;color:var(--ui-text-tertiary);font-size:12px;border-bottom:1px solid var(--ui-stroke-secondary)}
.fdesk-status .line{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdesk-status b{color:var(--ui-text-secondary);font-weight:600}
.fdesk-tabs{display:flex;flex-wrap:wrap;gap:2px;padding:8px 10px 0}
.fdesk-tabs button{border:0;background:transparent;color:var(--ui-text-tertiary);font-size:12px;padding:6px 8px;border-radius:8px 8px 0 0;white-space:nowrap}
.fdesk-tabs button:hover{color:var(--ui-text-secondary);background:var(--ui-control-hover-background)}
.fdesk-tabs button[aria-current=page]{color:var(--ui-text-primary);background:var(--ui-bg-card);box-shadow:inset 0 0 0 1px var(--ui-stroke-secondary)}
.fdesk-body{padding:10px 12px 14px}
.fdesk-grid{display:grid;grid-template-columns:1fr;gap:10px}
.fdesk-card{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:12px;padding:12px 14px;min-width:0}
.fdesk-card h2{font-size:11px;letter-spacing:.07em;text-transform:uppercase;color:var(--ui-text-tertiary);margin:0 0 10px;font-weight:600}
.fdesk-card h3{font-size:15px;font-weight:650;margin:0 0 4px}
.fdesk-grid .kalshi-quote-card{order:-1}
.fdesk-search{width:100%;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:7px 10px;font-size:13px;margin-bottom:8px}
.fdesk-search:focus{outline:none;box-shadow:inset 0 0 0 1px var(--ui-cyan)}
.fdesk-row{width:100%;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;text-align:left;background:transparent;border:1px solid transparent;border-radius:10px;padding:8px 10px;margin-bottom:4px}
.fdesk-row:hover{background:var(--ui-row-hover-background)}
.fdesk-row.on{background:color-mix(in srgb,var(--ui-cyan) 10%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 45%,transparent)}
.fdesk-row .title{font-size:13px;font-weight:600;overflow-wrap:anywhere}
.fdesk-row .meta{font-size:12px;color:var(--ui-text-tertiary);margin-top:2px;overflow-wrap:anywhere}
.fdesk-px{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.fdesk-px .yes{color:var(--ui-cyan);font-weight:650;font-size:14px}
.fdesk-px .no{color:var(--ui-text-secondary);font-size:12px}
.fdesk-badge{display:inline-block;font-size:10px;letter-spacing:.04em;text-transform:uppercase;padding:1px 6px;border-radius:99px;margin-right:6px;vertical-align:middle;white-space:nowrap}
.fdesk-badge.open,.fdesk-badge.rest{color:var(--ui-cyan);background:color-mix(in srgb,var(--ui-cyan) 14%,transparent)}
.fdesk-badge.no{color:var(--ui-red);background:color-mix(in srgb,var(--ui-red) 12%,transparent)}
.fdesk-badge.yes{color:var(--ui-green);background:color-mix(in srgb,var(--ui-green) 14%,transparent)}
.fdesk-badge.part{color:var(--ui-yellow);background:color-mix(in srgb,var(--ui-yellow) 14%,transparent)}
.fdesk-badge.miss,.fdesk-badge.closed{color:var(--ui-text-tertiary);background:var(--ui-bg-tertiary)}
.fdesk-quote{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:8px 0 12px}
.fdesk-q{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px;min-width:0}
.fdesk-q .l{font-size:11px;color:var(--ui-text-tertiary);letter-spacing:.04em;text-transform:uppercase}
.fdesk-q .v{font-size:26px;font-weight:650;margin-top:2px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.fdesk-q .s{font-size:12px;color:var(--ui-text-tertiary);margin-top:2px}
.fdesk-q.yes .v{color:var(--ui-cyan)}
.fdesk-facts{display:grid;gap:6px;font-size:13px;color:var(--ui-text-secondary);margin-bottom:12px}
.fdesk-facts div{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--ui-stroke-secondary);padding-bottom:6px}
.fdesk-facts span{color:var(--ui-text-tertiary)}
.fdesk-facts b{font-weight:600;text-align:right;overflow-wrap:anywhere}
.fdesk-facts.stack div{flex-direction:column;align-items:flex-start;gap:3px;min-width:0}
.fdesk-facts.stack b{text-align:left;overflow-wrap:anywhere;font-weight:500}
.fdesk-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.fdesk-btn{border:1px solid var(--ui-stroke-secondary);background:var(--ui-bg-elevated);border-radius:8px;padding:6px 10px;font-size:12px;color:var(--ui-text-primary)}
.fdesk-btn:hover{background:var(--ui-control-hover-background)}
.fdesk-btn.primary{border-color:color-mix(in srgb,var(--ui-cyan) 50%,transparent);color:var(--ui-cyan)}
.fdesk-btn.stub{color:var(--ui-text-tertiary)}
.fdesk-btn.primary{font-weight:600}
.fdesk-btn:disabled{opacity:1;color:var(--ui-red);font-weight:600;border-color:color-mix(in srgb,var(--ui-red) 50%,transparent);background:color-mix(in srgb,var(--ui-red) 8%,var(--ui-bg-elevated))}
.fdesk-form input,.fdesk-form select,.fdesk-rule-grid input,.fdesk-rule-grid select{color:var(--ui-text-primary)}
.fdesk input::placeholder{color:var(--ui-text-quaternary)}
.fdesk-fine{margin:8px 0 0;font-size:11px;color:var(--ui-text-tertiary);line-height:1.4}
.fdesk-fine code{font-family:var(--font-mono,ui-monospace,Consolas,monospace);font-size:10px;color:var(--ui-text-tertiary)}
.fdesk-read{font-size:14px;line-height:1.45;color:var(--ui-text-secondary)}
.fdesk-not-pick{display:inline-block;margin-bottom:8px;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-yellow);border:1px solid color-mix(in srgb,var(--ui-yellow) 40%,transparent);padding:2px 8px;border-radius:99px}
.fdesk-path{display:flex;gap:6px;margin-top:12px;flex-wrap:wrap}
.fdesk-chip{flex:1 1 54px;background:var(--ui-bg-elevated);border-radius:8px;padding:8px 4px;font-size:11px;text-align:center;color:var(--ui-text-secondary);white-space:nowrap}
.fdesk-chip b{display:block;font-size:13px;margin-bottom:2px}
.fdesk-chart{width:100%;height:auto;background:var(--ui-bg-elevated);border-radius:10px;display:block}
.fdesk-kpis{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}
.fdesk-kpi{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px;min-width:0}
.fdesk-kpi .l{font-size:11px;color:var(--ui-text-tertiary)}
.fdesk-kpi .v{font-size:20px;font-weight:650;margin-top:2px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fdesk-kpis.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.fdesk-kpis.two .v{font-size:18px}
.fdesk .up{color:var(--ui-green)}
.fdesk .down{color:var(--ui-red)}
.fdesk-table-wrap{overflow-x:auto;margin-bottom:4px}
.fdesk-table{width:100%;border-collapse:collapse;font-size:12px}
.fdesk-table th,.fdesk-table td{text-align:left;padding:6px 5px;border-bottom:1px solid var(--ui-stroke-secondary);font-variant-numeric:tabular-nums;white-space:nowrap;vertical-align:top}
.fdesk-table td.why{white-space:normal;min-width:7rem;color:var(--ui-text-secondary)}
.fdesk-table td.why .dock-only{display:block}
.fdesk-table td.contract{white-space:normal;overflow-wrap:anywhere;max-width:6rem}
.fdesk-table th{color:var(--ui-text-quaternary);font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase}
.fdesk .dock-hide{display:none}
.fdesk .dock-only{display:block}
.fdesk-kpis.five{grid-template-columns:repeat(3,minmax(0,1fr))}
.fdesk-kpis.five .v{font-size:18px}
.fdesk-form{display:flex;flex-wrap:wrap;gap:8px;align-items:end;margin-top:12px}
.fdesk-form label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--ui-text-tertiary)}
.fdesk-form input,.fdesk-form select{background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;font-size:13px;width:6.5rem}
.fdesk-null{color:var(--ui-red);margin:6px 0}
.fdesk-reading{color:var(--ui-text-tertiary);margin:6px 0}
.fdesk-setrow{display:flex;justify-content:space-between;gap:12px;font-size:13px;padding:6px 0;border-bottom:1px solid var(--ui-stroke-secondary)}
.fdesk-setrow b{font-weight:600;text-align:right;overflow-wrap:anywhere}
.fdesk-gates{margin-top:14px;display:grid;grid-template-columns:1fr;gap:10px}
.fdesk-gate{background:var(--ui-bg-elevated);border-radius:10px;padding:10px 12px}
.fdesk-gate h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-text-quaternary);margin:0 0 6px;font-weight:600}
.fdesk-gate p{font-size:13px;color:var(--ui-text-secondary);line-height:1.4}
.fdesk-rule-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px 10px}
.fdesk-rule-grid label,.fdesk-static{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--ui-text-tertiary);min-width:0}
.fdesk-rule-grid input,.fdesk-rule-grid select{background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;font-size:13px;width:100%}
.fdesk-static-value{color:var(--ui-text-primary);font-weight:600;font-size:13px;padding-top:6px}
.fdesk-switch{display:flex;align-items:center;justify-content:space-between;margin-top:10px;padding:8px 10px;background:var(--ui-bg-elevated);border-radius:10px;font-size:13px}
.fdesk-switch button{border:0;border-radius:99px;padding:4px 12px;font-size:12px;font-weight:650}
.fdesk-switch button.on{background:color-mix(in srgb,var(--ui-green) 18%,transparent);color:var(--ui-green);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-green) 45%,transparent)}
.fdesk-switch button.off{background:color-mix(in srgb,var(--ui-red) 12%,transparent);color:var(--ui-red);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-red) 40%,transparent)}
.fdesk-lockbox{margin-top:10px;border:1px solid color-mix(in srgb,var(--ui-red) 40%,transparent);background:color-mix(in srgb,var(--ui-red) 6%,transparent);border-radius:10px;padding:10px 12px}
.fdesk-lockbox h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-red);margin:0 0 6px;font-weight:600}
.fdesk-amount{font-size:28px;font-weight:650;margin:8px 0 4px;font-variant-numeric:tabular-nums}
.fdesk-modal{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:14px;padding:16px;margin:10px auto 0;box-shadow:0 12px 36px rgba(0,0,0,.18)}
.fdesk-lockbox .fdesk-modal{margin-top:12px;box-shadow:none}
.kalshi-fees{margin-bottom:8px}
.fdesk-modal h3{font-size:16px;font-weight:650;margin:0 0 4px}
.fdesk-src{display:block;font-size:10px;letter-spacing:.04em;text-transform:uppercase;color:var(--ui-text-quaternary);margin-top:2px}
.fdesk-list{margin:0;padding-left:1.1rem;color:var(--ui-text-secondary)}
@container fdesk (min-width: 640px){
.fdesk-grid{grid-template-columns:1.35fr .85fr}
.fdesk-grid.even{grid-template-columns:1fr 1fr}
.fdesk-grid.opening{grid-template-columns:.92fr 1.08fr}
.fdesk-kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
.fdesk-kpis.five{grid-template-columns:repeat(5,minmax(0,1fr))}
.fdesk-kpis.five .v{font-size:20px}
.fdesk-kpis.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.fdesk-gates{grid-template-columns:1.2fr .8fr}
.fdesk-modal{max-width:34rem}
.fdesk-tabs{gap:4px;padding:8px 12px 0}
.fdesk-tabs button{font-size:13px;padding:7px 10px}
.fdesk-grid .kalshi-quote-card{order:0}
.fdesk .dock-hide{display:table-cell}
.fdesk .dock-only,.fdesk-table td.why .dock-only{display:none}
.fdesk-table td.contract{white-space:nowrap;max-width:none}
}
`

// ---- pane.mjs ----
/** Pane model. Polls only while the pane is the visible tab. Never holds a key. */
const PLUGIN_ID = 'kalshi_desk'
const PANE_ID = 'desk'
const REFRESH_MS = 5000
const LIVE_MS = 1000
const MARKETS_MS = 30000
const STALE_MS = 3000
const LAG = 'Public prices can lag the book by a few seconds. No key.'

function shouldPoll(visible) {
  return visible === true
}

function pollIntervalMs(pollSeconds) {
  if (pollSeconds == null || pollSeconds === '') return null
  const seconds = Number(pollSeconds)
  if (!Number.isFinite(seconds) || seconds <= 0) return null
  return Math.max(REFRESH_MS, Math.round(seconds * 1000))
}

// The snapshot's own timer: the bot's kalshi.poll_seconds when set, else the backend's default, so a bot with no
// setting still refreshes. A desk never read, or whose last read failed, retries every 5 s whatever it said before.
// The 1 s quotes ride /live and never wait on this.
function snapshotIntervalMs(shot) {
  if (!shot || !shot.snapshot_time || shot.read_error) return REFRESH_MS
  return pollIntervalMs(shot.poll_seconds) ?? pollIntervalMs(shot.poll_default_seconds)
}

// arm() reads now and keeps a timer while the pane is visible; a second arm() is a no-op, so the host's
// visibility callback and the mount can both arm without a double read. follow() re-reads the interval: a changed
// one replaces the timer, a null one ends it.
function startPolling({ visible, refresh, schedule, clear, interval }) {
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

function dollars(centsValue) {
  if (centsValue == null) return '—'
  const whole = Math.abs(Number(centsValue))
  const text = `$${Math.floor(whole / 100).toLocaleString('en-US')}.${String(whole % 100).padStart(2, '0')}`
  return Number(centsValue) < 0 ? `−${text}` : text
}

function signed(centsValue) {
  if (centsValue == null) return '—'
  const amount = Number(centsValue)
  if (amount > 0) return `+${dollars(amount)}`
  return dollars(amount)
}

// What the desk did about settlement on this read, in words: a market it could not read is an error line, a
// market past its close with no result yet is a waiting line. Nothing is dropped.
function activityLines(activity) {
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
function askFor(market, side) {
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

function restReason(error) {
  const raw = error && typeof error === 'object' && 'message' in error ? String(error.message ?? '') : String(error ?? '')
  const text = stripWrapping(raw)
  const found = STATUS_BODY.exec(text)
  if (!found) return text || 'The desk did not answer, and said nothing about why.'
  return bodyWords(found[2]) || `The desk answered ${found[1]} without saying why.`
}

// ---- format.mjs ----
// The words and numbers the desk draws, kept apart from the views so each can be checked on its own. Times are in
// the timezone the snapshot names (the desk's, never the browser's); money is in whole cents from the ledger.

// The desk's own word for its zone: "CT" for America/Chicago, the way the snapshot label says it, so one screen
// never shows CT and CST side by side; any other zone gets Intl's short name.
function zoneWord(timeZone, when) {
  if (!timeZone) return ''
  if (timeZone === 'America/Chicago') return 'CT'
  try {
    const part = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'short' }).formatToParts(when).find(item => item.type === 'timeZoneName')
    return part ? part.value : ''
  } catch {
    return ''
  }
}

function clockLabel(iso, timeZone) {
  if (!iso) return '—'
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return '—'
  try {
    return new Intl.DateTimeFormat('en-US', { timeZone: timeZone || undefined, hour: 'numeric', minute: '2-digit' }).format(when)
  } catch {
    return when.toISOString().slice(11, 16) + ' UTC'
  }
}

function timeLabel(iso, timeZone) {
  const clock = clockLabel(iso, timeZone)
  if (clock === '—') return clock
  const zone = zoneWord(timeZone, new Date(iso))
  return zone ? `${clock} ${zone}` : clock
}

function isSettled(market) {
  const result = String((market && market.result) || '').toLowerCase()
  return result === 'yes' || result === 'no'
}

function closesLabel(market, timeZone) {
  if (!market || !market.close_time) return 'close not in the quote'
  return `${isSettled(market) || market.status === 'settled' || market.status === 'closed' ? 'closed' : 'closes'} ${timeLabel(market.close_time, timeZone)}`
}

function volumeText(fp) {
  if (fp == null || fp === '') return '—'
  const number = Number(fp)
  if (!Number.isFinite(number)) return String(fp)
  return Math.round(number).toLocaleString('en-US')
}

function rowBadge(market) {
  const result = String((market && market.result) || '').toLowerCase()
  if (result === 'yes') return { kind: 'yes', label: 'YES' }
  if (result === 'no') return { kind: 'no', label: 'NO' }
  if (market && (market.status === 'settled' || market.status === 'closed')) return { kind: 'closed', label: 'Closed' }
  return { kind: 'open', label: 'Open' }
}

function shortTicker(ticker) {
  return String(ticker || '').replace(/^KXBTC15M-/, '')
}

// A setting's own sentence, without the key the row above it already printed.
function withoutKey(label, text) {
  const value = String(text || '')
  return value.startsWith(label) ? value.slice(label.length).replace(/^\s+/, '') : value
}

// The bars of this window's yes price, laid out for a 640 x 200 picture: even odds (50¢) splits cyan from red,
// the scale hugs the bars so a 23¢ window is as readable as a 59¢ one, and three ticks name the scale.
function barGeometry(bars, timeZone, width = 640, height = 200) {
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
function feeEstimateCents(contracts, priceCents, rate) {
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
function breakEven(priceCents, contracts, rate) {
  if (priceCents == null) return null
  const count = Number.isInteger(Number(contracts)) && Number(contracts) >= 1 ? Number(contracts) : 1
  const fee = rate == null || rate === '' ? null : feeEstimateCents(count, priceCents, rate)
  return { percent: (priceCents * count + (fee || 0)) / count, fee, count }
}

function percentText(value) {
  if (value == null || !Number.isFinite(value)) return '—'
  const rounded = Math.round(value * 10) / 10
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`
}

function openingLogBadge(result) {
  if (result === 'Filled') return 'yes'
  if (result === 'Partly filled') return 'part'
  if (result === 'Resting') return 'rest'
  return 'miss'
}

// ---- live prices ---------------------------------------------------------------------------------------------

// Kalshi's dollar strings ('0.0420') in ten-thousandths of a dollar, so a tenth of a cent is never lost to a float.
function unitsOf(text) {
  if (text == null || text === '') return null
  const value = Number(text)
  if (!Number.isFinite(value)) return null
  return Math.round(value * 10000)
}

// A price in cents with exactly the precision Kalshi gave: 4.2¢, 62¢, 99.5¢, 4.25¢.
function priceText(units) {
  if (units == null || !Number.isFinite(units)) return '—'
  if (units % 100 === 0) return `${units / 100}¢`
  return `${(units / 100).toFixed(2).replace(/0$/, '')}¢`
}

function deciCents(text) {
  return priceText(unitsOf(text))
}

// One side's bid or ask for a market row: the dollar string when Kalshi gave one, else the whole cents. A 0¢ or
// 100¢ quote is nobody on that side, said in words. A stale row still shows its last number (the widget dims it and
// says its age); only a row /live was asked for and has nothing at all for is "no fresh quote".
const NO_FRESH_QUOTE = 'no fresh quote'

// A row /live priced (`quote_source` book or list) with nothing on a side is an empty side of the book: "no ask",
// never a dash. A dash is left only for a row nothing has priced yet, a table filler.
function quoteWord(row, side, kind) {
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
const NOT_QUOTED = 'not quoted yet'

function quoteSaid(row, side, kind) {
  const word = quoteWord(row, side, kind)
  return word === '—' ? NOT_QUOTED : word
}

// One side's bid and ask for the card's line, each in words when it has no price: "bid 62¢ · ask 63¢",
// "no bid · ask 63¢", "no bid · no ask".
function quoteLine(row, side) {
  if (quoteSaid(row, side, 'bid') === NOT_QUOTED && quoteSaid(row, side, 'ask') === NOT_QUOTED) return NOT_QUOTED
  return ['bid', 'ask'].map(kind => {
    const word = quoteSaid(row, side, kind)
    return /\d¢$/.test(word) ? `${kind} ${word}` : word
  }).join(' · ')
}

// The same quote for a line that names it itself ("bid 62¢ · ask 63¢"): a price, or a dash when there is none.
function quotePrice(row, side, kind) {
  const word = quoteWord(row, side, kind)
  return word === `no ${kind}` || word === NO_FRESH_QUOTE ? '—' : word
}

function sizeText(size) {
  const value = Number(size)
  if (!Number.isFinite(value)) return '—'
  return value.toLocaleString('en-US', { maximumFractionDigits: 2 })
}

// The book for one side, from /live's bids (best first, [cents, dollars, size]). That side's asks are the other
// side's bids: a NO bid at 37¢ is a YES ask at 63¢. Asks come back lowest first, bids highest first, each with its
// running total from the best price out and the /live key its size flashes under.
function ladder(book, side, depth = 10) {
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
function levelLimitCents(level) {
  if (!level || level.units == null) return null
  const cents = level.kind === 'ask' ? Math.ceil(level.units / 100) : Math.floor(level.units / 100)
  return cents >= 1 && cents <= 99 ? cents : null
}

// ---- markets ---------------------------------------------------------------------------------------------------

function marketName(row) {
  if (!row) return '—'
  return row.yes_sub_title || row.title || row.ticker
}

// The price a strike sits at: the floor, the middle of a range, or the cap of a below-strike.
function strikeOf(row) {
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
function strikeWindow(rows, spot, size = 12, keep = null) {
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
function openingTicker(rows, spot) {
  const list = Array.isArray(rows) ? rows.filter(row => row && row.ticker) : []
  if (!list.length) return null
  const oneEvent = list.length > 1 && list.every(row => row.close_time && row.close_time === list[0].close_time)
  const ranked = oneEvent ? rankByStrike(list, spot) : null
  if (ranked && ranked[0].gap !== Infinity) return list[ranked[0].index].ticker
  return list[0].ticker
}

// What a market pays on, from its floor and cap, for the head's words and the chart's lines alike.
function strikeLines(market) {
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
function strikeText(value) {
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
function dayKey(ms, timeZone) {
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
function shortClock(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return '—'
  const clock = `${parts.hour}${parts.minute === '00' ? '' : `:${parts.minute}`} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${clock} on ${parts.month} ${parts.day}`
}

// A fill's time to the second, with the date when it is not today: "9:30:41 AM" or "Dec 2, 9:30:41 AM".
function secondsClock(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return '—'
  const clock = `${parts.hour}:${parts.minute}:${parts.second} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${parts.month} ${parts.day}, ${clock}`
}

// A resting paper order's expiration: "until the market closes at 12:00 PM", with the date when it is not today.
function untilCloseWords(value, timeZone, now) {
  const ms = timeOf(value)
  const parts = ms == null ? null : zoneParts(ms, timeZone)
  if (!parts) return 'until the market closes'
  const clock = `until the market closes at ${parts.hour}:${parts.minute} ${parts.dayPeriod}`
  const today = now == null ? null : dayKey(now, timeZone)
  return today == null || dayKey(ms, timeZone) === today ? clock : `${clock} on ${parts.month} ${parts.day}`
}

// How long until a close, to the second: "4:07", "1:04:07"; null once it has passed or when there is no close.
function timeLeft(closeValue, now) {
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
function marketWords(row, { timeZone, now, series } = {}) {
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

function usdText(value) {
  if (value == null || value === '') return '—'
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  const text = `$${Math.abs(number).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
  return number < 0 ? `−${text}` : text
}

function clockSeconds(ms, timeZone) {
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
function oldWords(ms) {
  return ms == null ? 'old' : `${Math.round(Math.max(0, Number(ms)) / 1000)} s old`
}

function ageSeconds(ms) {
  return (Math.max(0, Number(ms)) / 1000).toFixed(1)
}

// Where a market row's prices came from, for the line under them: the order book and how old it is, or Kalshi's
// listed quote, which trails the book in a fast market. Null for a row /live has not priced.
function sourceWords(row, ageMs) {
  if (!row || row.missing) return null
  if (row.quote_source === 'book') return `from the order book, ${ageMs == null ? '—' : ageSeconds(ageMs)} s old`
  if (row.quote_source === 'list') return 'Kalshi\'s listed quote (can trail the book by seconds)'
  return null
}

// The measured gap between Kalshi's listed ask and the book's (feed.kalshi.list_lag), as a sentence when either
// side is 2¢ or more apart; null when they agree or there is no gap to measure.
const LAG_SAYS_C = 2

function lagWords(lag) {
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
function lineGeometry(points, { width = 560, height = 200, lines = [], marks = [], minSpan = 1 } = {}) {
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
function heldCount(row) {
  return Math.max(0, Number(row.filled || 0) - Number(row.sold || 0))
}

// What the held contracts cost: the row's cost less the share the sells took with them.
function heldCost(row) {
  return Number(row.cost_cents || 0) - Number(row.sold_cost_cents || 0)
}

// Contracts held now: bought, at least partly filled, not yet settled, closed or sold away.
function heldRows(placements) {
  return (placements || []).filter(row => row && row.action === 'buy' && heldCount(row) > 0 && !DONE.has(row.status))
}

// Limits still resting: open rows with contracts not yet filled.
function restingRows(placements) {
  return (placements || []).filter(row => row && row.status === 'open' && Number(row.filled || 0) < Number(row.contracts || 0))
}

function resultWord(row) {
  if (row.status === 'settled') return row.result && row.result === row.side ? 'won' : 'lost'
  if (row.status === 'closed') return 'closed early'
  return 'open'
}

// What a row paid per contract, to the hundredth of a cent when its fills were at different prices.
function averagePrice(row) {
  const filled = Number(row.filled || 0)
  if (filled <= 0 || row.cost_cents == null) return null
  return priceText(Math.round((Number(row.cost_cents) * 100) / filled))
}

// The live bid of a side in whole cents, rounded down the way a paper close sells; null when nobody bids.
function bidCents(quote, side) {
  if (!quote || quote.missing) return null
  const units = unitsOf(quote[`${side}_bid_dollars`])
  if (units != null) return units <= 0 || units >= 10000 ? null : Math.floor(units / 100)
  const cents = quote[`${side}_bid_cents`]
  return cents == null || cents <= 0 || cents >= 100 ? null : Number(cents)
}

// A held row's open P&L marked to the live bid when there is one, else to the mark of the last desk read.
function openPnl(row, quote) {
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
function fillHistory(placements, quoteOf = () => null) {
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
function feeTrades(placements) {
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
function centicentsText(centicents) {
  if (centicents == null || !Number.isFinite(Number(centicents))) return '—'
  const cents = Number(centicents) / 100
  return `${Number.isInteger(cents) ? cents : cents.toFixed(2).replace(/0$/, '')}¢`
}

// ---- jsx.mjs ----
// jsx children live in props (Holocron #5056). Never pass children as jsx()'s third argument.
// React 19 reads key only as that third argument, so pull it out of props.

function h(type, props, ...kids) {
  const p = { ...(props || {}) }
  const key = p.key
  delete p.key
  if (kids.length === 1) p.children = kids[0]
  else if (kids.length > 1) p.children = kids
  return kids.length > 1 ? jsxs(type, p, key) : jsx(type, p, key)
}

// ---- ui.mjs ----
// Small view pieces every widget shares, and the hook that keeps the pane on the store's latest state.

// The words for a live mode this build does not have, the same as the snapshot's own reason.
const LIVE_NOT_INSTALLED = 'Live trading is not installed in this build.'

function useDesk(store) {
  const [state, setState] = useState(store.state)
  useEffect(() => store.subscribe(setState), [store])
  return state
}

function nullLine(setting, message) {
  return h('p', { className: 'kalshi-null fdesk-null' }, message || `${setting} is NULL`)
}

// The pane draws before its first snapshot answers; until then a widget says so instead of showing an empty boot
// state as if it were the desk.
function readingLine() {
  return h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the desk…')
}

function hasSnapshot(shot) {
  return Boolean(shot && shot.snapshot_time)
}

// A widget fed by the paper book (or the Contest's paper money) says "Paper" in its header while the desk is in Live,
// where the top bar's mode is the Kalshi account and these numbers are not. `more` is the widget's own note, if any.
const PAPER_WORD = 'Paper'
function paperNote(more = () => null) {
  return state => {
    const own = more(state)
    if (!(state.shot && state.shot.mode === 'live')) return own
    return own ? `${PAPER_WORD} · ${own}` : PAPER_WORD
  }
}

function red(text) {
  return h('p', { className: 'kalshi-null fdesk-null' }, text)
}

function tone(centsValue) {
  if (centsValue == null) return ''
  return Number(centsValue) > 0 ? 'up' : Number(centsValue) < 0 ? 'down' : ''
}

function kpi(label, value, cls) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v${cls ? ' ' + cls : ''}` }, value),
  )
}

function fact(label, value, cls) {
  return h('div', null, h('span', null, label), h('b', { className: cls || undefined }, value))
}

function setrow(label, value, cls) {
  return h('div', { className: 'fdesk-setrow' }, h('span', null, label), h('b', { className: cls || undefined }, value))
}

function gate(title, text, isRed) {
  return h('div', { className: 'fdesk-gate' },
    h('h3', null, title),
    h('p', { className: isRed ? 'kalshi-null fdesk-null' : undefined }, text),
  )
}

// The watchlist star of one market: ☆ pins it, ★ unpins it, named for what it does. A refusal (the list is full,
// this Hermes cannot write settings) is one red sentence beside it; the next press clears it.
function PinButton({ ticker, words, pinned, onPin }) {
  const [state, setState] = useState({ busy: false, error: null })
  async function press() {
    setState({ busy: true, error: null })
    try {
      await onPin(ticker, !pinned)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  const name = words || ticker
  return h('span', { className: 'kd-pinbox' },
    h('button', {
      type: 'button',
      className: `kd-pin${pinned ? ' on' : ''}`,
      'aria-label': pinned ? `Remove ${name} from the watchlist` : `Add ${name} to the watchlist`,
      'aria-pressed': pinned ? 'true' : 'false',
      'data-pin': ticker,
      disabled: state.busy,
      onClick: press,
    }, pinned ? '★' : '☆'),
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-pin-error', role: 'alert' }, state.error) : null)
}

// A market as the desk names it, with its ticker under it in small type. A market the desk cannot name is its
// ticker once, not twice.
function marketLabel(words, ticker, small = ticker) {
  if (!words || words === ticker) return [h('span', { key: 'words', className: 'kd-mwords' }, small)]
  return [h('span', { key: 'words', className: 'kd-mwords' }, words), h('span', { key: 'ticker', className: 'kd-mticker' }, small)]
}

// ---- paper-ui.mjs ----
// Pieces the Paper ticket and the Portfolio share: the line of paper values in use with its Change form, and the
// Close button of a held row. Paper works out of the box on its starting values. Nothing here sends anything to
// Kalshi.

function seedForm(defaults) {
  return {
    cash_usd: defaults.cash_usd ?? '',
    max_contracts: defaults.max_contracts ?? '',
    fee_rate: defaults.fee_rate ?? '',
  }
}

// The three paper values the desk runs on, in one line: each the saved setting, or its starting value when NULL.
// "Change" opens the form that saves them through Hermes's own config writer; a Hermes that cannot write settings
// from the desk gets no Change, and the line says so.
function PaperInUse({ shot, onSetup }) {
  const [open, setOpen] = useState(false)
  const paper = (shot && shot.paper) || {}
  const inUse = paper.in_use || {}
  const setup = shot && shot.paper_setup
  const starting = Array.isArray(inUse.starting) ? inUse.starting : []
  const writable = Boolean(setup && setup.writable === true)
  const words = `Paper: ${dollars(paper.cash_cents)} cash · ${inUse.max_contracts ?? '—'} contracts max a fill · fee rate ${inUse.fee_rate ?? '—'}`
  const note = starting.length === 3 ? ' (starting values)' : starting.length ? ` (${starting.join(', ')} at the starting value)` : ''
  return h('div', { className: 'kd-paper-values' },
    h('p', { className: 'kd-inuse', 'data-inuse': 'paper' },
      h('span', null, `${words}${note}`),
      writable
        ? h('button', { type: 'button', className: 'kd-link kd-change', 'aria-expanded': open ? 'true' : 'false', onClick: () => setOpen(!open) }, open ? 'Cancel' : 'Change')
        : h('span', { className: 'fdesk-fine' }, 'This Hermes cannot write settings from the desk.')),
    open && writable ? h(PaperChange, { setup, onSetup, onDone: () => setOpen(false) }) : null)
}

// The Change form: the three values, shown as they are in use, saved together. Nothing here is a key or a live
// switch; a refusal is one red sentence and the form stays open.
function PaperChange({ setup, onSetup, onDone }) {
  const defaults = (setup && setup.defaults) || {}
  const [form, setForm] = useState(() => seedForm(defaults))
  const [touched, setTouched] = useState(false)
  const [state, setState] = useState({ busy: false, error: null })
  useEffect(() => {
    if (!touched) setForm(seedForm(defaults))
  }, [touched, defaults.cash_usd, defaults.max_contracts, defaults.fee_rate])
  function field(name, value) {
    setTouched(true)
    setForm(current => ({ ...current, [name]: value }))
  }
  async function save() {
    setState({ busy: true, error: null })
    try {
      await onSetup({
        cash_usd: Number(form.cash_usd),
        max_contracts: Number(form.max_contracts),
        fee_rate: form.fee_rate === '' ? null : Number(form.fee_rate),
      })
      setState({ busy: false, error: null })
      onDone()
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('section', { className: 'kalshi-paper-setup' },
    h('div', { className: 'fdesk-form' },
      h('label', null, 'Starting cash, dollars',
        h('input', { type: 'number', min: 1, step: '0.01', value: form.cash_usd, onChange: event => field('cash_usd', event.target.value) })),
      h('label', null, 'Max contracts per paper fill',
        h('input', { type: 'number', min: 1, step: 1, value: form.max_contracts, onChange: event => field('max_contracts', event.target.value) })),
      h('label', null, 'Taker fee rate',
        h('input', { type: 'number', min: 0, max: 1, step: '0.0001', value: form.fee_rate, onChange: event => field('fee_rate', event.target.value) })),
      h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy, onClick: save }, state.busy ? 'Saving…' : 'Save paper values')),
    h('p', { className: 'fdesk-fine kalshi-fee-source' }, `The starting fee rate is the ${setup.fee_source}. A value left as it is is not written again.`),
    state.error ? red(state.error) : null,
  )
}

// A held row's Close: sells all of it at the book bid on paper. "Closing…" while the write runs; a refusal is one
// red sentence beside the button, and the next press clears it. `wait` (a sentence) turns it off while that
// market's book is stale, said under it.
function CloseButton({ row, label, onClose, wait = null }) {
  const [state, setState] = useState({ busy: false, error: null })
  async function close() {
    setState({ busy: true, error: null })
    try {
      await onClose(row.id)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-close' },
    h('button', { type: 'button', className: 'fdesk-btn', disabled: state.busy || wait != null, 'aria-label': label, onClick: close }, state.busy ? 'Closing…' : 'Close'),
    wait ? h('span', { className: 'kd-wait' }, wait) : null,
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error' }, state.error) : null)
}

// The paper book's state in one place: its fee rate (null when refused) and why there is none.
function paperFacts(shot) {
  const paper = (shot && shot.paper) || {}
  return {
    paper,
    rate: paper.fee_error ? null : (paper.fee_rate ?? null),
    beforeFees: paper.before_fees === true,
    feeError: paper.fee_error || null,
    feeSetting: paper.fee_setting || 'kalshi.fee_rate',
    placements: Array.isArray(paper.placements) ? paper.placements : [],
  }
}

// ---- registry.mjs ----
// The desk's widgets. Each file in widgets/ calls registerWidget once when it loads; the canvas draws them in the
// order they registered. React-free, so the contract is testable without a DOM.

function createRegistry() {
  const widgets = []
  function register(widget) {
    const { id, title, defaultOn, span, dock, render, note, minSpan, maxSpan } = widget || {}
    if (typeof id !== 'string' || !/^[a-z][a-z0-9_-]*$/.test(id)) throw new Error(`widget id must be a lowercase word, got ${JSON.stringify(id)}`)
    if (widgets.some(item => item.id === id)) throw new Error(`widget ${id} is registered twice`)
    if (typeof title !== 'string' || !title.trim()) throw new Error(`widget ${id} has no title`)
    if (typeof render !== 'function') throw new Error(`widget ${id} has no render component`)
    if (dock != null && dock !== 'right') throw new Error(`widget ${id}: dock is 'right' or null, got ${JSON.stringify(dock)}`)
    if (note != null && typeof note !== 'function') throw new Error(`widget ${id}: note is a function of the state, or null`)
    const columns = Number(span)
    if (!Number.isInteger(columns) || columns < 1 || columns > 12) throw new Error(`widget ${id}: span is 1 to 12 columns, got ${JSON.stringify(span)}`)
    // a resize keeps the widget between minSpan and maxSpan columns (1 and 12 when it declares none)
    const least = minSpan == null ? 1 : Number(minSpan)
    const most = maxSpan == null ? 12 : Number(maxSpan)
    if (!Number.isInteger(least) || !Number.isInteger(most) || least < 1 || most > 12 || least > columns || columns > most) {
      throw new Error(`widget ${id}: minSpan <= span <= maxSpan, each 1 to 12 columns, got ${JSON.stringify({ minSpan, span, maxSpan })}`)
    }
    const entry = Object.freeze({ id, title: title.trim(), defaultOn: defaultOn === true, span: columns, minSpan: least, maxSpan: most, dock: dock || null, render, note: note || null })
    widgets.push(entry)
    return entry
  }
  return {
    register,
    list: () => widgets.slice(),
    byId: id => widgets.find(item => item.id === id) || null,
  }
}

const DESK_WIDGETS = createRegistry()

function registerWidget(widget) {
  return DESK_WIDGETS.register(widget)
}

function widgetList() {
  return DESK_WIDGETS.list()
}

// ---- layout.mjs ----
// Which widgets are on the canvas, in what order, which one is expanded, and the size of each one resized
// (`sizes`, kept only for widgets that left their default). Saved through the host's plugin
// storage (window.localStorage under hermes.plugin.kalshi_desk.<LAYOUT_KEY>). A saved layout from another version,
// or one naming a widget this build does not have, is cleaned or replaced by the default, never trusted blindly.

const LAYOUT_VERSION = 1
const LAYOUT_KEY = `layout.v${LAYOUT_VERSION}`

function canvasIds(widgets) {
  return widgets.filter(widget => !widget.dock).map(widget => widget.id)
}

// The default canvas before layouts recorded `known`: a layout saved then had seen exactly these and its own widgets.
const FIRST_DEFAULTS = Object.freeze(['market', 'orderbook', 'review', 'paperbook'])

// `known` is every canvas widget id the layout has seen. A default-on widget it has not seen is new in this build:
// it is added once at the end. One it has seen and is not in `order` was closed, and stays closed.
function defaultLayout(widgets) {
  return { v: LAYOUT_VERSION, order: widgets.filter(widget => widget.defaultOn && !widget.dock).map(widget => widget.id), expanded: null, known: canvasIds(widgets) }
}

// Widget ids a saved layout may still hold, and the widget each one became, in `order`, `known`, `expanded` and
// `sizes` alike. A layout saved with the Paper book predates the Portfolio and the Positions and watchlist rail: the
// rail joins it just before the Portfolio, unless the layout already knew the rail.
const RENAMED_WIDGETS = { paperbook: 'portfolio' }
const JOINS_RENAMED = { paperbook: 'watchlist' }

function renamed(id) {
  return RENAMED_WIDGETS[id] || id
}

function cleanLayout(saved, widgets) {
  if (!saved || typeof saved !== 'object' || saved.v !== LAYOUT_VERSION || !Array.isArray(saved.order)) return null
  const ids = new Set(canvasIds(widgets))
  const recorded = Array.isArray(saved.known) ? saved.known.filter(id => typeof id === 'string').map(renamed) : null
  const order = []
  for (const old of saved.order) {
    const id = renamed(old)
    const joins = JOINS_RENAMED[old]
    const hadJoin = recorded ? recorded.includes(joins) : saved.order.includes(joins)
    if (joins && ids.has(joins) && !order.includes(joins) && !hadJoin) order.push(joins)
    if (ids.has(id) && !order.includes(id)) order.push(id)
  }
  const seen = recorded || [...order, ...FIRST_DEFAULTS.map(renamed)]
  const known = [...new Set(seen)]
  for (const widget of widgets) {
    if (widget.dock || known.includes(widget.id)) continue
    known.push(widget.id)
    if (widget.defaultOn && !order.includes(widget.id)) order.push(widget.id)
  }
  const expanded = renamed(saved.expanded)
  const layout = { v: LAYOUT_VERSION, order, expanded: order.includes(expanded) ? expanded : null, known }
  const sizes = cleanSizes(saved.sizes && typeof saved.sizes === 'object' && !Array.isArray(saved.sizes)
    ? Object.fromEntries(Object.entries(saved.sizes).map(([id, size]) => [renamed(id), size]))
    : saved.sizes, widgets)
  return sizes ? { ...layout, sizes } : layout
}

// ---- size -------------------------------------------------------------------------------------------------------
// A canvas widget's size is `w` grid columns (of 12) by `h` rows of ROW_PX; `h` null means as tall as its content.
// Sizes live in `layout.sizes` only for widgets that were resized, so Reset layout (the default) clears them all.

const GRID_COLUMNS = 12
const ROW_PX = 120
const ROW_GAP_PX = 8
const MIN_ROWS = 1
const MAX_ROWS = 10

function spanLimits(widget) {
  return { min: widget.minSpan ?? 1, max: widget.maxSpan ?? GRID_COLUMNS }
}

function clampTo(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

// The size the widget is drawn at: its saved size, else its declared span and its content's height.
function sizeOf(layout, widget) {
  const saved = layout && layout.sizes ? layout.sizes[widget.id] : null
  const { min, max } = spanLimits(widget)
  return {
    w: clampTo(saved && Number.isInteger(saved.w) ? saved.w : widget.span, min, max),
    h: saved && Number.isInteger(saved.h) ? clampTo(saved.h, MIN_ROWS, MAX_ROWS) : null,
  }
}

// The pixel height of `h` rows, gaps included.
function rowsHeight(h) {
  return h * ROW_PX + (h - 1) * ROW_GAP_PX
}

// A new size, clamped to the widget's span limits and the rows the grid allows. A size equal to the default is kept
// out of `sizes`, so a widget resized back to where it started is a default widget again.
function resizeWidget(layout, widget, size) {
  const { min, max } = spanLimits(widget)
  const w = clampTo(Math.round(Number(size.w)), min, max)
  const h = size.h == null ? null : clampTo(Math.round(Number(size.h)), MIN_ROWS, MAX_ROWS)
  const sizes = { ...(layout.sizes || {}) }
  if (w === clampTo(widget.span, min, max) && h == null) delete sizes[widget.id]
  else sizes[widget.id] = { w, h }
  const { sizes: _old, ...rest } = layout
  return Object.keys(sizes).length ? { ...rest, sizes } : rest
}

// Keyboard: left/right one column narrower/wider, up/down one row shorter/taller. A widget as tall as its content
// starts from the rows it fills now (`fromRows`, measured by the canvas).
function stepSize(layout, widget, key, fromRows = MIN_ROWS) {
  const now = sizeOf(layout, widget)
  const rows = now.h ?? clampTo(fromRows, MIN_ROWS, MAX_ROWS)
  if (key === 'ArrowLeft') return resizeWidget(layout, widget, { w: now.w - 1, h: now.h })
  if (key === 'ArrowRight') return resizeWidget(layout, widget, { w: now.w + 1, h: now.h })
  if (key === 'ArrowUp') return resizeWidget(layout, widget, { w: now.w, h: rows - 1 })
  if (key === 'ArrowDown') return resizeWidget(layout, widget, { w: now.w, h: rows + 1 })
  return layout
}

// The rows a pixel height fills, at least MIN_ROWS.
function rowsFor(px) {
  return Math.max(MIN_ROWS, Math.round((Number(px) + ROW_GAP_PX) / (ROW_PX + ROW_GAP_PX)))
}

// "Market is now 6 wide, 3 tall": what a resize says in the live region.
function sizeWords(title, size) {
  return `${title} is now ${size.w} wide, ${size.h == null ? 'as tall as its content' : `${size.h} tall`}`
}

function cleanSizes(saved, widgets) {
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return null
  const out = {}
  for (const widget of widgets.filter(item => !item.dock)) {
    const size = saved[widget.id]
    if (!size || typeof size !== 'object' || !Number.isInteger(size.w)) continue
    if (size.h != null && !Number.isInteger(size.h)) continue
    const kept = resizeWidget({ v: LAYOUT_VERSION, order: [] }, widget, size)
    if (kept.sizes) out[widget.id] = kept.sizes[widget.id]
  }
  return Object.keys(out).length ? out : null
}

// A storage that throws on read (a corrupt value, storage switched off) opens the default layout.
function readLayout(storage, widgets) {
  if (!storage) return defaultLayout(widgets)
  let saved = null
  try {
    saved = storage.get(LAYOUT_KEY, null)
  } catch {
    return defaultLayout(widgets)
  }
  return cleanLayout(saved, widgets) || defaultLayout(widgets)
}

// True when the layout was written; false when there is no storage or it refused the write.
function writeLayout(storage, layout) {
  if (!storage) return false
  try {
    storage.set(LAYOUT_KEY, layout)
    return true
  } catch {
    return false
  }
}

// Drag: the dragged widget takes the target's place, and the target steps toward where the dragged one came from.
function moveWidget(layout, id, targetId) {
  const order = layout.order.slice()
  const from = order.indexOf(id)
  const to = order.indexOf(targetId)
  if (from < 0 || to < 0 || from === to) return layout
  order.splice(from, 1)
  order.splice(to, 0, id)
  return { ...layout, order }
}

// Keyboard: one place earlier (-1) or later (+1).
function nudgeWidget(layout, id, delta) {
  const order = layout.order.slice()
  const from = order.indexOf(id)
  const to = from + delta
  if (from < 0 || to < 0 || to >= order.length) return layout
  order.splice(from, 1)
  order.splice(to, 0, id)
  return { ...layout, order }
}

function closeWidget(layout, id) {
  return { ...layout, order: layout.order.filter(item => item !== id), expanded: layout.expanded === id ? null : layout.expanded }
}

function addWidget(layout, id) {
  if (layout.order.includes(id)) return layout
  return { ...layout, order: [...layout.order, id] }
}

function toggleExpand(layout, id) {
  return { ...layout, expanded: layout.expanded === id ? null : id }
}

// The registered widgets split three ways: on the canvas in layout order, docked right (always shown), and closed.
function arrange(widgets, layout) {
  const byId = new Map(widgets.map(widget => [widget.id, widget]))
  const canvas = layout.order.map(id => byId.get(id)).filter(widget => widget && !widget.dock)
  return {
    canvas,
    dock: widgets.filter(widget => widget.dock === 'right'),
    closed: widgets.filter(widget => !widget.dock && !layout.order.includes(widget.id)),
  }
}

// ---- said.mjs ----
// What the canvas says after a press: once in a polite live region and once in the bar for SAID_MS. Every press is
// acknowledged, the same words twice included: each one is a new node (a screen reader announces an added node, and
// React would skip a state set to the same text), and the bar shows it again.

const SAID_MS = 5000

function useSaying(store) {
  const [said, setSaid] = useState({ text: '', n: 0, shown: false })
  const timer = useRef(null)
  useEffect(() => () => {
    if (timer.current != null) store.cancel(timer.current)
  }, [store])
  const say = text => {
    if (timer.current != null) store.cancel(timer.current)
    setSaid(current => ({ text, n: current.n + 1, shown: true }))
    timer.current = store.later(() => {
      timer.current = null
      setSaid(current => ({ ...current, shown: false }))
    }, SAID_MS)
  }
  return [said, say]
}

function sameLayout(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

// The copy in the bar; the live region already speaks it, so this one is hidden from screen readers.
function SaidInBar({ said }) {
  return said.shown ? h('span', { key: `said-${said.n}`, className: 'kd-said', 'aria-hidden': 'true' }, said.text) : null
}

function SaidAloud({ said }) {
  return h('p', { className: 'kd-sr', role: 'status', 'aria-live': 'polite' }, said.n ? h('span', { key: `said-${said.n}` }, said.text) : null)
}

// ---- store.mjs ----
// The pane's one store, shared by the right-dock pane and the full page. React-free: widgets read `state` and call
// the actions; the store owns every read of the backend (through the `rest` and `load` doors it is given) and the
// three timers, which run only while the desk is on screen: /live every second, /markets/list every 30 s, /snapshot
// on the bot's poll setting or the backend default (every 5 s until a read succeeds).

const RANGES = ['live', '5m', '15m', '1h']
const RANGE_MINUTES = { '5m': 5, '15m': 15, '1h': 60 }
const LIVE_TIMEOUT_MS = 4000
const TAIL_POINTS = 900
const MAX_WATCH = 60
const MAX_BOOKS = 8
const QUOTE_FIELDS = ['yes_bid_dollars', 'yes_ask_dollars', 'no_bid_dollars', 'no_ask_dollars', 'last_price_dollars']
const PRICE_FIELDS = [...QUOTE_FIELDS, 'yes_bid_cents', 'yes_ask_cents', 'no_bid_cents', 'no_ask_cents', 'last_cents']

const BOOT_SHOT = {
  lag: LAG,
  ticket: { api_key_id: 'NULL', private_key: 'NULL', api_key_setting: 'kalshi.api_key_id', private_key_setting: 'kalshi.private_key' },
}

// `outside` is the row of a market picked from outside the list on screen (a search result, a position or a pin in
// another series): the list's 30 s re-read keeps it selected instead of moving to the list's opening market. `kept`
// marks a market picked from the list that a later read did not carry but that has not ended: `outside` holds its
// last row so it stays named, and it is let go when Kalshi says it ended.
function blankSelection(range = 'live') {
  return { series: null, event: null, ticker: null, range, outside: null, kept: false }
}

// Kalshi's statuses for a market that no longer trades.
const ENDED_STATUSES = new Set(['closed', 'settled', 'determined', 'finalized', 'disputed', 'amended'])

// True when Kalshi's own row says the market has ended: a result, an ended status, or its close time has passed.
function marketEnded(row, nowMs) {
  if (!row) return false
  if (isSettled(row) || ENDED_STATUSES.has(String(row.status || '').toLowerCase())) return true
  const closes = Date.parse(row.close_time || '')
  return Number.isFinite(closes) && closes <= nowMs
}

// A new market (or series, or owner) starts the ticket over: a buy whose limit follows the ask.
function freshTicket(ticket) {
  return { ...ticket, auto: true, action: 'buy' }
}

function listsTicker(markets, ticker) {
  const has = list => Array.isArray(list) && list.some(row => row && row.ticker === ticker)
  return Boolean(markets && ticker && (has(markets.open) || has(markets.settled)))
}

// ---- selectors: what a widget reads -------------------------------------------------------------------------

// The market the desk is on: the one picked, else the list's opening market (the strike nearest the spot for one
// event's strikes, the soonest window for a 15-minute series), else the snapshot's.
function selectedTicker(state) {
  if (state.selection.ticker) return state.selection.ticker
  const open = state.markets && Array.isArray(state.markets.open) ? state.markets.open : []
  const opening = openingTicker(open, spotPrice(state))
  if (opening) return opening
  const shot = state.shot || {}
  return shot.selected && shot.selected.ticker ? shot.selected.ticker : null
}

// A market row with the freshest quote laid over it: /live's view of that ticker when it has one. /live sends an old
// quote for up to 15 s marked `stale` with its age, and it is shown that way (dimmed, its age said). A ticker the
// last /live answer was asked for and has nothing at all for is `missing`: no number is shown for it.
function marketQuote(state, row) {
  if (!row) return null
  const live = state.live && state.live.markets ? state.live.markets[row.ticker] : null
  if (live) return { ...row, ...live }
  if (state.live && Array.isArray(state.liveAsked) && state.liveAsked.includes(row.ticker)) {
    const blank = { ...row, missing: true }
    for (const field of PRICE_FIELDS) blank[field] = null
    return blank
  }
  return row
}

// How long ago /live drew from its source: the server's own age plus the time since this answer arrived.
function drift(state, now) {
  return Math.max(0, now - (state.liveAt ?? now))
}

// How old a market row's prices are, in ms: the book's age when it is priced from the book, the listed quote's when
// it is listed. Null for a row /live has not priced.
function quoteAgeMs(state, row, now) {
  if (!row || row.missing || !state.live || state.live.server_ms == null) return null
  const at = row.quote_ts_ms ?? row.ts_ms
  if (at == null) return null
  return Math.max(0, Number(state.live.server_ms) - Number(at)) + drift(state, now)
}

// The order book /live holds for a ticker (the selected market's `book`, or one of the asked-for `books`), or null.
function bookFor(state, ticker) {
  const live = state.live
  if (!live || !ticker) return null
  if (live.books && live.books[ticker]) return live.books[ticker]
  return live.book && live.book.ticker === ticker ? live.book : null
}

// Why a paper buy or Close on this market waits, in a sentence, or null: /live holds its book but it is stale.
// The backend reads a fresh book itself for every fill; the buttons stay off so a stale ladder is never acted on.
function staleBookReason(state, ticker, now) {
  const book = bookFor(state, ticker)
  if (!book || book.stale !== true) return null
  const age = book.age_ms == null ? null : Number(book.age_ms) + drift(state, now)
  return `The order book for this market is ${age == null ? 'old' : `${Math.round(age / 1000)} s old`}; buying and closing wait for a fresh one.`
}

// The held positions as `{ ticker, side, opened_at }`, newest first: the portfolio's when it has been read, else the
// snapshot's paper rows.
function heldPositions(state) {
  const portfolio = state.portfolio
  if (portfolio && Array.isArray(portfolio.positions)) return portfolio.positions.filter(item => item && item.ticker)
  const paper = state.shot && state.shot.paper
  return heldRows(paper && Array.isArray(paper.placements) ? paper.placements : [])
    .slice()
    .sort((a, b) => String(b.opened_at || '').localeCompare(String(a.opened_at || '')))
}

// The books the pane asks /live for: the markets with positions first, newest position first, then the selected
// market, MAX_BOOKS at most. The backend adds the pinned markets after these while there is room, and always reads
// the selected market's own book.
function booksAsked(state, ticker) {
  return [...new Set([...heldPositions(state).map(row => row.ticker), ticker].filter(Boolean))].slice(0, MAX_BOOKS)
}

// The pinned tickers, newest pin first (kalshi.watchlist, read with the snapshot).
function watchlistTickers(state) {
  const watch = state.shot && state.shot.watchlist
  return watch && Array.isArray(watch.tickers) ? watch.tickers.filter(Boolean) : []
}

// True when the desk reads from a stand-in address, not the market (kalshi.public_base_url and its two siblings).
function readingTestData(state) {
  const fromLive = state.live && state.live.endpoints
  const fromShot = state.shot && state.shot.endpoints
  return Boolean((fromLive && fromLive.test_data) || (!fromLive && fromShot && fromShot.test_data))
}

function selectedMarket(state) {
  const ticker = selectedTicker(state)
  if (!ticker) return null
  const shot = state.shot || {}
  const markets = state.markets || {}
  const outside = state.selection.outside && state.selection.outside.ticker === ticker ? [state.selection.outside] : []
  const lists = [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : [], outside]
  for (const list of lists) {
    const row = Array.isArray(list) ? list.find(item => item && item.ticker === ticker) : null
    if (row) return marketQuote(state, row)
  }
  return marketQuote(state, { ticker })
}

// A market row's plain-word name on this desk: its zone, its today, and the series labels the list sent.
function namer(state, now) {
  const options = { timeZone: state.shot && state.shot.timezone, now, series: state.markets && state.markets.series }
  return row => marketWords(row, options)
}

// A ticker the desk holds or lists, as the row it knows best (for a name), else null. A market outside the list on
// screen (a pin, a position in another series) is known from the row /live sent for it.
function knownMarket(state, ticker) {
  const shot = state.shot || {}
  const markets = state.markets || {}
  const history = state.history && state.history.market ? [state.history.market] : []
  const outside = state.selection && state.selection.outside ? [state.selection.outside] : []
  for (const list of [markets.open, markets.settled, shot.open, shot.settled, shot.selected ? [shot.selected] : [], history, outside]) {
    const row = Array.isArray(list) ? list.find(item => item && item.ticker === ticker) : null
    if (row) return row
  }
  const live = state.live && state.live.markets ? state.live.markets[ticker] : null
  return live && typeof live === 'object' ? { ...live, ticker } : null
}

// A paper row's market in plain words when the desk knows that market's strikes, else its ticker.
function tickerName(state, now, ticker) {
  const row = knownMarket(state, ticker)
  return row ? namer(state, now)(row) : ticker
}

function spotPrice(state) {
  if (state.live && state.live.spot && state.live.spot.price != null) return state.live.spot.price
  if (state.markets && state.markets.spot && state.markets.spot.price != null) return state.markets.spot.price
  return state.shot && state.shot.spot != null ? state.shot.spot : null
}

// The CSS class a number wears for the second after it changed: green up, red down. Two names per direction so a
// number that moves the same way twice in a row replays the flash.
function flashClass(state, key) {
  const way = state.flash ? state.flash[key] : null
  return way ? `kd-fx-${way}-${state.tick % 2}` : ''
}

// The chip's three lanes, in the order a price is built: the book, Kalshi's listed quote, the spot.
const CHIP_LANES = [
  { name: 'book', label: 'book', source: 'Kalshi' },
  { name: 'kalshi', label: 'list', source: 'Kalshi' },
  { name: 'spot', label: 'spot', source: 'Coinbase' },
]

// The feed's own limits, fixed ages whatever a lane's backoff: older than STALE_MS (pane.mjs) is behind (amber,
// said); older than DROP_MS is gone, never shown as an age.
const DROP_MS = 15000

const STREAM_DOWN = /spot stream (reconnecting|unavailable)/

// A lane's trouble in a few plain words, from its cause: who answered how.
function causeWords(part, source) {
  const cause = String((part && part.cause) || '')
  if (/\b429\b/.test(cause)) return `${source} is turning reads away (429)`
  if (STREAM_DOWN.test(cause)) return 'the Coinbase stream is down, so spot is read once a second'
  if (/loop (could not start|stopped)/.test(cause)) return `the ${source} reader stopped and restarts on its own`
  if (cause && !/timed out|timeout/i.test(cause)) return `${source} did not answer`
  return `${source} answered slowly`
}

function sentence(text) {
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

// A lane reading cleanly again at a slower interval (/live's `recovering`): what is true now, not what went wrong.
// Its prices are old only because it reads less often for a while, so the banner says when that ends.
function recoveringWords(part, late) {
  const back = part && part.recovering
  if (!back || part.cause) return null
  const seconds = Math.max(0, Math.ceil((Number(back.in_ms) - late) / 1000))
  return `${back.source || 'Kalshi'} is answering again; reads are back to every ${Number(back.back_to_ms) / 1000} s in ${seconds} s.`
}

// True when the last /live answer is older than DROP_MS: nothing in it may be shown as current any more.
function liveExpired(state, now) {
  return state.live != null && state.liveAt != null && now - state.liveAt > DROP_MS
}

// One lane's chip text: its age; "starting" before its first read; "reconnecting" past DROP_MS (never a big age).
function laneText(label, age) {
  if (age == null) return `${label} starting`
  if (age > DROP_MS) return `${label} reconnecting`
  return `${label} ${ageSeconds(age)} s`
}

// The LIVE chip and the one banner line under the top bar. The chip says each lane's age ("book 0.3 s · list 0.9 s
// · spot 0.1 s"), amber when that lane is older than STALE_MS (a fixed 3 s, whatever its backoff) or not ok. Fresh
// only when every lane is in time and nothing is wrong; anything else is "Delayed" with ONE plain sentence, the worst
// lane's. A spot read by REST because the Coinbase stream is down is said in the banner without making it Delayed.
function liveStatus(state, now, timeZone) {
  const dropped = state.liveDropped === true || liveExpired(state, now)
  const live = dropped ? null : state.live
  if (!live) {
    const word = state.liveError ? 'Not live' : (dropped ? 'Reconnecting' : 'Connecting')
    const banner = state.liveError
      ? `The live read failed: ${state.liveError}`
      : (dropped ? 'Reconnecting to the live feed; the last prices were over 15 s old and are not shown.' : null)
    return { fresh: false, word, clock: null, lanes: [], banner }
  }
  const late = drift(state, now)
  const feed = live.feed || {}
  const lanes = CHIP_LANES.map(({ name, label, source }) => {
    const part = feed[name] || {}
    const age = part.age_ms != null ? Number(part.age_ms) + late : null
    const amber = part.ok === false || (age != null && age > STALE_MS)
    return { name, label, source, part, age, amber, text: laneText(label, age), note: part.note || null }
  })
  let banner = null
  let trouble = true
  if (state.liveError) {
    banner = `The live read failed: ${state.liveError}. Showing the last numbers.`
  } else if (feed.running === false) {
    banner = 'The live feed is not running.'
  } else {
    const behind = lanes
      .filter(lane => lane.part.stale_ms != null || (lane.age != null && lane.age > STALE_MS && lane.age <= DROP_MS))
      .map(lane => ({ lane, ms: lane.part.stale_ms != null ? Number(lane.part.stale_ms) + late : lane.age }))
      .filter(item => item.ms <= DROP_MS)
      .sort((a, b) => b.ms - a.ms)[0]
    const failing = lanes.filter(lane => lane.part.ok === false).sort((a, b) => (b.age ?? Infinity) - (a.age ?? Infinity))[0]
    const streamDown = lanes.find(lane => lane.name === 'spot' && STREAM_DOWN.test(String(lane.part.cause || '')))
    if (behind) {
      banner = recoveringWords(behind.lane.part, late)
        || `Prices are ${Math.round(behind.ms / 1000)} s behind: ${causeWords(behind.lane.part, behind.lane.source)}. Showing the last ones.`
    } else if (failing) {
      banner = `${sentence(causeWords(failing.part, failing.source))}.`
    } else if (lanes[1].age == null) {
      banner = 'No Kalshi quote has arrived yet.'
    } else if (streamDown) {
      banner = `${sentence(causeWords(streamDown.part, streamDown.source))}.`
      trouble = false
    } else {
      trouble = false
    }
  }
  const fresh = !trouble && !lanes.some(lane => lane.amber)
  return {
    fresh,
    word: fresh ? 'Live' : 'Delayed',
    clock: live.server_ms != null ? clockSeconds(live.server_ms, timeZone) : null,
    lanes,
    banner,
  }
}

// ---- /live --------------------------------------------------------------------------------------------------

function watchList(ticker, watched) {
  return [...new Set(watched)].filter(item => item && item !== ticker).slice(0, MAX_WATCH)
}

function liveQuery(ticker, watched, sinceSeq, books = []) {
  const others = watchList(ticker, watched)
  const booked = [...new Set(books)].filter(Boolean).slice(0, MAX_BOOKS)
  const parts = []
  if (ticker) parts.push(`ticker=${encodeURIComponent(ticker)}`)
  if (others.length) parts.push(`tickers=${others.map(encodeURIComponent).join(',')}`)
  if (booked.length) parts.push(`books=${booked.map(encodeURIComponent).join(',')}`)
  if (sinceSeq != null) parts.push(`since_seq=${sinceSeq}`)
  return parts.length ? `/live?${parts.join('&')}` : '/live'
}

// The spot tail arrives whole on the first read and as the newer points after; keyed by time, capped at 15 minutes.
function mergeTail(old, fresh) {
  const points = new Map()
  for (const point of [...(old || []), ...(fresh || [])]) {
    if (Array.isArray(point) && Number.isFinite(Number(point[0]))) points.set(Number(point[0]), point)
  }
  return [...points.values()].sort((a, b) => Number(a[0]) - Number(b[0])).slice(-TAIL_POINTS)
}

// A backend that started again: a new `boot`, or (from a backend that sends none) a sequence that went backwards.
function liveRestarted(prev, next) {
  if (!prev || !next) return false
  if (prev.boot != null && next.boot != null) return prev.boot !== next.boot
  return prev.seq != null && next.seq != null && Number(next.seq) < Number(prev.seq)
}

// Which numbers moved between two /live answers: the spot, each quote of each market, each book level's size.
function liveChanges(prev, next) {
  const out = {}
  if (!prev || !next) return out
  const compare = (key, before, after) => {
    if (before == null || after == null || before === after) return
    out[key] = after > before ? 'up' : 'down'
  }
  const number = value => (value == null || value === '' || !Number.isFinite(Number(value)) ? null : Number(value))
  compare('spot', number(prev.spot && prev.spot.price), number(next.spot && next.spot.price))
  for (const [ticker, row] of Object.entries(next.markets || {})) {
    const before = prev.markets ? prev.markets[ticker] : null
    if (!before) continue
    for (const field of QUOTE_FIELDS) compare(`${ticker}:${field}`, unitsOf(before[field]), unitsOf(row[field]))
  }
  if (prev.book && next.book && prev.book.ticker === next.book.ticker) {
    for (const side of ['yes_bids', 'no_bids']) {
      const sizes = new Map((prev.book[side] || []).map(level => [level[1], Number(level[2])]))
      for (const level of next.book[side] || []) compare(`book:${side}:${level[1]}`, sizes.has(level[1]) ? sizes.get(level[1]) : null, Number(level[2]))
    }
  }
  return out
}

// With AUTO on, the ticket's limit is the selected market's ask on the ticket's side (a buy) or its bid rounded down
// (a sell), every time either moves.
function syncTicket(state) {
  const ticket = state.ticket
  if (!ticket.auto) return state
  const market = selectedMarket(state)
  const price = ticket.action === 'sell' ? bidCents(market, ticket.side) : askFor(market, ticket.side)
  const limit = price == null ? '' : price
  return limit === ticket.limit ? state : { ...state, ticket: { ...ticket, limit } }
}

// ---- the store ----------------------------------------------------------------------------------------------

function createDesk({
  rest, load, visible, schedule, clear,
  now = () => Date.now(),
  later = (fn, ms) => setTimeout(fn, ms),
  cancel = id => clearTimeout(id),
  storage = null,
  widgets = [],
}) {
  let state = {
    shot: BOOT_SHOT,
    live: null,
    liveAsked: [],
    liveError: null,
    liveAt: null,
    liveDropped: false,
    tick: 0,
    flash: {},
    markets: null,
    marketsError: null,
    history: null,
    selection: blankSelection(),
    ticket: { action: 'buy', side: 'yes', count: 1, limit: '', auto: true },
    portfolio: null,
    portfolioError: null,
    layout: readLayout(storage, widgets),
    layoutKept: storage != null,
    switching: null,
  }
  const listeners = new Set()
  const watched = new Map()
  let disposed = false
  let liveBusy = false
  let liveReq = 0
  let liveSeq = null
  let pendingOwner = null
  let shotAsk = 0
  let marketsAsk = 0
  let historyAsk = 0
  let portfolioAsk = 0

  function set(patch) {
    state = syncTicket({ ...state, ...patch })
    for (const fn of listeners) fn(state)
  }

  // Drop a /live read in flight: its answer was asked for a market, an owner or a pane that is no longer current.
  function abandonLive() {
    liveReq += 1
    liveBusy = false
  }

  // A new bot behind the same pane: its own desk, its own markets, its own sequence numbers. Nothing of the
  // previous bot's selection, tail or desk carries over; until its snapshot answers, the desk says it is reading.
  function followOwner(owner, rereadSnapshot) {
    pendingOwner = rereadSnapshot ? owner : null
    liveSeq = null
    historyAsk += 1
    portfolioAsk += 1
    abandonLive()
    const patch = {
      selection: blankSelection(state.selection.range),
      markets: null,
      marketsError: null,
      history: null,
      live: null,
      liveDropped: false,
      liveAsked: [],
      liveError: null,
      flash: {},
      ticket: freshTicket(state.ticket),
      portfolio: null,
      portfolioError: null,
    }
    if (rereadSnapshot) Object.assign(patch, { shot: { ...BOOT_SHOT, owner }, switching: owner })
    set(patch)
    if (rereadSnapshot) refresh()
    loadMarkets()
  }

  // Only the newest snapshot read applies: a slow older answer never overwrites a newer one.
  async function refresh() {
    if (disposed || !visible()) return
    const ask = ++shotAsk
    try {
      const next = await load()
      if (ask !== shotAsk || disposed) return
      const before = state.shot
      const arrived = pendingOwner != null && next && next.owner === pendingOwner
      set({ shot: next, switching: arrived ? null : state.switching })
      if (arrived) pendingOwner = null
      else if (pendingOwner == null && before && before.owner && next && next.owner && before.owner !== next.owner) followOwner(next.owner, false)
      await loadPortfolio()
    } catch (error) {
      if (ask !== shotAsk || disposed) return
      // the GM's 404 of 12/1 was exactly this promise, rejected and unread: the pane stayed on its boot state
      set({ shot: { ...state.shot, read_error: restReason(error) } })
    }
    snapshotPoll.follow()
  }

  // The portfolio rides the snapshot's timer and every write; its numbers between reads move with /live (the
  // Portfolio widget lays the live bids over it). Only the newest read applies.
  async function loadPortfolio() {
    if (disposed) return
    const ask = ++portfolioAsk
    try {
      const answer = await rest('/portfolio')
      if (ask !== portfolioAsk || disposed) return
      if (!answer || typeof answer !== 'object' || !answer.summary || !Array.isArray(answer.positions)) {
        set({ portfolioError: 'the portfolio came back without its summary and positions' })
        return
      }
      set({ portfolio: answer, portfolioError: null })
    } catch (error) {
      if (ask === portfolioAsk && !disposed) set({ portfolioError: restReason(error) })
    }
  }

  // A /live that never answers is given up after LIVE_TIMEOUT_MS, said on the chip, and the next tick asks again.
  function withTimeout(promise) {
    return new Promise((resolve, reject) => {
      const timer = later(() => reject(new Error(`the live read took over ${LIVE_TIMEOUT_MS / 1000} s; asking again`)), LIVE_TIMEOUT_MS)
      Promise.resolve(promise).then(
        value => { cancel(timer); resolve(value) },
        error => { cancel(timer); reject(error) },
      )
    })
  }

  // A pane back after a long hide holds a /live answer past DROP_MS: it is dropped before anything draws it, and the
  // chip says it is reconnecting until the next answer.
  function expireLive() {
    if (!liveExpired(state, now())) return
    liveSeq = null
    set({ live: null, liveAsked: [], liveDropped: true, flash: {} })
  }

  async function liveTick() {
    if (disposed || !visible()) return
    expireLive()
    if (liveBusy) return
    const mine = ++liveReq
    liveBusy = true
    const ticker = selectedTicker(state)
    const others = watchList(ticker, [...watched.values()].flat())
    const askedSeq = liveSeq
    let answer
    try {
      answer = await withTimeout(rest(liveQuery(ticker, others, askedSeq, booksAsked(state, ticker))))
    } catch (error) {
      if (mine !== liveReq) return
      liveBusy = false
      set({ liveError: restReason(error), flash: {} })
      expireLive()
      return
    }
    if (mine !== liveReq) return
    liveBusy = false
    if (!answer || typeof answer !== 'object') {
      set({ liveError: 'the live read answered with nothing', flash: {} })
      return
    }
    const shotOwner = state.shot && state.shot.owner
    if (answer.owner && shotOwner && answer.owner !== shotOwner && answer.owner !== pendingOwner) {
      // another bot's answer, asked with the last bot's market and sequence: none of it is kept
      followOwner(answer.owner, true)
      return
    }
    const prev = state.live
    const restarted = liveRestarted(prev, answer)
    const asked = ticker ? [ticker, ...others] : others
    if (restarted && askedSeq != null) {
      // asked with the old process's sequence: its tail is a slice of the new one. Start over from a whole tail.
      liveSeq = null
      set({ live: { ...answer, spot_tail: [] }, liveAsked: asked, liveError: null, liveAt: now(), liveDropped: false, tick: state.tick + 1, flash: {} })
      liveTick()
      return
    }
    liveSeq = answer.seq ?? null
    const merged = { ...answer, spot_tail: mergeTail(restarted ? null : prev && prev.spot_tail, answer.spot_tail) }
    set({ live: merged, liveAsked: asked, liveError: null, liveAt: now(), liveDropped: false, tick: state.tick + 1, flash: liveChanges(prev, merged) })
    if (answer.owner && answer.owner === shotOwner && pendingOwner != null && pendingOwner !== shotOwner) {
      // the switch went back before its snapshot came: the desk on screen is the live owner's again
      pendingOwner = null
      set({ switching: null })
    }
  }

  async function loadMarkets() {
    if (disposed) return
    const ask = ++marketsAsk
    const { series, event } = state.selection
    const query = [series ? `series=${encodeURIComponent(series)}` : null, event ? `event=${encodeURIComponent(event)}` : null].filter(Boolean)
    try {
      const answer = await rest(`/markets/list${query.length ? `?${query.join('&')}` : ''}`)
      if (ask !== marketsAsk || disposed) return
      if (!answer || typeof answer !== 'object' || !Array.isArray(answer.open)) {
        set({ marketsError: 'the markets list came back without its open markets' })
        return
      }
      const pinned = state.selection.ticker
      const listed = list => Array.isArray(list) && list.some(row => row && row.ticker === pinned)
      // A market picked from the list that this read does not carry is let go only once Kalshi says it ended (the
      // window closed or settled); then the desk moves to the list's opening market. A read that missed it (a
      // partial list while Kalshi is slow) keeps it, with its last row. A market picked from outside the list
      // (search, a position, a pin) stays.
      const fromList = pinned && (!state.selection.outside || state.selection.kept)
      const carried = listed(answer.open) || listed(answer.settled)
      let selection = null
      let unpin = false
      if (fromList && !carried) {
        const last = knownMarket(state, pinned) || { ticker: pinned }
        unpin = marketEnded(marketQuote(state, last), now())
        selection = unpin
          ? { ...state.selection, ticker: null, outside: null, kept: false }
          : { ...state.selection, outside: { ...last, ticker: pinned }, kept: true }
      } else if (fromList && state.selection.kept) {
        selection = { ...state.selection, outside: null, kept: false }
      }
      const before = selectedTicker(state)
      set({
        markets: answer,
        marketsError: null,
        ...(selection ? { selection } : {}),
        ...(unpin ? { ticket: freshTicket(state.ticket) } : {}),
      })
      const after = selectedTicker(state)
      if (after !== before) {
        abandonLive()
        liveTick()
      }
      if (state.selection.range !== 'live' && (!state.history || state.history.ticker !== after)) loadHistory()
    } catch (error) {
      if (ask === marketsAsk && !disposed) set({ marketsError: restReason(error) })
    }
  }

  async function loadHistory() {
    if (disposed) return
    const ticker = selectedTicker(state)
    const minutes = RANGE_MINUTES[state.selection.range] || 60
    const ask = ++historyAsk
    if (!ticker) {
      set({ history: null })
      return
    }
    try {
      const answer = await rest(`/market/history?ticker=${encodeURIComponent(ticker)}&minutes=${minutes}`)
      if (ask !== historyAsk || disposed) return
      const body = answer && typeof answer === 'object' ? answer : {}
      set({
        history: {
          ticker,
          minutes,
          market: body.market && typeof body.market === 'object' ? body.market : null,
          bars: Array.isArray(body.bars) ? body.bars : [],
          error: body.bars_error || null,
          rows: Array.isArray(body.rows) ? body.rows : [],
          rowsError: body.rows_error || null,
        },
      })
    } catch (error) {
      if (ask === historyAsk && !disposed) set({ history: { ticker, minutes, market: null, bars: [], error: restReason(error), rows: [], rowsError: null } })
    }
  }

  function listTick() {
    loadMarkets()
    if (state.selection.range !== 'live') loadHistory()
  }

  const snapshotPoll = startPolling({ visible, refresh, schedule, clear, interval: () => snapshotIntervalMs(state.shot) })
  const livePoll = startPolling({ visible, refresh: liveTick, schedule, clear, interval: () => LIVE_MS })
  const listPoll = startPolling({ visible, refresh: listTick, schedule, clear, interval: () => MARKETS_MS })

  // A write while the desk is switching bots would land on the new bot's book under the old bot's numbers.
  function checkOwner() {
    if (pendingOwner != null) throw new Error(`Switching to ${pendingOwner}'s desk; reading it now. Nothing was sent.`)
  }

  async function afterWrite(answer) {
    // the next read applies the quote, so a limit at or above the ask shows its fill at once
    await refresh()
    return answer
  }

  function stop() {
    snapshotPoll.stop()
    livePoll.stop()
    listPoll.stop()
    abandonLive()
  }

  function selectMarket(ticker, row = null) {
    const name = ticker || null
    const outside = name && !listsTicker(state.markets, name)
      ? (row && row.ticker === name ? row : knownMarket(state, name) || { ticker: name })
      : null
    set({ selection: { ...state.selection, ticker: name, outside, kept: false }, ticket: freshTicket(state.ticket) })
    if (state.selection.range !== 'live') loadHistory()
    abandonLive()
    liveTick()
  }

  function setTicket(patch) {
    const next = { ...state.ticket, ...(typeof patch === 'function' ? patch(state.ticket) : patch) }
    set({ ticket: { action: next.action === 'sell' ? 'sell' : 'buy', side: next.side === 'no' ? 'no' : 'yes', count: next.count, limit: next.limit, auto: next.auto === true } })
  }

  return {
    get state() { return state },
    now,
    later,
    cancel,
    subscribe(fn) {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    arm() {
      if (disposed) return
      expireLive()
      snapshotPoll.arm()
      livePoll.arm()
      listPoll.arm()
    },
    stop,
    // The plugin unloaded: timers stop for good and late answers are dropped.
    dispose() {
      disposed = true
      stop()
      listeners.clear()
    },
    get disposed() { return disposed },
    poll: snapshotPoll,
    refresh,
    liveTick,
    loadMarkets,
    loadHistory,
    // A widget names the tickers it shows; /live quotes them with the selected one (60 at most).
    watch(id, tickers) {
      watched.set(id, Array.isArray(tickers) ? tickers.filter(Boolean) : [])
    },
    loadPortfolio,
    // `row` is the market's row when it comes from outside the list on screen (a search result), so the desk can
    // name and trade it before /live has quoted it.
    selectMarket,
    setSeries(series) {
      set({ selection: { ...blankSelection(state.selection.range), series: series || null }, markets: null, marketsError: null, ticket: freshTicket(state.ticket) })
      loadMarkets()
    },
    setEvent(event) {
      set({ selection: { ...state.selection, event: event || null, ticker: null, outside: null, kept: false }, markets: null, marketsError: null, ticket: freshTicket(state.ticket) })
      loadMarkets()
    },
    setRange(range) {
      if (!RANGES.includes(range)) return
      set({ selection: { ...state.selection, range } })
      const history = state.history
      if (range !== 'live' && (!history || history.ticker !== selectedTicker(state) || history.minutes !== RANGE_MINUTES[range])) loadHistory()
    },
    setTicket,
    // A position's Sell: its market on the desk, the ticket in sell mode on its side for every held contract, the
    // limit following the book's bid.
    sellFrom(position, row = null) {
      selectMarket(position.ticker, row)
      setTicket({ action: 'sell', side: position.side, count: Number(position.contracts), auto: true })
    },
    // The layout applies at once; a storage that refuses the write turns the "layout resets on reload" line on.
    setLayout(layout) {
      set({ layout })
      if (storage) {
        const kept = writeLayout(storage, layout)
        if (kept !== state.layoutKept) set({ layoutKept: kept })
      }
    },
    refreshNow() {
      return Promise.all([refresh(), loadMarkets(), liveTick()])
    },
    async saveRule(form) {
      checkOwner()
      return afterWrite(await rest('/opening/rule', {
        method: 'POST',
        body: {
          series: 'KXBTC15M',
          side: form.side,
          max_price_cents: Number(form.max_price_cents),
          contracts: Number(form.contracts),
          max_markets_per_day: Number(form.max_markets_per_day),
          daily_dollar_cap: Number(form.daily_dollar_cap),
          place_within_seconds: form.place_within_seconds === '' || form.place_within_seconds == null ? null : Number(form.place_within_seconds),
          enabled: form.enabled === true,
        },
      }))
    },
    async setupPaper(form) {
      checkOwner()
      // the write is done; a re-read that fails is a read error on the pane, not a failed setup
      return afterWrite(await rest('/paper/setup', { method: 'POST', body: form }))
    },
    // The desk's one mode. Live is the owner's arming click: it names the environment and both caps the desk showed
    // (shot.modes.live), and the backend refuses it when config says otherwise now. Paper is the off.
    async setMode(mode) {
      checkOwner()
      const live = (state.shot && state.shot.modes && state.shot.modes.live) || {}
      const body = mode === 'live'
        ? { mode, environment: live.environment ?? null, order_cap_usd: live.order_cap_usd ?? null, daily_cap_usd: live.daily_cap_usd ?? null }
        : { mode }
      return afterWrite(await rest('/mode', { method: 'POST', body }))
    },
    // A live-desk write the Account widget makes (key, caps, test). It POSTs, then re-reads the snapshot so the mode
    // control sees a newly connected key; the answer is the route's own.
    async liveWrite(path, body) {
      checkOwner()
      return afterWrite(await rest(path, { method: 'POST', body }))
    },
    async liveRead(path) {
      checkOwner()
      return rest(path)
    },
    async addPaperFill(body) {
      checkOwner()
      return afterWrite(await rest('/paper', { method: 'POST', body }))
    },
    async closePaper(id) {
      checkOwner()
      return afterWrite(await rest('/paper/close', { method: 'POST', body: { id } }))
    },
    // A position held over several paper rows closes row by row, oldest first; the first refusal stops it and is
    // thrown, and the desk is re-read either way so what did close shows.
    async closePosition(ids) {
      checkOwner()
      const answers = []
      try {
        for (const id of ids) answers.push(await rest('/paper/close', { method: 'POST', body: { id } }))
      } finally {
        await refresh()
      }
      return answers
    },
    // `{ id }` cancels one resting paper order, `{ ticker }` every one resting on that market.
    async cancelPaper(body) {
      checkOwner()
      return afterWrite(await rest('/paper/cancel', { method: 'POST', body }))
    },
    // `{ id, contracts?, limit_cents? }`: only the fields that changed.
    async editPaper(body) {
      checkOwner()
      return afterWrite(await rest('/paper/edit', { method: 'POST', body }))
    },
    // Pin or unpin a market (kalshi.watchlist). The answer is the list as written; the backend quotes it from the
    // next /live.
    async pin(ticker, pinned) {
      checkOwner()
      const answer = await rest('/watchlist', { method: 'POST', body: { ticker, pinned: pinned === true } })
      if (answer && Array.isArray(answer.tickers)) {
        set({ shot: { ...state.shot, watchlist: { ...(state.shot.watchlist || {}), ...answer, error: null } } })
      }
      return answer
    },
    searchKalshi(query) {
      return rest(`/markets/search?q=${encodeURIComponent(query)}`)
    },
  }
}

// ---- portfolio-model.mjs ----
// The portfolio as the widgets draw it: the /portfolio shape (README-widgets.md, "The portfolio shape") with /live
// laid over it, so a position's mark, value and change move every second between reads. Pure functions of the
// store's state; the same for a paper portfolio and a Kalshi account.

const SOURCE_LABELS = { paper: 'Paper portfolio', live: 'Kalshi account' }

function sourceLabel(portfolio) {
  return SOURCE_LABELS[portfolio && portfolio.source === 'live' ? 'live' : 'paper']
}

function pct(part, whole) {
  if (part == null || !whole) return null
  return Math.round((part * 10000) / whole) / 100
}

// The /live row of a ticker with the desk's best-known row under it, or null when /live has not quoted it.
function liveQuote(state, ticker) {
  if (!state.live || !state.live.markets || !state.live.markets[ticker]) return null
  return marketQuote(state, knownMarket(state, ticker) || { ticker })
}

function sourceOf(quote) {
  return quote.quote_source === 'book' ? 'book' : 'list'
}

// A position re-marked to the live bid of its side when /live holds one; else as the portfolio sent it. A stale
// row (the stale rule: older than three reads) keeps its price and carries its age, as the Market card shows it.
function markPosition(state, position, now) {
  const quote = liveQuote(state, position.ticker)
  const bid = quote ? bidCents(quote, position.side) : null
  if (bid == null) {
    const stale = position.stale === true
    return { ...position, live: false, stale, age_ms: stale && position.age_ms != null ? Number(position.age_ms) : null }
  }
  const stale = quote.stale === true
  const cost = Number(position.cost_cents || 0)
  const value = bid * Number(position.contracts || 0)
  const unrealized = value - cost
  const start = position.day_start_mark_cents
  return {
    ...position,
    mark_cents: bid,
    mark_source: sourceOf(quote),
    value_cents: value,
    unrealized_cents: unrealized,
    unrealized_pct: pct(unrealized, cost),
    change_cents: start == null ? null : bid - Number(start),
    live: true,
    stale,
    age_ms: stale ? quoteAgeMs(state, quote, now ?? state.liveAt ?? 0) : null,
  }
}

// A resting order's current price on its side: the ask for a buy, the bid for a sell, live when /live has it.
function priceOrder(state, order) {
  const quote = liveQuote(state, order.ticker)
  const price = quote ? (order.action === 'sell' ? bidCents(quote, order.side) : askFor(quote, order.side)) : null
  if (price == null) return order
  return { ...order, current_cents: price, current_source: sourceOf(quote) }
}

// The summary re-added from the re-marked positions: cash and reserved as sent, the positions at their live marks,
// the change against the value the day started at (the sent change moved by the same amount when the account gave
// no day-start value).
function liveSummary(base, positions) {
  if (!positions.some(item => item.live)) return base
  const marked = positions.filter(item => item.value_cents != null)
  const positionsValue = marked.reduce((sum, item) => sum + Number(item.value_cents), 0)
  const value = Number(base.value_cents) - Number(base.positions_value_cents || 0) + positionsValue
  const cost = marked.reduce((sum, item) => sum + Number(item.cost_cents || 0), 0)
  const unrealized = marked.length ? marked.reduce((sum, item) => sum + Number(item.unrealized_cents), 0) : base.unrealized_cents
  const start = base.day_start_value_cents != null
    ? Number(base.day_start_value_cents)
    : (base.change_today_cents == null ? null : Number(base.value_cents) - Number(base.change_today_cents))
  const change = start == null ? null : value - start
  return {
    ...base,
    value_cents: value,
    positions_value_cents: positionsValue,
    unrealized_cents: unrealized,
    unrealized_pct: pct(unrealized, cost),
    change_today_cents: change,
    change_today_pct: change == null ? null : pct(change, start),
  }
}

// The portfolio the widgets draw, or null before the first read. `now` (the store's clock) ages a stale mark.
function livePortfolio(state, now = null) {
  const portfolio = state.portfolio
  if (!portfolio || typeof portfolio !== 'object' || !portfolio.summary) return null
  const positions = (Array.isArray(portfolio.positions) ? portfolio.positions : []).map(item => markPosition(state, item, now))
  return {
    ...portfolio,
    summary: liveSummary(portfolio.summary, positions),
    positions,
    orders: (Array.isArray(portfolio.orders) ? portfolio.orders : []).map(item => priceOrder(state, item)),
    history: Array.isArray(portfolio.history) ? portfolio.history : [],
    notes: Array.isArray(portfolio.notes) ? portfolio.notes : [],
  }
}

// Resting orders grouped by market, in the order their markets first appear (newest order first).
function ordersByMarket(orders) {
  const groups = new Map()
  for (const order of orders || []) {
    if (!groups.has(order.ticker)) groups.set(order.ticker, { ticker: order.ticker, title: order.title, orders: [] })
    groups.get(order.ticker).orders.push(order)
  }
  return [...groups.values()]
}

// What a resting sell may still sell on one side of a market: the held contracts less those other resting sells
// already cover.
function sellRoom(portfolio, ticker, side) {
  const held = (portfolio && Array.isArray(portfolio.positions) ? portfolio.positions : [])
    .filter(item => item.ticker === ticker && item.side === side)
    .reduce((sum, item) => sum + Number(item.contracts || 0), 0)
  const covered = (portfolio && Array.isArray(portfolio.orders) ? portfolio.orders : [])
    .filter(item => item.action === 'sell' && item.ticker === ticker && item.side === side)
    .reduce((sum, item) => sum + Number(item.contracts || 0) - Number(item.filled || 0), 0)
  return { held, covered, free: Math.max(0, held - covered) }
}

const SIDE_WORD = side => (side === 'no' ? 'NO' : 'YES')

// A history line's event in words: "Bought YES", "Sold NO", "Settled YES".
function eventWords(event) {
  const side = SIDE_WORD(event.side)
  if (event.kind === 'fill') return `Bought ${side}`
  if (event.kind === 'sell') return `Sold ${side}`
  if (event.kind === 'close') return `Closed ${side} at the bid`
  if (event.kind === 'settle') return `Settled ${String(event.result || '').toUpperCase() || 'with no result'}`
  if (event.kind === 'cancel') return `Cancelled ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  if (event.kind === 'expire') return `Expired ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  if (event.kind === 'edit') return `Edited ${event.action === 'sell' ? 'sell' : 'buy'} ${side}`
  return String(event.kind || '')
}

// The history lines that match: one market's when `ticker` is set, and every word of `text` somewhere in the line's
// words, its market's name or its reason.
function filterHistory(history, { ticker = null, text = '', nameOf = value => value } = {}) {
  const words = String(text || '').toLowerCase().split(/\s+/).filter(Boolean)
  return (history || []).filter(event => {
    if (ticker && event.ticker !== ticker) return false
    if (!words.length) return true
    const said = `${eventWords(event)} ${event.ticker || ''} ${event.title || ''} ${nameOf(event.ticker)} ${event.reason || ''}`.toLowerCase()
    return words.every(word => said.includes(word))
  })
}

// Every trade that paid a fee (a buy fill, a sale, a close), newest first.
function feeEvents(history) {
  return (history || []).filter(event => ['fill', 'sell', 'close'].includes(event.kind))
}

// ---- canvas-css.mjs ----
// The canvas's own stylesheet, laid over the shared desk theme on the host's --ui-* tokens. Text never uses the
// tertiary or quaternary ink: on the host's light card those fall under WCAG AA, so labels take the secondary ink
// and coloured words are mixed toward the primary ink (darker in light, lighter in dark) to keep their contrast.
// The sticky top bar lays the card tint over the host's opaque editor surface: --ui-bg-card alone is nearly
// transparent, and rows scrolling under the bar would show through its text.
const CANVAS_CSS = `
.fdesk.kd{font-size:14px;line-height:1.45;--kd-up:color-mix(in srgb,var(--ui-green) 72%,var(--ui-text-primary));--kd-down:color-mix(in srgb,var(--ui-red) 78%,var(--ui-text-primary));--kd-amber:color-mix(in srgb,var(--ui-yellow) 70%,var(--ui-text-primary));--kd-accent:color-mix(in srgb,var(--ui-cyan) 72%,var(--ui-text-primary))}
.kd .kd-num{font-variant-numeric:tabular-nums}
.kd button:focus-visible,.kd input:focus-visible,.kd select:focus-visible{outline:2px solid var(--ui-cyan);outline-offset:1px}
.kd .up{color:var(--kd-up)}
.kd .down{color:var(--kd-down)}
.kd .fdesk-null{color:var(--kd-down)}
.kd-head{position:sticky;top:0;z-index:3;background-color:var(--ui-bg-editor,var(--ui-bg-elevated));background-image:linear-gradient(var(--ui-bg-card),var(--ui-bg-card));border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-top{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;padding:10px 12px 6px}
.kd-top > *{min-width:0}
.kd-top h1{font-size:18px;font-weight:650;margin:0}
.kd-label{font-size:13px;color:var(--ui-text-secondary)}
.kd-owner{display:inline-flex;align-items:baseline;gap:6px}
.kd-owner b{font-size:15px;font-weight:650}
.kd-src{font-size:13px;color:var(--ui-text-secondary);min-width:0;overflow-wrap:anywhere}
.kd-spacer{flex:1 1 auto}
.kd-cash{display:inline-flex;align-items:baseline;gap:6px}
.kd-cash b{font-size:17px;font-weight:650;font-variant-numeric:tabular-nums}
.kd .fdesk-tag{font-size:13px;padding:3px 10px;color:var(--ui-text-secondary)}
.kd .fdesk-tag.paper{color:var(--kd-up)}
.kd .fdesk-tag.off{color:var(--kd-down)}
.kd-live{display:inline-flex;align-items:center;gap:8px;padding:3px 11px;border-radius:99px;border:1px solid var(--ui-stroke-secondary);font-size:13px;color:var(--ui-text-secondary);white-space:nowrap}
.kd-live b{font-size:13.5px;font-weight:650;color:var(--ui-text-primary)}
.kd-live .kd-clock{font-size:15px;font-weight:600;color:var(--ui-text-primary)}
.kd-live .dot{width:8px;height:8px;border-radius:50%;background:var(--ui-text-secondary)}
.kd-live.fresh{border-color:color-mix(in srgb,var(--ui-green) 50%,transparent)}
.kd-live.fresh .dot{background:var(--ui-green);animation:kd-pulse 2s ease-in-out infinite}
.kd-live.fresh b{color:var(--kd-up)}
.kd-live.stale{border-color:color-mix(in srgb,var(--ui-yellow) 60%,transparent)}
.kd-live.stale .dot{background:var(--ui-yellow)}
.kd-live.stale b{color:var(--kd-amber)}
@keyframes kd-pulse{0%,100%{opacity:1}50%{opacity:.35}}
.kd-lanes{font-size:13px;color:var(--ui-text-secondary)}
.kd-lane.amber{color:var(--kd-amber);font-weight:600}
.kd-page .kd-top{padding-left:max(12px,var(--titlebar-content-inset,0rem));padding-right:calc(var(--titlebar-tools-right,0.75rem) + var(--titlebar-tools-width,0px) + 0.75rem)}
.kd-pane .kd-top{padding-right:calc(var(--titlebar-tools-right,0.75rem) + var(--titlebar-tools-width,0px) + 0.75rem)}
.kd-mode{display:inline-flex;align-items:center;gap:6px}
.kd-modes{display:inline-flex;border:1px solid var(--ui-stroke-secondary);border-radius:8px;overflow:hidden}
.kd-mode-opt{border:0;background:transparent;padding:4px 12px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-mode-opt[aria-checked=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-mode-opt:disabled{cursor:not-allowed;color:var(--ui-text-secondary);text-decoration:line-through}
.kd-mode-error{font-size:13px}
.kd-mode-why{font-size:13px;color:var(--ui-text-secondary);max-width:22rem}
.kd-testdata{font-size:13px;font-weight:700;padding:2px 8px;border-radius:6px;color:var(--kd-amber);border:1px solid color-mix(in srgb,var(--ui-yellow) 55%,transparent)}
.kd-note{font-size:13.5px}
.kd .kd-stale-v{opacity:.55}
.kd .kd-old{color:var(--kd-amber);font-size:13px;font-weight:600}
.kd-srcline{margin:0 0 6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-lag{margin:6px 0 0;font-size:13.5px;color:var(--kd-amber)}
.kd-wait{margin:6px 0 0;font-size:13px;color:var(--kd-amber)}
.kd-inuse{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;margin:0 0 10px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-tdtag{margin-left:6px;font-size:13px;font-weight:650;color:var(--kd-amber)}
.kd-amber{margin:0;padding:6px 12px;font-size:14px;color:var(--kd-amber);background:color-mix(in srgb,var(--ui-yellow) 10%,transparent);border-top:1px solid color-mix(in srgb,var(--ui-yellow) 32%,transparent)}
.kd-status{margin:0;padding:4px 12px 8px;font-size:13px;color:var(--ui-text-secondary);display:flex;flex-wrap:wrap;gap:2px 12px}
.kd-setting{font-size:13px;color:var(--ui-text-secondary);font-family:var(--font-mono,ui-monospace,Consolas,monospace)}
.kd-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 12px}
.kd-bar-label{font-size:13.5px;font-weight:650;color:var(--ui-text-secondary)}
.kd-said{font-size:13px;color:var(--ui-text-primary,inherit);animation:kd-said-in .6s ease-out}
@keyframes kd-said-in{from{opacity:.35}to{opacity:1}}
@media (prefers-reduced-motion:reduce){.kd-said{animation:none}}
.kd-ghost{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:5px 11px;font-size:13.5px;color:var(--ui-text-primary)}
.kd-ghost:hover{background:var(--ui-control-hover-background)}
.kd-ghost[aria-pressed=true],.kd-ghost[aria-expanded=true]{background:var(--ui-bg-card);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 55%,transparent);font-weight:600}
.kd-link{border:0;background:transparent;padding:0;font-size:inherit;color:var(--kd-accent);text-decoration:underline}
.kd-menu{display:flex;flex-wrap:wrap;gap:6px;margin:0 12px 8px;padding:8px;border:1px solid var(--ui-stroke-secondary);border-radius:10px;background:var(--ui-bg-card)}
.kd-menu .fdesk-fine{margin:0}
.kd-stage{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;padding:0 10px 14px}
.kd-canvas{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;align-content:start;min-width:0}
.kd-dock{display:grid;gap:8px;align-content:start;min-width:0}
.kd-w{background:var(--ui-bg-card);border:1px solid var(--ui-stroke-secondary);border-radius:12px;min-width:0;display:flex;flex-direction:column}
.kd-w.dragging{opacity:.45}
.kd-w.drop{outline:2px dashed var(--ui-cyan);outline-offset:-3px}
.kd-w-head{display:flex;align-items:center;gap:6px;padding:5px 8px;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-w-head h2{flex:1;min-width:0;margin:0;font-size:14.5px;font-weight:650;color:var(--ui-text-primary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kd-grip,.kd-wbtn{border:0;background:transparent;color:var(--ui-text-secondary);border-radius:6px;line-height:1;min-width:30px;height:30px;font-size:15px}
.kd-grip{cursor:grab}
.kd-grip:active{cursor:grabbing}
.kd-grip:hover,.kd-wbtn:hover{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-w-body{padding:10px 12px 12px;min-width:0}
.kd-w-body > .fdesk-card{border:0;background:transparent;padding:0;border-radius:0}
.kd-w{position:relative}
.kd-w.sized{height:var(--kd-h)}
.kd-w.sized .kd-w-body{flex:1;min-height:0;overflow:auto}
.kd-w.resizing{outline:2px dashed var(--ui-cyan);outline-offset:-3px}
.kd-resize{position:absolute;right:2px;bottom:2px;width:22px;height:22px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--ui-text-secondary);font-size:13px;line-height:1;cursor:nwse-resize;touch-action:none}
.kd-resize:hover,.kd-resize:focus-visible{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-empty{padding:12px}
.kd-dock{order:-1}
.kd-w-note{flex:0 1 auto;min-width:0;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.kd-sr{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.kd-read-error{padding:6px 12px}
.kd-switching{margin:0;padding:6px 12px;font-size:14px;color:var(--kd-accent);border-top:1px solid var(--ui-stroke-secondary)}
@container fdesk (min-width: 720px){
.kd-canvas{grid-template-columns:repeat(12,minmax(0,1fr))}
.kd-w{grid-column:span var(--kd-span,12)}
.kd-w.expanded{grid-column:1/-1}
.kd-stage.with-dock{grid-template-columns:minmax(0,1fr) 340px}
.kd-dock{order:0}
}
@container fdesk (max-width: 719px){
.kd-stage:has(.kd-w.expanded) .kd-w:not(.expanded){display:none}
}
.kd .fdesk-card h2{font-size:14px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-fine{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-fine code{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-reading{color:var(--ui-text-secondary)}
.kd .fdesk-read{font-size:14.5px;color:var(--ui-text-secondary)}
.kd .fdesk-q .l,.kd .fdesk-kpi .l{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-q .s{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-kpi .v{font-size:20px;white-space:normal;overflow:visible;text-overflow:clip;overflow-wrap:anywhere}
.kd .fdesk-kpi .s{font-size:13px;color:var(--ui-text-secondary);margin-top:2px}
.kd .kd-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
.kd .kd-kpis .v{font-size:18px}
@container fdesk (min-width: 640px){
.kd .kd-kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
}
.kd .fdesk-table{font-size:14px}
.kd .fdesk-table th{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-table td.why{color:var(--ui-text-secondary)}
.kd .fdesk-gate h3,.kd .fdesk-lockbox h3{font-size:13.5px;letter-spacing:0;text-transform:none}
.kd .fdesk-gate h3{color:var(--ui-text-secondary)}
.kd .fdesk-lockbox h3{color:var(--kd-down)}
.kd .fdesk-gate p,.kd .fdesk-facts,.kd .fdesk-setrow{font-size:14px}
.kd .fdesk-facts span{color:var(--ui-text-secondary)}
.kd .fdesk-src{font-size:13px;letter-spacing:0;text-transform:none;color:var(--ui-text-secondary)}
.kd .fdesk-badge{font-size:13px;letter-spacing:0;text-transform:none}
.kd .fdesk-badge.yes{color:var(--kd-up)}
.kd .fdesk-badge.no{color:var(--kd-down)}
.kd .fdesk-badge.open,.kd .fdesk-badge.rest{color:var(--kd-accent)}
.kd .fdesk-badge.part{color:var(--kd-amber)}
.kd .fdesk-badge.miss,.kd .fdesk-badge.closed{color:var(--ui-text-secondary)}
.kd .fdesk-not-pick{font-size:13px;letter-spacing:0;text-transform:none;color:var(--kd-amber)}
.kd .fdesk-form label,.kd .fdesk-rule-grid label,.kd .fdesk-static{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-form input,.kd .fdesk-form select,.kd .fdesk-rule-grid input,.kd .fdesk-rule-grid select,.kd .fdesk-search{font-size:15px;font-variant-numeric:tabular-nums}
.kd input::placeholder{color:var(--ui-text-secondary)}
.kd .fdesk-btn{font-size:13.5px;padding:7px 12px}
.kd .fdesk-btn.primary{color:var(--kd-accent)}
.kd .fdesk-btn.stub{color:var(--ui-text-secondary)}
.kd .fdesk-btn:disabled{color:var(--kd-down)}
.kd .fdesk-btn.primary:disabled{color:var(--ui-text-secondary)}
.kd .fdesk-chip{font-size:13px;color:var(--ui-text-secondary)}
.kd .fdesk-px .no,.kd .fdesk-row .meta,.kd .fdesk-status,.kd .fdesk-tabs button{font-size:13px}
.kd .fdesk-switch button{font-size:13px}
.kd .fdesk-switch button.on{color:var(--kd-up)}
.kd .fdesk-switch button.off{color:var(--kd-down)}
.kd-mcell{white-space:normal}
.kd-open-row{cursor:pointer}
.kd-open-row:hover td{background:var(--ui-row-hover-background)}
.kd-open-market{display:inline-flex;flex-direction:column;align-items:flex-start;gap:1px;border:0;background:transparent;padding:0;text-align:left;font-size:13px;color:var(--ui-cyan)}
.kd-open-market:hover .kd-mwords{text-decoration:underline}
.kd-live-missing{margin:8px 0;font-size:13.5px;font-weight:600;color:var(--ui-text-primary)}
.kd-mwords{display:block;font-weight:600;color:var(--ui-text-primary);overflow-wrap:anywhere}
.kd-mticker{display:block;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.kd-ticket .kd-tk-market{margin:0;font-size:16px;font-weight:650;color:var(--ui-text-primary)}
.kd-ticket .kd-tk-ticker{margin:2px 0 10px}
.kd-tk-sides{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px}
.kd-tk-side{display:flex;flex-direction:column;align-items:flex-start;gap:2px;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:8px 12px;color:var(--ui-text-primary);text-align:left;min-width:0}
.kd-tk-side .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-tk-side .v{font-size:22px;font-weight:650}
.kd-tk-side[aria-pressed=true]{border-color:color-mix(in srgb,var(--ui-cyan) 60%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 40%,transparent)}
.kd-tk-fields{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.kd-tk-fields label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--ui-text-secondary)}
.kd-tk-fields input{font-size:15px;font-variant-numeric:tabular-nums;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:6px 8px;color:var(--ui-text-primary);min-width:0}
.kd-money{margin:10px 0;padding:8px 12px;background:var(--ui-bg-elevated);border-radius:10px;font-size:14.5px;font-variant-numeric:tabular-nums}
.kd-money p{margin:2px 0}
.kd-ticket .kd-add{width:100%;font-size:15px;padding:9px 12px}
.kd-write-error{margin:6px 0 0}
.kd-tk-pos-title,.kd-even h3,.kd-last5 h3{margin:14px 0 6px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-position p{margin:2px 0;font-size:14px}
.kd-position-rows{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:6px}
.kd-position-rows li{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;font-size:14px}
.kd-close{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px}
.kd-row-error{font-size:13px}
.kd-book-market{margin:0 0 8px}
.kd-book-note{margin:8px 0;font-size:14px;color:var(--kd-amber)}
.kd-book-set{margin:6px 0 0;min-height:1em;font-size:13.5px;color:var(--kd-accent)}
.kd-nofresh{grid-column:span 2;font-size:14px;font-weight:600;color:var(--kd-amber)}
.kd-result{grid-column:span 2}
.kd-list-say{margin:4px 0}
.kd-mark-key{margin:6px 0 0}
.kd-book-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin:12px 0 6px}
.kd-book-tabs{display:flex;flex-wrap:wrap;gap:2px}
.kd-book-tabs button{border:0;background:transparent;border-radius:8px;padding:6px 10px;font-size:14px;color:var(--ui-text-secondary)}
.kd-book-tabs button[aria-selected=true]{color:var(--ui-text-primary);font-weight:650;box-shadow:inset 0 -2px 0 var(--ui-cyan)}
.kd-count{font-size:13px;color:var(--ui-text-secondary)}
.kd-totals{margin:8px 0 0;font-size:14px}
.kd-about{margin-top:12px}
.kd-about summary{font-size:14px;color:var(--ui-text-secondary);cursor:pointer}
.kd-review-name{margin:0 0 8px;font-size:15px;font-weight:650}
.kd-facts{margin:0;display:grid;gap:6px}
.kd-facts div{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 8px}
.kd-facts dt{font-size:13px;color:var(--ui-text-secondary)}
.kd-facts dd{margin:0;font-size:14.5px;font-weight:600}
.kd-even p{margin:4px 0;font-size:14px}
.kd-last5-list{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.kd-last5-list li{background:var(--ui-bg-elevated);border-radius:8px;padding:4px 8px;font-size:13.5px}
.kd-series{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.kd-event{display:flex;align-items:center;gap:8px;margin-bottom:10px;font-size:13px;color:var(--ui-text-secondary)}
.kd-event select{flex:1;min-width:0;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:5px 8px;font-size:14px;color:var(--ui-text-primary)}
.kd-mhead{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:8px 16px}
.kd-mname{min-width:0;flex:1 1 14rem}
.kd-mtitle{font-size:16px;font-weight:650}
.kd-msub{font-size:14px;color:var(--ui-text-secondary);margin-top:2px}
.kd-mtick{font-size:13px;color:var(--ui-text-secondary);margin-top:2px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.kd-beat{text-align:right;flex:0 0 auto}
.kd-beat .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-beat .l b{color:var(--ui-text-primary);font-size:14px}
.kd-beat .spot{font-size:24px;font-weight:650;margin-top:1px;border-radius:4px}
.kd-beat .diff{font-size:14px;font-weight:600}
.kd-quotes{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:10px 0 8px}
.kd-qbtn{display:flex;flex-direction:column;align-items:flex-start;text-align:left;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:8px 12px;color:var(--ui-text-primary);min-width:0}
.kd-qbtn[aria-pressed=true]{border-color:color-mix(in srgb,var(--ui-cyan) 60%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 40%,transparent)}
.kd-qbtn .l{font-size:13px;color:var(--ui-text-secondary)}
.kd-qbtn .v{font-size:26px;font-weight:650;border-radius:4px}
.kd-qbtn.yes .v{color:var(--kd-accent)}
.kd-qbtn .s{font-size:13px;color:var(--ui-text-secondary)}
.kd-chartbox{margin:4px 0 10px}
.kd-chart{background:var(--ui-bg-elevated);border-radius:10px;overflow:hidden}
.kd-chart svg{display:block;max-width:100%;height:auto}
.kd-chart-empty{padding:24px 12px;background:var(--ui-bg-elevated);border-radius:10px;margin:0}
.kd-dot{animation:kd-pulse 2s ease-in-out infinite}
.kd-ranges{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:6px}
.kd-ranges button{border:0;background:transparent;border-radius:6px;padding:4px 10px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-ranges button[aria-pressed=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-ranges .note{margin-left:auto;font-size:13px;color:var(--ui-text-secondary)}
.kd-list-head{display:grid;grid-template-columns:minmax(0,1fr) 5.5rem 5.5rem;gap:8px;padding:6px 10px 4px;font-size:13px;color:var(--ui-text-secondary)}
.kd-list-head span:not(:first-child){text-align:right}
.kd .fdesk-row.kd-strike{grid-template-columns:minmax(0,1fr) 5.5rem 5.5rem;gap:2px 8px;align-items:center;margin-bottom:2px;padding:7px 10px;color:var(--ui-text-primary)}
.kd .fdesk-row.kd-strike .title{font-size:14.5px;font-weight:600;display:block}
.kd .fdesk-row.kd-strike .meta{font-size:13px;color:var(--ui-text-secondary);display:block;margin-top:1px}
.kd .fdesk-row.kd-strike.on{box-shadow:inset 3px 0 0 var(--ui-cyan),inset 0 0 0 1px color-mix(in srgb,var(--ui-cyan) 45%,transparent)}
.kd-sname{min-width:0}
.kd-px{text-align:right;font-size:15.5px;font-weight:650;white-space:nowrap;border-radius:4px}
.kd-more{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-top:6px}
.kd-more .fdesk-fine{margin:0}
.kd-settled h3{font-size:14.5px;font-weight:650;margin:16px 0 6px}
.kd-side{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:8px}
.kd-side button{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:6px 8px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-side button[aria-pressed=true]{color:var(--ui-text-primary);background:color-mix(in srgb,var(--ui-cyan) 14%,transparent);border-color:color-mix(in srgb,var(--ui-cyan) 55%,transparent)}
.kd-lad-head,.kd-lev{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;padding:0 8px}
.kd-lad-head{font-size:13px;color:var(--ui-text-secondary);padding-bottom:4px}
.kd-lad-head span:not(:first-child),.kd-lev span:nth-child(n+3){text-align:right}
.kd-asks{display:flex;flex-direction:column-reverse}
.kd-bids{display:flex;flex-direction:column}
.kd-lev{position:relative;width:100%;min-height:27px;align-items:center;border:0;background:transparent;border-radius:4px;font-size:14.5px;text-align:left;color:var(--ui-text-primary)}
.kd-lev:hover{background:var(--ui-row-hover-background)}
.kd-lev:disabled{cursor:default}
.kd-lev span{position:relative;z-index:1}
.kd-lev .bar{position:absolute;top:2px;bottom:2px;right:0;border-radius:3px;z-index:0}
.kd-lev.ask .bar{background:color-mix(in srgb,var(--ui-red) 17%,transparent)}
.kd-lev.bid .bar{background:color-mix(in srgb,var(--ui-green) 17%,transparent)}
.kd-lev.ask span:nth-child(2){color:var(--kd-down);font-weight:650}
.kd-lev.bid span:nth-child(2){color:var(--kd-up);font-weight:650}
.kd-spread{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 8px;margin:4px 0;padding:5px 8px;background:var(--ui-bg-elevated);border-radius:6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-spread b{color:var(--ui-text-primary);font-size:14px}
@container fdesk (max-width: 719px){
.kd-asks .kd-lev:nth-child(n+6),.kd-bids .kd-lev:nth-child(n+6){display:none}
}
.kd-mtitle-row{display:flex;align-items:center;gap:6px}
.kd-pinbox{display:inline-flex;flex-wrap:wrap;align-items:center;gap:4px;vertical-align:middle}
.kd-pin{border:1px solid transparent;background:transparent;border-radius:6px;min-width:30px;height:30px;padding:0 6px;font-size:16px;line-height:1;color:var(--ui-text-secondary)}
.kd-pin:hover{background:var(--ui-control-hover-background);color:var(--ui-text-primary)}
.kd-pin.on{color:var(--kd-amber)}
.kd-pin-error{font-size:13px}
.kd-strike-wrap{display:flex;align-items:center;gap:4px;margin-bottom:2px}
.kd-strike-wrap > .kd-strike{flex:1;min-width:0;margin-bottom:0}
.kd-list-head{padding-right:44px}
.kd-kalshi-search{margin:0 0 10px}
.kd-search-say,.kd-search-note{margin:6px 0 0}
.kd-search-error{margin:6px 0 0;font-size:14px}
.kd-found-list{list-style:none;margin:6px 0 0;padding:0;display:grid;gap:2px;max-height:360px;overflow:auto}
.kd-found{display:flex;align-items:center;gap:4px}
.kd-found-open{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:2px 8px;border:0;background:transparent;border-radius:8px;padding:6px 8px;text-align:left;color:var(--ui-text-primary)}
.kd-found-open:hover{background:var(--ui-row-hover-background)}
.kd-found-open .title{display:block;font-size:14.5px;font-weight:600;overflow-wrap:anywhere}
.kd-found-open .meta{display:block;font-size:13px;color:var(--ui-text-secondary);overflow-wrap:anywhere}
.kd-found-px{font-size:14px;font-weight:650;white-space:nowrap}
.kd-tk-actions{margin:0 0 10px}
.kd-tk-action{display:inline-flex}
.kd-sell-off,.kd-sell-room{margin:4px 0 0}
.kd-oversold{font-size:14px}
.kd-pf-mode{margin:0 0 8px;font-size:13.5px;color:var(--ui-text-secondary)}
.kd-pf-label{font-size:15px;font-weight:650;color:var(--ui-text-primary)}
.kd .kd-pf-summary{grid-template-columns:repeat(2,minmax(0,1fr))}
@container fdesk (min-width: 640px){
.kd .kd-pf-summary{grid-template-columns:repeat(3,minmax(0,1fr))}
}
.kd-pf-note{margin:6px 0 0}
.kd-pf-filter{margin:0 0 8px;width:100%}
.kd-pf-acts{white-space:nowrap}
.kd-pf-acts > *{margin-right:4px}
.kd-order-groups{display:grid;gap:12px}
.kd-order-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:0 0 4px}
.kd-order-what b{display:block;font-size:14px}
.kd-order-note{display:block;color:var(--kd-amber)}
.kd-edit{width:5.5rem;font-size:14.5px;background:var(--ui-bg-elevated);border:1px solid var(--ui-stroke-secondary);border-radius:6px;padding:4px 6px;color:var(--ui-text-primary)}
.kd-save{padding:4px 10px}
.kd-cancel{color:var(--kd-down)}
.kd-cancel-all{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px}
.kd-confirm{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:14px;color:var(--ui-text-primary)}
.kd-rail-title{margin:0 0 6px;font-size:14px;font-weight:650;color:var(--ui-text-secondary)}
.kd-rail-title:not(:first-child){margin-top:14px}
.kd-rail-list{list-style:none;margin:0;padding:0;display:grid;gap:2px}
.kd-rail-row{display:flex;align-items:center;gap:4px}
.kd-rail-open{flex:1;min-width:0;display:flex;flex-direction:column;align-items:flex-start;gap:1px;border:0;background:transparent;border-radius:8px;padding:6px 8px;text-align:left;color:var(--ui-text-primary)}
.kd-rail-open:hover{background:var(--ui-row-hover-background)}
.kd-rail-name{font-size:14px;font-weight:600;overflow-wrap:anywhere}
.kd-rail-meta{font-size:13px;color:var(--ui-text-secondary)}
.kd-rail-move{font-size:13px;font-weight:600;color:var(--ui-text-secondary)}
.kd-rail-move.up{color:var(--kd-up)}
.kd-rail-move.down{color:var(--kd-down)}
.kd-rail-empty,.kd-rail-fine{margin:4px 0 0}
@keyframes kd-up-0{from{background:color-mix(in srgb,var(--ui-green) 38%,transparent)}to{background:transparent}}
@keyframes kd-up-1{from{background:color-mix(in srgb,var(--ui-green) 38%,transparent)}to{background:transparent}}
@keyframes kd-down-0{from{background:color-mix(in srgb,var(--ui-red) 38%,transparent)}to{background:transparent}}
@keyframes kd-down-1{from{background:color-mix(in srgb,var(--ui-red) 38%,transparent)}to{background:transparent}}
.kd-fx-up-0{animation:kd-up-0 .9s ease-out}
.kd-fx-up-1{animation:kd-up-1 .9s ease-out}
.kd-fx-down-0{animation:kd-down-0 .9s ease-out}
.kd-fx-down-1{animation:kd-down-1 .9s ease-out}
@media (prefers-reduced-motion: reduce){
.kd-live.fresh .dot,.kd-dot{animation:none}
}
.kd-acct{display:flex;flex-direction:column;gap:10px;min-width:0;overflow-wrap:anywhere}
.kd-acct h4{margin:0 0 6px;font-size:14.5px;font-weight:650;color:var(--ui-text-primary)}
.kd-acct-steps{margin:0;padding-left:1.4em;display:flex;flex-direction:column;gap:14px}
.kd-acct-step{min-width:0}
.kd-acct-row,.kd-acct-envs,.kd-acct-confirm{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.kd-acct-confirm p{flex-basis:100%;margin:0;font-size:14px}
.kd .kd-acct-btn,.kd-acct-env,.kd-acct-link{min-height:44px;min-width:44px;box-sizing:border-box;font-size:14px}
.kd-acct-env{border:1px solid var(--ui-stroke-secondary);background:transparent;border-radius:8px;padding:6px 14px;color:var(--ui-text-secondary)}
.kd-acct-env[aria-checked=true]{background:color-mix(in srgb,var(--ui-cyan) 16%,transparent);color:var(--ui-text-primary);font-weight:650}
.kd-acct-link{display:inline-flex;align-items:center;color:var(--kd-accent);text-decoration:underline}
.kd-acct-label{font-size:13.5px;color:var(--ui-text-secondary)}
.kd-acct-input{min-height:44px;box-sizing:border-box;max-width:100%;flex:1 1 12rem;font-size:15px;padding:6px 10px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:transparent;color:var(--ui-text-primary)}
.kd-acct-money{flex:0 1 7rem}
.kd-acct-pem{display:block;width:100%;box-sizing:border-box;margin:4px 0 8px;font-size:13.5px;line-height:1.4;font-family:ui-monospace,Consolas,monospace;padding:8px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:transparent;color:var(--ui-text-primary);resize:vertical}
.kd-acct-fp{font-family:ui-monospace,Consolas,monospace;font-size:13.5px;word-break:break-all}
.kd-acct-paste{margin:8px 0 4px;font-size:14px;color:var(--ui-text-primary)}
.kd-acct-ok{margin:0;color:var(--kd-up);font-size:14px}
.kd-acct-said{margin:0;color:var(--kd-amber);font-size:14px}
.kd-acct-send{margin:0;font-size:14px;color:var(--ui-text-secondary)}
.kd-acct-danger{color:var(--kd-down)}
.kd textarea:focus-visible,.kd a:focus-visible{outline:2px solid var(--ui-cyan);outline-offset:1px}
`

// ---- contest-css.mjs ----
// The Contest widget's stylesheet. Its own module so build.mjs can raise its sizes on the phone with the desk's.
const CONTEST_CSS = `
.kd-cup{container-type:inline-size;font-size:14px}
.kd-cup h3{margin:12px 0 6px;font-size:14px;font-weight:650}
.kd-cup p{margin:6px 0}
.kd-cup .kd-cup-fine{font-size:13px;color:var(--ui-text-secondary)}
.kd-cup .kd-cup-red{color:var(--kd-down)}
.kd-cup .kd-cup-amber{color:var(--kd-amber)}
.kd-cup .kd-cup-ok{color:var(--kd-up)}
.kd-cup .kd-cup-dim{opacity:.55}
.kd-cup-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px}
.kd-cup-clock{font-size:16px;font-weight:650;font-variant-numeric:tabular-nums}
.kd-cup-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:8px 0}
.kd-cup-tabs{display:flex;flex-wrap:wrap;gap:2px;margin:10px 0 6px}
.kd-cup-tabs button{border:0;background:transparent;border-radius:8px;padding:6px 10px;font-size:14px;color:var(--ui-text-secondary)}
.kd-cup-tabs button[aria-selected=true]{color:var(--ui-text-primary);font-weight:650;box-shadow:inset 0 -2px 0 var(--ui-cyan)}
.kd-cup-wrap{overflow-x:auto}
.kd-cup-table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
.kd-cup-table th,.kd-cup-table td{padding:5px 8px;text-align:left;vertical-align:top;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-table th{font-size:13px;font-weight:500;color:var(--ui-text-secondary)}
.kd-cup-table th button{border:0;background:transparent;padding:0;font-size:13px;color:inherit;text-align:left}
.kd-cup-table th[aria-sort=ascending] button,.kd-cup-table th[aria-sort=descending] button{color:var(--ui-text-primary);font-weight:650}
.kd-cup-table tr.mine{background:var(--ui-bg-card)}
.kd-cup-table tr.comparison td{border-top:1px dashed var(--ui-stroke-secondary)}
.kd-cup-tag{display:inline-block;margin-left:6px;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-tag.mine{color:var(--kd-accent)}
.kd-cup-name{border:0;background:transparent;padding:0;font-size:14px;font-weight:600;color:var(--kd-accent);text-align:left;text-decoration:underline}
.kd-cup-live{min-width:12em;font-size:13px}
.kd-cup-facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:4px 16px;margin:6px 0}
.kd-cup-facts div{display:flex;justify-content:space-between;gap:8px;border-bottom:1px solid var(--ui-stroke-secondary);padding:3px 0}
.kd-cup-facts dt{font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-facts dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.kd-cup-summary{font-weight:550}
.kd-cup-short{display:inline-block;margin-left:8px;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-group ul{margin:4px 0 10px;padding:0;list-style:none}
.kd-cup-group li{margin:0;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-row{display:block;width:100%;border:0;background:transparent;padding:5px 2px;font-size:14px;color:inherit;text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kd-cup-row::before{content:"\\25B8";display:inline-block;width:1em;color:var(--ui-text-secondary)}
.kd-cup-row[aria-expanded=true]::before{content:"\\25BE"}
.kd-cup-row .kd-cup-pname{font-weight:600}
.kd-cup-says{margin:0 0 6px 1em;font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-confirm{margin:8px 0;padding:10px 12px;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:var(--ui-bg-card)}
.kd-cup-events{max-height:260px;overflow:auto;margin:4px 0;padding-left:18px;font-size:13px}
@container (max-width:640px){
.kd-cup-table thead tr{display:flex;flex-wrap:wrap;gap:4px 10px}
.kd-cup-table thead th{border:0;padding:2px 0}
.kd-cup-table tbody tr{display:grid;grid-template-columns:1fr 1fr;gap:2px 10px;padding:6px 0;border-bottom:1px solid var(--ui-stroke-secondary)}
.kd-cup-table tbody td{border:0;padding:1px 0}
.kd-cup-table tbody td[data-label]::before{content:attr(data-label) ": ";font-size:13px;color:var(--ui-text-secondary)}
.kd-cup-table tbody td.wide{grid-column:1 / -1}
}
`

// ---- cup.mjs ----
// The Kalshi Cup's data for the Contest widget, and the plain words it shows. React-free. The source reads the
// backend's /cup* routes through the desk's REST door only while a Contest widget is mounted and the desk is on
// screen: one 1 s timer counts the clock down, reads /cup/now every 2 s, and reads /cup when the runner wrote new
// standings, when the status changed, and every 30 s. The routes only read files the runner wrote, so no read here
// waits on a calculation.

const CUP_TICK_MS = 1000
const CUP_NOW_MS = 2000
const CUP_BOARD_MS = 30000
const CUP_TOP = 10
const CUP_SOURCES = new WeakMap()
const CUP_SAID = {
  start: 'Start sent. The contest runner picks it up within 2 seconds.',
  pause: 'Pause sent. The contest runner applies it within 2 seconds.',
  resume: 'Resume sent. The contest runner applies it within 2 seconds.',
}

// The desk's store carries no backend door, so the plugin binds one Cup source to it and the widget finds it here.
function bindCup(store, cup) {
  CUP_SOURCES.set(store, cup)
  return cup
}

function cupOf(store) {
  return CUP_SOURCES.get(store) || null
}

function createCup({ rest, visible, schedule, clear, now = () => Date.now() }) {
  let state = {
    clock: now(),
    now: null, nowAt: null, nowSkew: 0, nowError: null,
    board: null, boardAt: null, boardError: null,
    rules: null, rulesError: null,
    players: {}, windows: {},
    post: null,
  }
  const listeners = new Set()
  let users = 0
  let disposed = false
  let nowAsk = 0
  let boardAsk = 0
  let rulesAsk = 0
  let nowBusy = false
  let boardBusy = false
  let lastNowAsk = null
  let lastBoardAsk = null
  let lastRulesAsk = null

  function set(patch) {
    if (disposed) return
    state = { ...state, ...patch }
    for (const fn of listeners) fn(state)
  }

  const active = () => !disposed && users > 0 && visible()

  async function readNow() {
    const ask = ++nowAsk
    nowBusy = true
    lastNowAsk = now()
    try {
      const body = await rest('/cup/now')
      if (ask !== nowAsk || disposed) return
      const at = now()
      const skew = body && Number.isFinite(body.ts_ms) && Number.isFinite(body.age_ms) ? body.ts_ms + body.age_ms - at : 0
      set({ now: body, nowAt: at, nowSkew: skew, nowError: null })
      const board = state.board
      const stamp = body && body.standings ? body.standings.ts_ms : null
      if (board && !boardBusy && ((stamp != null && stamp !== board.standings_ts_ms) || body.status !== board.cup.status || body.paused !== board.cup.paused)) readBoard()
    } catch (error) {
      if (ask === nowAsk) set({ nowError: restReason(error) })
    } finally {
      if (ask === nowAsk) nowBusy = false
    }
  }

  async function readBoard() {
    const ask = ++boardAsk
    boardBusy = true
    lastBoardAsk = now()
    try {
      const body = await rest('/cup')
      if (ask !== boardAsk || disposed) return
      set({ board: body, boardAt: now(), boardError: null })
    } catch (error) {
      if (ask === boardAsk) set({ boardError: restReason(error) })
    } finally {
      if (ask === boardAsk) boardBusy = false
    }
  }

  async function readRules() {
    const ask = ++rulesAsk
    lastRulesAsk = now()
    try {
      const body = await rest('/cup/rules')
      if (ask !== rulesAsk || disposed) return
      set({ rules: body, rulesError: null })
    } catch (error) {
      if (ask === rulesAsk) set({ rulesError: restReason(error) })
    }
  }

  // a read still in flight is not asked again on the next second; it is asked again once it answers
  function tick() {
    if (disposed) return
    const at = now()
    set({ clock: at })
    if (!nowBusy && (lastNowAsk == null || at - lastNowAsk >= CUP_NOW_MS)) readNow()
    if (!boardBusy && (lastBoardAsk == null || at - lastBoardAsk >= CUP_BOARD_MS)) readBoard()
    if (!state.rules && (lastRulesAsk == null || at - lastRulesAsk >= CUP_BOARD_MS)) readRules()
  }

  const poll = startPolling({ visible: active, refresh: tick, schedule, clear, interval: () => CUP_TICK_MS })

  function follow() {
    if (active()) poll.arm()
    else poll.stop()
  }

  async function send(command) {
    if (disposed || (state.post && state.post.busy)) return
    set({ post: { command, busy: true, said: null, error: null } })
    try {
      await rest(`/cup/${command}`, command === 'start' ? { method: 'POST', body: { confirm: true } } : { method: 'POST' })
    } catch (error) {
      set({ post: { command, busy: false, said: null, error: restReason(error) } })
      return
    }
    set({ post: { command, busy: false, said: CUP_SAID[command], error: null } })
    readNow()
    readBoard()
  }

  async function readDetail(kind, id) {
    const path = kind === 'players' ? `/cup/strategy?id=${encodeURIComponent(id)}` : `/cup/window?id=${encodeURIComponent(id)}`
    const before = state[kind][id] || {}
    set({ [kind]: { ...state[kind], [id]: { ...before, loading: true, error: null } } })
    try {
      const body = await rest(path)
      set({ [kind]: { ...state[kind], [id]: { body, at: now(), loading: false, error: null } } })
    } catch (error) {
      set({ [kind]: { ...state[kind], [id]: { ...(state[kind][id] || {}), loading: false, error: restReason(error) } } })
    }
  }

  return {
    get state() { return state },
    subscribe(fn) {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    // A mounted Contest widget counts itself in; the timer runs while one is mounted and the desk is on screen.
    use() {
      users += 1
      follow()
      return () => {
        users -= 1
        follow()
      }
    },
    follow,
    get armed() { return poll.armed },
    dispose() {
      poll.stop()
      disposed = true
      listeners.clear()
    },
    retry() {
      if (!state.board) set({ boardError: null })
      readNow()
      readBoard()
      if (!state.rules) readRules()
    },
    start: () => send('start'),
    pause: () => send('pause'),
    resume: () => send('resume'),
    openPlayer: id => readDetail('players', id),
    openWindow: id => readDetail('windows', id),
  }
}

// ---- words ---------------------------------------------------------------------------------------------------

// Centicents (a hundredth of a cent) to whole cents, half away from zero, for the desk's dollar words.
function cupCents(cc) {
  if (cc == null || !Number.isFinite(Number(cc))) return null
  const value = Number(cc)
  return Math.sign(value) * Math.round(Math.abs(value) / 100)
}

function cupMoney(cc) {
  return dollars(cupCents(cc))
}

function cupSigned(cc) {
  const cents = cupCents(cc)
  return cents === 0 ? '$0.00' : signed(cents)
}

// A contract price as Kalshi writes it ('0.4100') in cents: 41¢, or 41.5¢ for a tenth of a cent.
function cupPrice(text) {
  if (text == null || text === '') return '—'
  const cents = Math.round(Number(text) * 1000) / 10
  return Number.isFinite(cents) ? `${cents}¢` : '—'
}

function cupCountdown(ms) {
  const whole = Math.max(0, Math.floor(ms / 1000))
  const hours = Math.floor(whole / 3600)
  const minutes = Math.floor((whole % 3600) / 60)
  const seconds = String(whole % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${String(minutes).padStart(2, '0')}:${seconds}`
}

// A moment in this computer's own time zone: "3:03 PM", with seconds only when they are not :00.
function cupClock(ms) {
  const date = new Date(ms)
  const options = { hour: 'numeric', minute: '2-digit' }
  if (date.getSeconds()) options.second = '2-digit'
  return date.toLocaleTimeString('en-US', options)
}

function cupFamily(family) {
  return family === 'hourly' ? 'hourly' : '15-minute'
}

function cupAge(ms) {
  const seconds = Math.max(0, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds} s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`
  return `${Math.floor(seconds / 3600)} h`
}

// A window as a person names it: "15-minute window, 3:00 PM to 3:15 PM".
function windowWords(window) {
  return `${cupFamily(window.family)} window, ${cupClock(window.opens_ms)} to ${cupClock(window.closes_ms)}`
}

// The rules before a start, in the three groups the contest compares: the owner's double-down group (its primary
// first), the other strategies, and the luck controls.
function ruleGroups(rules) {
  if (!rules || !Array.isArray(rules.rules)) return []
  const group = rules.primary_group || []
  const mine = rules.rules.filter(rule => rule.id === rules.primary || group.includes(rule.id))
    .sort((a, b) => (b.id === rules.primary) - (a.id === rules.primary))
  return [
    { id: 'mine', title: 'Your double-down strategy', rules: mine },
    { id: 'others', title: 'Other strategies', rules: rules.rules.filter(rule => !rule.control && !mine.includes(rule)) },
    { id: 'luck', title: 'Luck (controls)', rules: rules.rules.filter(rule => rule.control && !mine.includes(rule)) },
  ]
}

// `{ rule id: short label }` from /cup/rules, for the one-line player rows; empty before the rules are read.
function shortLabels(rules) {
  const out = {}
  for (const rule of rules && Array.isArray(rules.rules) ? rules.rules : []) if (rule && rule.short) out[rule.id] = rule.short
  return out
}

// A player's plain name from its rule id: the owner's own prefix dropped, words spaced, a lone letter capitalised.
function playerName(id, owner) {
  const words = String(id || '').split('-').filter(Boolean)
  if (words.length > 1 && owner && words[0] === String(owner).toLowerCase()) words.shift()
  const text = words.map(word => (word.length === 1 ? word.toUpperCase() : word)).join(' ')
  return text ? text[0].toUpperCase() + text.slice(1) : String(id)
}

// What a player is doing in one open window, from its now.json row.
function cupLiveWords(row) {
  const gap = row.gap ? ' (the runner was down for part of this window)' : ''
  if (row.state === 'holding') {
    const mark = row.pnl_at_bid_cc == null ? 'no bid to mark it' : cupSigned(row.pnl_at_bid_cc)
    return `holding ${row.contracts} ${String(row.side).toUpperCase()} at ${cupPrice(row.entry_price)} (${mark})${gap}`
  }
  if (row.state === 'skipped') return `skipped: ${row.why || 'no reason logged'}${gap}`
  if (row.state === 'waiting') {
    const bet = row.next_bet ? ` (bet ${row.next_bet})` : ''
    if (row.waiting_for === 'm15_call') return `waiting for the 15-minute call${bet}${gap}`
    if (row.waiting_for === 'fill') return `decided; it fills on the next second${gap}`
    if (row.waiting_for === 'rebuy') return `sold at its target; may buy back${gap}`
    if (row.waiting_for === 'scan') return `watching for its price until ${cupClock(row.entry_ms)}${bet}${gap}`
    return `waiting: decides at ${cupClock(row.entry_ms)}${bet}${gap}`
  }
  if (row.why === 'traded and flat') return `traded and flat (${cupSigned(row.pnl_at_bid_cc)})${gap}`
  return `done: no trade this window${gap}`
}

// Each open window with its number in the count of 100: scored windows first, then the closed ones still being
// scored, then the open ones by close.
function openWindows(now) {
  if (!now || !Array.isArray(now.windows)) return []
  const open = now.windows.slice().sort((a, b) => a.closes_ms - b.closes_ms)
  const scoring = Math.max(0, (now.in_flight || 0) - open.length)
  return open.map((window, index) => ({ ...window, number: Math.min(now.target || Infinity, (now.scored || 0) + scoring + index + 1) }))
}

// The live words and money per player across every open window.
function livePlayers(now) {
  const players = {}
  for (const window of openWindows(now)) {
    for (const row of window.strategies || []) {
      const entry = players[row.id] || { lines: [], atRisk: 0, rank: 9 }
      entry.lines.push({ family: window.family, words: cupLiveWords(row) })
      entry.atRisk += Number(row.at_risk_cc || 0)
      entry.rank = Math.min(entry.rank, { holding: 0, waiting: 1, skipped: 2, done: 3 }[row.state] ?? 4)
      players[row.id] = entry
    }
  }
  return players
}

function liveText(entry) {
  if (!entry) return 'not playing this window'
  if (entry.lines.length === 1) return entry.lines[0].words
  return entry.lines.map(line => `${line.family === 'hourly' ? 'hour' : '15 min'}: ${line.words}`).join('; ')
}

// How the runner is, in sentences: red ones stop trading, amber ones warn, and one plain line when all is well.
function healthLines(cup) {
  const { now, nowError, board, clock, nowSkew } = cup
  const lines = []
  const started = board && board.cup && board.cup.status !== 'not started'
  if (!now) {
    if (nowError) lines.push({ level: started ? 'red' : 'amber', text: nowError })
    return lines
  }
  // before a contest is started /cup/now says so and has no report to age
  if (now.ts_ms == null) return lines
  const age = Math.max(0, Math.round((clock + nowSkew - now.ts_ms) / 1000))
  if (now.stale || age > 10) lines.push({ level: 'red', text: `The contest runner has not reported for ${age} s; the numbers are not moving.` })
  if (board && board.runner && board.runner.state === 'no runner' && started) lines.push({ level: 'red', text: 'No contest runner is running on this machine; no window is being played.' })
  for (const problem of now.problems || []) {
    if (problem.code === 'start_refused' && started) continue
    lines.push({ level: problem.level === 'red' ? 'red' : 'amber', text: problem.text })
  }
  const playing = now.status === 'running' && Array.isArray(now.windows) && now.windows.length
  if (playing && now.feed) {
    const quotes = now.feed.quotes
    if (!now.feed.book || now.feed.book.ok === false) lines.push({ level: 'red', text: 'Not trading: the price feed has no order books yet.' })
    if (!quotes || quotes.ok === false) lines.push({ level: 'red', text: `Not trading: Kalshi prices are not arriving${quotes && quotes.note ? ` (${quotes.note})` : ''}.` })
    if (now.feed.spot && now.feed.spot.ok === false) lines.push({ level: 'red', text: 'Not trading: the Bitcoin price is not arriving.' })
  }
  if (now.standings && now.standings.error) lines.push({ level: 'red', text: now.standings.error })
  if (!lines.length && started) lines.push({ level: 'ok', text: `Runner healthy: prices from the order book, reported ${age} s ago.` })
  return lines
}

// ---- the leaderboard --------------------------------------------------------------------------------------------

const STANDING_ORDER = { leading: 0, ahead: 1, no_better_than_luck: 2, unmeasured: 3, behind: 4, luck: 5, did_not_trade: 6 }

const CUP_COLUMNS = [
  { key: 'rank', label: 'Rank', first: 'asc', value: row => (row.rank == null ? Infinity : row.rank) },
  { key: 'player', label: 'Player', first: 'asc', value: row => row.name.toLowerCase() },
  { key: 'net', label: 'Net $', first: 'desc', value: row => row.net_cc },
  { key: 'trades', label: 'Windows traded', first: 'desc', value: row => row.trades },
  { key: 'record', label: 'Wins–losses', first: 'desc', value: row => row.wins * 1000 - row.losses },
  { key: 'risk', label: 'At risk now', first: 'desc', value: row => row.atRisk },
  { key: 'stake', label: 'Biggest stake', first: 'desc', value: row => row.peak_stake || 0 },
  { key: 'run', label: 'Longest losing run', first: 'desc', value: row => row.longest_losing_run || 0 },
  { key: 'status', label: 'Status', first: 'asc', value: row => STANDING_ORDER[row.standing] ?? 9 },
  { key: 'live', label: 'This window', first: 'asc', value: row => row.liveRank },
]

function groupOf(row, primary, group) {
  if (row.id === primary) return 'Your strategy'
  if (group.includes(row.id)) return 'Your double-down'
  if (row.control) return 'Luck'
  return 'Other'
}

// The rows the table shows: the owner's primary player pinned first whatever its rank, then the rest by the chosen
// column, the top CUP_TOP unless all are asked for, and the best luck control always (marked when it is only there
// for comparison).
function leaderRows(rows, { primary = null, group = [], live = {}, sort = { key: 'net', dir: 'desc' }, all = false } = {}) {
  const column = CUP_COLUMNS.find(item => item.key === sort.key) || CUP_COLUMNS[2]
  const made = rows.map(row => {
    const entry = live[row.id]
    return { ...row, name: playerName(row.id, row.owner), tag: groupOf(row, primary, group), atRisk: entry ? entry.atRisk : 0, liveRank: entry ? entry.rank : 9, live: liveText(entry) }
  })
  const pinned = made.filter(row => row.id === primary)
  const rest = made.filter(row => row.id !== primary)
  const sign = sort.dir === 'asc' ? 1 : -1
  rest.sort((a, b) => {
    const x = column.value(a)
    const y = column.value(b)
    if (x < y) return -sign
    if (x > y) return sign
    return (a.rank ?? Infinity) - (b.rank ?? Infinity) || a.id.localeCompare(b.id)
  })
  const top = all ? rest : rest.slice(0, CUP_TOP)
  const luck = rest.find(row => row.best_luck)
  const extra = luck && !top.includes(luck) ? [{ ...luck, comparison: true }] : []
  return { rows: [...pinned, ...top, ...extra], hidden: rest.length - top.length, total: made.length }
}

// ---- the finished contest in one paragraph ------------------------------------------------------------------------

function perContract(cc) {
  return `${(Math.abs(Number(cc)) / 100).toFixed(2)}¢`
}

// Who won and by how much, whether the standings' own luck test backs it, and how the owner's players did. It says
// no more than the rows and the verdict support.
function finishedSummary(board) {
  const rows = (board && board.tables && board.tables.combined) || []
  const verdict = (board && board.verdict) || {}
  const cup = (board && board.cup) || {}
  const group = cup.primary_group || []
  const name = row => playerName(row.id, row.owner)
  const players = rows.filter(row => !row.control && row.trades)
  const luck = rows.find(row => row.best_luck) || null
  const parts = []
  if (!players.length) {
    parts.push('No strategy traded, so there is no winner.')
  } else {
    const top = players.slice().sort((a, b) => (b.net_per_contract_cc ?? -Infinity) - (a.net_per_contract_cc ?? -Infinity))[0]
    const leader = verdict.state === 'leader' ? rows.find(row => row.id === verdict.leader) : null
    if (leader) {
      const lead = luck ? leader.net_per_contract_cc - luck.net_per_contract_cc : null
      parts.push(`${name(leader)} won with ${cupSigned(leader.net_cc)} over ${cup.scored} windows${lead != null ? `, ${perContract(lead)} a contract per window more than the best luck control, ${name(luck)} (${cupSigned(luck.net_cc)})` : ''}. The standings' luck test says this lead is real: ${verdict.text}.`)
    } else if (!luck || (top.net_per_contract_cc ?? -Infinity) > (luck.net_per_contract_cc ?? -Infinity)) {
      parts.push(`${name(top)} finished first with ${cupSigned(top.net_cc)}${luck ? `, ${perContract(top.net_per_contract_cc - luck.net_per_contract_cc)} a contract per window ahead of the best luck control, ${name(luck)} (${cupSigned(luck.net_cc)})` : ''}. That is not proven: the standings' luck test does not clear it (${verdict.text || 'no verdict'}), so it may be luck.`)
    } else {
      parts.push(`No strategy beat luck: the best luck control, ${name(luck)}, made ${perContract(luck.net_per_contract_cc)} a contract per window (${cupSigned(luck.net_cc)}), at least as much as the top strategy, ${name(top)} (${cupSigned(top.net_cc)}).`)
    }
  }
  const mine = group.map(id => rows.find(row => row.id === id)).filter(Boolean)
  if (mine.length) {
    parts.push(`Your double-down strategies: ${mine.map(row => `${name(row)} ${cupSigned(row.net_cc)} (${row.rank == null ? 'no rank' : `rank ${row.rank} of ${rows.length}`}, ${row.standing_text || row.status})`).join('; ')}.`)
  }
  return parts.join(' ')
}

// ---- a player's standings row, every column with a label a person can read ----------------------------------------

const CC = value => (value == null ? '—' : cupSigned(value))
const COUNT = value => (value == null ? '—' : String(value))
const PER = value => (value == null ? '—' : `${(Number(value) / 100).toFixed(2)}¢`)

const ROW_LABELS = [
  ['rank', 'Rank (by net per contract per window)', COUNT],
  ['standing_text', 'Status', value => value || '—'],
  ['family', 'Plays', value => ({ both: '15-minute and hourly windows', m15: '15-minute windows', hourly: 'hourly windows' })[value] || value],
  ['control', 'Luck control', value => (value ? 'yes: it is here to show what luck does' : 'no')],
  ['status', 'Traded', value => value],
  ['windows', 'Windows counted', COUNT],
  ['trades', 'Windows traded', COUNT],
  ['wins', 'Wins', COUNT],
  ['losses', 'Losses', COUNT],
  ['skips', 'Windows skipped', COUNT],
  ['skip_reasons', 'Why it skipped', value => (value && Object.keys(value).length ? Object.entries(value).map(([reason, count]) => `${reason} ×${count}`).join(', ') : 'never skipped')],
  ['net_cc', 'Net after fees', CC],
  ['net_per_contract_cc', 'Net per contract per window', PER],
  ['fees_cc', 'Fees paid', value => (value == null ? '—' : cupMoney(value))],
  ['maker_view_net_cc', 'Net if exits paid no fee', CC],
  ['saved_cc', 'Kept (set aside from wins)', CC],
  ['at_risk_cc', 'Still at risk (net minus kept)', CC],
  ['lowest_at_risk_cc', 'Lowest at-risk point', CC],
  ['ci90', '90% range of net per contract', value => (Array.isArray(value) ? `${PER(value[0])} to ${PER(value[1])}` : '—')],
  ['ci90_note', 'Range note', value => value || '—'],
  ['max_stake', 'Most contracts open at once', COUNT],
  ['peak_stake', 'Biggest bet (contracts)', COUNT],
  ['peak_stake_cc', 'Biggest bet (dollars)', value => (value == null ? '—' : cupMoney(value))],
  ['peak_hourly_exposure', 'Most contracts at stake with an hour open', COUNT],
  ['peak_hourly_exposure_cc', 'Most dollars at stake with an hour open', value => (value == null ? '—' : cupMoney(value))],
  ['longest_losing_run', 'Longest losing run', COUNT],
  ['worst_run_cc', 'Worst drop from a high', CC],
  ['net_without_worst_run_cc', 'Net without that drop', CC],
  ['at_cap_bets', 'Bets at the cap', COUNT],
  ['at_cap_losses', 'Windows lost at the cap', COUNT],
  ['four_loss_run_chance', 'Chance of a 4-loss run in 100 windows', value => (value == null ? 'needs 20 traded windows' : `${Math.round(value * 100)}%`)],
  ['skips_thin_book', 'Skips: book too thin', COUNT],
  ['skips_ask_out_of_range', 'Skips: price out of its range', COUNT],
  ['skips_after_losses', 'Skips after 2 or more losses', COUNT],
  ['skips_while_stake_high', 'Skips while the bet was 40 or more', COUNT],
  ['stale_ladder_bets', 'Bets sized before the last result was known', COUNT],
  ['hours_played', 'Hourly windows traded', COUNT],
  ['hours_won', 'Hourly windows won', COUNT],
  ['pooled_hours', 'Clock hours traded', COUNT],
  ['pooled_hours_won', 'Clock hours won', COUNT],
  ['pooled_net_cc', 'Net over those hours', CC],
]
const ROW_UNSHOWN = new Set(['id', 'owner', 'says', 'standing', 'best_luck'])

// Every column of a standings row as [label, words]; a column this build has no label for is still shown.
function rowFacts(row) {
  const facts = []
  const known = new Set()
  for (const [key, label, format] of ROW_LABELS) {
    known.add(key)
    if (key in row) facts.push([label, format(row[key])])
  }
  for (const [key, value] of Object.entries(row)) {
    if (known.has(key) || ROW_UNSHOWN.has(key)) continue
    facts.push([key.replace(/_/g, ' '), value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)])
  }
  return facts
}

// ---- widgets/market.mjs ----
// Market: pick a series, a time window and a strike; see the selected market against the live spot, its quotes to
// the tenth of a cent, and a chart (LIVE = the spot tail against the line; 5m/15m/1H = the contract's own one-minute
// bars, with this desk's paper fills marked). The last settled markets are their own list, never mixed into the
// open ones. Markets are named in plain words, the ticker in small type under the name.

const RANGE_WORDS = { live: 'LIVE', '5m': '5m', '15m': '15m', '1h': '1H' }
const NEAR_SPOT = 12

function marketSearchText(row, words) {
  return `${row.ticker} ${words} ${row.title || ''} ${row.yes_sub_title || ''} ${row.line ?? ''}`.toLowerCase()
}

// What the market asks of the spot, in words: the line to beat (or stay under, or the range), and how far the
// spot is from it right now. `way` colours the gap green when YES is winning, red when it is not.
function beatWords(market, spot) {
  const strikes = strikeLines(market)
  const price = spot == null || spot === '' || !Number.isFinite(Number(spot)) ? null : Number(spot)
  if (strikes.kind === 'range') {
    const target = `${usdText(strikes.floor)} to ${usdText(strikes.cap)}`
    if (price == null) return { label: 'Range', target, diff: null, way: '' }
    if (price < strikes.floor) return { label: 'Range', target, diff: `${usdText(strikes.floor - price)} under the range`, way: 'down' }
    if (price > strikes.cap) return { label: 'Range', target, diff: `${usdText(price - strikes.cap)} over the range`, way: 'down' }
    return { label: 'Range', target, diff: 'inside the range', way: 'up' }
  }
  if (strikes.kind == null) return { label: 'To beat', target: 'not in the quote', diff: null, way: '' }
  const under = strikes.kind === 'below'
  const strike = strikes.lines[0]
  const label = under ? 'Stay under' : 'To beat'
  if (price == null) return { label, target: usdText(strike), diff: null, way: '' }
  const delta = price - strike
  if (Math.abs(delta) < 0.005) return { label, target: usdText(strike), diff: 'even with the line', way: '' }
  return { label, target: usdText(strike), diff: `${delta > 0 ? '+' : '−'}${usdText(Math.abs(delta))} ${delta > 0 ? 'over' : 'under'}`, way: (delta > 0) !== under ? 'up' : 'down' }
}

// The words each chart line carries: the one line to beat or stay under, or both edges of a range.
function lineWords(market) {
  const strikes = strikeLines(market)
  const words = new Map()
  if (strikes.kind === 'range') {
    words.set(strikes.floor, `range from ${usdText(strikes.floor)}`)
    words.set(strikes.cap, `range to ${usdText(strikes.cap)}`)
  } else if (strikes.kind) {
    words.set(strikes.lines[0], `${strikes.kind === 'below' ? 'stay under' : 'to beat'} ${usdText(strikes.lines[0])}`)
  }
  return { values: strikes.lines, words }
}

// A line chart drawn at the width it is shown, so its type stays real type at the dock and wide alike.
function LineChart({ points, lines, marks, valueText, scaleText, minSpan, label, timeZone }) {
  const box = useRef(null)
  const [width, setWidth] = useState(560)
  useEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return undefined
    const watcher = new ResizeObserver(entries => {
      const next = Math.round(entries[0].contentRect.width)
      if (next >= 240) setWidth(next)
    })
    watcher.observe(node)
    return () => watcher.disconnect()
  }, [])
  const height = 200
  const g = lineGeometry(points, { width, height, lines: lines.values, marks, minSpan })
  if (g.empty) return null
  const right = width - g.pad.r
  const ink = 'var(--ui-text-secondary)'
  const at = ms => clockLabel(new Date(ms).toISOString(), timeZone)
  const offAbove = g.lines.filter(line => line.off === 'above')
  const offBelow = g.lines.filter(line => line.off === 'below')
  return h('div', { ref: box, className: 'kd-chart' },
    h('svg', { viewBox: `0 0 ${width} ${height}`, width, height, role: 'img', 'aria-label': label },
      ...g.ticks.map((tick, index) => h('g', { key: `tick-${index}` },
        h('line', { x1: g.pad.l, y1: tick.y, x2: right, y2: tick.y, stroke: 'var(--ui-stroke-secondary)' }),
        h('text', { x: g.pad.l - 8, y: tick.y + 4, textAnchor: 'end', fontSize: 13, fill: ink }, scaleText(tick.v)))),
      ...g.lines.filter(line => line.y != null).map(line => h('g', { key: `line-${line.value}`, 'data-line': String(line.value) },
        h('line', { x1: g.pad.l, y1: line.y, x2: right, y2: line.y, stroke: 'var(--ui-yellow)', strokeWidth: 1.4, strokeDasharray: '6 5' }),
        h('text', { x: g.pad.l + 4, y: line.y - 6, fontSize: 13, fill: 'var(--kd-amber)' }, lines.words.get(line.value) || usdText(line.value)))),
      offAbove.length
        ? h('text', { x: g.pad.l + 4, y: g.pad.t + 12, fontSize: 13, fill: 'var(--kd-amber)' }, `${offAbove.map(line => lines.words.get(line.value)).join(', ')}: above this chart`)
        : null,
      offBelow.length
        ? h('text', { x: g.pad.l + 4, y: height - g.pad.b - 6, fontSize: 13, fill: 'var(--kd-amber)' }, `${offBelow.map(line => lines.words.get(line.value)).join(', ')}: below this chart`)
        : null,
      h('path', { d: g.area, fill: 'var(--ui-cyan)', fillOpacity: 0.14 }),
      h('path', { d: g.path, fill: 'none', stroke: 'var(--ui-cyan)', strokeWidth: 2, strokeLinejoin: 'round', strokeLinecap: 'round' }),
      ...g.marks.map((mark, index) => h('g', { key: `mark-${index}`, className: 'kd-fill-mark', 'data-mark': mark.label },
        h('title', null, mark.label),
        h('rect', { x: mark.x - 5, y: mark.y - 5, width: 10, height: 10, transform: `rotate(45 ${mark.x} ${mark.y})`, fill: 'var(--ui-bg-card)', stroke: 'var(--kd-amber)', strokeWidth: 2 }))),
      h('circle', { className: 'kd-dot', cx: g.dot.x, cy: g.dot.y, r: 4, fill: 'var(--ui-cyan)' }),
      h('text', { x: g.dot.x + 8, y: g.dot.y + 4, fontSize: 13, fontWeight: 600, fill: 'var(--kd-accent)' }, valueText(g.dot.v)),
      h('text', { x: g.pad.l, y: height - 6, fontSize: 13, fill: ink }, at(g.first)),
      h('text', { x: right, y: height - 6, fontSize: 13, fill: ink, textAnchor: 'end' }, at(g.last))),
    g.marks.length ? h('p', { className: 'fdesk-fine kd-mark-key' }, `◆ ${g.marks.length === 1 ? 'your paper fill' : `your ${g.marks.length} paper fills`} on this chart: ${g.marks.map(mark => mark.label).join('; ')}`) : null,
  )
}

// This desk's paper fills on the market, on the YES price scale: a NO fill at 40¢ sits where YES is 60¢.
function fillMarks(rows) {
  const marks = []
  for (const row of rows || []) {
    for (const fill of (row && Array.isArray(row.fills) ? row.fills : [])) {
      const t = Date.parse(fill && fill.at)
      const price = Number(fill && fill.price_cents)
      if (!Number.isFinite(t) || !Number.isFinite(price)) continue
      const SIDE = String(row.side).toUpperCase()
      marks.push({ t, v: row.side === 'no' ? 100 - price : price, label: `${SIDE} ${fill.contracts} at ${price}¢` })
    }
  }
  return marks
}

function MarketChart({ state, store, market }) {
  const range = state.selection.range
  const timeZone = state.shot && state.shot.timezone
  let body
  if (range === 'live') {
    const tail = (state.live && state.live.spot_tail) || []
    const points = tail.map(point => ({ t: Number(point[0]), v: Number(point[1]) }))
    const lines = lineWords(market)
    body = points.length
      ? h(LineChart, { points, lines, marks: [], valueText: usdText, scaleText: usdText, minSpan: 5, timeZone, label: `Spot, last ${Math.max(1, Math.round((points[points.length - 1].t - points[0].t) / 60000))} minutes, against ${[...lines.words.values()].join(' and ') || 'no line'}` })
      : h('p', { className: 'fdesk-fine kd-chart-empty' }, state.live ? 'The spot stream has sent no points yet.' : 'Waiting for the live feed.')
  } else {
    const minutes = RANGE_MINUTES[range]
    const history = state.history
    if (!market) body = null
    else if (!history || history.ticker !== market.ticker) body = h('p', { className: 'fdesk-fine kd-chart-empty' }, 'Reading this market’s one-minute bars…')
    else if (history.error) body = red(`Bars read failed: ${history.error}`)
    else {
      const all = history.bars
        .filter(bar => bar && bar.yes_close_cents != null && bar.end_period_ts != null)
        .map(bar => ({ t: Number(bar.end_period_ts) * 1000, v: Number(bar.yes_close_cents) }))
      // a settled market's bars end at its close: the window ends there too, not at the wall clock
      const end = isSettled(market) && all.length ? Math.max(...all.map(point => point.t)) : store.now()
      const points = all.filter(point => point.t >= end - minutes * 60000 && point.t <= end)
      const marks = fillMarks(history.rows)
      const cents = value => `${Math.round(value)}¢`
      body = points.length
        ? h(LineChart, { points, lines: { values: [], words: new Map() }, marks, valueText: cents, scaleText: cents, minSpan: 4, timeZone, label: `Yes price, one-minute bars, ${minutes} minutes${marks.length ? `, with ${marks.length} paper fill${marks.length === 1 ? '' : 's'} marked` : ''}` })
        : h('p', { className: 'fdesk-fine kd-chart-empty' }, `No one-minute bars for this market in the last ${minutes} minutes${isSettled(market) ? ' before its close' : ''}.`)
    }
  }
  return h('div', { className: 'kd-chartbox' },
    body,
    state.history && state.history.rowsError && range !== 'live' ? red(`Your paper fills on this market could not be read: ${state.history.rowsError}`) : null,
    h('div', { className: 'kd-ranges', role: 'group', 'aria-label': 'Chart range' },
      ...RANGES.map(name => h('button', { key: name, type: 'button', 'aria-pressed': name === range ? 'true' : 'false', onClick: () => store.setRange(name) }, RANGE_WORDS[name])),
      h('span', { className: 'note' }, range === 'live' ? 'Spot against the line' : 'Yes price, one-minute bars')),
  )
}

// "4 s old" for a quote /live sent as stale, in amber beside the dimmed number; null for a fresh one.
function staleWords(state, store, row) {
  if (!row || row.stale !== true) return null
  return oldWords(quoteAgeMs(state, row, store.now()))
}

function QuoteBox({ state, store, market, side }) {
  const settled = isSettled(market)
  const ask = quoteSaid(market, side, 'ask')
  const SIDE = side === 'yes' ? 'Yes' : 'No'
  const old = settled ? null : staleWords(state, store, market)
  return h('button', { type: 'button', className: `kd-qbtn ${side}`, 'aria-pressed': state.ticket.side === side ? 'true' : 'false', onClick: () => store.setTicket({ side, auto: true }) },
    h('span', { className: 'l' }, SIDE),
    h('span', { className: `v kd-num ${old ? 'kd-stale-v ' : ''}${flashClass(state, `${market.ticker}:${side}_ask_dollars`)}` }, settled ? (market.result === side ? '$1' : '0¢') : ask),
    h('span', { className: 's kd-num' },
      settled
        ? `settled ${market.result}`
        : market.missing ? 'the live feed has no quote for this market' : quoteLine(market, side),
      old ? h('span', { className: 'kd-old' }, ` · ${old}`) : null))
}

function MarketHead({ state, store, market, spot, words }) {
  if (!market) {
    return h('div', { className: 'kalshi-quote-card' }, h('p', { className: 'fdesk-fine' }, 'No open market in this read.'))
  }
  const timeZone = state.shot && state.shot.timezone
  const beat = beatWords(market, spot)
  return h('div', { className: 'kalshi-quote-card' },
    h('div', { className: 'kd-mhead' },
      h('div', { className: 'kd-mname' },
        h('div', { className: 'kd-mtitle-row' },
          h('div', { className: 'kd-mtitle' }, words),
          h(PinButton, { ticker: market.ticker, words, pinned: watchlistTickers(state).includes(market.ticker), onPin: store.pin })),
        h('div', { className: 'kd-mtick' }, `${market.ticker} · ${closesLabel(market, timeZone)}`)),
      h('div', { className: 'kd-beat' },
        h('div', { className: 'l' }, `${beat.label} `, h('b', { className: 'kd-num' }, beat.target)),
        h('div', { className: `spot kd-num ${flashClass(state, 'spot')}` }, spot == null ? 'spot not in this read' : usdText(spot)),
        beat.diff ? h('div', { className: `diff kd-num ${beat.way}` }, beat.diff) : null)),
    h('div', { className: 'kd-quotes' },
      h(QuoteBox, { state, store, market, side: 'yes' }),
      h(QuoteBox, { state, store, market, side: 'no' })),
    isSettled(market) ? null : h(SourceLine, { state, store, market }),
  )
}

// Where these prices came from: the order book and its age, or Kalshi's listed quote.
function SourceLine({ state, store, market }) {
  const words = sourceWords(market, quoteAgeMs(state, market, store.now()))
  if (!words) return null
  return h('p', { className: 'kd-srcline', 'data-source': market.quote_source }, sentenceCase(words))
}

function sentenceCase(text) {
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

function StrikeRow({ state, store, row, on, name }) {
  const quote = marketQuote(state, row)
  const timeZone = state.shot && state.shot.timezone
  const words = name(quote)
  const old = staleWords(state, store, quote)
  const dim = old ? 'kd-stale-v ' : ''
  const said = old ? `, ${old}` : ''
  return h('div', { className: 'kd-strike-wrap' }, h('button', { type: 'button', className: `fdesk-row kd-strike${on ? ' on' : ''}${old ? ' stale' : ''}`, 'data-ticker': row.ticker, 'aria-pressed': on ? 'true' : 'false', onClick: () => store.selectMarket(row.ticker) },
    h('span', { className: 'kd-sname' },
      h('span', { className: 'title' }, words),
      h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(quote, timeZone)} · vol ${volumeText(quote.volume_fp)}`,
        old ? h('span', { className: 'kd-old' }, ` · ${old}`) : null)),
    quote.missing
      ? h('span', { className: 'kd-px kd-nofresh' }, quoteWord(quote, 'yes', 'ask'))
      : [
        h('span', { key: 'yes', className: `kd-px kd-num ${dim}${flashClass(state, `${row.ticker}:yes_ask_dollars`)}`, 'aria-label': `Yes ask ${quoteWord(quote, 'yes', 'ask')}${said}` }, quoteWord(quote, 'yes', 'ask')),
        h('span', { key: 'no', className: `kd-px kd-num ${dim}${flashClass(state, `${row.ticker}:no_ask_dollars`)}`, 'aria-label': `No ask ${quoteWord(quote, 'no', 'ask')}${said}` }, quoteWord(quote, 'no', 'ask')),
      ]),
  h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

function SettledRow({ state, store, row, on, name }) {
  const badge = rowBadge(row)
  const words = name(row)
  return h('div', { className: 'kd-strike-wrap' },
    h('button', { type: 'button', className: `fdesk-row kd-strike${on ? ' on' : ''}`, 'data-ticker': row.ticker, 'aria-pressed': on ? 'true' : 'false', onClick: () => store.selectMarket(row.ticker) },
      h('span', { className: 'kd-sname' },
        h('span', { className: 'title' }, words),
        h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(row, state.shot && state.shot.timezone)}`)),
      h('span', { className: 'kd-px kd-result' }, h('span', { className: `fdesk-badge ${badge.kind}` }, badge.kind === 'yes' || badge.kind === 'no' ? `${badge.label} won` : badge.label))),
    h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

const SEARCH_WAIT_MS = 400

// One market found across Kalshi: its event and outcome in Kalshi's words, when it closes, its Yes and No asks
// from Kalshi's list; a click opens it on the desk (Market card, book, ticket and review follow).
function FoundRow({ state, store, row, timeZone, onOpened }) {
  const outcome = row.yes_sub_title || row.title || row.ticker
  const words = row.event_title && row.event_title !== outcome ? `${row.event_title}: ${outcome}` : outcome
  return h('li', { className: 'kd-found', 'data-ticker': row.ticker },
    h('button', {
      type: 'button',
      className: 'kd-found-open',
      onClick: () => {
        store.selectMarket(row.ticker, row)
        onOpened(words)
      },
    },
    h('span', { className: 'kd-sname' },
      h('span', { className: 'title' }, words),
      h('span', { className: 'meta' }, `${row.ticker} · ${closesLabel(row, timeZone)}`)),
    h('span', { className: 'kd-found-px kd-num', 'aria-label': `Yes ask ${quoteWord(row, 'yes', 'ask')}, No ask ${quoteWord(row, 'no', 'ask')}` },
      `Yes ${quoteWord(row, 'yes', 'ask')} · No ${quoteWord(row, 'no', 'ask')}`)),
    h(PinButton, { ticker: row.ticker, words, pinned: watchlistTickers(state).includes(row.ticker), onPin: store.pin }))
}

// "Search all of Kalshi": every open Kalshi market by its words, asked 400 ms after the typing stops, at most 25
// rows. A failed or turned-away read is said in Kalshi's words; nothing is retried behind the owner's back.
function KalshiSearch({ state, store }) {
  const [query, setQuery] = useState('')
  const [found, setFound] = useState({ status: 'idle', answer: null, error: null })
  const [opened, setOpened] = useState('')
  const timer = useRef(null)
  const asked = useRef(0)
  useEffect(() => () => {
    if (timer.current != null) store.cancel(timer.current)
  }, [store])
  async function run(words) {
    timer.current = null
    const mine = ++asked.current
    setFound({ status: 'busy', answer: null, error: null })
    try {
      const answer = await store.searchKalshi(words)
      if (mine === asked.current) setFound({ status: 'done', answer: answer && Array.isArray(answer.results) ? answer : { results: [], notes: [] }, error: null })
    } catch (error) {
      if (mine === asked.current) setFound({ status: 'error', answer: null, error: restReason(error) })
    }
  }
  function change(value) {
    setQuery(value)
    setOpened('')
    if (timer.current != null) store.cancel(timer.current)
    timer.current = null
    asked.current += 1
    const words = value.trim()
    if (words.length < 2) {
      setFound({ status: words ? 'short' : 'idle', answer: null, error: null })
      return
    }
    setFound({ status: 'waiting', answer: null, error: null })
    timer.current = store.later(() => run(words), SEARCH_WAIT_MS)
  }
  const timeZone = state.shot && state.shot.timezone
  const answer = found.answer
  let body = null
  if (found.status === 'short') body = h('p', { className: 'fdesk-fine kd-search-say' }, 'Type at least 2 characters to search Kalshi.')
  else if (found.status === 'waiting' || found.status === 'busy') body = h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, 'Searching Kalshi…')
  else if (found.status === 'error') body = h('p', { className: 'kalshi-null fdesk-null kd-search-error', role: 'alert' }, found.error)
  else if (found.status === 'done') {
    const notes = (answer.notes || []).map((note, index) => h('p', { key: `note-${index}`, className: 'fdesk-fine kd-search-note' }, note))
    body = answer.results.length
      ? h('div', null,
        h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, answer.total > answer.results.length
          ? `The first ${answer.results.length} of ${answer.total} open markets that match, soonest close first.`
          : `${answer.results.length} open market${answer.results.length === 1 ? '' : 's'} match, soonest close first.`),
        h('ul', { className: 'kd-found-list', 'aria-label': 'Kalshi markets found' },
          ...answer.results.map(row => h(FoundRow, { key: row.ticker, state, store, row, timeZone, onOpened: setOpened }))),
        ...notes)
      : h('div', null, h('p', { className: 'fdesk-fine kd-search-say', role: 'status' }, `No open Kalshi market matches “${query.trim()}”.`), ...notes)
  }
  return h('section', { className: 'kd-kalshi-search', 'aria-label': 'Search all of Kalshi' },
    h('input', { className: 'fdesk-search', type: 'search', placeholder: 'Search all of Kalshi: a word, a name, a ticker', 'aria-label': 'Search all of Kalshi', value: query, onChange: event => change(event.target.value) }),
    body,
    opened ? h('p', { className: 'kd-book-set kd-search-opened', role: 'status' }, `${opened} is open on the desk.`) : null)
}

function MarketWidget({ state, store }) {
  const [query, setQuery] = useState('')
  const [showAll, setShowAll] = useState(false)
  const uid = useId()
  const seriesSeen = useRef([])
  const markets = state.markets
  if (markets && Array.isArray(markets.series)) seriesSeen.current = markets.series
  const market = selectedMarket(state)
  const spot = spotPrice(state)
  const name = namer(state, store.now())
  const open = markets && Array.isArray(markets.open) ? markets.open : []
  const settled = markets && Array.isArray(markets.settled) ? markets.settled : []
  const pickedTicker = market ? market.ticker : null
  const needle = query.trim().toLowerCase()
  const matches = needle ? open.filter(row => marketSearchText(row, name(row)).includes(needle)) : open
  const view = needle || showAll ? { rows: matches, hidden: 0 } : strikeWindow(matches, spot, NEAR_SPOT, pickedTicker)
  const shown = view.rows.map(row => row.ticker)
  useEffect(() => {
    store.watch(`market${uid}`, shown)
    return () => store.watch(`market${uid}`, [])
  }, [store, uid, shown.join(',')])
  const chosenSeries = state.selection.series || (markets && markets.selected_series)
  const events = markets && Array.isArray(markets.events) ? markets.events : []
  const settledTitle = `kd-settled-title${uid}`
  return h('section', { className: 'kd-market' },
    seriesSeen.current.length
      ? h('div', { className: 'kd-series', role: 'group', 'aria-label': 'Series' },
        ...seriesSeen.current.map(item => h('button', { key: item.ticker, type: 'button', className: 'kd-ghost', 'aria-pressed': item.ticker === chosenSeries ? 'true' : 'false', onClick: () => store.setSeries(item.ticker) }, item.label || item.ticker)))
      : null,
    events.length
      ? h('label', { className: 'kd-event' }, 'Time window',
        h('select', { value: markets.selected_event || '', onChange: event => store.setEvent(event.target.value) },
          ...events.map(item => h('option', { key: item.event_ticker, value: item.event_ticker }, item.sub_title || item.title || item.event_ticker))))
      : null,
    h(KalshiSearch, { state, store }),
    h(MarketHead, { state, store, market, spot, words: market ? name(market) : '' }),
    h(MarketChart, { state, store, market }),
    h('input', { className: 'fdesk-search', type: 'search', placeholder: 'Search this list: strike, time or ticker', 'aria-label': 'Search markets', value: query, onChange: event => setQuery(event.target.value) }),
    state.marketsError ? red(`The markets list could not be read: ${state.marketsError}`) : null,
    markets && markets.error ? red(markets.error) : null,
    !markets
      ? (state.marketsError ? null : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the markets…'))
      : h('div', null,
        h('p', { className: 'fdesk-fine kd-list-say' }, markets.partial
          ? `Open markets, a partial list: Kalshi did not list them all in time.${state.selection.kept ? ' The market you picked is not in it and stays picked until Kalshi says it closed.' : ''} Click one to chart and trade it.`
          : 'Open markets. Click one to chart and trade it.'),
        h('div', { className: 'kd-list-head' }, h('span', null, 'Market'), h('span', null, 'Yes ask'), h('span', null, 'No ask')),
        view.rows.length
          ? h('div', { className: 'kalshi-market-rows' }, ...view.rows.map(row => h(StrikeRow, { key: row.ticker, state, store, row, name, on: row.ticker === pickedTicker })))
          : h('p', { className: 'fdesk-fine' }, open.length ? 'No match. Try a strike, a time or a ticker.' : 'No open market in this series right now.'),
        !needle && open.length > NEAR_SPOT
          ? h('div', { className: 'kd-more' },
            h('span', { className: 'fdesk-fine' }, showAll ? `All ${open.length} strikes.` : `The ${NEAR_SPOT} strikes nearest the spot, of ${open.length}.`),
            h('button', { type: 'button', className: 'kd-ghost', onClick: () => setShowAll(!showAll) }, showAll ? `Show the ${NEAR_SPOT} nearest the spot` : `Show all ${open.length}`))
          : null,
        h('section', { className: 'kd-settled', 'aria-labelledby': settledTitle },
          h('h3', { id: settledTitle }, 'Last settled, how each ended'),
          settled.length
            ? h('div', { className: 'kalshi-settled-rows' }, ...settled.map(row => h(SettledRow, { key: row.ticker, state, store, row, name, on: row.ticker === pickedTicker })))
            : h('p', { className: 'fdesk-fine' }, 'No settled market in this series yet.'))),
  )
}

registerWidget({ id: 'market', title: 'Market', defaultOn: true, span: 6, minSpan: 3, dock: null, render: MarketWidget })

// ---- widgets/orderbook.mjs ----
// Order book: Kalshi's public book for the selected market from /live, asks above in red and bids below in green,
// 10 levels a side (5 under 720 px). The YES/NO switch is the ticket's side; a click on a level sets the ticket's
// limit by hand and says so here. A book /live sends as stale is drawn dimmed with its age; one it no longer sends
// is not drawn: its reason is. When Kalshi's listed quote is 2¢ or more off this book, a line says by how much.

const BOOK_DEPTH = 10

// The feed's notes are lowercase clauses joined by "; ": said here as one sentence.
function noteSentence(note) {
  const text = String(note).trim()
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}${/[.!?]$/.test(text) ? '' : '.'}`
}

function LadderLevel({ state, level, widest, onPick }) {
  const limit = levelLimitCents(level)
  const width = widest > 0 && Number.isFinite(level.size) ? Math.max(2, Math.round((level.size / widest) * 100)) : 0
  const word = level.kind === 'ask' ? 'ask' : 'bid'
  return h('button', {
    type: 'button',
    className: `kd-lev ${level.kind}`,
    disabled: limit == null,
    'aria-label': limit == null ? `${level.price} ${word}, ${sizeText(level.size)} shares` : `${level.price} ${word}, ${sizeText(level.size)} shares. Set the ticket limit to ${limit}¢`,
    onClick: () => onPick(limit),
  },
  h('span', { className: 'bar', style: { width: `${width}%` }, 'aria-hidden': 'true' }),
  h('span', { className: 'kd-num' }, level.price),
  h('span', { className: `kd-num ${flashClass(state, level.key)}` }, sizeText(level.size)),
  h('span', { className: 'kd-num' }, sizeText(level.total)))
}

function OrderBookWidget({ state, store }) {
  const [picked, setPicked] = useState(null)
  const market = selectedMarket(state)
  const side = state.ticket.side
  const ticker = market ? market.ticker : null
  const words = market ? namer(state, store.now())(market) : null
  const book = bookFor(state, ticker)
  const feed = state.live && state.live.feed ? state.live.feed : {}
  const feedBook = feed.book || {}
  const view = book ? ladder(book, side, BOOK_DEPTH) : { bids: [], asks: [], spread: null }
  const best = name => {
    const asks = book ? ladder(book, name, 1).asks : []
    return asks.length ? `ask ${asks[0].price}` : (book ? 'no ask' : '')
  }
  const widest = Math.max(0, ...view.asks.map(level => level.size), ...view.bids.map(level => level.size))
  const late = Math.max(0, store.now() - (state.liveAt ?? store.now()))
  const bookAge = book && state.live.server_ms != null ? Math.max(0, Number(state.live.server_ms) - Number(book.ts_ms)) + late : null
  const age = bookAge != null ? `${ageSeconds(bookAge)} s old` : null
  const old = book && book.stale === true
  // the gap is measured on the selected market's own row, so it is said only beside that market's book
  const lag = book && feed.kalshi && ticker === (state.live && state.live.book && state.live.book.ticker) ? lagWords(feed.kalshi.list_lag) : null
  const pick = limit => {
    store.setTicket({ limit, auto: false })
    setPicked({ ticker, limit, side })
  }
  let body
  if (!ticker) body = h('p', { className: 'fdesk-fine' }, 'Pick a market to see its book.')
  else if (!state.live) body = h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the book…')
  else if (!book && feedBook.note) body = h('p', { className: 'kd-book-note', role: 'status' }, noteSentence(feedBook.note))
  else if (!book) body = h('p', { className: 'fdesk-fine' }, `No book yet for ${words}.`)
  else if (!view.asks.length && !view.bids.length) body = h('p', { className: 'fdesk-fine' }, 'Nobody is bidding on either side of this market.')
  else {
    body = h('div', { className: `kd-ladder${old ? ' kd-stale-v' : ''}` },
      h('div', { className: 'kd-lad-head', 'aria-hidden': 'true' }, h('span', null, 'Price'), h('span', null, 'Shares'), h('span', null, 'Total')),
      h('div', { className: 'kd-asks', role: 'group', 'aria-label': `${side.toUpperCase()} asks, best first` },
        ...view.asks.map(level => h(LadderLevel, { key: level.key, state, level, widest, onPick: pick }))),
      h('div', { className: 'kd-spread' },
        view.spread == null
          ? h('span', null, view.asks.length ? 'No bid on this side' : 'No ask on this side')
          : h('span', null, h('b', { className: 'kd-num' }, priceText(view.spread)), ' spread'),
        h('span', { className: 'kd-num' }, `${view.bids.length ? view.bids[0].price : 'no'} bid · ${view.asks.length ? view.asks[0].price : 'no'} ask`)),
      h('div', { className: 'kd-bids', role: 'group', 'aria-label': `${side.toUpperCase()} bids, best first` },
        ...view.bids.map(level => h(LadderLevel, { key: level.key, state, level, widest, onPick: pick }))))
  }
  const confirm = picked && picked.ticker === ticker && !state.ticket.auto && String(state.ticket.limit) === String(picked.limit)
  return h('section', { className: 'kd-book' },
    words ? h('p', { className: 'kd-book-market' }, ...marketLabel(words, ticker)) : null,
    h('div', { className: 'kd-side', role: 'group', 'aria-label': 'Book side, the ticket side' },
      ...['yes', 'no'].map(name => h('button', { key: name, type: 'button', 'aria-pressed': side === name ? 'true' : 'false', onClick: () => store.setTicket({ side: name, auto: true }) },
        `${name.toUpperCase()} `, h('span', { className: 'kd-num' }, best(name))))),
    old ? h('p', { className: 'kd-old kd-book-old', role: 'status' }, `This book is ${age}: the feed has not read a newer one. Showing the last one.`) : null,
    body,
    lag ? h('p', { className: 'kd-lag', 'data-lag': 'list' }, `${lag}.`) : null,
    h('p', { className: 'kd-book-set', role: 'status' }, confirm ? `Limit set to ${picked.limit}¢ on the paper ticket, ${picked.side.toUpperCase()} side.` : ''),
    h('p', { className: 'fdesk-fine' }, `Kalshi public book · no key${age ? ` · ${age}` : ''}. A click on a level sets the paper ticket's limit.`),
  )
}

registerWidget({ id: 'orderbook', title: 'Order book', defaultOn: true, span: 3, minSpan: 2, dock: null, render: OrderBookWidget })

// ---- widgets/review.mjs ----
// Market review: facts about the selected market, nothing predictive. Time left to the second, where the spot sits
// against the line, what each side has to win to break even after the fee at its ask, and how the series' last five
// settled markets ended. Every percent carries its price.

function reviewCount(value) {
  const count = Number(value)
  return Number.isInteger(count) && count >= 1 ? count : 1
}

// "$41.20 above the line", "$3.10 under the range", "inside the range"; null without a spot or a line.
function spotAgainstLine(market, spot) {
  const price = spot == null || spot === '' ? null : Number(spot)
  if (price == null || !Number.isFinite(price)) return null
  const strikes = strikeLines(market)
  if (strikes.kind === 'range') {
    if (price < strikes.floor) return { text: `${usdText(strikes.floor - price)} under the range`, way: 'down' }
    if (price > strikes.cap) return { text: `${usdText(price - strikes.cap)} over the range`, way: 'down' }
    return { text: 'inside the range', way: 'up' }
  }
  if (strikes.kind == null) return null
  const line = strikes.kind === 'above' ? strikes.floor : (strikes.cap ?? strikes.floor)
  const gap = price - line
  if (Math.abs(gap) < 0.005) return { text: 'even with the line', way: '' }
  const above = gap > 0
  return { text: `${usdText(Math.abs(gap))} ${above ? 'above' : 'under'} the line`, way: above === (strikes.kind === 'above') ? 'up' : 'down' }
}

// One side's break-even in words: the whole-cent price paper pays at the ask, and the share of wins it needs.
function breakEvenLine(market, side, count, facts) {
  const SIDE = side.toUpperCase()
  if (market.missing) return `${SIDE}: no fresh quote, so no price to break even against.`
  const units = unitsOf(market[`${side}_ask_dollars`])
  if (units != null && units > 9900 && units < 10000) return `${SIDE}: the ask is ${quoteWord(market, side, 'ask')}, above the 99¢ paper can buy.`
  const price = askFor(market, side)
  if (price == null) return `${SIDE}: no ask right now, so no price to break even against.`
  const even = breakEven(price, count, facts.rate)
  const size = `${even.count} contract${even.count === 1 ? '' : 's'}`
  if (even.fee == null && facts.feeError) return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even before the fee, which is not counted until ${facts.feeSetting} is fixed.`
  if (even.fee == null) return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even, before fees (${facts.feeSetting} is NULL).`
  return `${SIDE} at ${price}¢ needs to win ${percentText(even.percent)} of the time to break even after the ${even.fee}¢ fee on ${size}.`
}

function ReviewWidget({ state, store }) {
  const market = selectedMarket(state)
  if (!market) return h('p', { className: 'fdesk-fine' }, 'Pick a market to review it.')
  const now = store.now()
  const timeZone = state.shot && state.shot.timezone
  const words = namer(state, now)(market)
  const settled = isSettled(market)
  const left = timeLeft(market.close_time, now)
  const against = spotAgainstLine(market, spotPrice(state))
  const facts = paperFacts(state.shot)
  const count = reviewCount(state.ticket.count)
  const series = state.markets && Array.isArray(state.markets.settled) ? state.markets.settled.filter(isSettled).slice(0, 5) : []
  return h('section', { className: 'kd-review' },
    h('p', { className: 'kd-review-name' }, words),
    h('dl', { className: 'kd-facts' },
      h('div', { 'data-fact': 'time' },
        h('dt', null, 'Time left'),
        h('dd', { className: 'kd-num' }, settled
          ? `Settled ${String(market.result).toUpperCase()}`
          : left == null
            ? (market.close_time ? 'Closed; waiting on the result' : 'No close time in the quote')
            : `${left} until the ${shortClock(market.close_time, timeZone, now)} close`)),
      h('div', { 'data-fact': 'spot' },
        h('dt', null, 'Spot against the line'),
        h('dd', { className: `kd-num ${against ? against.way : ''}` }, against ? against.text : 'spot or line not in this read'))),
    settled
      ? null
      : h('div', { className: 'kd-even', 'data-fact': 'break-even' },
        h('h3', null, 'Break-even after the fee'),
        ...['yes', 'no'].map(side => h('p', { key: side, 'data-side': side, className: market.stale === true ? 'kd-stale-v' : undefined }, breakEvenLine(market, side, count, facts))),
        market.stale === true ? h('p', { className: 'kd-old' }, 'These asks are from an old quote; the live feed has not read a newer one.') : null,
        h('p', { className: 'fdesk-fine' }, `At the ask, for the ticket's ${count} contract${count === 1 ? '' : 's'}: the price plus its share of the order's taker fee, out of the $1 a win pays.`)),
    h('div', { className: 'kd-last5', 'data-fact': 'settled' },
      h('h3', null, 'Last five settled in this series'),
      series.length
        ? h('ol', { className: 'kd-last5-list' }, ...series.map(row => h('li', { key: row.ticker, className: row.result === 'yes' ? 'up' : 'down' },
          h('b', null, String(row.result).toUpperCase()),
          ` ${shortClock(row.close_time, timeZone, now)}`)))
        : h('p', { className: 'fdesk-fine' }, state.markets ? 'No settled market in this series yet.' : 'Reading the markets…'),
      series.length ? h('p', { className: 'fdesk-fine' }, 'Newest first. YES paid $1 a YES contract; NO paid $1 a NO contract.') : null),
    h('p', { className: 'fdesk-fine' }, 'Facts from the quote and the series. Not a pick.'),
  )
}

registerWidget({ id: 'review', title: 'Market review', defaultOn: true, span: 3, minSpan: 2, dock: null, render: ReviewWidget })

// ---- widgets/watchlist.mjs ----
// Positions and watchlist: a narrow rail. "Positions" lists every held market with its side, its bid and how far that
// bid moved since the day started; "Watchlist" lists the pinned markets (kalshi.watchlist, newest pin first) with
// the yes bid and its move against Kalshi's price a day ago. A row opens its market on the desk. Pinned markets are
// quoted by the feed after the positions and the selected market (8 books at most); a pin without a book shows
// Kalshi's listed quote and says so. A settled pin shows its result and offers Remove.

// "▲ +3¢ today": the arrow, the sign and the words together, so the move never rests on colour alone.
function moveWords(units, since) {
  if (units == null) return { text: `no change ${since} known yet`, cls: '' }
  if (units === 0) return { text: `no change ${since}`, cls: '' }
  return { text: `${units > 0 ? '▲ +' : '▼ −'}${priceText(Math.abs(units))} ${since}`, cls: units > 0 ? 'up' : 'down' }
}

// A settled pin's way off the list; a refusal is said beside it.
function RemoveButton({ ticker, words, onPin }) {
  const [state, setState] = useState({ busy: false, error: null })
  async function remove() {
    setState({ busy: true, error: null })
    try {
      await onPin(ticker, false)
      setState({ busy: false, error: null })
    } catch (error) {
      setState({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-pinbox' },
    h('button', { type: 'button', className: 'kd-ghost kd-rail-remove', 'aria-label': `Remove ${words} from the watchlist`, disabled: state.busy, onClick: remove }, 'Remove'),
    state.error ? h('span', { className: 'kalshi-null fdesk-null kd-pin-error', role: 'alert' }, state.error) : null)
}

function RailRow({ ticker, words, meta, move, onOpen, extra = null, old = null }) {
  return h('li', { className: 'kd-rail-row', 'data-ticker': ticker },
    h('button', { type: 'button', className: 'kd-rail-open', onClick: onOpen },
      h('span', { className: 'kd-rail-name' }, words),
      h('span', { className: `kd-rail-meta kd-num${old ? ' kd-stale-v' : ''}` }, meta),
      old ? h('span', { className: 'kd-old kd-rail-old' }, old) : null,
      move ? h('span', { className: `kd-rail-move kd-num ${move.cls}` }, move.text) : null),
    extra)
}

function WatchlistWidget({ state, store }) {
  const uid = useId()
  const portfolio = livePortfolio(state, store.now())
  const positions = portfolio ? portfolio.positions : []
  const watchKey = [...new Set(positions.map(item => item.ticker))].join(',')
  useEffect(() => {
    store.watch(`watchlist${uid}`, watchKey ? watchKey.split(',') : [])
    return () => store.watch(`watchlist${uid}`, [])
  }, [store, uid, watchKey])
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  const name = namer(state, store.now())
  const nameOf = (ticker, title = null) => {
    const row = knownMarket(state, ticker)
    return row ? name(row) : (title || ticker)
  }
  const open = ticker => store.selectMarket(ticker, knownMarket(state, ticker))
  const pins = watchlistTickers(state)
  const watch = shot.watchlist || {}
  let held
  if (!portfolio) held = state.portfolioError ? red(`The positions could not be read: ${state.portfolioError}`) : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the positions…')
  else if (!positions.length) held = h('p', { className: 'fdesk-fine kd-rail-empty' }, 'No position held.')
  else {
    held = h('ul', { className: 'kd-rail-list', 'aria-label': 'Positions' },
      ...positions.map(position => {
        const SIDE = String(position.side).toUpperCase()
        const mark = position.mark_cents == null ? 'no bid' : `${position.mark_cents}¢ bid`
        return h(RailRow, {
          key: position.key,
          ticker: position.ticker,
          words: nameOf(position.ticker, position.title),
          meta: `${SIDE} · ${position.contracts} held · ${mark}`,
          old: position.stale ? oldWords(position.age_ms) : null,
          move: moveWords(position.change_cents == null ? null : position.change_cents * 100, 'today'),
          onOpen: () => open(position.ticker),
        })
      }))
  }
  const pinned = pins.length
    ? h('ul', { className: 'kd-rail-list', 'aria-label': 'Watchlist' },
      ...pins.map(ticker => {
        const row = knownMarket(state, ticker)
        const quote = row ? marketQuote(state, row) : null
        const words = row ? name(row) : ticker
        if (quote && isSettled(quote)) {
          return h(RailRow, {
            key: ticker,
            ticker,
            words,
            meta: `Settled ${String(quote.result).toUpperCase()}`,
            move: null,
            onOpen: () => open(ticker),
            extra: h(RemoveButton, { ticker, words, onPin: store.pin }),
          })
        }
        const live = state.live && state.live.markets ? state.live.markets[ticker] : null
        const bid = quote && live ? unitsOf(quote.yes_bid_dollars) : null
        const before = quote ? unitsOf(quote.previous_yes_bid_dollars) : null
        const source = !live ? 'no quote yet' : quote.quote_source === 'book' ? 'book' : 'listed quote'
        return h(RailRow, {
          key: ticker,
          ticker,
          words,
          meta: `Yes bid ${live ? quoteWord(quote, 'yes', 'bid') : '—'} · ${source}`,
          old: live && quote.stale === true ? oldWords(quoteAgeMs(state, quote, store.now())) : null,
          move: live ? moveWords(bid == null || before == null ? null : bid - before, 'vs a day ago') : null,
          onOpen: () => open(ticker),
          extra: h(PinButton, { ticker, words, pinned: true, onPin: store.pin }),
        })
      }))
    : h('p', { className: 'fdesk-fine kd-rail-empty' }, 'No pinned market. Press ☆ on a market to pin it here.')
  return h('section', { className: 'kd-rail' },
    h('h3', { className: 'kd-rail-title' }, 'Positions'),
    held,
    h('h3', { className: 'kd-rail-title' }, 'Watchlist'),
    watch.error ? red(watch.error) : null,
    pinned,
    h('p', { className: 'fdesk-fine kd-rail-fine' }, `${pins.length} of ${watch.max || 30} pinned. Pinned markets are quoted after your positions and the selected market; one without a fresh book shows Kalshi's listed quote and says so.`))
}

registerWidget({ id: 'watchlist', title: 'Positions and watchlist', defaultOn: true, span: 3, minSpan: 2, dock: null, note: paperNote(), render: WatchlistWidget })

// ---- widgets/ticket.mjs ----
// Paper ticket, docked right on a wide desk (first under 720 px): the paper values in use with their Change, the
// selected market in plain words, Buy | Sell, a side with its ask (or bid), contracts, a limit that follows that
// price until it is edited, and the money lines for the chosen action; then this market's position with a Close per
// held row. A paper buy fills at the order book's ask and a sell at its bid, never Kalshi's listed quote; a sell is
// off where nothing is held (paper never sells short); nothing is sent to Kalshi. While /live holds this market's
// book as stale, buying and closing wait, and say so under the button.

function wholeCount(value) {
  const count = Number(value)
  return Number.isInteger(count) && count >= 1 ? count : null
}

function wholeLimit(value) {
  if (value === '' || value == null) return null
  const limit = Number(value)
  return Number.isInteger(limit) && limit >= 1 && limit <= 99 ? limit : null
}

// Why the limit cannot follow the ask, in words, or null when it can.
function askProblem(market, side, words) {
  const SIDE = side.toUpperCase()
  if (market.missing) return `No fresh quote for ${words} right now, so the limit cannot follow the ask. Type a limit to rest one.`
  const units = unitsOf(market[`${side}_ask_dollars`])
  if (units != null && units > 9900 && units < 10000) {
    return `The ask is ${deciCents(market[`${side}_ask_dollars`])}. Paper trades in whole cents up to 99¢, so this side cannot be bought on paper right now.`
  }
  if (askFor(market, side) == null) return `No ${SIDE} ask on ${words} right now; nobody is offering that side. Pick the other side, or type a limit to rest.`
  return null
}

function feeLine(fee, facts) {
  if (fee != null) return `Fee ${dollars(fee)}`
  return facts.feeError ? `Fee not counted: ${facts.feeSetting} cannot be read` : `Fee not counted: ${facts.feeSetting} is NULL, so this is before fees`
}

// What the order would cost at its limit, its taker fee, and what a win pays, in three plain lines. A sell says what
// it brings in, its fee, and its P&L against what the contracts cost.
function MoneyLines({ count, limit, facts, selling, average }) {
  if (count == null || limit == null) {
    return h('div', { className: 'kd-money' }, h('p', { className: 'fdesk-fine' }, `Enter whole contracts and a limit from 1¢ to 99¢ to see the ${selling ? 'proceeds' : 'cost'}.`))
  }
  const fee = facts.rate == null ? null : feeEstimateCents(count, limit, facts.rate)
  if (selling) {
    const proceeds = count * limit
    const net = proceeds - (fee || 0)
    const pnl = average == null ? null : net - Math.round(average * count)
    return h('div', { className: 'kd-money', 'aria-label': 'What this paper sell brings in' },
      h('p', { 'data-money': 'proceeds' }, `Proceeds ${dollars(proceeds)}`),
      h('p', { 'data-money': 'fee' }, feeLine(fee, facts)),
      h('p', { 'data-money': 'net' }, `If it fills you get ${dollars(net)}${fee == null ? ' before fees' : ' after the fee'}${pnl == null ? '' : ` (P&L ${signed(pnl)} against the ${priceText(Math.round(average * 100))} a contract they cost)`}`),
    )
  }
  const cost = count * limit
  const payout = count * 100
  const profit = payout - cost - (fee || 0)
  return h('div', { className: 'kd-money', 'aria-label': 'What this paper buy costs' },
    h('p', { 'data-money': 'cost' }, `Cost ${dollars(cost)}`),
    h('p', { 'data-money': 'fee' }, feeLine(fee, facts)),
    h('p', { 'data-money': 'win' }, `If you are right you get ${dollars(payout)} (profit ${dollars(profit)}${fee == null ? ' before fees' : ''})`),
  )
}

// What this side of the selected market holds and what a new sell may still take: the portfolio's numbers when it
// has been read, else the snapshot's paper rows.
function holding(state, facts, ticker, side) {
  if (state.portfolio && Array.isArray(state.portfolio.positions)) {
    const room = sellRoom(state.portfolio, ticker, side)
    const position = state.portfolio.positions.find(item => item.ticker === ticker && item.side === side)
    return { ...room, average: position && position.contracts ? Number(position.cost_cents) / Number(position.contracts) : null }
  }
  const rows = heldRows(facts.placements).filter(row => row.ticker === ticker && row.side === side)
  const held = rows.reduce((sum, row) => sum + heldCount(row), 0)
  const cost = rows.reduce((sum, row) => sum + heldCost(row), 0)
  return { held, covered: 0, free: held, average: held ? cost / held : null }
}

// This market's held rows: per side the contracts, the average price and the open P&L at the live bid, then each
// row with its own Close.
function Position({ state, store, market, facts, words }) {
  const rows = heldRows(facts.placements).filter(row => row.ticker === market.ticker)
  if (!rows.length) return h('p', { className: 'fdesk-fine kd-position-none' }, `No paper position on ${words}.`)
  const quote = marketQuote(state, market)
  const sides = ['yes', 'no'].map(side => {
    const mine = rows.filter(row => row.side === side)
    if (!mine.length) return null
    const held = mine.reduce((sum, row) => sum + heldCount(row), 0)
    const cost = mine.reduce((sum, row) => sum + heldCost(row), 0)
    const pnls = mine.map(row => openPnl(row, quote).cents)
    const pnl = pnls.some(value => value == null) ? null : pnls.reduce((sum, value) => sum + value, 0)
    const bid = bidCents(quote, side)
    const where = quote && quote.quote_source === 'book' ? 'book' : 'listed'
    return h('p', { key: side, className: 'kd-position-side', 'data-side': side },
      `${side.toUpperCase()} · ${held} contract${held === 1 ? '' : 's'} · average ${averagePrice({ filled: held, cost_cents: cost })} · open P&L `,
      h('b', { className: `kd-num ${tone(pnl)}` }, signed(pnl)),
      bid == null ? ' at the last desk read' : ` at the ${bid}¢ ${where} bid`)
  })
  const wait = staleBookReason(state, market.ticker, store.now())
  return h('div', { className: 'kd-position' },
    ...sides.filter(Boolean),
    h('ul', { className: 'kd-position-rows' },
      ...rows.map(row => h('li', { key: row.id },
        h('span', null, `${row.side.toUpperCase()} ${heldCount(row)}/${row.contracts} at ${averagePrice(row)}`),
        h(CloseButton, { row, label: `Close ${row.side.toUpperCase()} ${heldCount(row)} on ${words}`, onClose: store.closePaper, wait })))),
  )
}

// Why the limit cannot follow the bid on a sell, in words, or null when it can.
function bidProblem(market, side, words) {
  if (market.missing) return `No fresh quote for ${words} right now, so the limit cannot follow the bid. Type a limit to rest a sell.`
  if (bidCents(market, side) == null) return `No ${side.toUpperCase()} bid on ${words} right now; nobody is buying that side. Type a limit to rest a sell until someone bids it.`
  return null
}

// Buy | Sell. Sell is off, with its reason under it, while nothing is held on this side of this market.
function ActionSwitch({ store, selling, room, side, words, reasonId }) {
  const SIDE = side.toUpperCase()
  const options = [
    { id: 'buy', label: 'Buy', disabled: false },
    { id: 'sell', label: 'Sell', disabled: room.held <= 0 },
  ]
  return h('div', { className: 'kd-tk-actions' },
    h('div', { className: 'kd-modes kd-tk-action', role: 'radiogroup', 'aria-label': 'Buy or sell' },
      ...options.map(option => h('button', {
        key: option.id,
        type: 'button',
        role: 'radio',
        className: 'kd-mode-opt',
        'aria-checked': (option.id === 'sell') === selling ? 'true' : 'false',
        'aria-describedby': option.id === 'sell' && option.disabled ? reasonId : undefined,
        disabled: option.disabled,
        onClick: () => store.setTicket({ action: option.id, auto: true, ...(option.id === 'sell' ? { count: room.free || room.held } : {}) }),
      }, option.label))),
    room.held <= 0
      ? h('p', { id: reasonId, className: 'fdesk-fine kd-sell-off' }, `Sell is off: no ${SIDE} contracts are held on ${words}, and paper never sells short.`)
      : h('p', { className: 'fdesk-fine kd-sell-room' }, `You hold ${room.held} ${SIDE} here${room.covered ? `; resting sells already cover ${room.covered}, so a new sell can be at most ${room.free}` : ''}.`))
}

function TicketForm({ state, store, market, facts, words }) {
  const [write, setWrite] = useState({ busy: false, error: null, done: null })
  const reasonId = `kd-sell-off${useId()}`
  const ticket = state.ticket
  const side = ticket.side
  const SIDE = side.toUpperCase()
  const room = holding(state, facts, market.ticker, side)
  const selling = ticket.action === 'sell' && room.held > 0
  const quoteKind = selling ? 'bid' : 'ask'
  const count = wholeCount(ticket.count)
  const limit = wholeLimit(ticket.limit)
  const problem = selling ? bidProblem(market, side, words) : askProblem(market, side, words)
  const quoteText = market[`${side}_${quoteKind}_dollars`]
  const priceUnits = unitsOf(quoteText)
  const rounded = priceUnits != null && priceUnits % 100 !== 0 && ticket.auto && limit != null
  const wait = staleBookReason(state, market.ticker, store.now())
  const overSold = selling && count != null && count > room.free
  const blocked = facts.feeError != null || wait != null || overSold
  async function add() {
    setWrite({ busy: true, error: null, done: null })
    try {
      const answer = await store.addPaperFill({
        ticker: market.ticker,
        side,
        action: selling ? 'sell' : 'buy',
        limit_cents: limit,
        contracts: count,
        market_open: market.open_time || null,
        market_close: market.close_time || null,
        title: market.title || null,
      })
      // the order is booked; the next limit follows the live quote again, not the one just used
      store.setTicket({ auto: true })
      const row = answer && answer.placement
      const fill = row && Array.isArray(row.fills) && row.fills.length ? row.fills[row.fills.length - 1] : null
      let done
      if (selling) {
        done = row && row.status === 'sold' && fill
          ? `Paper sell filled: ${count} ${SIDE} on ${words} at ${fill.price_cents}¢, the order book's bid. Nothing was sent to Kalshi.`
          : `Paper sell resting: ${count} ${SIDE} on ${words} at ${limit}¢; ${row && row.note ? row.note : 'the book\'s bid is under it'}. Nothing was sent to Kalshi.`
      } else {
        done = row && row.status === 'filled' && fill
          ? `Paper buy filled: ${count} ${SIDE} on ${words} at ${fill.price_cents}¢, the order book's ask. Nothing was sent to Kalshi.`
          : `Paper limit resting: ${count} ${SIDE} on ${words} at ${limit}¢; the book's ask is above it. Nothing was sent to Kalshi.`
      }
      setWrite({ busy: false, error: null, done })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error), done: null })
    }
  }
  const verb = selling ? 'Sell' : 'Buy'
  return h('form', { className: 'kd-ticket-form kalshi-paper-ticket', 'data-action': selling ? 'sell' : 'buy', onSubmit: event => { event.preventDefault(); if (!write.busy && count != null && limit != null && !blocked) add() } },
    h(ActionSwitch, { store, selling, room, side, words, reasonId }),
    h('div', { className: 'kd-tk-sides', role: 'group', 'aria-label': 'Side' },
      ...['yes', 'no'].map(name => h('button', {
        key: name,
        type: 'button',
        className: `kd-tk-side ${name}`,
        'aria-pressed': side === name ? 'true' : 'false',
        onClick: () => store.setTicket({ side: name, auto: true }),
      }, h('span', { className: 'l' }, `${verb} ${name.toUpperCase()}`), h('span', { className: 'v kd-num' }, quoteSaid(market, name, quoteKind))))),
    h('div', { className: 'kd-tk-fields' },
      h('label', null, 'Contracts',
        h('input', { type: 'number', min: 1, step: 1, inputMode: 'numeric', value: ticket.count, onChange: event => store.setTicket({ count: event.target.value }) })),
      h('label', null, 'Limit ¢',
        h('input', { type: 'number', min: 1, max: 99, step: 1, inputMode: 'numeric', value: ticket.limit, onChange: event => store.setTicket({ limit: event.target.value, auto: false }) }))),
    h('p', { className: 'fdesk-fine kd-limit-mode' },
      ticket.auto ? `Limit follows the ${SIDE} ${quoteKind}.` : 'Limit set by hand. ',
      ticket.auto ? null : h('button', { type: 'button', className: 'kd-link', onClick: () => store.setTicket({ auto: true }) }, `Reset to ${quoteKind}`)),
    rounded
      ? h('p', { className: 'fdesk-fine kd-rounded' }, selling
        ? `Bid ${deciCents(quoteText)} → limit ${limit}¢: paper sells in whole cents, rounded down so the limit never asks above the bid.`
        : `Ask ${deciCents(quoteText)} → limit ${limit}¢: paper buys in whole cents, rounded up so the limit reaches the ask.`)
      : null,
    problem ? h('p', { className: 'kalshi-null fdesk-null kalshi-no-ask' }, problem) : null,
    overSold ? h('p', { className: 'kalshi-null fdesk-null kd-oversold' }, `A sell can be at most ${room.free} ${SIDE} here; paper never sells more than it holds.`) : null,
    h(MoneyLines, { count, limit, facts, selling, average: room.average }),
    facts.feeError != null ? red(`No paper fill is booked until ${facts.feeSetting} is fixed; the Portfolio says what is wrong with it.`) : null,
    selling
      ? h('button', { type: 'submit', className: 'fdesk-btn primary kd-add', disabled: write.busy || count == null || limit == null || blocked }, write.busy ? 'Placing paper sell…' : 'Place paper sell')
      : h('button', { type: 'submit', className: 'fdesk-btn primary kd-add', disabled: write.busy || count == null || limit == null || blocked }, write.busy ? 'Adding paper fill…' : 'Add paper fill'),
    wait ? h('p', { className: 'kd-wait', role: 'status' }, wait) : null,
    write.error ? h('p', { className: 'kalshi-null fdesk-null kd-write-error', role: 'alert' }, write.error) : null,
    write.done ? h('p', { className: 'fdesk-fine kd-write-done', role: 'status' }, write.done) : null,
    h('p', { className: 'fdesk-fine' }, selling
      ? `A paper sell reads this market's order book: at or under the book's ${SIDE} bid it fills now at that bid, rounded down to a whole cent, if the best bid holds the whole order, and pays the fee; above it the sell rests until the bid comes up to it, or the market closes. Never at Kalshi's listed quote. Nothing is sent to Kalshi.`
      : `A paper buy reads this market's order book: at or under your limit it fills now at the book's ${SIDE} ask, rounded up to a whole cent, if the best offer holds the whole order, and pays the fee; above it the limit rests. Never at Kalshi's listed quote. Nothing is sent to Kalshi.`),
  )
}

function PaperTicketWidget({ state, store }) {
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  const facts = paperFacts(shot)
  const values = h(PaperInUse, { shot, onSetup: store.setupPaper })
  const market = selectedMarket(state)
  if (!market) return h('section', { className: 'kd-ticket' }, values, h('p', { className: 'fdesk-fine' }, 'No open market to trade in this read.'))
  const words = namer(state, store.now())(market)
  const settled = isSettled(market)
  return h('section', { className: 'kd-ticket' },
    values,
    h('h3', { className: 'kd-tk-market' }, words),
    words === market.ticker ? null : h('p', { className: 'fdesk-fine kd-tk-ticker' }, market.ticker),
    settled
      ? h('p', { className: 'fdesk-fine' }, `This market settled ${String(market.result).toUpperCase()}. Pick an open market to trade.`)
      : h(TicketForm, { key: market.ticker, state, store, market, facts, words }),
    h('h3', { className: 'kd-tk-pos-title' }, 'Position on this market'),
    h(Position, { state, store, market, facts, words }),
  )
}

registerWidget({
  id: 'ticket',
  title: 'Paper ticket',
  defaultOn: true,
  span: 4,
  dock: 'right',
  note: paperNote(state => (state.shot && state.shot.owner ? `Book: ${state.shot.owner}` : null)),
  render: PaperTicketWidget,
})

// ---- widgets/portfolio.mjs ----
// Portfolio: the whole book at a glance, the way Kalshi's own Portfolio page lays it out. A summary row (value, change
// today, unrealized return, positions, cash, realized), then Positions | Orders | History | Fees. It reads the one
// portfolio shape (`GET /portfolio`, README-widgets.md), so the same widget shows the paper book today and a Kalshi
// account when one is wired ("Kalshi account" instead of "Paper portfolio"). Marks move with /live between reads.
// On paper every order can be edited, cancelled, sold or closed here; nothing is sent to Kalshi.

const PF_TABS = [
  { id: 'positions', label: 'Positions' },
  { id: 'orders', label: 'Orders' },
  { id: 'history', label: 'History' },
  { id: 'fees', label: 'Fees' },
]

// Up, down or even, in a word: a number's colour is never the only way it says which.
function wayWord(cents) {
  if (cents == null) return ''
  return cents > 0 ? 'up' : cents < 0 ? 'down' : 'even'
}

function pctWords(cents, pct) {
  if (cents == null) return ''
  return pct == null ? wayWord(cents) : `${wayWord(cents)} ${Math.abs(pct).toFixed(2)}%`
}

function pfTile(label, value, cls, sub) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v kd-num${cls ? ' ' + cls : ''}` }, value),
    sub ? h('div', { className: 's' }, sub) : null)
}

function Summary({ portfolio, view, facts }) {
  const s = portfolio.summary
  const paper = portfolio.source !== 'live'
  const reserved = Number(s.reserved_cents || 0)
  const change = s.change_today_cents
  const since = s.change_today_since ? `since you started today at ${view.clock(s.change_today_since)}` : 'today'
  const held = portfolio.positions.length
  const feeWord = paper && facts.beforeFees ? 'before fees' : 'after fees'
  return h('div', { className: 'fdesk-kpis kd-kpis kd-pf-summary' },
    pfTile('Portfolio value', dollars(s.value_cents), '', `cash ${dollars(s.cash_cents)} + positions ${dollars(s.positions_value_cents)}${reserved ? ` + ${dollars(reserved)} held for resting buys` : ''}`),
    pfTile('Change today', change == null ? '—' : signed(change), tone(change), change == null ? 'Nothing booked yet today' : `${pctWords(change, s.change_today_pct)} ${since}`),
    pfTile('Unrealized return', s.unrealized_cents == null ? '—' : signed(s.unrealized_cents), tone(s.unrealized_cents),
      held ? (s.unrealized_cents == null ? 'no bid to mark to' : `${pctWords(s.unrealized_cents, s.unrealized_pct)} on what the held contracts cost`) : 'Nothing held'),
    pfTile('Positions', dollars(s.positions_value_cents), '', held ? `${held} position${held === 1 ? '' : 's'} at the bid` : 'Nothing held'),
    pfTile('Cash', dollars(s.cash_cents), '', reserved ? `${dollars(reserved)} more held for resting buys` : (paper && s.starting_cash_cents != null ? `of ${dollars(s.starting_cash_cents)} paper` : 'free to trade')),
    pfTile('Realized', s.realized_cents == null ? '—' : signed(s.realized_cents), tone(s.realized_cents), `fees paid ${dollars(s.fees_paid_cents)}, ${feeWord}`))
}

function MarketCell({ words, ticker, testData = false, onOpen }) {
  return h('td', { className: 'kd-mcell' },
    h('button', { type: 'button', className: 'kd-open-market', 'aria-label': `Open ${ticker}`, onClick: () => onOpen(ticker) }, ...marketLabel(words, ticker)),
    testData ? h('span', { className: 'kd-tdtag', 'data-test-data': 'true' }, 'test data') : null)
}

// A click anywhere on a row opens its market, except on a control of its own.
function opensOnClick(view, ticker) {
  return {
    className: 'kd-open-row',
    onClick: event => {
      const inner = event.target && event.target.closest ? event.target.closest('button, a, input, select, summary') : null
      if (!inner) view.open(ticker)
    },
  }
}

function PfTable({ heads, rows, label }) {
  return h('div', { className: 'fdesk-table-wrap' },
    h('table', { className: 'fdesk-table kd-book-table', 'aria-label': label },
      h('thead', null, h('tr', null, ...heads.map((name, index) => h('th', { key: `h-${index}`, scope: 'col' }, name)))),
      h('tbody', null, ...rows)))
}

function markWords(position) {
  if (position.mark_cents == null) return '—'
  const where = position.mark_source === 'book' ? 'book' : 'listed'
  const old = position.stale ? ` · ${oldWords(position.age_ms)}` : ''
  return `${position.mark_cents}¢ ${where} bid${position.live ? '' : ' at the last read'}${old}`
}

function changeWords(cents) {
  if (cents == null) return 'not known yet'
  if (cents === 0) return 'no change'
  return `${cents > 0 ? '▲ +' : '▼ −'}${Math.abs(cents)}¢`
}

function PositionsTab({ positions, view, store, writable }) {
  return h(PfTable, {
    label: 'Positions',
    heads: ['Market', 'Side', 'Contracts', 'Average', 'Mark', 'Value', 'Unrealized', 'Today', ''],
    rows: positions.map(position => {
      const words = view.nameOf(position.ticker, position.title)
      const SIDE = String(position.side).toUpperCase()
      const what = `${SIDE} ${position.contracts} on ${words}`
      return h('tr', { key: position.key, 'data-position': position.key, ...opensOnClick(view, position.ticker) },
        h(MarketCell, { words, ticker: position.ticker, testData: position.test_data === true, onOpen: view.open }),
        h('td', null, SIDE),
        h('td', { className: 'kd-num' }, String(position.contracts)),
        h('td', { className: 'kd-num' }, position.average_cents == null ? '—' : priceText(Math.round(Number(position.average_cents) * 100))),
        h('td', { className: `kd-num${position.stale ? ' kd-stale-v' : ''}` }, markWords(position)),
        h('td', { className: 'kd-num' }, dollars(position.value_cents)),
        h('td', { className: `kd-num ${tone(position.unrealized_cents)}` }, position.unrealized_cents == null ? '—' : `${signed(position.unrealized_cents)}${position.unrealized_pct == null ? '' : ` (${pctWords(position.unrealized_cents, position.unrealized_pct)})`}`),
        h('td', { className: `kd-num ${tone(position.change_cents)}` }, changeWords(position.change_cents)),
        h('td', { className: 'kd-pf-acts' }, writable
          ? [
            h('button', { key: 'sell', type: 'button', className: 'fdesk-btn', 'aria-label': `Sell ${what}`, onClick: () => view.sell(position, words) }, 'Sell'),
            h(CloseButton, { key: 'close', row: { id: position.key }, label: `Close ${what}`, onClose: () => store.closePosition(position.rows || []), wait: view.waitOf(position.ticker) }),
          ]
          : null))
    }),
  })
}

function orderWords(order, words) {
  return `${order.action === 'sell' ? 'Sell' : 'Buy'} ${String(order.side).toUpperCase()} ${order.contracts} at ${order.limit_cents}¢ on ${words}`
}

function expiryWords(expires, view) {
  if (!expires || expires.kind === 'market_close') return untilCloseWords(expires && expires.at, view.timeZone, view.now)
  if (expires.kind === 'time') return `until ${view.clock(expires.at)}`
  return 'Good \'til canceled'
}

// One resting order. Contracts and Limit are fields: Save appears once either changed, Enter saves, Escape puts
// them back. ✕ cancels the order at once (paper: nothing to lose but the order).
function OrderRow({ order, words, view, store, writable }) {
  const start = { contracts: String(order.contracts), limit: String(order.limit_cents) }
  const [draft, setDraft] = useState(start)
  const [write, setWrite] = useState({ busy: false, error: null })
  const changed = draft.contracts !== start.contracts || draft.limit !== start.limit
  const what = orderWords(order, words)
  async function run(action) {
    setWrite({ busy: true, error: null })
    try {
      await action()
      setWrite({ busy: false, error: null })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error) })
    }
  }
  function save() {
    const body = { id: order.id }
    if (draft.contracts !== start.contracts) body.contracts = Number(draft.contracts)
    if (draft.limit !== start.limit) body.limit_cents = Number(draft.limit)
    return run(() => store.editPaper(body))
  }
  function keys(event) {
    if (event.key === 'Enter') {
      event.preventDefault()
      if (changed && !write.busy) save()
    } else if (event.key === 'Escape') {
      event.preventDefault()
      setDraft(start)
      setWrite({ busy: false, error: null })
    }
  }
  const field = (name, label, extra) => (writable
    ? h('input', { type: 'number', className: 'kd-edit kd-num', step: 1, inputMode: 'numeric', 'aria-label': `${label} for ${what}`, value: draft[name], disabled: write.busy, onChange: event => setDraft({ ...draft, [name]: event.target.value }), onKeyDown: keys, ...extra })
    : String(name === 'contracts' ? order.contracts : `${order.limit_cents}¢`))
  const current = order.current_cents == null ? '—' : `${order.current_cents}¢ ${order.current_kind === 'bid' ? 'bid' : 'ask'}${order.current_source === 'book' ? '' : ', listed'}`
  return h('tr', { 'data-order': order.id, ...opensOnClick(view, order.ticker) },
    h('td', { className: 'kd-order-what' },
      h('b', null, `${order.action === 'sell' ? 'Sell' : 'Buy'} ${String(order.side).toUpperCase()}`),
      order.test_data ? h('span', { className: 'kd-tdtag', 'data-test-data': 'true' }, 'test data') : null,
      order.note ? h('span', { className: 'fdesk-fine kd-order-note' }, order.note) : null,
      write.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error', role: 'alert' }, write.error) : null),
    h('td', { className: 'kd-num' }, String(order.filled || 0)),
    h('td', null, field('contracts', 'Contracts', { min: 1 })),
    h('td', null, field('limit', 'Limit in cents', { min: 1, max: 99 })),
    h('td', { className: 'kd-num' }, current),
    h('td', { className: 'kd-num' }, dollars(order.cash_held_cents || 0)),
    h('td', { className: 'kd-num' }, dollars(order.fees_cents || 0)),
    h('td', { className: 'kd-num' }, secondsClock(order.placed_at, view.timeZone, view.now)),
    h('td', null, expiryWords(order.expires, view)),
    h('td', { className: 'kd-pf-acts' }, writable
      ? [
        changed ? h('button', { key: 'save', type: 'button', className: 'fdesk-btn primary kd-save', 'aria-label': `Save ${what}`, disabled: write.busy, onClick: save }, write.busy ? 'Saving…' : 'Save') : null,
        h('button', { key: 'cancel', type: 'button', className: 'kd-wbtn kd-cancel', 'aria-label': `Cancel ${what}`, disabled: write.busy, onClick: () => run(() => store.cancelPaper({ id: order.id })) }, '✕'),
      ]
      : null))
}

// "Cancel all for <market>": asks first, in a line under the market's name, then cancels every order resting there.
function CancelAll({ group, words, store }) {
  const [asking, setAsking] = useState(false)
  const [write, setWrite] = useState({ busy: false, error: null })
  const count = group.orders.length
  async function cancelAll() {
    setWrite({ busy: true, error: null })
    try {
      await store.cancelPaper({ ticker: group.ticker })
      setWrite({ busy: false, error: null })
      setAsking(false)
    } catch (error) {
      setWrite({ busy: false, error: restReason(error) })
    }
  }
  return h('span', { className: 'kd-cancel-all' },
    asking
      ? h('span', { className: 'kd-confirm', role: 'group', 'aria-label': `Confirm cancelling every order on ${words}` },
        h('span', null, `Cancel all ${count} resting order${count === 1 ? '' : 's'} on ${words}?`),
        h('button', { type: 'button', className: 'fdesk-btn', disabled: write.busy, onClick: cancelAll }, write.busy ? 'Cancelling…' : 'Yes, cancel all'),
        h('button', { type: 'button', className: 'kd-ghost', disabled: write.busy, onClick: () => setAsking(false) }, 'Keep them'))
      : h('button', { type: 'button', className: 'kd-ghost', 'aria-label': `Cancel all for ${words}`, onClick: () => setAsking(true) }, 'Cancel all'),
    write.error ? h('span', { className: 'kalshi-null fdesk-null kd-row-error', role: 'alert' }, write.error) : null)
}

function OrdersTab({ orders, view, store, writable }) {
  return h('div', { className: 'kd-order-groups' },
    ...ordersByMarket(orders).map(group => {
      const words = view.nameOf(group.ticker, group.title)
      return h('section', { key: group.ticker, className: 'kd-order-group', 'data-ticker': group.ticker, 'aria-label': `Orders on ${words}` },
        h('div', { className: 'kd-order-head' },
          h('button', { type: 'button', className: 'kd-open-market', 'aria-label': `Open ${group.ticker}`, onClick: () => view.open(group.ticker) }, ...marketLabel(words, group.ticker)),
          h('span', { className: 'kd-count' }, `${group.orders.length} resting`),
          writable ? h(CancelAll, { group, words, store }) : null),
        h(PfTable, {
          label: `Resting orders on ${words}`,
          heads: ['Order', 'Filled', 'Contracts', 'Limit', 'Current', 'Cash', 'Fees', 'Placed', 'Expiration', ''],
          rows: group.orders.map(order => h(OrderRow, { key: `${order.id}:${order.contracts}:${order.limit_cents}:${order.edits || 0}`, order, words, view, store, writable })),
        }))
    }))
}

function editWords(edit) {
  if (!edit) return ''
  const parts = []
  if (Array.isArray(edit.contracts) && edit.contracts[0] !== edit.contracts[1]) parts.push(`contracts ${edit.contracts[0]} → ${edit.contracts[1]}`)
  if (Array.isArray(edit.limit_cents) && edit.limit_cents[0] !== edit.limit_cents[1]) parts.push(`limit ${edit.limit_cents[0]}¢ → ${edit.limit_cents[1]}¢`)
  return parts.join(', ')
}

function HistoryTab({ lines, view }) {
  return h(PfTable, {
    label: 'History',
    heads: ['Time', 'Market', 'What', 'Contracts', 'Price', 'Fee', 'P&L', 'Why'],
    rows: lines.map(event => h('tr', { key: event.id, 'data-event': event.kind, ...opensOnClick(view, event.ticker) },
      h('td', { className: 'kd-num' }, secondsClock(event.at, view.timeZone, view.now)),
      h(MarketCell, { words: view.nameOf(event.ticker, event.title), ticker: event.ticker, testData: event.test_data === true, onOpen: view.open }),
      h('td', null, eventWords(event)),
      h('td', { className: 'kd-num' }, event.contracts == null ? '—' : String(event.contracts)),
      h('td', { className: 'kd-num' }, event.price_cents == null ? '—' : `${event.price_cents}¢`),
      h('td', { className: 'kd-num' }, event.fee_cents == null ? (['fill', 'sell', 'close'].includes(event.kind) ? 'booked before fees' : '—') : dollars(event.fee_cents)),
      h('td', { className: `kd-num ${tone(event.pnl_cents)}` }, event.pnl_cents == null ? '—' : signed(event.pnl_cents)),
      h('td', { className: 'why' }, event.reason || editWords(event.edit) || ''))),
  })
}

function tradeWords(event) {
  const SIDE = String(event.side).toUpperCase()
  if (event.kind === 'sell') return `Sell ${SIDE} at the book bid`
  if (event.kind === 'close') return `Close ${SIDE} at the book bid`
  return `Buy ${SIDE}`
}

function FeesTab({ lines, view, total }) {
  return h('div', null,
    h(PfTable, {
      label: 'Fees',
      heads: ['Time', 'Market', 'Trade', 'Contracts', 'Price', 'Fee a contract', 'Fee'],
      rows: lines.map(event => h('tr', { key: event.id, ...opensOnClick(view, event.ticker) },
        h('td', { className: 'kd-num' }, secondsClock(event.at, view.timeZone, view.now)),
        h(MarketCell, { words: view.nameOf(event.ticker, event.title), ticker: event.ticker, testData: event.test_data === true, onOpen: view.open }),
        h('td', null, tradeWords(event)),
        h('td', { className: 'kd-num' }, event.contracts == null ? '—' : String(event.contracts)),
        h('td', { className: 'kd-num' }, event.price_cents == null ? '—' : `${event.price_cents}¢`),
        h('td', { className: 'kd-num' }, event.fee_centicents == null || !event.contracts ? '—' : centicentsText(Number(event.fee_centicents) / Number(event.contracts))),
        h('td', { className: 'kd-num' }, event.fee_centicents == null ? 'booked before fees' : centicentsText(event.fee_centicents)))),
    }),
    h('p', { className: 'kd-totals', 'data-totals': 'fees' }, `Fees paid ${dollars(total)}`),
    h('p', { className: 'fdesk-fine' }, 'Every paper fill takes the ask and every sale and Close takes the bid, so each pays the taker fee. Each order\'s fee is rounded up to a whole cent once, on its total.'))
}

const PF_EMPTY = {
  positions: 'No paper position held. Pick a market and press Add paper fill.',
  orders: 'No resting order. A buy under the ask, or a sell over the bid, waits here until the book reaches it or the market closes.',
  history: 'Nothing has happened in this portfolio yet.',
  fees: 'No fee paid yet. Each paper fill, sale and Close lands here with its fee.',
}

// The lines only a paper book has: its fee rate, rows booked before fees, settlement trouble, and what it started on.
function paperLines(shot, facts) {
  const activity = activityLines(shot.paper_activity)
  return [
    facts.feeError
      ? red(`${facts.feeError} No paper fill is booked until it is fixed.`)
      : facts.beforeFees
        ? red(`${facts.feeSetting} is NULL. P&L is before fees.`)
        : h('p', { className: 'fdesk-fine kalshi-fees' }, `Fees: Kalshi's taker schedule at ${facts.paper.fee_rate} × P × (1 − P) per contract, paid on every fill. P&L is after fees.`),
    !facts.beforeFees && facts.paper.before_fees_rows > 0
      ? h('p', { className: 'fdesk-fine kalshi-before-fees-rows' }, `${facts.paper.before_fees_rows} ${facts.paper.before_fees_rows === 1 ? 'row was' : 'rows were'} booked before the desk charged fees, so no fee was taken on ${facts.paper.before_fees_rows === 1 ? 'its' : 'their'} fills. Each says so.`)
      : null,
    shot.paper_error && shot.paper_error !== facts.feeError ? red(`Paper book: ${shot.paper_error}`) : null,
    ...activity.map(line => h('p', { className: line.kind === 'error' ? 'kalshi-null fdesk-null' : 'fdesk-fine' }, line.text)),
  ]
}

function PortfolioWidget({ state, store }) {
  const [tab, setTab] = useState('positions')
  const [onlyThis, setOnlyThis] = useState(false)
  const [filter, setFilter] = useState('')
  const [said, setSaid] = useState('')
  const uid = useId()
  const portfolio = livePortfolio(state, store.now())
  const watchKey = portfolio ? [...new Set([...portfolio.positions, ...portfolio.orders].map(item => item.ticker))].join(',') : ''
  useEffect(() => {
    store.watch(`portfolio${uid}`, watchKey ? watchKey.split(',') : [])
    return () => store.watch(`portfolio${uid}`, [])
  }, [store, uid, watchKey])
  const shot = state.shot
  if (!hasSnapshot(shot)) return readingLine()
  if (!portfolio) {
    return h('section', { className: 'kd-portfolio' },
      state.portfolioError ? red(`The portfolio could not be read: ${state.portfolioError}`) : h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the portfolio…'))
  }
  const now = store.now()
  const timeZone = shot.timezone
  const name = namer(state, now)
  const facts = paperFacts(shot)
  const paper = portfolio.source !== 'live'
  const view = {
    now,
    timeZone,
    clock: value => clockLabel(value, timeZone),
    waitOf: ticker => staleBookReason(state, ticker, now),
    open: ticker => store.selectMarket(ticker, knownMarket(state, ticker)),
    nameOf: (ticker, title = null) => {
      const row = knownMarket(state, ticker)
      return row ? name(row) : (title || ticker)
    },
    sell: (position, words) => {
      store.sellFrom(position, knownMarket(state, position.ticker))
      setSaid(`The ticket is set to sell ${position.contracts} ${String(position.side).toUpperCase()} on ${words}, the limit following the book's bid.`)
    },
  }
  const picked = selectedTicker(state)
  const mine = rows => (onlyThis && picked ? rows.filter(row => row.ticker === picked) : rows)
  const history = mine(portfolio.history)
  const rows = {
    positions: mine(portfolio.positions),
    orders: mine(portfolio.orders),
    history: filterHistory(history, { text: filter, nameOf: ticker => view.nameOf(ticker) }),
    fees: feeEvents(history),
  }
  const panelId = `kd-pf-panel${uid}`
  const tabId = id => `kd-pf-tab-${id}${uid}`
  const moveTab = (event, index) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = PF_TABS[(index + step + PF_TABS.length) % PF_TABS.length]
    setTab(next.id)
    const button = event.currentTarget.parentNode && event.currentTarget.parentNode.querySelector(`[data-tab="${next.id}"]`)
    if (button) button.focus()
  }
  let body
  if (!rows[tab].length) {
    let words = PF_EMPTY[tab]
    if (!paper && tab === 'positions') words = 'No position held on the Kalshi account.'
    if (tab === 'history' && filter.trim() && history.length) words = `No history line matches “${filter.trim()}”.`
    else if (onlyThis && picked) words = `Nothing on ${view.nameOf(picked)} in this tab.`
    body = h('p', { className: 'fdesk-fine kd-book-empty' }, words)
  } else if (tab === 'positions') body = h(PositionsTab, { positions: rows.positions, view, store, writable: paper })
  else if (tab === 'orders') body = h(OrdersTab, { orders: rows.orders, view, store, writable: paper })
  else if (tab === 'history') body = h(HistoryTab, { lines: rows.history, view })
  else body = h(FeesTab, { lines: rows.fees, view, total: portfolio.summary.fees_paid_cents })
  return h('section', { className: 'kd-portfolio', 'data-source': portfolio.source },
    h('p', { className: 'kd-pf-mode' },
      h('b', { className: 'kd-pf-label' }, sourceLabel(portfolio)),
      ` · read at ${secondsClock(portfolio.as_of_ms, timeZone, now)}`,
      paper ? ' · nothing here is sent to Kalshi' : ' · read only on this desk: orders are changed on Kalshi'),
    state.portfolioError ? red(`The last portfolio read failed: ${state.portfolioError}. Showing the one before it.`) : null,
    h(Summary, { portfolio, view, facts }),
    ...portfolio.notes.map((note, index) => h('p', { key: `note-${index}`, className: 'fdesk-fine kd-pf-note' }, note)),
    ...(paper ? paperLines(shot, facts) : []),
    h('div', { className: 'kd-book-bar' },
      h('div', { className: 'kd-book-tabs', role: 'tablist', 'aria-label': 'Portfolio' },
        ...PF_TABS.map((item, index) => h('button', {
          key: item.id,
          id: tabId(item.id),
          type: 'button',
          role: 'tab',
          'data-tab': item.id,
          'aria-selected': tab === item.id ? 'true' : 'false',
          'aria-controls': panelId,
          tabIndex: tab === item.id ? 0 : -1,
          onClick: () => setTab(item.id),
          onKeyDown: event => moveTab(event, index),
        }, item.label, ' ', h('span', { className: 'kd-count kd-num' }, String(rows[item.id].length))))),
      h('button', { type: 'button', className: 'kd-ghost kd-only', 'aria-pressed': onlyThis ? 'true' : 'false', disabled: !picked, onClick: () => setOnlyThis(!onlyThis) }, 'This market only')),
    tab === 'history'
      ? h('input', { className: 'fdesk-search kd-pf-filter', type: 'search', placeholder: 'Filter: a word, a market, a reason', 'aria-label': 'Filter history', value: filter, onChange: event => setFilter(event.target.value) })
      : null,
    h('div', { id: panelId, role: 'tabpanel', 'aria-labelledby': tabId(tab), className: 'kd-book-panel' }, body),
    h('p', { className: 'kd-book-set kd-pf-said', role: 'status' }, said),
    paper
      ? h('p', { className: 'fdesk-fine' }, `Started at ${dollars(portfolio.summary.starting_cash_cents)} paper cash. Sends nothing. ${facts.beforeFees ? 'Before fees.' : 'After fees.'} The max per fill is kalshi.paper_max_contracts. Book ${facts.paper.book}.`)
      : null,
    paper
      ? h('details', { className: 'kd-about' },
        h('summary', null, 'About paper trading'),
        h('div', { className: 'fdesk-gates' },
          gate('What an agent may do', 'Read markets, the quote, and this written-style status. Propose a paper fill, which this desk can refuse. No tool can place, size, or time a real trade. No tool can move money.'),
          gate('What stays off', 'Live trading is not installed in this build. Both keys stay NULL. A later real order would need your confirm, with the dollar amount on the button. Not this build.', true)))
      : null,
  )
}

registerWidget({ id: 'portfolio', title: 'Portfolio', defaultOn: true, span: 9, minSpan: 4, dock: null, note: paperNote(), render: PortfolioWidget })

// ---- widgets/research.mjs ----
// Research: this window's one-minute yes bars, the last settled windows, and the written read (never a pick).

// The chart is drawn at the width it is shown, so its type is real type at the dock and wide alike; the first and
// last bars are labelled always, every bar when there is room.
function BarChart({ bars, timeZone }) {
  const box = useRef(null)
  const [width, setWidth] = useState(640)
  useEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return undefined
    const watcher = new ResizeObserver(entries => {
      const next = Math.round(entries[0].contentRect.width)
      if (next >= 200) setWidth(next)
    })
    watcher.observe(node)
    return () => watcher.disconnect()
  }, [])
  const geometry = barGeometry(bars, timeZone, width)
  const bottom = 160
  const labelled = new Set(geometry.bars.length <= Math.floor(width / 90) ? geometry.bars.map((_, index) => index) : [0, geometry.bars.length - 1])
  return h('div', { ref: box },
    h('svg', { className: 'fdesk-chart', viewBox: `0 0 ${geometry.width} ${geometry.height}`, width: geometry.width, height: geometry.height, role: 'img', 'aria-label': geometry.bars.map(bar => bar.label).join(', ') },
      h('line', { x1: 44, y1: 16, x2: 44, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      h('line', { x1: 44, y1: bottom, x2: geometry.width - 12, y2: bottom, stroke: 'currentColor', strokeOpacity: 0.12 }),
      ...geometry.ticks.map((tick, index) => h('text', { key: `tick-${index}`, x: 6, y: tick.y + 4, fill: 'currentColor', fillOpacity: 0.75, fontSize: 13 }, tick.label)),
      ...geometry.bars.map((bar, index) => h('g', { key: `bar-${index}` },
        h('rect', { x: bar.x, y: bar.y, width: bar.width, height: bar.height, fill: bar.up ? 'var(--ui-cyan)' : 'var(--ui-red)' }),
        labelled.has(index)
          ? h('text', { x: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? bar.x + bar.width : bar.x, y: 182, fill: 'currentColor', fillOpacity: 0.8, fontSize: 13, textAnchor: index === geometry.bars.length - 1 && geometry.bars.length > 1 ? 'end' : 'start' }, bar.label)
          : null))),
  )
}

function Research({ shot, onRefresh }) {
  if (!hasSnapshot(shot)) return readingLine()
  const bars = (shot.bars || []).filter(bar => bar && bar.yes_close_cents != null)
  const settled = [...(shot.settled || [])].filter(isSettled).reverse()
  const count = `${bars.length} one-minute bar${bars.length === 1 ? '' : 's'}`
  return h('section', { className: 'fdesk-grid kalshi-research' },
    h('div', { className: 'fdesk-card' },
      h('h2', null, `Yes price · this window only · ${count}`),
      !bars.length
        ? (shot.bars_error ? red(`Bars read failed: ${shot.bars_error}`) : null)
        : h(BarChart, { bars, timeZone: shot.timezone }),
      h('p', { className: 'fdesk-fine kalshi-bars-line' }, !bars.length && !shot.bars_error
        ? `${count} returned. No older bars. The window just opened; the first bar lands at the next minute.`
        : `${count} returned. No older bars.`),
      settled.length
        ? h('div', { className: 'fdesk-path' }, ...settled.map(row => h('div', { className: 'fdesk-chip', key: row.ticker },
          h('b', { className: row.result === 'yes' ? 'up' : 'down' }, String(row.result).toUpperCase()),
          clockLabel(row.close_time, shot.timezone))))
        : null,
      h('p', { className: 'fdesk-fine' }, `Last settled windows, oldest on the left, closes in ${timeLabel(settled[0] ? settled[0].close_time : null, shot.timezone).replace(/^.*\s/, '') || 'CT'}. Green paid $1. Red paid $0.`)),
    h('div', { className: 'fdesk-card' },
      h('h2', null, 'Written read · information, not a pick'),
      h('div', { className: 'fdesk-not-pick' }, 'Not a pick'),
      h('p', { className: 'fdesk-read kalshi-read' }, shot.read || '—'),
      h('div', { className: 'fdesk-actions' }, h('button', { type: 'button', className: 'fdesk-btn', onClick: onRefresh }, 'Refresh read')),
      h('p', { className: 'fdesk-fine' }, 'The read states the price, the line, the spot and the path. It never says buy, sell or recommend; the desk refuses a read that does.')),
  )
}

function ResearchWidget({ state, store }) {
  return h(Research, { shot: state.shot, onRefresh: store.refreshNow })
}

registerWidget({ id: 'research', title: 'Research', defaultOn: false, span: 12, minSpan: 3, dock: null, render: ResearchWidget })

// ---- widgets/opening.mjs ----
// Opening limits: the paper rule placed at each KXBTC15M open and its log. A live arm is not installed in this build,
// so the box under the rule says so and has no control.

function openingEnabledLine(rule) {
  if (rule.on === true) {
    if (rule.message) return rule.message
    const side = rule.side || '—'
    const price = rule.max_price_cents == null ? '—' : rule.max_price_cents
    const contracts = rule.contracts == null ? '—' : rule.contracts
    return `kalshi.opening_limits_enabled is on. Side ${side}. Max price ${price} cents. Contracts ${contracts}.`
  }
  return rule.message || 'kalshi.opening_limits_enabled is NULL. Opening limits are off.'
}

function openingWithinLine(rule) {
  if (rule.place_within_seconds == null) {
    return 'kalshi.opening_place_within_seconds is NULL. Do not place.'
  }
  return `kalshi.opening_place_within_seconds is ${rule.place_within_seconds}. A named setting.`
}

function armLine(form) {
  const price = form.max_price_cents === '' || form.max_price_cents == null ? '—' : `${form.max_price_cents}¢`
  const cap = form.daily_dollar_cap === '' || form.daily_dollar_cap == null ? '—' : `$${Number(form.daily_dollar_cap).toFixed(2)}`
  return `Each new KXBTC15M at its open · ${String(form.side || 'yes').toUpperCase()} · ${form.contracts || '—'} contracts · limit ${price} · max daily ${cap}`
}

function Opening({ shot, nameOf, onSave }) {
  const switchLabel = `kd-rule-switch${useId()}`
  const opening = shot.opening || {}
  const rule = opening.rule || {}
  const live = rule.live_armed || {}
  const day = opening.day
  const log = opening.log || []
  const [form, setForm] = useState({
    side: rule.side || 'yes',
    max_price_cents: rule.max_price_cents ?? '',
    contracts: rule.contracts ?? '',
    max_markets_per_day: rule.max_markets_per_day ?? '',
    daily_dollar_cap: rule.daily_dollar_cap ?? '',
    place_within_seconds: rule.place_within_seconds ?? '',
    enabled: rule.on === true,
  })
  const [state, setState] = useState({ busy: false, error: null, saved: false })
  function field(name, value) {
    setState(current => ({ ...current, saved: false }))
    setForm(current => ({ ...current, [name]: value }))
  }
  async function save() {
    setState({ busy: true, error: null, saved: false })
    try {
      await onSave({ ...form, series: 'KXBTC15M' })
      setState({ busy: false, error: null, saved: true })
    } catch (error) {
      setState({ busy: false, error: restReason(error), saved: false })
    }
  }
  return h('section', { className: 'fdesk-grid opening kalshi-opening' },
    h('div', { className: 'fdesk-card' },
      h('h2', { className: 'kalshi-kicker' }, 'Opening limits · you set this · an agent cannot'),
      h('div', { className: 'fdesk-rule-grid' },
        h('div', { className: 'fdesk-static' }, 'Series', h('span', { className: 'fdesk-static-value' }, 'KXBTC15M'), h('span', { className: 'fdesk-src' }, 'Fixed · the only series this rule reads')),
        h('label', null, 'Side',
          h('select', { value: form.side, onChange: event => field('side', event.target.value) },
            h('option', { value: 'yes' }, 'YES'),
            h('option', { value: 'no' }, 'NO'))),
        h('label', null, 'Max price ¢',
          h('input', { type: 'number', min: 1, max: 99, placeholder: 'not set', value: form.max_price_cents, onChange: event => field('max_price_cents', event.target.value) })),
        h('label', null, 'Contracts / market',
          h('input', { type: 'number', min: 1, placeholder: 'not set', value: form.contracts, onChange: event => field('contracts', event.target.value) })),
        h('label', null, 'Max markets / day',
          h('input', { type: 'number', min: 1, placeholder: 'not set', value: form.max_markets_per_day, onChange: event => field('max_markets_per_day', event.target.value) })),
        h('label', null, 'Daily dollar cap, $',
          h('input', { type: 'number', min: 0, step: '0.01', placeholder: 'not set', value: form.daily_dollar_cap, onChange: event => field('daily_dollar_cap', event.target.value) })),
        h('label', null, 'Place within, seconds of the open',
          h('input', { type: 'number', min: 1, max: 300, placeholder: 'not set', value: form.place_within_seconds, onChange: event => field('place_within_seconds', event.target.value) }))),
      h('div', { className: 'fdesk-switch' },
        h('span', { id: switchLabel }, 'Paper rule'),
        h('button', { type: 'button', role: 'switch', className: form.enabled ? 'on' : 'off', 'aria-checked': form.enabled ? 'true' : 'false', 'aria-labelledby': switchLabel, onClick: () => field('enabled', !form.enabled) }, form.enabled ? 'On' : 'Off')),
      h('div', { className: 'fdesk-actions' },
        h('button', { type: 'button', className: 'fdesk-btn primary', disabled: state.busy, onClick: save }, state.busy ? 'Saving…' : 'Save rule'),
        state.saved ? h('span', { className: 'fdesk-fine', style: { margin: 0, alignSelf: 'center' } }, 'Saved. Nothing was sent.') : null),
      state.error ? red(state.error) : null,
      h('p', { className: 'fdesk-fine' }, 'Save writes the rule into this desk’s ledger. Nothing is sent. The rule stays off until you turn it on; off, the next open is skipped and the log says so.'),
      h('div', { className: 'fdesk-facts stack', style: { marginTop: 8, marginBottom: 0 } },
        fact('kalshi.opening_limits_enabled', withoutKey('kalshi.opening_limits_enabled', openingEnabledLine(rule)), rule.on ? 'kalshi-on' : 'kalshi-null fdesk-null'),
        fact('kalshi.opening_place_within_seconds', withoutKey('kalshi.opening_place_within_seconds', openingWithinLine(rule)), rule.place_within_seconds == null ? 'kalshi-null fdesk-null' : undefined),
        fact('kalshi.opening_live_armed', withoutKey('kalshi.opening_live_armed', live.message || 'kalshi.opening_live_armed is NULL. Paper only.'), 'kalshi-null fdesk-null')),
      h('div', { className: 'fdesk-lockbox kalshi-arm-lock' },
        h('h3', null, 'Live arm'),
        h('p', { className: 'fdesk-read' }, armLine(form)),
        h('p', { className: 'kd-live-missing', 'data-live': 'not-installed' }, LIVE_NOT_INSTALLED),
        h('p', { className: 'fdesk-fine' }, 'This rule places paper orders only. An agent cannot arm this, size it, or time it. No tool can arm, size, or time this rule.'))),
    h('div', { className: 'fdesk-card' },
      h('h2', null, 'Paper book at each open · not a Kalshi receipt'),
      h('div', { className: 'fdesk-kpis two' },
        kpi('Fill rate', day && day.placed ? `${day.filled_contracts || 0} / ${day.placed_contracts || 0}` : '—'),
        kpi('Day P&L', day && day.placed && day.pnl_cents != null ? signed(day.pnl_cents) : '—', tone(day && day.placed ? day.pnl_cents : null)),
        kpi('Markets today', day && day.placed ? `${day.placed}${rule.max_markets_per_day ? ' / ' + rule.max_markets_per_day : ''}` : '0'),
        kpi('Dollars used', day && day.placed ? dollars((day.cost_cents || 0) + (day.fees_cents || 0)) : '—')),
      log.length
        ? h('div', { className: 'fdesk-table-wrap' }, h('table', { className: 'fdesk-table kalshi-opening-log' },
          h('thead', null, h('tr', null, ...['Window', 'Placed', 'Result', 'Fill', 'P&L'].map((name, index) => h('th', { key: `o-${index}` }, name)))),
          h('tbody', null, ...log.map((row, index) => h('tr', { key: `${row.ticker || 'skip'}-${index}` },
            row.ticker
              ? h('td', { className: 'kd-mcell', title: row.ticker }, ...marketLabel(nameOf(row.ticker), row.ticker, shortTicker(row.ticker)))
              : h('td', null, '—'),
            h('td', null, row.placed ? timeLabel(row.placed, shot.timezone) : '—'),
            h('td', null, h('span', { className: `fdesk-badge ${openingLogBadge(row.result)}` }, row.result), row.reason ? ` ${row.reason}` : ''),
            h('td', null, row.fill),
            h('td', { className: tone(row.pnl_cents) }, row.pnl_cents == null ? '—' : signed(row.pnl_cents)))))))
        : h('p', { className: 'fdesk-fine' }, 'No opening rows in this ledger.'),
      h('p', { className: 'fdesk-fine' }, `${day && day.placed
        ? `Today ${day.filled_contracts || 0}/${day.placed_contracts || 0} filled · P&L ${day.pnl_cents == null ? '—' : signed(day.pnl_cents)} ${day.before_fees ? 'before' : 'after'} fees · fees ${dollars(day.fees_cents || 0)}.`
        : 'No opening order today; a paper fill from the Paper ticket is not one.'} Not a receipt. One order per market. A restart must not place a second. Unfilled size dies at that close.`)),
  )
}

// The rule form seeds itself from the snapshot once, so it waits for the first read and starts over for another
// bot's desk rather than carry one bot's rule into the next.
function OpeningWidget({ state, store }) {
  if (!hasSnapshot(state.shot)) return readingLine()
  return h(Opening, { key: state.shot.owner || 'desk', shot: state.shot, nameOf: ticker => tickerName(state, store.now(), ticker), onSave: store.saveRule })
}

registerWidget({ id: 'opening', title: 'Opening limits', defaultOn: false, span: 12, minSpan: 4, dock: null, note: paperNote(), render: OpeningWidget })

// ---- widgets/realticket.mjs ----
// Real ticket: what a real order on the ticket draft would cost, and the desk's own sentence on sending one. It has
// no control: nothing here can send an order.

// The snapshot's own sentence: why Live cannot be chosen when it cannot, else what the desk says about sending a
// real order (the same words the top bar and the Account widget draw). Before the first read, LIVE_NOT_INSTALLED.
function liveReason(shot) {
  const live = shot && shot.modes && shot.modes.live
  if (live && live.available !== true && live.reason) return live.reason
  return (live && live.send_reason) || LIVE_NOT_INSTALLED
}

function RealTicket({ shot, ticket, market, words }) {
  const titleId = `kalshi-real-ticket-title${useId()}`
  const keys = (shot && shot.ticket) || {}
  const limit = ticket.limit !== '' && ticket.limit != null ? Number(ticket.limit) : askFor(market, ticket.side)
  const count = Number(ticket.count) || 1
  const amount = market && limit != null ? limit * count : null
  const paper = (shot && shot.paper) || {}
  const rate = paper.fee_rate != null
    ? paper.fee_rate
    : (shot && shot.paper_setup && shot.paper_setup.defaults ? shot.paper_setup.defaults.fee_rate : null)
  const fee = amount != null && rate != null ? feeEstimateCents(count, limit, rate) : null
  return h('section', { className: 'fdesk-modal kalshi-ticket', 'aria-labelledby': titleId },
    h('h3', { id: titleId }, 'Real ticket'),
    h('p', { className: 'kd-live-missing', 'data-live': 'not-installed' }, liveReason(shot)),
    h('div', { className: 'fdesk-amount' }, amount == null ? '—' : dollars(amount)),
    h('p', { className: 'fdesk-read' }, market
      ? `${String(ticket.side || 'yes').toUpperCase()} · ${count} contract${count === 1 ? '' : 's'} · limit ${limit == null ? '—' : limit + '¢'} · ${words} (${market.ticker})`
      : 'No open market in this read.'),
    h('p', { className: 'fdesk-fine' }, amount == null
      ? 'Nothing to price without a market.'
      : `A real order like this would cost ${dollars(amount)}${fee == null ? '' : `, plus about ${dollars(fee)} in taker fees at the schedule`}.`),
    h('div', { style: { margin: '12px 0' } },
      setrow('kalshi.api_key_id', `${keys.api_key_id || 'NULL'} · secret, never shown`, keys.api_key_id === 'set' ? undefined : 'kalshi-null fdesk-null'),
      setrow('kalshi.private_key', `${keys.private_key || 'NULL'} · secret, never shown`, keys.private_key === 'set' ? undefined : 'kalshi-null fdesk-null')),
    h('p', { className: 'fdesk-fine' }, 'Agents have no order tool. Paper trades go through the Paper ticket.'),
  )
}

function RealTicketWidget({ state, store }) {
  const market = selectedMarket(state)
  return h(RealTicket, { shot: state.shot, ticket: state.ticket, market, words: market ? namer(state, store.now())(market) : '' })
}

registerWidget({ id: 'realticket', title: 'Real ticket', defaultOn: false, span: 6, minSpan: 3, dock: null, render: RealTicketWidget })

// ---- widgets/contest.mjs ----
// Contest: the Kalshi Cup on paper. Before a start it says what the contest is in one line with the Start button (behind
// a confirm step) under it, then lists every player by group, one row each with its short label, its full rule opened
// in place on a press; while it runs it counts the open window down, says how the runner is, and
// keeps a sortable leaderboard with each player's live move this window; a player or a window opens in place.
// Every number comes from the files the contest runner writes; nothing here sends anything to Kalshi.

const RUNNING = new Set(['running', 'paused'])
const STATUS_WORDS = {
  running: 'Running',
  paused: 'Paused',
  finished: 'Finished',
  'waiting for a runner': 'Waiting for a runner: no contest runner has reported in the last 10 seconds',
}

function useCupState(cup) {
  const [state, setState] = useState(cup ? cup.state : null)
  useEffect(() => {
    if (!cup) return undefined
    const off = cup.subscribe(setState)
    const release = cup.use()
    setState(cup.state)
    return () => {
      off()
      release()
    }
  }, [cup])
  return state
}

function line(text, cls, key) {
  return h('p', { key, className: cls }, text)
}

function contestStatus(cupState) {
  const { now, board } = cupState
  const fresh = now && !now.stale
  return (fresh && now.status) || (board && board.cup.status) || (now && now.status) || null
}

// The contest's own clock: this computer's time moved by how far the runner's clock was ahead at the last read.
function serverNow(cupState) {
  return cupState.clock + cupState.nowSkew
}

function SentLine({ post, commands }) {
  if (!post || !commands.includes(post.command) || post.busy) return null
  return post.error ? line(post.error, 'kd-cup-red kd-cup-post') : line(post.said, 'kd-cup-ok kd-cup-post')
}

function HealthLines({ cupState }) {
  const lines = healthLines(cupState)
  if (!lines.length) return null
  return h('div', { className: 'kd-cup-health', role: 'status' },
    ...lines.map((item, index) => line(item.text, item.level === 'red' ? 'kd-cup-red' : item.level === 'amber' ? 'kd-cup-amber' : 'kd-cup-ok', `health-${index}`)))
}

function ReadErrors({ cupState }) {
  const { now, nowError, nowAt, board, boardError, boardAt, clock } = cupState
  const lines = []
  if (board && boardError) lines.push(line(`Could not read the standings: ${boardError}. The table below is from ${cupAge(clock - boardAt)} ago.`, 'kd-cup-amber', 'board'))
  if (now && nowError) lines.push(line(`Could not read what the runner is doing: ${nowError}. The live numbers are from ${cupAge(clock - nowAt)} ago.`, 'kd-cup-amber', 'now'))
  return lines.length ? h('div', { className: 'kd-cup-errors' }, ...lines) : null
}

// ---- not started ----------------------------------------------------------------------------------------------------

// A player's one-line words: its name, "Your strategy" on the owner's own, and its short label (rules_short.json).
// The same in the list before a start and in the standings after.
function playerWords(name, mine, short) {
  return [
    h('b', { key: 'name', className: 'kd-cup-pname' }, name),
    mine ? h('span', { key: 'mine', className: 'kd-cup-tag mine' }, 'Your strategy') : null,
    short ? h('span', { key: 'short', className: 'kd-cup-short' }, short) : null,
  ]
}

// One player, one row; pressing it (or Enter on it) opens its full sentence in place, and closes the one open before.
function PlayerRow({ rule, mine, open, onToggle, uid }) {
  const saysId = `kd-cup-says-${rule.id}${uid}`
  return h('li', { 'data-rule': rule.id, className: open ? 'open' : undefined },
    h('button', { type: 'button', className: 'kd-cup-row', 'aria-expanded': open ? 'true' : 'false', 'aria-controls': open ? saysId : undefined, onClick: onToggle },
      ...playerWords(playerName(rule.id, rule.owner), mine, rule.short)),
    open ? h('p', { id: saysId, className: 'kd-cup-says' }, rule.says) : null)
}

function NotStarted({ cup, cupState }) {
  const [confirm, setConfirm] = useState(false)
  const [openId, setOpenId] = useState(null)
  const uid = useId()
  const whyId = `kd-cup-start-why${uid}`
  const { board, rules, rulesError, post } = cupState
  const about = board.cup.about_hours
  const target = board.cup.target
  const busy = Boolean(post && post.busy && post.command === 'start')
  const groups = ruleGroups(rules)
  const count = rules && Array.isArray(rules.rules) ? rules.rules.length : null
  return h('div', { className: 'kd-cup-start' },
    h('p', { className: 'kd-cup-summary' }, `${count == null ? 'Every strategy' : `${count} strategies`}, luck controls included, play the same Bitcoin markets side by side on paper for ${target} windows (15-minute and hourly), about ${about} hours.`),
    confirm
      ? h('div', { className: 'kd-cup-confirm', role: 'group', 'aria-label': 'Confirm the start' },
        h('p', null, `Starts now and runs about ${about} hours. Paper money only. Nothing is sent to Kalshi.`),
        h('div', { className: 'kd-cup-bar' },
          h('button', { type: 'button', className: 'kd-ghost', onClick: () => { setConfirm(false); cup.start() } }, 'Yes, start the contest'),
          h('button', { type: 'button', className: 'kd-ghost', onClick: () => setConfirm(false) }, 'Cancel')))
      : h('div', { className: 'kd-cup-bar' },
        h('button', { type: 'button', className: 'kd-ghost', disabled: busy, 'aria-describedby': busy ? whyId : undefined, onClick: () => setConfirm(true) }, 'Start contest'),
        busy ? h('span', { id: whyId, className: 'kd-cup-fine' }, 'Sending the start…') : null),
    h(SentLine, { post, commands: ['start'] }),
    board.runner && board.runner.state === 'no runner' ? line('No contest runner is running on this machine right now.', 'kd-cup-amber') : null,
    h('p', { className: 'kd-cup-fine' }, 'Each strategy bets by its own written rule. The luck controls show what chance alone makes, so a strategy only counts as better when it beats the best of them by more than luck could explain. Money is paper money; Kalshi is only read for prices. Press a player to read its rule.'),
    rulesError && !rules ? line(`Could not read the strategies: ${rulesError}`, 'kd-cup-red') : null,
    !rules && !rulesError ? line('Reading the strategies…', 'kd-cup-fine') : null,
    ...groups.map(group => h('section', { key: group.id, className: 'kd-cup-group', 'data-group': group.id },
      h('h3', null, `${group.title} (${group.rules.length})`),
      group.rules.length
        ? h('ul', null, ...group.rules.map(rule => h(PlayerRow, {
          key: rule.id,
          rule,
          uid,
          mine: rule.id === rules.primary,
          open: openId === rule.id,
          onToggle: () => setOpenId(openId === rule.id ? null : rule.id),
        })))
        : line('None in this contest.', 'kd-cup-fine'))),
  )
}

// ---- running ----------------------------------------------------------------------------------------------------------

function WindowClocks({ cupState }) {
  const { now } = cupState
  const open = openWindows(now)
  const target = (now && now.target) || cupState.board.cup.target
  if (!open.length) {
    const scored = now ? now.scored : cupState.board.cup.scored
    return h('p', { className: 'kd-cup-clock' }, `No window open: ${scored} of ${target} scored; the next opens on the quarter hour.`)
  }
  const at = serverNow(cupState)
  return h('div', { className: 'kd-cup-clocks' },
    ...open.map(window => h('div', { key: window.id, 'data-window': window.id },
      h('p', { className: 'kd-cup-clock' }, `Window ${window.number} of ${target} · closes in ${cupCountdown(window.closes_ms - at)}`),
      h('p', { className: 'kd-cup-fine' }, `${windowWords(window)}${window.void ? '; voided, it does not count' : ''}`))))
}

function RunControls({ cup, cupState, status }) {
  const { post, board, now } = cupState
  const whyId = `kd-cup-run-why${useId()}`
  const paused = board ? Boolean(board.cup.paused) : Boolean(now && now.paused)
  const busy = Boolean(post && post.busy && (post.command === 'pause' || post.command === 'resume'))
  const why = busy ? `Sending the ${post.command}…` : RUNNING.has(status) ? null : `Pause works while the contest runs; it is ${status}.`
  return h('div', { className: 'kd-cup-run' },
    paused ? line('Paused: open positions are kept; no new bets', 'kd-cup-amber kd-cup-paused') : null,
    h('div', { className: 'kd-cup-bar' },
      h('button', {
        type: 'button',
        className: 'kd-ghost',
        disabled: Boolean(why),
        'aria-describedby': why ? whyId : undefined,
        onClick: () => (paused ? cup.resume() : cup.pause()),
      }, paused ? 'Resume' : 'Pause'),
      why ? h('span', { id: whyId, className: 'kd-cup-fine' }, why) : null),
    h(SentLine, { post, commands: ['pause', 'resume'] }),
  )
}

// ---- the leaderboard -------------------------------------------------------------------------------------------------

function cupStakeText(row) {
  if (!row.peak_stake) return '—'
  return `${row.peak_stake} (${cupMoney(row.peak_stake_cc)})`
}

const CELLS = {
  rank: row => (row.rank == null ? '—' : String(row.rank)),
  net: row => cupSigned(row.net_cc),
  trades: row => String(row.trades),
  record: row => `${row.wins}–${row.losses}`,
  risk: row => (row.atRisk ? cupMoney(row.atRisk) : '$0.00'),
  stake: cupStakeText,
  run: row => String(row.longest_losing_run || 0),
  status: row => row.standing_text || row.status,
}

function cupTone(cc) {
  if (cc == null) return ''
  return cc > 0 ? 'up' : cc < 0 ? 'down' : ''
}

function Leaderboard({ cupState, live, showLive, onOpen, dim, look, setLook }) {
  const { sort, all } = look
  const setSort = next => setLook({ ...look, sort: next })
  const setAll = next => setLook({ ...look, all: next })
  const { board, rules } = cupState
  const shorts = shortLabels(rules)
  const rows = board.tables.combined || []
  if (!rows.length) return line(board.standings_note || 'No standings yet.', 'kd-cup-fine')
  const columns = CUP_COLUMNS.filter(column => showLive || column.key !== 'live')
  const shown = leaderRows(rows, { primary: board.cup.primary, group: board.cup.primary_group || [], live, sort, all })
  const sortBy = column => setSort(sort.key === column.key ? { key: column.key, dir: sort.dir === 'asc' ? 'desc' : 'asc' } : { key: column.key, dir: column.first })
  return h('div', { className: `kd-cup-board${dim ? ' kd-cup-dim' : ''}` },
    h('div', { className: 'kd-cup-wrap' },
      h('table', { className: 'kd-cup-table', 'aria-label': 'Contest leaderboard' },
        h('thead', null, h('tr', null, ...columns.map(column => h('th', {
          key: column.key,
          scope: 'col',
          'aria-sort': sort.key === column.key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none',
        }, h('button', { type: 'button', 'aria-label': `Sort by ${column.label}`, onClick: () => sortBy(column) },
          column.label, sort.key === column.key ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''))))),
        h('tbody', null, ...shown.rows.map(row => h('tr', {
          key: `${row.id}${row.comparison ? '-luck' : ''}`,
          'data-player': row.id,
          className: [row.tag === 'Your strategy' ? 'mine' : '', row.comparison ? 'comparison' : ''].filter(Boolean).join(' ') || undefined,
        }, ...columns.map(column => {
          if (column.key === 'player') {
            return h('td', { key: 'player', className: 'wide' },
              h('button', { type: 'button', className: 'kd-cup-name', 'aria-label': `Open ${row.name}`, onClick: () => onOpen(row.id) }, row.name),
              h('span', { className: `kd-cup-tag${row.tag === 'Your strategy' ? ' mine' : ''}` }, row.comparison ? `${row.tag}, shown for comparison` : row.tag),
              shorts[row.id] ? h('span', { className: 'kd-cup-short' }, shorts[row.id]) : null)
          }
          if (column.key === 'live') return h('td', { key: 'live', className: 'kd-cup-live wide', 'data-label': column.label }, row.live)
          const cls = column.key === 'net' ? cupTone(row.net_cc) : undefined
          return h('td', { key: column.key, className: cls, 'data-label': column.label }, CELLS[column.key](row))
        })))))),
    shown.hidden || all
      ? h('div', { className: 'kd-cup-bar' },
        h('button', { type: 'button', className: 'kd-ghost', onClick: () => setAll(!all) }, all ? `Show the top ${CUP_TOP}` : `Show all ${shown.total} players`),
        all ? null : h('span', { className: 'kd-cup-fine' }, `${shown.hidden} more not shown.`))
      : null,
    h('p', { className: 'kd-cup-fine' }, 'Ranked by net per contract per window, after fees. Your strategy is pinned first; the best luck control is always shown.'),
  )
}

function WindowsList({ board, onOpen }) {
  const windows = (board.windows || []).filter(window => window.n != null)
  if (!windows.length) return line('No window has been played yet.', 'kd-cup-fine')
  let scored = 0
  const items = windows.map(window => {
    if (window.scored) scored += 1
    const state = window.void ? `void: ${window.void}` : window.scored ? `scored, window ${scored}` : window.closed ? 'closed, being scored' : 'open'
    return { window, state }
  }).reverse()
  return h('ul', { className: 'kd-cup-windows' },
    ...items.map(({ window, state }) => h('li', { key: window.id, 'data-window': window.id },
      h('button', { type: 'button', className: 'kd-cup-name', 'aria-label': `Open the ${windowWords(window)}`, onClick: () => onOpen(window.id) }, windowWords(window)),
      h('span', { className: 'kd-cup-tag' }, state))))
}

// ---- a player -------------------------------------------------------------------------------------------------------

function PlayerDetail({ cup, cupState, id, onBack, onWindow }) {
  const { board, players, clock } = cupState
  const row = (board.tables.combined || []).find(item => item.id === id)
  const name = playerName(id, row && row.owner)
  const detail = players[id] || {}
  const body = detail.body
  return h('section', { className: 'kd-cup-player', 'data-player-detail': id },
    h('div', { className: 'kd-cup-bar' }, h('button', { type: 'button', className: 'kd-ghost', onClick: onBack }, 'Back to leaderboard')),
    h('h3', null, name, row && id === board.cup.primary ? h('span', { className: 'kd-cup-tag mine' }, 'Your strategy') : null),
    h('p', null, (body && body.says) || (row && row.says) || ''),
    row
      ? h('dl', { className: 'kd-cup-facts' }, ...rowFacts(row).map(([label, value]) => h('div', { key: label }, h('dt', null, label), h('dd', null, value))))
      : line('This player has no standings row yet.', 'kd-cup-fine'),
    h('h3', null, 'Window by window'),
    detail.error ? line(`Could not read ${name}'s windows: ${detail.error}${body ? `. Showing what was read ${cupAge(clock - detail.at)} ago.` : ''}`, body ? 'kd-cup-amber' : 'kd-cup-red') : null,
    detail.error ? h('div', { className: 'kd-cup-bar' }, h('button', { type: 'button', className: 'kd-ghost', onClick: () => cup.openPlayer(id) }, `Read ${name} again`)) : null,
    !body && !detail.error ? line(`Reading ${name}'s windows…`, 'kd-cup-fine') : null,
    body ? h(LadderTable, { body, onWindow, dim: Boolean(detail.error) }) : null,
  )
}

function LadderTable({ body, onWindow, dim }) {
  if (!body.windows.length) return line('No window counted for this player yet.', 'kd-cup-fine')
  return h('div', { className: dim ? 'kd-cup-dim' : undefined },
    h('p', { className: 'kd-cup-fine' }, body.ladder_path.length ? `Bets in order: ${body.ladder_path.join(', ')} contracts.` : 'No bet yet.'),
    h('div', { className: 'kd-cup-wrap' },
      h('table', { className: 'kd-cup-table', 'aria-label': 'Stake ladder' },
        h('thead', null, h('tr', null, ...['Window', 'Bet', 'Result', 'Net', 'Next bet'].map(label => h('th', { key: label, scope: 'col' }, label)))),
        h('tbody', null, ...body.windows.map(item => h('tr', { key: item.window, 'data-window': item.window },
          h('td', { className: 'wide' }, h('button', { type: 'button', className: 'kd-cup-name', 'aria-label': `Open the ${windowWords(item)}`, onClick: () => onWindow(item.window) }, windowWords(item))),
          h('td', { 'data-label': 'Bet' }, item.bet == null ? '—' : String(item.bet)),
          h('td', { 'data-label': 'Result' }, item.result === 'void' ? `void: ${item.void}` : item.result === 'did not trade' && item.skip_reason ? `did not trade: ${item.skip_reason}` : item.result),
          h('td', { 'data-label': 'Net', className: cupTone(item.net_cc) }, item.net_cc == null ? '—' : cupSigned(item.net_cc)),
          h('td', { 'data-label': 'Next bet' }, item.next_bet == null ? '—' : `${item.next_bet}${item.at_cap ? ' (at the cap)' : ''}`)))))),
  )
}

// ---- a window -------------------------------------------------------------------------------------------------------

function cupUsd(text) {
  const value = Number(text)
  return Number.isFinite(value) ? `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : String(text)
}

function legLine(leg) {
  if (leg.line == null) return '—'
  return leg.cap == null ? cupUsd(leg.line) : `${cupUsd(leg.line)} to ${cupUsd(leg.cap)}`
}

const EVENT_WORDS = { window_open: 'window opened', window_close: 'window closed', decision: 'decided', fill: 'filled', skip: 'skipped', settle: 'settled', void: 'voided', problem: 'problem', runner_gap: 'runner was down' }

// One log line in words: "1:10 PM filled Double down: buy YES 1 at 41¢ (entry)".
function cupEventWords(event, owners) {
  const parts = [event.ts_ms ? cupClock(event.ts_ms) : null, EVENT_WORDS[event.kind] || event.kind.replace(/_/g, ' ')]
  if (event.strategy) parts.push(`${playerName(event.strategy, owners[event.strategy])}:`)
  else if (event.ticker) parts.push(event.ticker)
  parts.push(event.action, event.side && String(event.side).toUpperCase(), event.contracts, event.price && `at ${cupPrice(event.price)}`)
  const why = event.why || event.reason || event.result
  return parts.filter(item => item != null && item !== '').join(' ') + (why ? ` (${why})` : '')
}

function WindowDetail({ cup, cupState, id, backLabel, onBack }) {
  const { windows, board, clock } = cupState
  const detail = windows[id] || {}
  const summary = detail.body && detail.body.summary
  const owners = Object.fromEntries((board.tables.combined || []).map(row => [row.id, row.owner]))
  const nets = summary ? Object.entries(summary.nets_cc).sort((a, b) => (b[1] ?? -Infinity) - (a[1] ?? -Infinity)) : []
  const state = !summary ? '' : summary.void ? `void: ${summary.void}` : Object.keys(summary.settles).length ? 'settled' : summary.closed ? 'closed, waiting on the result' : 'open'
  return h('section', { className: 'kd-cup-window', 'data-window-detail': id },
    h('div', { className: 'kd-cup-bar' }, h('button', { type: 'button', className: 'kd-ghost', onClick: onBack }, backLabel)),
    detail.error ? line(`Could not read this window: ${detail.error}${summary ? `. Showing what was read ${cupAge(clock - detail.at)} ago.` : ''}`, summary ? 'kd-cup-amber' : 'kd-cup-red') : null,
    detail.error ? h('div', { className: 'kd-cup-bar' }, h('button', { type: 'button', className: 'kd-ghost', onClick: () => cup.openWindow(id) }, 'Read this window again')) : null,
    !summary && !detail.error ? line('Reading the window…', 'kd-cup-fine') : null,
    summary
      ? h('div', { className: detail.error ? 'kd-cup-dim' : undefined },
        h('h3', null, `${windowWords(summary)}: ${state}`),
        h('div', { className: 'kd-cup-wrap' },
          h('table', { className: 'kd-cup-table', 'aria-label': 'Markets in this window' },
            h('thead', null, h('tr', null, ...['Market', 'Role', 'Line', 'Result'].map(label => h('th', { key: label, scope: 'col' }, label)))),
            h('tbody', null, ...summary.legs.map(leg => h('tr', { key: leg.ticker },
              h('td', { className: 'wide' }, leg.ticker),
              h('td', { 'data-label': 'Role' }, leg.role),
              h('td', { 'data-label': 'Line' }, legLine(leg)),
              h('td', { 'data-label': 'Result' }, summary.settles[leg.ticker] ? String(summary.settles[leg.ticker]).toUpperCase() : 'not settled yet')))))),
        h('h3', null, 'Who made what'),
        nets.length
          ? h('ul', { className: 'kd-cup-nets' }, ...nets.map(([player, net]) => h('li', { key: player, 'data-player': player },
            `${playerName(player, owners[player])}: `,
            h('b', { className: cupTone(net) }, net == null ? 'waiting on the result' : cupSigned(net)))))
          : line('No player traded in this window.', 'kd-cup-fine'),
        h('details', null,
          h('summary', null, `Every event in this window (${detail.body.events.length})`),
          h('ol', { className: 'kd-cup-events' }, ...detail.body.events.map((event, index) => h('li', { key: `${index}` }, cupEventWords(event, owners))))))
      : null,
  )
}

// ---- the widget -----------------------------------------------------------------------------------------------------

function Running({ cup, cupState, status, onPlayer, onWindow, look, setLook }) {
  const { tab } = look
  const setTab = next => setLook({ ...look, tab: next })
  const { now, board, nowError } = cupState
  const showLive = RUNNING.has(status)
  const live = now && !now.stale && showLive ? livePlayers(now) : {}
  const finished = status === 'finished'
  return h('div', { className: 'kd-cup-running' },
    finished
      ? h('div', { className: 'kd-cup-finished' },
        h('p', { className: 'kd-cup-clock' }, `Contest finished: ${board.cup.scored} windows`),
        h('p', { className: 'kd-cup-summary' }, finishedSummary(board)))
      : h('div', { className: nowError && now ? 'kd-cup-dim' : undefined },
        h('div', { className: 'kd-cup-head' },
          h('b', { className: 'kd-cup-status' }, STATUS_WORDS[status] || status),
          h('span', { className: 'kd-cup-fine' }, `${board.cup.scored} of ${board.cup.target} windows scored; started ${board.cup.starts_at ? cupClock(board.cup.starts_at) : '—'}.`)),
        RUNNING.has(status) ? h(WindowClocks, { cupState }) : null),
    finished ? null : h(HealthLines, { cupState }),
    finished ? null : h(RunControls, { cup, cupState, status }),
    board.standings_note ? line(board.standings_note, 'kd-cup-amber kd-cup-behind') : null,
    board.verdict && board.verdict.text && !finished ? line(`Luck test: ${board.verdict.text}`, 'kd-cup-fine kd-cup-verdict') : null,
    h('div', { className: 'kd-cup-tabs', role: 'tablist', 'aria-label': 'Contest' },
      ...[['leaderboard', 'Leaderboard'], ['windows', 'Windows']].map(([id, label]) => h('button', {
        key: id, type: 'button', role: 'tab', 'data-tab': id, 'aria-selected': tab === id ? 'true' : 'false', onClick: () => setTab(id),
      }, label))),
    h('div', { role: 'tabpanel', 'aria-label': tab === 'leaderboard' ? 'Leaderboard' : 'Windows' },
      tab === 'leaderboard'
        ? h(Leaderboard, { cupState, live, showLive, onOpen: onPlayer, dim: Boolean(cupState.boardError), look, setLook })
        : h(WindowsList, { board, onOpen: onWindow })),
  )
}

function ContestWidget({ store }) {
  const cup = cupOf(store)
  const cupState = useCupState(cup)
  const [view, setView] = useState({ page: 'board', id: null, from: null })
  const [look, setLook] = useState({ tab: 'leaderboard', sort: { key: 'net', dir: 'desc' }, all: false })
  if (!cup || !cupState) return line('This desk has no contest source; the plugin did not bind one.', 'kd-cup-red')
  const { board, boardError } = cupState
  let body
  if (!board) {
    body = boardError
      ? h('div', null,
        line(`Could not read the contest: ${boardError}`, 'kd-cup-red'),
        h('div', { className: 'kd-cup-bar' }, h('button', { type: 'button', className: 'kd-ghost', onClick: () => cup.retry() }, 'Try again')))
      : line('Reading the contest…', 'kd-cup-fine')
  } else {
    const status = contestStatus(cupState)
    const openPlayer = id => {
      setView({ page: 'player', id, from: null })
      cup.openPlayer(id)
    }
    const openWindow = from => id => {
      setView({ page: 'window', id, from })
      cup.openWindow(id)
    }
    if (status === 'not started') body = h(NotStarted, { cup, cupState })
    else if (view.page === 'player') body = h(PlayerDetail, { cup, cupState, id: view.id, onBack: () => setView({ page: 'board', id: null, from: null }), onWindow: openWindow(view.id) })
    else if (view.page === 'window') {
      const owner = view.from && (board.tables.combined || []).find(row => row.id === view.from)
      body = h(WindowDetail, {
        cup,
        cupState,
        id: view.id,
        backLabel: view.from ? `Back to ${playerName(view.from, owner && owner.owner)}` : 'Back to leaderboard',
        onBack: () => (view.from ? setView({ page: 'player', id: view.from, from: null }) : setView({ page: 'board', id: null, from: null })),
      })
    } else body = h(Running, { cup, cupState, status, onPlayer: openPlayer, onWindow: openWindow(null), look, setLook })
  }
  return h('section', { className: 'kd-cup' },
    h('style', null, CONTEST_CSS),
    board && board.cup.test_data ? h('div', { className: 'kd-cup-bar' }, h('span', { className: 'kd-testdata', role: 'note' }, 'TEST DATA (not the market)')) : null,
    board ? h(ReadErrors, { cupState }) : null,
    body,
    h('p', { className: 'kd-cup-fine' }, 'Paper money only. Nothing is sent to Kalshi.'),
  )
}

registerWidget({ id: 'contest', title: 'Contest', defaultOn: true, span: 12, minSpan: 6, dock: null, note: paperNote(), render: ContestWidget })

// ---- widgets/account.mjs ----
// Account: connect the owner's Kalshi account from the desk. The desk makes the key pair on this computer and shows
// only the public key; the owner registers it on Kalshi and pastes back the Key ID Kalshi shows; a test reads the
// balance and the key's scopes, never an order. A private key is never asked for, shown or pasted. Works the same
// in the Desktop pane and in a phone's browser: plain links, navigator.clipboard with a select fallback, controls
// big enough to tap. It reads /live/status once on mount and after each of its own writes, never on a timer.

const KALSHI_KEYS_PAGE = { production: 'https://kalshi.com/account/profile', demo: 'https://demo.kalshi.co/account/profile' }
const ENV_WORDS = { production: 'Production', demo: 'Demo' }
const PASTE_STEPS = 'Kalshi → Profile Settings → API Keys → Create New API Key → paste into the public key field. Tick read only if you only want to see your account here.'
const CAPS_WHY = 'Caps are the most Live may spend: one order, and all orders in a day (Central time), each counting the worst-case fee.'

function accountWhen(iso, timeZone) {
  if (!iso) return '—'
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return '—'
  try {
    return new Intl.DateTimeFormat('en-US', { timeZone: timeZone || undefined, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' }).format(when)
  } catch {
    return when.toISOString().slice(0, 16).replace('T', ' ') + ' UTC'
  }
}

const capText = cents => (cents == null ? '' : `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`)

// Copy through the browser's own clipboard; where that is refused or missing, select the key so a person can copy
// it by hand, and say so on screen.
async function copyPublicKey(text, box) {
  try {
    if (!globalThis.navigator || !navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') throw new Error('no clipboard')
    await navigator.clipboard.writeText(text)
    return { copied: true, said: 'Public key copied.' }
  } catch {
    if (box) {
      box.focus()
      box.select()
    }
    return { copied: false, said: 'This browser did not let the desk copy. The public key is selected: copy it with Ctrl+C, or press and hold, then Copy.' }
  }
}

function Steps({ account, env, busy, run, store, timeZone }) {
  const box = useRef(null)
  const [keyId, setKeyId] = useState('')
  const [copied, setCopied] = useState(null)
  const [replacing, setReplacing] = useState(false)
  const made = account.state === 'key_made'
  const damaged = account.state === 'damaged'
  async function create(replace) {
    setReplacing(false)
    setCopied(null)
    await run(() => store.liveWrite('/live/key/generate', { environment: env, replace }))
  }
  async function saveAndTest() {
    const saved = await run(() => store.liveWrite('/live/key/id', { environment: env, api_key_id: keyId.trim() }))
    if (saved) {
      setKeyId('')
      await run(() => store.liveWrite('/live/key/test', { environment: env }), true)
    }
  }
  async function chooseEnvironment(next) {
    if (next === env) return
    await run(() => store.liveWrite('/settings', { setting: 'kalshi.live_environment', value: next }))
  }
  return h('ol', { className: 'kd-acct-steps' },
    h('li', { className: 'kd-acct-step', 'data-step': '1' },
      h('h4', null, 'Create a key on this computer'),
      h('div', { className: 'kd-acct-envs', role: 'radiogroup', 'aria-label': 'Kalshi account' },
        ...['production', 'demo'].map(name => h('button', {
          key: name,
          type: 'button',
          role: 'radio',
          className: 'kd-acct-env',
          'aria-checked': env === name ? 'true' : 'false',
          disabled: busy,
          onClick: () => chooseEnvironment(name),
        }, ENV_WORDS[name]))),
      damaged
        ? h('div', { className: 'kd-acct-row' },
          h('p', { className: 'kalshi-null fdesk-null', 'data-account-problem': 'true' }, account.problem),
          h('button', { type: 'button', className: 'kd-ghost kd-acct-btn', disabled: busy, onClick: () => run(() => store.liveWrite('/live/key/clear', { environment: env })) }, 'Disconnect'))
        : null,
      made
        ? h('p', { className: 'fdesk-fine' }, `Key made ${accountWhen(account.created_ts, timeZone)}. Fingerprint `, h('span', { className: 'kd-acct-fp' }, account.fingerprint), '.')
        : null,
      account.state === 'none'
        ? h('button', { type: 'button', className: 'fdesk-btn kd-acct-btn', disabled: busy, onClick: () => create(false) }, 'Create a key on this computer')
        : replacing
          ? h('div', { className: 'kd-acct-confirm', role: 'group', 'aria-label': 'Replace the key' },
            h('p', null, 'A new key replaces this one. Kalshi will need the new public key.'),
            h('button', { type: 'button', className: 'fdesk-btn kd-acct-btn', disabled: busy, onClick: () => create(true) }, 'Replace the key'),
            h('button', { type: 'button', className: 'kd-ghost kd-acct-btn', onClick: () => setReplacing(false) }, 'Keep this key'))
          : h('button', { type: 'button', className: 'kd-ghost kd-acct-btn', disabled: busy, onClick: () => setReplacing(true) }, 'Create a new key')),
    h('li', { className: 'kd-acct-step', 'data-step': '2' },
      h('h4', null, 'Register the public key on Kalshi'),
      made
        ? h('div', null,
          h('label', { className: 'kd-acct-label', htmlFor: `kd-acct-pem-${env}` }, 'Public key'),
          h('textarea', { id: `kd-acct-pem-${env}`, ref: box, className: 'kd-acct-pem', readOnly: true, rows: 4, value: account.public_key_pem || '', spellCheck: false }),
          h('button', {
            type: 'button',
            className: 'fdesk-btn kd-acct-btn',
            onClick: async () => setCopied(await copyPublicKey(account.public_key_pem || '', box.current)),
          }, 'Copy public key'),
          copied ? h('p', { className: copied.copied ? 'fdesk-fine' : 'kd-acct-said', role: 'status' }, copied.said) : null)
        : h('p', { className: 'fdesk-fine' }, 'The public key shows here once the key is made.'),
      h('p', { className: 'kd-acct-paste' }, PASTE_STEPS),
      h('a', { className: 'kd-acct-link', href: KALSHI_KEYS_PAGE[env], target: '_blank', rel: 'noopener' }, "Open Kalshi's API keys page")),
    h('li', { className: 'kd-acct-step', 'data-step': '3' },
      h('h4', null, 'Paste the Key ID Kalshi shows you'),
      made
        ? h('form', { className: 'kd-acct-row', onSubmit: event => { event.preventDefault(); saveAndTest() } },
          h('label', { className: 'kd-acct-label', htmlFor: `kd-acct-id-${env}` }, 'Key ID'),
          h('input', { id: `kd-acct-id-${env}`, className: 'kd-acct-input', type: 'text', autoComplete: 'off', spellCheck: false, value: keyId, onChange: event => setKeyId(event.target.value) }),
          h('button', { type: 'submit', className: 'fdesk-btn kd-acct-btn', disabled: busy || !keyId.trim() }, 'Save and test'))
        : h('p', { className: 'fdesk-fine' }, 'After step 2, Kalshi shows a Key ID. It goes here.')))
}

function Connected({ account, status, busy, run, store, timeZone }) {
  const [asking, setAsking] = useState(false)
  const env = account.environment
  async function disconnect() {
    setAsking(false)
    await run(() => store.liveWrite('/live/key/clear', { environment: env }))
  }
  return h('div', { className: 'kd-acct-connected' },
    h('div', { className: 'fdesk-facts stack' },
      h('div', null, h('span', null, 'Kalshi'), h('b', null, ENV_WORDS[env] || env)),
      h('div', null, h('span', null, 'Fingerprint'), h('b', { className: 'kd-acct-fp' }, account.fingerprint)),
      h('div', null, h('span', null, 'This key'), h('b', { 'data-scopes': account.can_trade == null ? 'unknown' : String(account.can_trade) }, account.scopes_text)),
      h('div', null, h('span', null, 'Last test'), h('b', null, account.tested_ts ? `${accountWhen(account.tested_ts, timeZone)} · ${account.test_message}` : 'Not tested yet'))),
    h('div', { className: 'kd-acct-row' },
      h('button', { type: 'button', className: 'fdesk-btn kd-acct-btn', disabled: busy, onClick: () => run(() => store.liveWrite('/live/key/test', { environment: env }), true) }, 'Test again'),
      asking
        ? h('div', { className: 'kd-acct-confirm', role: 'group', 'aria-label': 'Disconnect' },
          h('p', null, `Disconnect your Kalshi ${ENV_WORDS[env] || env} key? Live orders stop and this computer forgets the key. Delete it on Kalshi too.`),
          h('button', { type: 'button', className: 'fdesk-btn kd-acct-btn kd-acct-danger', disabled: busy, onClick: disconnect }, 'Yes, disconnect'),
          h('button', { type: 'button', className: 'kd-ghost kd-acct-btn', onClick: () => setAsking(false) }, 'Keep it connected'))
        : h('button', { type: 'button', className: 'kd-ghost kd-acct-btn', disabled: busy, onClick: () => setAsking(true) }, 'Disconnect')),
    h(Caps, { status, busy, run, store }))
}

function Caps({ status, busy, run, store }) {
  const [order, setOrder] = useState(capText(status.order_cap_cents))
  const [daily, setDaily] = useState(capText(status.daily_cap_cents))
  const live = status.mode === 'live'
  const shown = status.order_cap_cents == null || status.daily_cap_cents == null
    ? 'No caps are set.'
    : `$${capText(status.order_cap_cents)} an order · $${capText(status.daily_cap_cents)} a day`
  return h('section', { className: 'kd-acct-caps', 'aria-label': 'Caps' },
    h('h4', null, 'Caps'),
    h('p', { className: 'fdesk-fine' }, CAPS_WHY),
    live
      ? h('form', { className: 'kd-acct-row', onSubmit: event => { event.preventDefault(); run(() => store.liveWrite('/live/arm', { order_cap_usd: order.trim(), daily_cap_usd: daily.trim(), environment: status.environment })) } },
        h('label', { className: 'kd-acct-label', htmlFor: 'kd-acct-order-cap' }, 'Per order, $'),
        h('input', { id: 'kd-acct-order-cap', className: 'kd-acct-input kd-acct-money', type: 'text', inputMode: 'decimal', value: order, onChange: event => setOrder(event.target.value) }),
        h('label', { className: 'kd-acct-label', htmlFor: 'kd-acct-daily-cap' }, 'Per day, $'),
        h('input', { id: 'kd-acct-daily-cap', className: 'kd-acct-input kd-acct-money', type: 'text', inputMode: 'decimal', value: daily, onChange: event => setDaily(event.target.value) }),
        h('button', { type: 'submit', className: 'fdesk-btn kd-acct-btn', disabled: busy || !order.trim() || !daily.trim() }, 'Save caps'))
      : h('p', { className: 'fdesk-fine', 'data-caps': 'paper' }, `${shown} Choose Live in the top bar to set them.`))
}

function Account({ state, store }) {
  const [status, setStatus] = useState(null)
  const [readError, setReadError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [said, setSaid] = useState(null)
  const alive = useRef(true)
  async function read() {
    try {
      const next = await store.liveRead('/live/status')
      if (alive.current) {
        setStatus(next)
        setReadError(null)
      }
    } catch (failure) {
      if (alive.current) setReadError(restReason(failure))
    }
  }
  useEffect(() => {
    alive.current = true
    read()
    return () => { alive.current = false }
  }, [])
  // One write, then one read of the account. A test answers in its own sentence, shown whether it passed or not.
  async function run(write, saysResult = false) {
    setBusy(true)
    setError(null)
    setSaid(null)
    let answer = null
    try {
      answer = await write()
      if (saysResult && alive.current && answer && answer.message) setSaid({ ok: answer.ok === true, text: answer.message })
    } catch (failure) {
      if (alive.current) setError(restReason(failure))
    }
    await read()
    if (alive.current) setBusy(false)
    return answer
  }
  const timeZone = state.shot && state.shot.timezone
  if (readError && !status) return h('p', { className: 'kalshi-null fdesk-null', role: 'alert' }, readError)
  if (!status) return h('p', { className: 'fdesk-fine', role: 'status' }, 'Reading your Kalshi account…')
  const account = status.account || { state: 'none', environment: status.environment }
  const env = status.environment || account.environment || 'production'
  return h('div', { className: 'kd-acct', 'data-account': account.state },
    account.state === 'connected'
      ? h(Connected, { account, status, busy, run, store, timeZone })
      : h(Steps, { account, env, busy, run, store, timeZone }),
    said ? h('p', { className: said.ok ? 'kd-acct-ok' : 'kd-acct-said', role: 'status', 'data-test-result': said.ok ? 'ok' : 'failed' }, said.text) : null,
    error ? h('p', { className: 'kalshi-null fdesk-null kd-acct-error', role: 'alert' }, error) : null,
    status.mode === 'live'
      ? h('p', { className: 'kd-acct-send', 'data-armed': status.armed ? 'yes' : 'no' }, status.armed
        ? `Armed: caps $${capText(status.order_cap_cents)} per order, $${capText(status.daily_cap_cents)} per day.`
        : `Not armed: ${status.armed_reason}`)
      : null,
    status.mode === 'live' && status.send_reason
      ? h('p', { className: 'kd-acct-send', 'data-send': status.send_ready ? 'ready' : 'off' }, status.send_reason)
      : null)
}

registerWidget({ id: 'account', title: 'Account', defaultOn: false, span: 6, minSpan: 3, dock: null, render: Account })

// ---- topbar.mjs ----
// The desk's top bar: whose book this is, the paper cash, the desk's one mode (Paper | Live), a TEST DATA label
// when it reads from a stand-in, and the LIVE chip (clock with seconds and each lane's age: book, listed quote,
// spot). When the feed is slow or wrong the chip says Delayed and ONE plain sentence sits in an amber line under the
// bar, the worst lane's. It never says Live about stale numbers. In the pane it also opens the full /kalshi page. It
// stays at the top while the canvas scrolls.

const MODE_WORDS = { paper: 'Paper', live: 'Live' }

function LiveChip({ status }) {
  const mood = status.fresh ? 'fresh' : (status.word === 'Connecting' || status.word === 'Reconnecting' ? 'waiting' : 'stale')
  return h('span', { className: `kd-live ${mood}`, 'data-live': mood },
    h('i', { className: 'dot', 'aria-hidden': 'true' }),
    h('b', null, status.word),
    status.clock ? h('span', { className: 'kd-num kd-clock' }, status.clock) : null,
    status.lanes.length
      ? h('span', { className: 'kd-lanes' },
        ...status.lanes.map((lane, index) => h('span', {
          key: lane.name,
          className: `kd-num kd-lane${lane.amber ? ' amber' : ''}`,
          'data-lane': lane.name,
          title: lane.note || undefined,
        }, `${index ? ' · ' : ''}${lane.text}`)))
      : null)
}

// What choosing Live arms with, said before the click: the Kalshi it trades and both caps, or that the caps come
// first. The click sends exactly these back, and the desk refuses it if config holds something else by then.
function liveTerms(live) {
  if (!live || !live.environment) return null
  const where = `Live trades your Kalshi ${live.environment === 'demo' ? 'demo' : 'production'} account`
  if (live.order_cap_usd == null || live.daily_cap_usd == null) return `${where}; no caps are set yet, so it only reads your account until you set them.`
  return `${where}, up to $${live.order_cap_usd} an order and $${live.daily_cap_usd} a day.`
}

// Paper | Live, one choice: there is no other on/off for live orders. Choosing Live is the owner's arming click and
// choosing Paper the off, both on the server. Live re-arms only with the caps the desk itself armed with before; when
// config's caps are other ones, the server's sentence (modes.live.caps_note) sits beside the switch. Live stays drawn when it cannot be chosen, disabled, with why as its
// accessible description; on the owner's desk "Connect account" beside it opens the Account widget.
function ModeSwitch({ state, shot, store }) {
  const uid = useId()
  const [write, setWrite] = useState({ busy: false, error: null })
  const modes = shot.modes || { paper: { available: true, reason: null }, live: { available: false, reason: null } }
  const current = shot.mode || 'paper'
  const live = modes.live || {}
  function openAccount() {
    const layout = state.layout
    if (layout && Array.isArray(layout.order) && !layout.order.includes('account')) store.setLayout(addWidget(layout, 'account'))
  }
  async function choose(mode) {
    if (mode === current || write.busy) return
    setWrite({ busy: true, error: null })
    try {
      await store.setMode(mode)
      if (mode === 'live') openAccount()
      setWrite({ busy: false, error: null })
    } catch (error) {
      setWrite({ busy: false, error: restReason(error) })
    }
  }
  const terms = live.available === true && current !== 'live' ? liveTerms(live) : null
  const why = mode => `kd-mode-why-${mode}${uid}`
  const shut = ['paper', 'live'].filter(mode => (modes[mode] || {}).available !== true && (modes[mode] || {}).reason)
  return h('span', { className: 'kd-mode' },
    h('span', { className: 'kd-modes', role: 'radiogroup', 'aria-label': 'Trading mode' },
      ...['paper', 'live'].map(mode => {
        const info = modes[mode] || { available: false, reason: null }
        const off = info.available !== true
        // the name is the mode word alone; why it is off is the visible line beside the group, as its description
        return h('button', {
          key: mode,
          type: 'button',
          role: 'radio',
          className: `kd-mode-opt ${mode}`,
          'aria-checked': current === mode ? 'true' : 'false',
          'aria-disabled': off ? 'true' : undefined,
          'aria-describedby': off && info.reason ? why(mode) : undefined,
          disabled: off,
          onClick: () => choose(mode),
        }, MODE_WORDS[mode])
      })),
    ...shut.map(mode => h('span', { key: `why-${mode}`, id: why(mode), className: 'kd-mode-why', 'data-mode-why': mode }, modes[mode].reason)),
    live.available !== true && live.environment
      ? h('button', { type: 'button', className: 'kd-ghost kd-connect', onClick: openAccount }, 'Connect account')
      : null,
    terms ? h('span', { className: 'kd-mode-why', 'data-mode-terms': 'live' }, terms) : null,
    live.available === true && live.caps_note ? h('span', { className: 'kd-mode-why', 'data-mode-caps': 'outside', role: 'status' }, live.caps_note) : null,
    write.error ? h('span', { className: 'kalshi-null fdesk-null kd-mode-error', role: 'alert' }, write.error) : null)
}

function TopBar({ state, store, onOpenPage = null }) {
  const shot = state.shot || {}
  const read = hasSnapshot(shot)
  const paper = shot.paper || {}
  const summary = paper.summary || {}
  const owner = shot.owner || (state.live && state.live.owner) || null
  const status = liveStatus(state, store.now(), shot.timezone)
  const testData = readingTestData(state)
  const sendReason = shot.modes && shot.modes.live && shot.modes.live.send_reason
  return h('div', { className: 'kd-head' },
    h('header', { className: 'kd-top' },
      h('h1', null, 'Desk'),
      owner ? h('span', { className: 'kd-owner', title: 'Whose paper book this is' }, h('span', { className: 'kd-label' }, 'Book'), h('b', null, owner)) : null,
      testData
        ? h('span', { className: 'kd-testdata', role: 'note' }, 'TEST DATA (not the market)')
        : h('span', { className: 'kd-src' }, 'Kalshi public data · no key'),
      h('span', { className: 'kd-spacer' }),
      read && summary.cash_left_cents != null
        ? h('span', { className: 'kd-cash' }, h('span', { className: 'kd-label' }, 'Paper cash'), h('b', { className: 'kd-num' }, dollars(summary.cash_left_cents)))
        : null,
      read ? h(ModeSwitch, { state, shot, store }) : null,
      h(LiveChip, { status }),
      onOpenPage ? h('button', { type: 'button', className: 'kd-ghost kd-open-page', onClick: onOpenPage }, 'Open full desk') : null),
    state.switching ? h('p', { className: 'kd-switching', role: 'status' }, `Reading ${state.switching}'s desk… Nothing from the last desk is shown, and no paper write is sent until it is read.`) : null,
    status.banner ? h('p', { className: 'kd-amber', role: 'status' }, status.banner) : null,
    ...(read && Array.isArray(shot.notes) ? shot.notes : []).map((note, index) => h('p', { key: `note-${index}`, className: 'kd-amber kd-note' }, note)),
    h('p', { className: 'kd-status' },
      `Desk read ${read ? shot.snapshot_label || '—' : '…'} · ${shot.mode === 'live' ? `Live: your Kalshi account is read here.${sendReason ? ` ${sendReason}` : ''}` : 'paper only, nothing here sends an order'}`),
  )
}

// ---- canvas.mjs ----
// The canvas: a 12-column grid of widgets (one column under about 720 px of pane), each with a header to drag,
// expand or close it and a corner handle to resize it, and docked widgets in a right column (first, under 720 px).
// "+ Widget" brings a closed one back and "Reset layout" restores the default, sizes included. Drag by the grip or
// move it with the arrow keys; drag the corner or press the arrow keys on it to resize. Every move, resize, close,
// add and reset is said in a polite live region. The same Desk draws in the right-dock pane and on the /kalshi page,
// both on the one store, so every id is made unique per mount.

const KEY_MOVES = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }
// The corner handle: drag it to a new size, or press the arrow keys on it (left/right one column, up/down one row).
// A drag shows the size it would take as it goes and saves it once, on release.
function ResizeHandle({ widget, size, frame, onSize, onPreview }) {
  const drag = useRef(null)
  const measure = () => {
    const box = frame.current
    const grid = box && box.parentNode
    const width = grid && grid.clientWidth ? grid.clientWidth : 0
    return {
      column: width ? (width - ROW_GAP_PX * (GRID_COLUMNS - 1)) / GRID_COLUMNS : 0,
      height: box ? box.offsetHeight : 0,
      width: box ? box.offsetWidth : 0,
    }
  }
  const sizeAt = event => {
    const start = drag.current
    const dx = event.clientX - start.x
    const dy = event.clientY - start.y
    const w = start.column ? Math.round((start.width + dx + ROW_GAP_PX) / (start.column + ROW_GAP_PX)) : size.w
    return { w, h: rowsFor(start.height + dy) }
  }
  return h('button', {
    type: 'button',
    className: 'kd-resize',
    'aria-label': `Resize ${widget.title}`,
    title: 'Drag to resize, or use the arrow keys: left and right change the width, up and down the height.',
    onKeyDown: event => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
      event.preventDefault()
      onSize(layout => stepSize(layout, widget, event.key, rowsFor(measure().height)))
    },
    onPointerDown: event => {
      if (event.button != null && event.button !== 0) return
      event.preventDefault()
      drag.current = { x: event.clientX, y: event.clientY, ...measure() }
      if (event.currentTarget.setPointerCapture && event.pointerId != null) event.currentTarget.setPointerCapture(event.pointerId)
    },
    onPointerMove: event => {
      if (!drag.current) return
      onPreview(sizeAt(event))
    },
    onPointerUp: event => {
      if (!drag.current) return
      const next = sizeAt(event)
      drag.current = null
      onPreview(null)
      onSize(layout => resizeWidget(layout, widget, next))
    },
    onPointerCancel: () => {
      drag.current = null
      onPreview(null)
    },
  }, h('span', { 'aria-hidden': 'true' }, '◢'))
}

function WidgetFrame({ widget, state, store, uid, docked, expanded, dragId, focusToken, size = null, onDragId, onDrop, onNudge, onClose, onExpand, onSize }) {
  const [over, setOver] = useState(false)
  const [preview, setPreview] = useState(null)
  const grip = useRef(null)
  const frame = useRef(null)
  // a keyboard move re-orders the DOM and an added widget mounts below the fold: the grip takes focus and comes into view
  useEffect(() => {
    if (focusToken == null || !grip.current) return
    grip.current.focus()
    if (typeof grip.current.scrollIntoView === 'function') grip.current.scrollIntoView({ block: 'nearest' })
  }, [focusToken])
  const Body = widget.render
  const canDrop = !docked && dragId && dragId !== widget.id
  const titleId = `kd-title-${widget.id}${uid}`
  const note = widget.note ? widget.note(state) : null
  const shown = preview ? { w: Math.min(widget.maxSpan, Math.max(widget.minSpan, preview.w)), h: preview.h } : size
  const style = { '--kd-span': String(shown ? shown.w : widget.span) }
  if (shown && shown.h != null) style['--kd-h'] = `${rowsHeight(shown.h)}px`
  return h('article', {
    ref: frame,
    className: `kd-w${expanded ? ' expanded' : ''}${docked ? ' docked' : ''}${over ? ' drop' : ''}${dragId === widget.id ? ' dragging' : ''}${shown && shown.h != null ? ' sized' : ''}${preview ? ' resizing' : ''}`,
    'data-widget': widget.id,
    'data-size': shown ? `${shown.w}x${shown.h ?? 'auto'}` : undefined,
    'aria-labelledby': titleId,
    style,
    onDragOver: event => {
      if (!canDrop) return
      event.preventDefault()
      if (!over) setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: event => {
      setOver(false)
      if (!canDrop) return
      event.preventDefault()
      onDrop(dragId, widget.id)
    },
  },
  h('header', { className: 'kd-w-head' },
    docked
      ? null
      : h('button', {
        ref: grip,
        type: 'button',
        className: 'kd-grip',
        draggable: true,
        'aria-label': `Move ${widget.title}. Drag it, or use the arrow keys.`,
        onDragStart: event => {
          onDragId(widget.id)
          if (event.dataTransfer) {
            event.dataTransfer.effectAllowed = 'move'
            event.dataTransfer.setData('text/plain', widget.id)
          }
        },
        onDragEnd: () => onDragId(null),
        onKeyDown: event => {
          const delta = KEY_MOVES[event.key]
          if (!delta) return
          event.preventDefault()
          onNudge(delta)
        },
      }, '⠿'),
    h('h2', { id: titleId }, widget.title),
    note ? h('span', { className: 'kd-w-note' }, note) : null,
    docked ? null : h('button', { type: 'button', className: 'kd-wbtn kd-expand', 'aria-pressed': expanded ? 'true' : 'false', 'aria-label': `Expand ${widget.title}`, onClick: onExpand }, expanded ? '⤡' : '⤢'),
    docked ? null : h('button', { type: 'button', className: 'kd-wbtn', 'aria-label': `Close ${widget.title} widget`, onClick: onClose }, '✕')),
  h('div', { className: 'kd-w-body' }, h(Body, { state, store })),
  docked ? null : h(ResizeHandle, { widget, size, frame, onSize, onPreview: setPreview }))
}

function Desk({ state, store, where = 'pane', onOpenPage = null }) {
  const widgets = widgetList()
  const layout = state.layout
  const { canvas, dock, closed } = arrange(widgets, layout)
  const uid = useId()
  const [menu, setMenu] = useState(false)
  const [dragId, setDragId] = useState(null)
  const [focus, setFocus] = useState({ id: null, n: 0 })
  const [said, setSaid] = useSaying(store)
  const addButton = useRef(null)
  const menuId = `kd-widget-menu${uid}`
  const save = next => store.setLayout(next)
  const place = (next, id, before = null) => `${widgets.find(item => item.id === id).title} ${before && sameLayout(next, before) ? 'is already at' : 'moved to'} position ${next.order.indexOf(id) + 1} of ${next.order.length}`
  const focusAdd = () => {
    if (addButton.current) addButton.current.focus()
  }
  return h('div', { className: `kalshi-desk fdesk kd kd-${where}` },
    h('style', null, DESK_CSS),
    h('style', null, CANVAS_CSS),
    h(TopBar, { state, store, onOpenPage }),
    h('div', { className: 'kd-bar' },
      h('span', { className: 'kd-bar-label' }, 'Canvas'),
      h('button', { ref: addButton, type: 'button', className: 'kd-ghost', 'aria-expanded': menu ? 'true' : 'false', 'aria-controls': menuId, onClick: () => setMenu(!menu) }, '+ Widget'),
      h('button', {
        type: 'button',
        className: 'kd-ghost',
        onClick: () => {
          // in Live mode the Account widget is part of the desk: it holds the caps and says why Send is off
          const base = defaultLayout(widgets)
          const next = state.shot && state.shot.mode === 'live' && widgets.some(widget => widget.id === 'account') ? addWidget(base, 'account') : base
          const already = sameLayout(next, layout)
          if (!already) save(next)
          setMenu(false)
          setSaid(already ? 'Layout is already the default' : 'Layout reset to the default')
        },
      }, 'Reset layout'),
      h(SaidInBar, { said }),
      state.layoutKept ? null : h('span', { className: 'fdesk-fine kd-nokeep' }, 'This Hermes gives the pane no storage, so the layout resets when the pane reloads.')),
    menu
      ? h('div', { id: menuId, className: 'kd-menu', role: 'group', 'aria-label': 'Closed widgets', onKeyDown: event => { if (event.key === 'Escape') { setMenu(false); focusAdd() } } },
        ...(closed.length
          ? closed.map(widget => h('button', {
            key: widget.id,
            type: 'button',
            className: 'kd-ghost',
            'aria-label': `Add ${widget.title}`,
            onClick: () => {
              const next = addWidget(layout, widget.id)
              save(next)
              setMenu(false)
              setSaid(`${widget.title} added at position ${next.order.indexOf(widget.id) + 1} of ${next.order.length}`)
              setFocus(current => ({ id: widget.id, n: current.n + 1 }))
            },
          }, `+ ${widget.title}`))
          : [h('p', { key: 'none', className: 'fdesk-fine' }, 'Every widget is on the canvas.')]))
      : null,
    h(SaidAloud, { said }),
    // a snapshot that could not be read is said above every widget; the last good snapshot, if any, stays underneath
    state.shot.read_error ? h('p', { className: 'kalshi-null fdesk-null kalshi-read-error kd-read-error' }, `The desk could not be read: ${state.shot.read_error}`) : null,
    h('div', { className: `kd-stage${dock.length ? ' with-dock' : ''}` },
      h('div', { className: 'kd-canvas' },
        ...canvas.map(widget => h(WidgetFrame, {
          key: widget.id,
          widget,
          state,
          store,
          uid,
          expanded: layout.expanded === widget.id,
          size: sizeOf(layout, widget),
          dragId,
          focusToken: focus.id === widget.id ? focus.n : null,
          onDragId: setDragId,
          onDrop: (from, to) => {
            const next = moveWidget(layout, from, to)
            save(next)
            setDragId(null)
            setSaid(place(next, from))
          },
          onNudge: delta => {
            const next = nudgeWidget(layout, widget.id, delta)
            save(next)
            setFocus(current => ({ id: widget.id, n: current.n + 1 }))
            setSaid(place(next, widget.id, layout))
          },
          onClose: () => {
            save(closeWidget(layout, widget.id))
            setSaid(`${widget.title} closed. + Widget brings it back.`)
            focusAdd()
          },
          onExpand: () => {
            save(toggleExpand(layout, widget.id))
            setSaid(layout.expanded === widget.id ? `${widget.title} back to its size` : `${widget.title} expanded`)
          },
          onSize: change => {
            const before = store.state.layout
            const next = change(before)
            save(next)
            const words = sizeWords(widget.title, sizeOf(next, widget))
            setSaid(sameLayout(next, before) ? `${words}; that is as far as it goes` : words)
          },
        })),
        canvas.length ? null : h('p', { className: 'fdesk-fine kd-empty' }, 'Every widget is closed. + Widget brings one back.')),
      dock.length
        ? h('aside', { className: 'kd-dock', 'aria-label': 'Docked widgets' }, ...dock.map(widget => h(WidgetFrame, { key: widget.id, widget, state, store, uid, docked: true })))
        : null),
  )
}

// The right-dock pane. "Open full desk" goes to the /kalshi page when the host can navigate.
function DeskPane({ store, onOpenPage = null }) {
  const state = useDesk(store)
  return h('div', { className: 'kalshi-pane', style: { height: '100%' } }, h(Desk, { state, store, where: 'pane', onOpenPage }))
}

// The /kalshi page: the same store as the pane. While it is mounted the desk counts as on screen (`onView` returns
// the call that says it left), so the timers run with the pane hidden.
function DeskPage({ store, onView = null }) {
  const state = useDesk(store)
  useEffect(() => (onView ? onView() : undefined), [onView])
  return h('div', { className: 'kalshi-page', style: { height: '100%' } }, h(Desk, { state, store, where: 'page' }))
}

// ---- phone.mjs ----
// The desk on a phone: the web dashboard's /kalshi page on a window under PHONE_MAX_PX. One column, every widget full
// width in its saved order with the docked ones first; no drag grid and no resize handle. Each widget header has Move
// up, Move down and Close, and "+ Widget" brings a closed one back. This layout is saved apart from the wide one
// (`phone.` keys in the same plugin storage), so arranging the phone never moves the desk on a big screen. Anything the
// desk shows on hover (a `title`) is also shown in a line under the bar when it is tapped or focused.

const PHONE_MAX_PX = 700
const PHONE_QUERY = `(max-width: ${PHONE_MAX_PX - 0.02}px)`

function phoneStorage(storage) {
  if (!storage) return null
  return {
    get: (key, fallback) => storage.get(`phone.${key}`, fallback),
    set: (key, value) => storage.set(`phone.${key}`, value),
  }
}

// The words a tap or focus on `target` shows: the nearest `title` inside the desk, unless it only repeats the text.
function tipFor(target, root) {
  const node = target && typeof target.closest === 'function' ? target.closest('[title]') : null
  if (!node || !root.contains(node)) return null
  const words = (node.getAttribute('title') || '').trim()
  if (!words || words === (node.textContent || '').trim()) return null
  return words
}

function PhoneFrame({ widget, state, store, uid, docked = false, first = false, last = false, focus = null, onMove = null, onClose = null }) {
  const up = useRef(null)
  const down = useRef(null)
  // after a move the same button keeps focus on the moved widget; at the top or bottom it is off, so its twin takes it
  useEffect(() => {
    if (!focus) return
    const wanted = focus.dir < 0 ? up.current : down.current
    const twin = focus.dir < 0 ? down.current : up.current
    const target = wanted && !wanted.disabled ? wanted : twin
    if (!target) return
    target.focus()
    if (typeof target.scrollIntoView === 'function') target.scrollIntoView({ block: 'nearest' })
  }, [focus && focus.n])
  const Body = widget.render
  const titleId = `kd-ptitle-${widget.id}${uid}`
  const note = widget.note ? widget.note(state) : null
  return h('article', { className: `kd-w kd-pw${docked ? ' docked' : ''}`, 'data-widget': widget.id, 'aria-labelledby': titleId },
    h('header', { className: 'kd-w-head kd-pw-head' },
      h('h2', { id: titleId }, widget.title),
      note ? h('span', { className: 'kd-w-note' }, note) : null,
      docked
        ? null
        : h('span', { className: 'kd-pw-tools' },
          h('button', { ref: up, type: 'button', className: 'kd-wbtn kd-move-up', 'aria-label': `Move ${widget.title} up`, disabled: first, onClick: () => onMove(-1) }, '↑'),
          h('button', { ref: down, type: 'button', className: 'kd-wbtn kd-move-down', 'aria-label': `Move ${widget.title} down`, disabled: last, onClick: () => onMove(1) }, '↓'),
          h('button', { type: 'button', className: 'kd-wbtn kd-pw-close', 'aria-label': `Close ${widget.title} widget`, onClick: onClose }, '✕'))),
    h('div', { className: 'kd-w-body' }, h(Body, { state, store })))
}

function PhoneDesk({ state, store, storage = null }) {
  const widgets = widgetList()
  const kept = useRef(phoneStorage(storage))
  const [layout, setLayout] = useState(() => readLayout(kept.current, widgets))
  const [layoutKept, setLayoutKept] = useState(kept.current != null)
  const { canvas, dock, closed } = arrange(widgets, layout)
  const uid = useId()
  const [menu, setMenu] = useState(false)
  const [focus, setFocus] = useState({ id: null, n: 0, dir: 0 })
  const [said, setSaid] = useSaying(store)
  const [tip, setTip] = useState(null)
  const addButton = useRef(null)
  const menuId = `kd-phone-menu${uid}`
  const save = next => {
    setLayout(next)
    setLayoutKept(writeLayout(kept.current, next))
  }
  const place = (next, id, before = null) => `${widgets.find(item => item.id === id).title} ${before && sameLayout(next, before) ? 'is already at' : 'moved to'} position ${next.order.indexOf(id) + 1} of ${next.order.length}`
  const focusAdd = () => {
    if (addButton.current) addButton.current.focus()
  }
  const showTip = event => {
    const words = tipFor(event.target, event.currentTarget)
    if (words) setTip(words)
  }
  return h('div', { className: 'kalshi-desk fdesk kd kd-phone-desk', onClick: showTip, onFocus: showTip },
    h('style', null, DESK_CSS),
    h('style', null, CANVAS_CSS),
    h(TopBar, { state, store }),
    h('div', { className: 'kd-bar' },
      h('span', { className: 'kd-bar-label' }, 'Canvas'),
      h('button', { ref: addButton, type: 'button', className: 'kd-ghost', 'aria-expanded': menu ? 'true' : 'false', 'aria-controls': menuId, onClick: () => setMenu(!menu) }, '+ Widget'),
      h('button', {
        type: 'button',
        className: 'kd-ghost',
        onClick: () => {
          const next = defaultLayout(widgets)
          const already = sameLayout(next, layout)
          if (!already) save(next)
          setMenu(false)
          setSaid(already ? 'Layout is already the default' : 'Layout reset to the default')
        },
      }, 'Reset layout'),
      h(SaidInBar, { said }),
      layoutKept ? null : h('span', { className: 'fdesk-fine kd-nokeep' }, 'This browser keeps no storage for the page, so the layout resets when it reloads.')),
    menu
      ? h('div', { id: menuId, className: 'kd-menu', role: 'group', 'aria-label': 'Closed widgets', onKeyDown: event => { if (event.key === 'Escape') { setMenu(false); focusAdd() } } },
        ...(closed.length
          ? closed.map(widget => h('button', {
            key: widget.id,
            type: 'button',
            className: 'kd-ghost',
            'aria-label': `Add ${widget.title}`,
            onClick: () => {
              const next = addWidget(layout, widget.id)
              save(next)
              setMenu(false)
              setSaid(`${widget.title} added at position ${next.order.indexOf(widget.id) + 1} of ${next.order.length}`)
              setFocus(current => ({ id: widget.id, n: current.n + 1, dir: -1 }))
            },
          }, `+ ${widget.title}`))
          : [h('p', { key: 'none', className: 'fdesk-fine' }, 'Every widget is on the canvas.')]))
      : null,
    tip
      ? h('div', { className: 'kd-tip' },
        h('p', { role: 'status' }, tip),
        h('button', { type: 'button', className: 'kd-ghost', onClick: () => setTip(null) }, 'Hide'))
      : null,
    h(SaidAloud, { said }),
    state.shot.read_error ? h('p', { className: 'kalshi-null fdesk-null kalshi-read-error kd-read-error' }, `The desk could not be read: ${state.shot.read_error}`) : null,
    h('div', { className: 'kd-stage kd-phone-stage' },
      ...dock.map(widget => h(PhoneFrame, { key: `dock-${widget.id}`, widget, state, store, uid, docked: true })),
      h('div', { className: 'kd-canvas' },
        ...canvas.map((widget, index) => h(PhoneFrame, {
          key: widget.id,
          widget,
          state,
          store,
          uid,
          first: index === 0,
          last: index === canvas.length - 1,
          focus: focus.id === widget.id ? focus : null,
          onMove: delta => {
            const next = nudgeWidget(layout, widget.id, delta)
            save(next)
            setFocus(current => ({ id: widget.id, n: current.n + 1, dir: delta }))
            setSaid(place(next, widget.id, layout))
          },
          onClose: () => {
            save(closeWidget(layout, widget.id))
            setSaid(`${widget.title} closed. + Widget brings it back.`)
            focusAdd()
          },
        })),
        canvas.length ? null : h('p', { className: 'fdesk-fine kd-empty' }, 'Every widget is closed. + Widget brings one back.'))),
  )
}

// ---- dashboard-entry.mjs ----
// The desk as a page of the web dashboard (the one the owner opens on his phone). The dashboard loads this bundle as a
// classic <script> and hands it window.__HERMES_PLUGIN_SDK__ (React, fetchJSON) and window.__HERMES_PLUGINS__.register
// (web/src/plugins/registry.ts). The widgets get the same store they get in Desktop; only the host doors differ:
// - rest: SDK.fetchJSON on /api/plugins/kalshi_desk/<path>, the dashboard's own auth (session-token header on loopback,
//   the sign-in cookie behind the password gate) and its 401 → sign-in redirect;
// - storage: localStorage under hermes.plugin.kalshi_desk.<key>, the keys Desktop's ctx.storage uses;
// - visibility: the page counts as on screen while it is mounted AND the tab is visible, so a phone with the page in
//   the background or the screen off reads nothing.

function dashboardRest(fetchJSON, pluginId = PLUGIN_ID) {
  return async (path, opts) => {
    const suffix = path.startsWith('/') ? path : `/${path}`
    // the namespace is the boundary, as in Desktop's pluginRest: no segment may climb out of it
    if (suffix.split(/[?#]/, 1)[0].split('/').includes('..')) throw new Error(`kalshi desk: illegal path traversal in "${path}"`)
    const url = `/api/plugins/${pluginId}${suffix}`
    if (!opts) return fetchJSON(url)
    const init = { method: opts.method || 'GET' }
    if (opts.body !== undefined) {
      init.headers = { 'Content-Type': 'application/json' }
      init.body = JSON.stringify(opts.body)
    }
    return fetchJSON(url, init)
  }
}

function dashboardStorage(win, pluginId = PLUGIN_ID) {
  const scoped = key => `hermes.plugin.${pluginId}.${key}`
  return {
    get(key, fallback) {
      let raw = null
      try {
        raw = win.localStorage.getItem(scoped(key))
      } catch {
        return fallback
      }
      if (raw === null) return fallback
      try {
        return JSON.parse(raw)
      } catch {
        return fallback
      }
    },
    set(key, value) {
      win.localStorage.setItem(scoped(key), JSON.stringify(value))
    },
  }
}

function usePhone(win) {
  const [phone, setPhone] = useState(() => win.matchMedia(PHONE_QUERY).matches)
  useEffect(() => {
    const query = win.matchMedia(PHONE_QUERY)
    const follow = () => setPhone(query.matches)
    follow()
    query.addEventListener('change', follow)
    return () => query.removeEventListener('change', follow)
  }, [win])
  return phone
}

function mountDashboard({ rest, storage, win, now = () => Date.now() }) {
  let views = 0
  const visible = () => views > 0 && win.document.visibilityState === 'visible'
  const desk = createDesk({
    rest,
    load: () => rest('/snapshot'),
    visible,
    schedule: (fn, ms) => win.setInterval(fn, ms),
    clear: id => win.clearInterval(id),
    later: (fn, ms) => win.setTimeout(fn, ms),
    cancel: id => win.clearTimeout(id),
    now,
    storage,
    widgets: widgetList(),
  })
  // the Contest widget's own source, on the same door and the same rule: read only while it is mounted and on screen
  const cup = bindCup(desk, createCup({
    rest,
    visible,
    schedule: (fn, ms) => win.setInterval(fn, ms),
    clear: id => win.clearInterval(id),
    now,
  }))
  const follow = () => {
    if (visible()) desk.arm()
    else desk.stop()
    cup.follow()
  }
  win.document.addEventListener('visibilitychange', follow)
  const onView = () => {
    views += 1
    follow()
    return () => {
      views -= 1
      follow()
    }
  }
  function DashboardPage() {
    const state = useDesk(desk)
    const phone = usePhone(win)
    useEffect(onView, [])
    return h('div', { className: `kd-dash${phone ? ' kd-phone' : ''}`, 'data-layout': phone ? 'phone' : 'wide' },
      phone ? h(PhoneDesk, { state, store: desk, storage }) : h(Desk, { state, store: desk, where: 'page' }))
  }
  return { store: desk, Page: DashboardPage, onView }
}

function registerDashboard(win) {
  const sdk = win.__HERMES_PLUGIN_SDK__
  const plugins = win.__HERMES_PLUGINS__
  if (!sdk || typeof sdk.fetchJSON !== 'function' || !plugins || typeof plugins.register !== 'function') {
    throw new Error('kalshi desk: this dashboard gives plugins no __HERMES_PLUGIN_SDK__.fetchJSON or __HERMES_PLUGINS__.register')
  }
  const mounted = mountDashboard({ rest: dashboardRest(sdk.fetchJSON), storage: dashboardStorage(win), win })
  plugins.register(PLUGIN_ID, mounted.Page)
  return mounted
}

registerDashboard(window)
})()
