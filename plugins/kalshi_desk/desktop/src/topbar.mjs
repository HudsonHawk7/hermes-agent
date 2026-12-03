// The desk's top bar: whose book this is, the paper cash, paper and live-order state in plain words, and the LIVE
// chip (clock with seconds, how old the quotes are). When the feed is slow or wrong the chip says Delayed and the
// reason sits in an amber line under the bar. It never says Live about stale numbers. In the pane it also opens the
// full /kalshi page. It stays at the top while the canvas scrolls.
import { h } from './jsx.mjs'
import { dollars } from './pane.mjs'
import { liveStatus } from './store.mjs'
import { hasSnapshot } from './ui.mjs'

function LiveChip({ status }) {
  const mood = status.fresh ? 'fresh' : (status.word === 'Connecting' ? 'waiting' : 'stale')
  return h('span', { className: `kd-live ${mood}`, 'data-live': mood },
    h('i', { className: 'dot', 'aria-hidden': 'true' }),
    h('b', null, status.word),
    status.clock ? h('span', { className: 'kd-num kd-clock' }, status.clock) : null,
    status.age ? h('span', { className: 'kd-num kd-age' }, status.age) : null)
}

export function TopBar({ state, store, onOpenPage = null }) {
  const shot = state.shot || {}
  const read = hasSnapshot(shot)
  const paper = shot.paper || {}
  const ticket = shot.ticket || {}
  const summary = paper.summary || {}
  const owner = shot.owner || (state.live && state.live.owner) || null
  const status = liveStatus(state, store.now(), shot.timezone)
  return h('div', { className: 'kd-head' },
    h('header', { className: 'kd-top' },
      h('h1', null, 'Desk'),
      owner ? h('span', { className: 'kd-owner', title: 'Whose paper book this is' }, h('span', { className: 'kd-label' }, 'Book'), h('b', null, owner)) : null,
      h('span', { className: 'kd-src' }, 'Kalshi public data · no key'),
      h('span', { className: 'kd-spacer' }),
      read && paper.on && summary.cash_left_cents != null
        ? h('span', { className: 'kd-cash' }, h('span', { className: 'kd-label' }, 'Paper cash'), h('b', { className: 'kd-num' }, dollars(summary.cash_left_cents)))
        : null,
      read ? h('span', { className: `fdesk-tag ${paper.on ? 'paper' : 'off'}` }, paper.on ? 'Paper on' : 'Paper off') : null,
      h('span', { className: 'fdesk-tag off' }, ticket.live_orders_enabled == null ? 'Live orders off' : 'Live orders locked'),
      h(LiveChip, { status }),
      onOpenPage ? h('button', { type: 'button', className: 'kd-ghost kd-open-page', onClick: onOpenPage }, 'Open full desk') : null),
    state.switching ? h('p', { className: 'kd-switching', role: 'status' }, `Reading ${state.switching}'s desk… Nothing from the last desk is shown, and no paper write is sent until it is read.`) : null,
    status.lines.length ? h('p', { className: 'kd-amber', role: 'status' }, status.lines.join(' ')) : null,
    h('p', { className: 'kd-status' },
      `Desk read ${read ? shot.snapshot_label || '—' : '…'} · paper only, nothing here sends an order`,
      ticket.live_message ? h('span', { className: 'kd-setting' }, ticket.live_message) : null),
  )
}
