import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { REFRESH_MS, shouldPoll, startPolling, ticketModel } from '../src/pane.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))

test('a closed pane does not schedule a refresh', () => {
  const calls = []
  const poll = startPolling({
    visible: () => false,
    refresh: () => calls.push('refresh'),
    schedule: (fn, ms) => calls.push(['schedule', ms, fn]),
    clear: () => calls.push('clear'),
  })
  poll.arm()
  assert.deepEqual(calls, [])
  assert.equal(shouldPoll(false), false)
})

test('an open pane refreshes now and then at most every 5 seconds', () => {
  const scheduled = []
  let refreshed = 0
  const poll = startPolling({
    visible: () => true,
    refresh: () => { refreshed += 1 },
    schedule: (fn, ms) => { scheduled.push({ fn, ms }); return 7 },
    clear: () => {},
  })
  poll.arm()
  poll.arm()
  assert.equal(refreshed, 1)
  assert.equal(scheduled.length, 1)
  assert.equal(scheduled[0].ms, REFRESH_MS)
  assert.equal(REFRESH_MS, 5000)
})

test('closing the pane clears the timer and a later tick does not refresh', () => {
  let visible = true
  let refreshed = 0
  let cleared = 0
  let tick = null
  const poll = startPolling({
    visible: () => visible,
    refresh: () => { refreshed += 1 },
    schedule: (fn) => { tick = fn; return 3 },
    clear: () => { cleared += 1 },
  })
  poll.arm()
  visible = false
  poll.stop()
  tick()
  assert.equal(cleared, 1)
  assert.equal(refreshed, 1)
})

test('the ticket model stays locked and never carries a key value', () => {
  const model = ticketModel({
    live_orders_enabled: null,
    live_message: 'kalshi.live_orders_enabled is NULL. Real orders are off.',
    api_key_id: 'NULL',
    private_key: 'NULL',
    api_key_setting: 'kalshi.api_key_id',
    private_key_setting: 'kalshi.private_key',
  })
  assert.equal(model.locked, true)
  assert.equal(model.placeEnabled, false)
  assert.equal(model.liveRed, true)
  const text = JSON.stringify(model)
  assert.match(text, /kalshi\.live_orders_enabled is NULL/)
  assert.doesNotMatch(text, /BEGIN|private key value|sk_/)
})

test('a null poll setting does not schedule, and a named interval is never faster than 5 seconds', async () => {
  const { pollIntervalMs } = await import('../src/pane.mjs')
  assert.equal(pollIntervalMs(null), null)
  assert.equal(pollIntervalMs(1), REFRESH_MS)
  assert.equal(pollIntervalMs(8), 8000)
  const scheduled = []
  const poll = startPolling({
    visible: () => true,
    refresh: () => {},
    schedule: (_fn, ms) => { scheduled.push(ms); return 9 },
    clear: () => {},
    interval: () => null,
  })
  poll.arm()
  assert.deepEqual(scheduled, [])
})

test('the bundle names no order, cancel, or amend tool', () => {
  const bundle = readFileSync(join(HERE, '..', 'plugin.js'), 'utf8')
  assert.match(bundle, /Public prices can lag the book by a few seconds/)
  assert.match(bundle, /Off · live_orders_enabled is NULL/)
  assert.match(bundle, /disabled: true/)
  assert.equal(bundle.includes('portfolio/events/orders'), false)
  assert.match(bundle, /kalshi\.opening_limits_enabled is NULL/)
  assert.match(bundle, /opening_live_armed is NULL/)
  assert.doesNotMatch(bundle, /design shot|in the shot/, 'design-review copy never reaches the GM')
  assert.match(bundle, /An agent cannot arm this, size it, or time it/)
})
