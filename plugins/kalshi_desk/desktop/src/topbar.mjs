// The desk's top bar: whose book this is, the paper cash, the desk's one mode (Paper | Live), a TEST DATA label
// when it reads from a stand-in, and the LIVE chip (clock with seconds and each lane's age: book, listed quote,
// spot). When the feed is slow or wrong the chip says Delayed and ONE plain sentence sits in an amber line under the
// bar, the worst lane's. It never says Live about stale numbers. In the pane it also opens the full /kalshi page. It
// stays at the top while the canvas scrolls.
import { useId, useState } from 'react'
import { h } from './jsx.mjs'
import { dollars, restReason } from './pane.mjs'
import { liveStatus, readingTestData } from './store.mjs'
import { addWidget } from './layout.mjs'
import { hasSnapshot } from './ui.mjs'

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
export function liveTerms(live) {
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

export function TopBar({ state, store, onOpenPage = null }) {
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
