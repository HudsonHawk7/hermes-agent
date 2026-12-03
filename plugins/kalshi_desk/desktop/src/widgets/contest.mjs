// Contest: the Kalshi Cup on paper. Before a start it explains the contest and lists every player by group, with a
// Start button behind a confirm step; while it runs it counts the open window down, says how the runner is, and
// keeps a sortable leaderboard with each player's live move this window; a player or a window opens in place.
// Every number comes from the files the contest runner writes; nothing here sends anything to Kalshi.
import { useEffect, useId, useState } from 'react'
import { h } from '../jsx.mjs'
import { registerWidget } from '../registry.mjs'
import { CUP_COLUMNS, CUP_TOP, cupAge, cupClock, cupCountdown, cupMoney, cupOf, cupPrice, cupSigned, finishedSummary, healthLines, leaderRows, livePlayers, openWindows, playerName, rowFacts, ruleGroups, windowWords } from '../cup.mjs'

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
.kd-cup-group ul{margin:4px 0 10px;padding-left:18px}
.kd-cup-group li{margin:3px 0}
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

function NotStarted({ cup, cupState }) {
  const [confirm, setConfirm] = useState(false)
  const whyId = `kd-cup-start-why${useId()}`
  const { board, rules, rulesError, post } = cupState
  const about = board.cup.about_hours
  const target = board.cup.target
  const busy = Boolean(post && post.busy && post.command === 'start')
  const groups = ruleGroups(rules)
  const count = rules && Array.isArray(rules.rules) ? rules.rules.length : null
  return h('div', { className: 'kd-cup-start' },
    h('p', null, `The Kalshi Cup plays ${count == null ? 'every strategy' : `${count} strategies`}, luck controls included, against the same Bitcoin markets, side by side, on paper, for ${target} windows (15-minute and hourly), about ${about} hours. Each strategy bets by its own written rule. The luck controls show what chance alone makes, so a strategy only counts as better when it beats the best of them by more than luck could explain. Money is paper money; Kalshi is only read for prices.`),
    board.runner && board.runner.state === 'no runner' ? line('No contest runner is running on this machine right now.', 'kd-cup-amber') : null,
    rulesError && !rules ? line(`Could not read the strategies: ${rulesError}`, 'kd-cup-red') : null,
    !rules && !rulesError ? line('Reading the strategies…', 'kd-cup-fine') : null,
    ...groups.map(group => h('section', { key: group.id, className: 'kd-cup-group', 'data-group': group.id },
      h('h3', null, `${group.title} (${group.rules.length})`),
      group.rules.length
        ? h('ul', null, ...group.rules.map(rule => h('li', { key: rule.id, 'data-rule': rule.id },
          h('b', null, playerName(rule.id, rule.owner)),
          rule.id === rules.primary ? h('span', { className: 'kd-cup-tag mine' }, 'Your strategy') : null,
          `: ${rule.says}`)))
        : line('None in this contest.', 'kd-cup-fine'))),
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
  const { board } = cupState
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
              h('span', { className: `kd-cup-tag${row.tag === 'Your strategy' ? ' mine' : ''}` }, row.comparison ? `${row.tag}, shown for comparison` : row.tag))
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

registerWidget({ id: 'contest', title: 'Contest', defaultOn: true, span: 12, minSpan: 6, dock: null, render: ContestWidget })
