// The Kalshi Cup's data for the Contest widget, and the plain words it shows. React-free. The source reads the
// backend's /cup* routes through the desk's REST door only while a Contest widget is mounted and the desk is on
// screen: one 1 s timer counts the clock down, reads /cup/now every 2 s, and reads /cup when the runner wrote new
// standings, when the status changed, and every 30 s. The routes only read files the runner wrote, so no read here
// waits on a calculation.
import { dollars, restReason, signed, startPolling } from './pane.mjs'

export const CUP_TICK_MS = 1000
export const CUP_NOW_MS = 2000
export const CUP_BOARD_MS = 30000
export const CUP_TOP = 10
const CUP_SOURCES = new WeakMap()
const CUP_SAID = {
  start: 'Start sent. The contest runner picks it up within 2 seconds.',
  pause: 'Pause sent. The contest runner applies it within 2 seconds.',
  resume: 'Resume sent. The contest runner applies it within 2 seconds.',
}

// The desk's store carries no backend door, so the plugin binds one Cup source to it and the widget finds it here.
export function bindCup(store, cup) {
  CUP_SOURCES.set(store, cup)
  return cup
}

export function cupOf(store) {
  return CUP_SOURCES.get(store) || null
}

export function createCup({ rest, visible, schedule, clear, now = () => Date.now() }) {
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
export function cupCents(cc) {
  if (cc == null || !Number.isFinite(Number(cc))) return null
  const value = Number(cc)
  return Math.sign(value) * Math.round(Math.abs(value) / 100)
}

export function cupMoney(cc) {
  return dollars(cupCents(cc))
}

export function cupSigned(cc) {
  const cents = cupCents(cc)
  return cents === 0 ? '$0.00' : signed(cents)
}

// A contract price as Kalshi writes it ('0.4100') in cents: 41¢, or 41.5¢ for a tenth of a cent.
export function cupPrice(text) {
  if (text == null || text === '') return '—'
  const cents = Math.round(Number(text) * 1000) / 10
  return Number.isFinite(cents) ? `${cents}¢` : '—'
}

export function cupCountdown(ms) {
  const whole = Math.max(0, Math.floor(ms / 1000))
  const hours = Math.floor(whole / 3600)
  const minutes = Math.floor((whole % 3600) / 60)
  const seconds = String(whole % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${String(minutes).padStart(2, '0')}:${seconds}`
}

// A moment in this computer's own time zone: "3:03 PM", with seconds only when they are not :00.
export function cupClock(ms) {
  const date = new Date(ms)
  const options = { hour: 'numeric', minute: '2-digit' }
  if (date.getSeconds()) options.second = '2-digit'
  return date.toLocaleTimeString('en-US', options)
}

export function cupFamily(family) {
  return family === 'hourly' ? 'hourly' : '15-minute'
}

export function cupAge(ms) {
  const seconds = Math.max(0, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds} s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`
  return `${Math.floor(seconds / 3600)} h`
}

// A window as a person names it: "15-minute window, 3:00 PM to 3:15 PM".
export function windowWords(window) {
  return `${cupFamily(window.family)} window, ${cupClock(window.opens_ms)} to ${cupClock(window.closes_ms)}`
}

// The rules before a start, in the three groups the contest compares: the owner's double-down group (its primary
// first), the other strategies, and the luck controls.
export function ruleGroups(rules) {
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
export function shortLabels(rules) {
  const out = {}
  for (const rule of rules && Array.isArray(rules.rules) ? rules.rules : []) if (rule && rule.short) out[rule.id] = rule.short
  return out
}

// A player's plain name from its rule id: the owner's own prefix dropped, words spaced, a lone letter capitalised.
export function playerName(id, owner) {
  const words = String(id || '').split('-').filter(Boolean)
  if (words.length > 1 && owner && words[0] === String(owner).toLowerCase()) words.shift()
  const text = words.map(word => (word.length === 1 ? word.toUpperCase() : word)).join(' ')
  return text ? text[0].toUpperCase() + text.slice(1) : String(id)
}

// What a player is doing in one open window, from its now.json row.
export function cupLiveWords(row) {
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
export function openWindows(now) {
  if (!now || !Array.isArray(now.windows)) return []
  const open = now.windows.slice().sort((a, b) => a.closes_ms - b.closes_ms)
  const scoring = Math.max(0, (now.in_flight || 0) - open.length)
  return open.map((window, index) => ({ ...window, number: Math.min(now.target || Infinity, (now.scored || 0) + scoring + index + 1) }))
}

// The live words and money per player across every open window.
export function livePlayers(now) {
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

export function liveText(entry) {
  if (!entry) return 'not playing this window'
  if (entry.lines.length === 1) return entry.lines[0].words
  return entry.lines.map(line => `${line.family === 'hourly' ? 'hour' : '15 min'}: ${line.words}`).join('; ')
}

// How the runner is, in sentences: red ones stop trading, amber ones warn, and one plain line when all is well.
export function healthLines(cup) {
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

export const CUP_COLUMNS = [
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

export function groupOf(row, primary, group) {
  if (row.id === primary) return 'Your strategy'
  if (group.includes(row.id)) return 'Your double-down'
  if (row.control) return 'Luck'
  return 'Other'
}

// The rows the table shows: the owner's primary player pinned first whatever its rank, then the rest by the chosen
// column, the top CUP_TOP unless all are asked for, and the best luck control always (marked when it is only there
// for comparison).
export function leaderRows(rows, { primary = null, group = [], live = {}, sort = { key: 'net', dir: 'desc' }, all = false } = {}) {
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
export function finishedSummary(board) {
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

export const ROW_LABELS = [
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
export function rowFacts(row) {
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
