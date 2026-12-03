import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { REFRESH_MS, restReason, shouldPoll, snapshotIntervalMs, startPolling } from '../src/pane.mjs'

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
  assert.match(bundle, /Live trading is not installed in this build\./)
  assert.doesNotMatch(bundle, /live_orders_enabled|live_message|Turn on paper trading/, 'no off switch and no live_orders line in the desk')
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

// 1: every refusal reaches the screen as the backend's sentence alone, whichever host carried it.
const SENTENCE = 'No YES sell offers in the book right now; nothing filled.'

test('1: an Electron IPC refusal is the backend sentence, not the invoke wrapper (the shape the e2e run saw)', () => {
  const ipc = new Error(`Error invoking remote method 'hermes:api': Error: 409: ${JSON.stringify({ detail: SENTENCE })}`)
  assert.equal(restReason(ipc), SENTENCE)
  assert.equal(restReason(new Error(`409: ${JSON.stringify({ detail: SENTENCE })}`)), SENTENCE, 'ctx.rest without IPC')
  assert.equal(restReason(`Error: 409: ${JSON.stringify({ detail: SENTENCE })}`), SENTENCE, 'a bare string rejection')
  const colons = 'Prices: 4 s behind; Kalshi said: wait.'
  assert.equal(restReason(new Error(`Error invoking remote method 'hermes:api': Error: 502: ${JSON.stringify({ detail: colons })}`)), colons, 'colons inside the sentence stay')
})

test('1: a detail that is a list says each msg; a non-JSON body is said as its text; an empty or HTML body says the status in words', () => {
  const list = { detail: [{ loc: ['body', 'contracts'], msg: 'Input should be a valid integer', type: 'int_parsing' }, { loc: ['body', 'side'], msg: 'Field required' }] }
  assert.equal(restReason(new Error(`Error invoking remote method 'hermes:api': Error: 422: ${JSON.stringify(list)}`)), 'Input should be a valid integer; Field required')
  assert.equal(restReason(new Error("Error invoking remote method 'hermes:api': Error: 502: Bad Gateway")), 'Bad Gateway')
  assert.equal(restReason(new Error("Error invoking remote method 'hermes:api': Error: 500: ")), 'The desk answered 500 without saying why.')
  assert.equal(restReason(new Error('502: <html><body>proxy</body></html>')), 'The desk answered 502 without saying why.')
  assert.equal(restReason(new Error('409: {"detail":')), 'The desk answered 409 without saying why.', 'a body cut short')
  assert.equal(restReason(new Error('the live read took over 4 s; asking again')), 'the live read took over 4 s; asking again', 'the desk\'s own sentences pass through')
  assert.equal(restReason(new Error("Error invoking remote method 'hermes:api': Error: Gateway ticket control socket missing")), 'Gateway ticket control socket missing')
})

test('1: the web dashboard door: fetchJSON rejects with the detail as its message (ApiError), and that sentence is what is said', async () => {
  class ApiError extends Error {
    constructor(message, status, body) {
      super(message)
      this.name = 'ApiError'
      this.status = status
      this.body = body
    }
  }
  // web/src/lib/api-error.ts apiErrorFromResponse: the message is extractDetail(body) or the status in words
  assert.equal(restReason(new ApiError(SENTENCE, 409, JSON.stringify({ detail: SENTENCE }))), SENTENCE)
  assert.equal(restReason(new ApiError('Input should be a valid integer', 422, '{"detail":[{"msg":"Input should be a valid integer"}]}')), 'Input should be a valid integer')
  assert.equal(restReason(new ApiError('Kalshi said: wait 2 s.', 409, '{"detail":"Kalshi said: wait 2 s."}')), 'Kalshi said: wait 2 s.')
})

test('1: every widget and the store read a failed call through restReason, never the error itself', () => {
  const SRC = join(HERE, '..', 'src')
  const files = ['store.mjs', 'cup.mjs', 'topbar.mjs', 'ui.mjs', 'paper-ui.mjs', 'phone.mjs', ...readdirSync(join(SRC, 'widgets')).map(name => `widgets/${name}`)]
  for (const name of files) {
    const source = readFileSync(join(SRC, name), 'utf8')
    for (const found of source.matchAll(/catch \((\w+)\) \{([\s\S]*?)\n\s*\}/g)) {
      const [, variable, block] = found
      const raw = new RegExp(`\$\{${variable}\}|${variable}\.message|String\(${variable}\)|: ${variable}[ ,})]`)
      assert.doesNotMatch(block, raw, `${name}: a caught ${variable} is drawn raw`)
    }
  }
})

// ---- 7 and 9: the top bar in every shipped output ----------------------------------------------------------------

const SHIPPED = {
  'desktop/plugin.js': join(HERE, '..', 'plugin.js'),
  'dashboard/dist/index.js': join(HERE, '..', '..', 'dashboard', 'dist', 'index.js'),
}
const HARD_COLOUR = /#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/i

test('7: the sticky top bar is opaque, above the canvas, on theme tokens only, in every bundle; nothing else repaints it', () => {
  for (const [name, path] of Object.entries(SHIPPED)) {
    const text = readFileSync(path, 'utf8')
    const rules = text.match(/(?:^|[}\s,])\.kd-head\{[^}]*\}/gm) || []
    assert.equal(rules.length, 1, `${name}: one .kd-head rule`)
    const rule = rules[0]
    for (const part of ['position:sticky', 'top:0', 'z-index:3', 'background-color:var(--ui-bg-editor,var(--ui-bg-elevated))',
      'background-image:linear-gradient(var(--ui-bg-card),var(--ui-bg-card))']) {
      assert.ok(rule.includes(part), `${name}: .kd-head has ${part}`)
    }
    assert.doesNotMatch(rule, /background:var\(--ui-bg-card\)/, `${name}: never the near-transparent card tint alone`)
    assert.doesNotMatch(rule, HARD_COLOUR, `${name}: a theme token, not a hardcoded colour`)
    assert.doesNotMatch(text, /\.kd-(?:phone|pane|page|dash)[^{}]*\.kd-head\{[^}]*background/, `${name}: no layout repaints the bar`)
    assert.match(text, /\.kd-pane \.kd-top\{padding-right:calc\(var\(--titlebar-tools-right,0\.75rem\) \+ var\(--titlebar-tools-width,0px\) \+ 0\.75rem\)\}/,
      `${name}: 9: the docked pane's bar keeps out from under the window buttons`)
    assert.match(text, /\.kd-src\{[^}]*overflow-wrap:anywhere[^}]*\}/, `${name}: 9: the source words wrap in a narrow bar`)
    assert.match(text, /\.kd-top > \*\{min-width:0\}/, `${name}: 9: no item in the bar holds it wider than the pane`)
  }
  const style = readFileSync(join(HERE, '..', '..', 'dashboard', 'dist', 'style.css'), 'utf8')
  assert.match(style, /\.kd-dash\{[^}]*--ui-bg-editor:var\(--background-base,#041c1c\);/, 'the dashboard gives the bar its own opaque ground, from its theme')
  assert.doesNotMatch(style, /\.kd-head[^{]*\{[^}]*background/, 'the phone page\'s two-row bar is the same opaque bar')
})
