// Small view pieces every widget shares, and the hook that keeps the pane on the store's latest state.
import { useEffect, useState } from 'react'
import { h } from './jsx.mjs'
import { restReason } from './pane.mjs'

// The words for a live mode this build does not have, the same as the snapshot's own reason.
export const LIVE_NOT_INSTALLED = 'Live trading is not installed in this build.'

export function useDesk(store) {
  const [state, setState] = useState(store.state)
  useEffect(() => store.subscribe(setState), [store])
  return state
}

export function nullLine(setting, message) {
  return h('p', { className: 'kalshi-null fdesk-null' }, message || `${setting} is NULL`)
}

// The pane draws before its first snapshot answers; until then a widget says so instead of showing an empty boot
// state as if it were the desk.
export function readingLine() {
  return h('p', { className: 'kalshi-reading fdesk-reading' }, 'Reading the desk…')
}

export function hasSnapshot(shot) {
  return Boolean(shot && shot.snapshot_time)
}

// A widget fed by the paper book (or the Contest's paper money) says "Paper" in its header while the desk is in Live,
// where the top bar's mode is the Kalshi account and these numbers are not. `more` is the widget's own note, if any.
export const PAPER_WORD = 'Paper'
export function paperNote(more = () => null) {
  return state => {
    const own = more(state)
    if (!(state.shot && state.shot.mode === 'live')) return own
    return own ? `${PAPER_WORD} · ${own}` : PAPER_WORD
  }
}

export function red(text) {
  return h('p', { className: 'kalshi-null fdesk-null' }, text)
}

export function tone(centsValue) {
  if (centsValue == null) return ''
  return Number(centsValue) > 0 ? 'up' : Number(centsValue) < 0 ? 'down' : ''
}

export function kpi(label, value, cls) {
  return h('div', { className: 'fdesk-kpi', 'data-kpi': label },
    h('div', { className: 'l' }, label),
    h('div', { className: `v${cls ? ' ' + cls : ''}` }, value),
  )
}

export function fact(label, value, cls) {
  return h('div', null, h('span', null, label), h('b', { className: cls || undefined }, value))
}

export function setrow(label, value, cls) {
  return h('div', { className: 'fdesk-setrow' }, h('span', null, label), h('b', { className: cls || undefined }, value))
}

export function gate(title, text, isRed) {
  return h('div', { className: 'fdesk-gate' },
    h('h3', null, title),
    h('p', { className: isRed ? 'kalshi-null fdesk-null' : undefined }, text),
  )
}

// The watchlist star of one market: ☆ pins it, ★ unpins it, named for what it does. A refusal (the list is full,
// this Hermes cannot write settings) is one red sentence beside it; the next press clears it.
export function PinButton({ ticker, words, pinned, onPin }) {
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
export function marketLabel(words, ticker, small = ticker) {
  if (!words || words === ticker) return [h('span', { key: 'words', className: 'kd-mwords' }, small)]
  return [h('span', { key: 'words', className: 'kd-mwords' }, words), h('span', { key: 'ticker', className: 'kd-mticker' }, small)]
}
