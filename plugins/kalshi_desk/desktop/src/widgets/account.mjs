// Account: connect the owner's Kalshi account from the desk. The desk makes the key pair on this computer and shows
// only the public key; the owner registers it on Kalshi and pastes back the Key ID Kalshi shows; a test reads the
// balance and the key's scopes, never an order. A private key is never asked for, shown or pasted. Works the same
// in the Desktop pane and in a phone's browser: plain links, navigator.clipboard with a select fallback, controls
// big enough to tap. It reads /live/status once on mount and after each of its own writes, never on a timer.
import { useEffect, useRef, useState } from 'react'
import { h } from '../jsx.mjs'
import { restReason } from '../pane.mjs'
import { registerWidget } from '../registry.mjs'

const KALSHI_KEYS_PAGE = { production: 'https://kalshi.com/account/profile', demo: 'https://demo.kalshi.co/account/profile' }
const ENV_WORDS = { production: 'Production', demo: 'Demo' }
export const PASTE_STEPS = 'Kalshi → Profile Settings → API Keys → Create New API Key → paste into the public key field. Tick read only if you only want to see your account here.'
export const CAPS_WHY = 'Caps are the most Live may spend: one order, and all orders in a day (Central time), each counting the worst-case fee.'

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
