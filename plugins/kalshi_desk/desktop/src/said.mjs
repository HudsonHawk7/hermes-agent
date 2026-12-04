// What the canvas says after a press: once in a polite live region and once in the bar for SAID_MS. Every press is
// acknowledged, the same words twice included: each one is a new node (a screen reader announces an added node, and
// React would skip a state set to the same text), and the bar shows it again.
import { useEffect, useRef, useState } from 'react'
import { h } from './jsx.mjs'

export const SAID_MS = 5000

export function useSaying(store) {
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

export function sameLayout(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

// The copy in the bar; the live region already speaks it, so this one is hidden from screen readers.
export function SaidInBar({ said }) {
  return said.shown ? h('span', { key: `said-${said.n}`, className: 'kd-said', 'aria-hidden': 'true' }, said.text) : null
}

export function SaidAloud({ said }) {
  return h('p', { className: 'kd-sr', role: 'status', 'aria-live': 'polite' }, said.n ? h('span', { key: `said-${said.n}` }, said.text) : null)
}
