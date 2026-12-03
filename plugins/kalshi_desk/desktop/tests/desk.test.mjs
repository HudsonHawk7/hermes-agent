import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { REFRESH_MS, shouldPoll, snapshotIntervalMs, startPolling, ticketModel } from '../src/pane.mjs'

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

// A fake timer door: each scheduled timer is a record the test fires by hand.
function timerDoor() {
  const timers = []
  return {
    timers,
    schedule: (fn, ms) => { timers.push({ fn, ms, cleared: false }); return timers.length },
    clear: id => { timers[id - 1].cleared = true },
    live: () => timers.filter(item => !item.cleared).map(item => item.ms),
  }
}

test('P7: follow() re-arms the timer when the interval changes, keeps it when it does not, and ends it on null', () => {
  const door = timerDoor()
  let ms = 15000
  let refreshed = 0
  const poll = startPolling({ visible: () => true, refresh: () => { refreshed += 1 }, schedule: door.schedule, clear: door.clear, interval: () => ms })
  poll.arm()
  assert.deepEqual(door.live(), [15000])
  poll.follow()
  assert.equal(door.timers.length, 1, 'the same interval keeps the timer it has')
  ms = 8000
  poll.follow()
  assert.deepEqual(door.live(), [8000], 'a changed poll setting replaces the timer')
  assert.equal(door.timers[0].cleared, true)
  ms = null
  poll.follow()
  assert.deepEqual(door.live(), [], 'a null interval ends the timer')
  ms = 5000
  poll.follow()
  assert.deepEqual(door.live(), [5000], 'and a setting that comes back arms it again')
  assert.equal(refreshed, 1, 'following an interval never reads by itself')
  poll.stop()
  poll.follow()
  assert.deepEqual(door.live(), [], 'a stopped poll is not re-armed by follow()')
})

test('P25: a tick queued before stop() reads nothing, even while the pane still says visible', () => {
  const door = timerDoor()
  let refreshed = 0
  const poll = startPolling({ visible: () => true, refresh: () => { refreshed += 1 }, schedule: door.schedule, clear: door.clear })
  poll.arm()
  const tick = door.timers[0].fn
  poll.stop()
  tick()
  assert.equal(refreshed, 1)
  assert.equal(poll.armed, false)
})

test('P1 / P7: the snapshot timer is 5 s until a read succeeds or after one fails, then the bot\'s setting, then the backend default', () => {
  assert.equal(snapshotIntervalMs(null), 5000)
  assert.equal(snapshotIntervalMs({ owner: 'a' }), 5000, 'never read')
  assert.equal(snapshotIntervalMs({ snapshot_time: 't', read_error: 'Plugin not found', poll_seconds: 30 }), 5000, 'the last read failed')
  assert.equal(snapshotIntervalMs({ snapshot_time: 't', poll_seconds: 30, poll_default_seconds: 15 }), 30000)
  assert.equal(snapshotIntervalMs({ snapshot_time: 't', poll_seconds: null, poll_default_seconds: 15 }), 15000)
  assert.equal(snapshotIntervalMs({ snapshot_time: 't', poll_seconds: 2, poll_default_seconds: 15 }), 5000, 'never faster than 5 s')
  assert.equal(snapshotIntervalMs({ snapshot_time: 't', poll_seconds: null, poll_default_seconds: null }), null)
})
