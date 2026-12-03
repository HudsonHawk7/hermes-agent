// Loads the shipped plugin.js against Desktop React's real exports.
// A stub that supplies `h` hides the mount failure. React 19 has no `h`.
import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const BUNDLE = join(HERE, '..', 'plugin.js')
const SOURCE = join(HERE, '..', 'src', 'plugin.mjs')
// Parent 36ddf568 Tools/hermes-force-media/kalshi/desktop/plugin.js.
// This is the file Desktop rejected, not a hand-built { id, setup } object.
// git blob bda24078d234f2bda7942e193e85882547b75a0a.
const REJECTED_BUNDLE = join(HERE, 'fixtures', 'plugin-36ddf568.js')
const REJECTED_SHA256 = '61696e33e66b1d0963f71e3339b46f81981e60be2b4426428324377782696250'

function desktopReactDir() {
  const root = process.env.LOCALAPPDATA
  assert.ok(root, 'LOCALAPPDATA is unset; the pane must load against Desktop React, not a stub')
  const pkgPath = join(root, 'hermes', 'hermes-agent', 'apps', 'desktop', 'node_modules', 'react', 'package.json')
  assert.equal(existsSync(pkgPath), true, `Desktop React is not at ${pkgPath}`)
  const meta = JSON.parse(readFileSync(pkgPath, 'utf8'))
  assert.equal(String(meta.version).startsWith('19.'), true, `Desktop React ${meta.version} is not 19`)
  return dirname(pkgPath)
}

const REACT_DIR = desktopReactDir()
const REACT_URL = pathToFileURL(join(REACT_DIR, 'index.js')).href
const JSX_URL = pathToFileURL(join(REACT_DIR, 'jsx-runtime.js')).href
const REACT_DOM_URL = pathToFileURL(join(REACT_DIR, '..', 'react-dom', 'client.js')).href
const JSDOM_URL = pathToFileURL(join(REACT_DIR, '..', 'jsdom', 'lib', 'api.js')).href

const { JSDOM } = await import(JSDOM_URL)

// The DOM exists BEFORE react-dom loads. Loaded first, react-dom decides the page has no DOM, treats `input`
// events as unsupported and routes onChange through its keyup/selectionchange polyfill, so a dispatched input
// event never reaches a pane's onChange and a typed value looks taken when only the native DOM changed.
const dom = new JSDOM('<!DOCTYPE html><html><body><div id="root"></div></body></html>', { url: 'http://localhost/' })
globalThis.window = dom.window
globalThis.document = dom.window.document
globalThis.HTMLElement = dom.window.HTMLElement
globalThis.Element = dom.window.Element
globalThis.Node = dom.window.Node
globalThis.DocumentFragment = dom.window.DocumentFragment
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window)
globalThis.MutationObserver = dom.window.MutationObserver
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const React = await import(REACT_URL)
const { createRoot } = await import(REACT_DOM_URL)

function ticket() {
  return {
    live_orders_enabled: null,
    live_message: 'kalshi.live_orders_enabled is NULL. Real orders are off.',
    api_key_id: 'NULL',
    private_key: 'NULL',
    api_key_setting: 'kalshi.api_key_id',
    private_key_setting: 'kalshi.private_key',
  }
}

function shotWith(rule) {
  return {
    snapshot_time: '2026-11-29T08:18:00+00:00',
    snapshot_label: '2:18 AM CT',
    lag: 'Public prices can lag the book by a few seconds. No key.',
    poll_seconds: null,
    poll_setting: 'kalshi.poll_seconds',
    selected: null,
    settled: [],
    bars: [],
    read: 'a written read. not a pick.',
    paper: { on: false, setting: 'kalshi.paper_cash_usd', message: 'kalshi.paper_cash_usd is NULL. Paper desk is off.' },
    opening: {
      rule,
      log: [],
      day: null,
    },
    ticket: ticket(),
  }
}

const ON_RULE = {
  on: true,
  series: 'KXBTC15M',
  side: 'yes',
  max_price_cents: 55,
  contracts: 2,
  max_markets_per_day: 3,
  daily_dollar_cap: 10,
  place_within_seconds: 5,
  live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
  sends: false,
}

const OFF_WITH_BOUND = {
  on: false,
  setting: 'kalshi.opening_limits_enabled',
  state: 'off',
  message: 'kalshi.opening_limits_enabled is off. The next open is skipped.',
  place_within_seconds: 5,
  live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
  sends: false,
}

async function loadBundle(bundlePath = BUNDLE) {
  const folder = mkdtempSync(join(tmpdir(), 'kalshi-mount-'))
  const sdk = join(folder, 'sdk.mjs')
  writeFileSync(sdk, [
    'export const PANES_AREA = "panes"',
    'export const host = { paneVisibility() { return { get() { return globalThis.__kalshiVisible === true }, subscribe() { return () => {} } } } }',
    '',
  ].join('\n'))
  const rewritten = readFileSync(bundlePath, 'utf8')
    .replace("'@hermes/plugin-sdk'", `'${pathToFileURL(sdk).href}'`)
    .replace("'react/jsx-runtime'", `'${JSX_URL}'`)
    .replace(/from 'react'/g, `from '${REACT_URL}'`)
  const file = join(folder, 'plugin.mjs')
  writeFileSync(file, rewritten)
  const plugin = (await import(pathToFileURL(file).href)).default
  return { plugin, cleanup: () => rmSync(folder, { recursive: true, force: true }) }
}

async function mount(plugin, shot) {
  const contributions = []
  const ctx = {
    registerMany: (items) => { contributions.push(...items); return () => {} },
    onDispose: () => {},
    rest: async (path) => {
      if (path !== '/snapshot') throw new Error(`unexpected host REST path ${path}`)
      return shot
    },
  }
  const previous = globalThis.fetch
  globalThis.__kalshiVisible = false
  globalThis.fetch = async () => {
    throw new Error('relative fetch must not run inside the packaged Desktop')
  }
  let handle
  try {
    handle = plugin.register(ctx)
    globalThis.__kalshiVisible = true
    await handle.refresh()
  } finally {
    globalThis.__kalshiVisible = false
    globalThis.fetch = previous
  }
  assert.equal(contributions.length, 1)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await React.act(async () => {
    root.render(contributions[0].render())
  })
  return {
    root,
    async unmount() {
      await React.act(() => { root.unmount() })
      host.remove()
    },
  }
}

async function clickTab(name) {
  const button = [...document.querySelectorAll('button')].find(item => item.textContent === name)
  assert.ok(button, `missing tab ${name}`)
  await React.act(async () => {
    button.click()
  })
}

test('Desktop React 19 exports no h', () => {
  assert.equal('h' in React, false)
  assert.equal(typeof React.useState, 'function')
  assert.equal(typeof React.createElement, 'function')
})

test('the shipped bundle does not import h from react', () => {
  const bundle = readFileSync(BUNDLE, 'utf8')
  const source = readFileSync(SOURCE, 'utf8')
  for (const text of [bundle, source]) {
    assert.doesNotMatch(text, /import\s*\{[^}]*\bh\b[^}]*\}\s*from\s*'react'/)
  }
  assert.match(bundle, /from 'react\/jsx-runtime'/)
  assert.doesNotMatch(bundle, /\? Opening\(\{/)
  assert.match(bundle, /h\(Opening,/)
})

test('the bundle loads against Desktop React and the opening tab does not change the hook count', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(ON_RULE))
    await clickTab('Opening limits')
    await clickTab('Markets')
    await clickTab('Research')
    await clickTab('Paper desk')
    await clickTab('Real ticket')
    await clickTab('Opening limits')
    assert.match(document.body.textContent, /Opening limits/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('an on rule with no message is not drawn as NULL and off', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(ON_RULE))
    await clickTab('Opening limits')
    const text = document.body.textContent
    assert.doesNotMatch(text, /is NULL\. Opening limits are off\./)
    assert.equal(factValue('kalshi.opening_limits_enabled').slice(0, 15), 'is on. Side yes')
    assert.equal(factValue('kalshi.opening_place_within_seconds').slice(0, 5), 'is 5.')
    assert.doesNotMatch(text, /design shot|in the shot/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('an off rule still shows a set place-within bound', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith(OFF_WITH_BOUND))
    await clickTab('Opening limits')
    assert.equal(factValue('kalshi.opening_limits_enabled').slice(0, 6), 'is off')
    assert.equal(factValue('kalshi.opening_place_within_seconds').slice(0, 5), 'is 5.')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// Same predicate the Desktop host uses before it will load a pane.
// hermes-agent apps/desktop/src/contrib/runtime-loader.ts and contrib/plugins.ts:
//   if (!plugin?.id || typeof plugin.register !== 'function')
//     throw new Error(`${origin} has no valid default HermesPlugin export`)
function hostHermesPluginError(plugin, origin) {
  if (!plugin?.id || typeof plugin.register !== 'function') {
    return `${origin} has no valid default HermesPlugin export`
  }
  return null
}

function assertHostHermesPlugin(plugin, origin) {
  const message = hostHermesPluginError(plugin, origin)
  if (message) throw new Error(message)
  return plugin
}

test('the host rejects parent 36ddf568 plugin.js, the file Desktop logged', async () => {
  const bytes = readFileSync(REJECTED_BUNDLE)
  assert.equal(createHash('sha256').update(bytes).digest('hex'), REJECTED_SHA256)
  const text = bytes.toString('utf8')
  assert.match(text, /setup\(ctx\)/)
  assert.doesNotMatch(text, /register\(ctx\)/)
  const loaded = await loadBundle(REJECTED_BUNDLE)
  try {
    assert.equal(loaded.plugin.id, 'kalshi_desk')
    assert.equal(typeof loaded.plugin.setup, 'function')
    assert.equal(loaded.plugin.register, undefined)
    assert.deepEqual(Object.keys(loaded.plugin).sort(), ['id', 'setup'])
    assert.equal(
      hostHermesPluginError(loaded.plugin, 'kalshi_desk'),
      'kalshi_desk has no valid default HermesPlugin export',
    )
    assert.throws(
      () => assertHostHermesPlugin(loaded.plugin, 'kalshi_desk'),
      (error) => error.message === 'kalshi_desk has no valid default HermesPlugin export',
    )
  } finally {
    loaded.cleanup()
  }
})

test('the shipped bundle passes the host HermesPlugin check', async () => {
  const loaded = await loadBundle()
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    assert.equal(plugin.id, 'kalshi_desk')
    assert.equal(typeof plugin.name, 'string')
    assert.ok(plugin.name.length > 0)
    assert.equal(typeof plugin.description, 'string')
    assert.ok(plugin.description.length > 0)
    assert.equal(typeof plugin.register, 'function')
    assert.equal(plugin.setup, undefined)
  } finally {
    loaded.cleanup()
  }
})

test('a host with no REST door is said on the pane, in the host\'s own words', async () => {
  // it used to reject the refresh promise, which nobody read (the GM's 12/1 404 was the same silence);
  // now the pane says it on every tab and keeps saying it until a read succeeds
  const loaded = await loadBundle()
  globalThis.__kalshiVisible = false
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    const contributions = []
    const handle = plugin.register({
      registerMany: (items) => { contributions.push(...items); return () => {} },
      onDispose: () => {},
    })
    globalThis.__kalshiVisible = true
    await handle.refresh()
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host)
    await React.act(async () => { root.render(contributions[0].render()) })
    assert.match(document.body.textContent, /The desk could not be read: kalshi desk has no host REST door \(ctx\.rest\)/)
    await React.act(() => { root.unmount() })
    host.remove()
  } finally {
    globalThis.__kalshiVisible = false
    loaded.cleanup()
  }
})

test('snapshot and rule save go through ctx.rest, not a relative fetch', async () => {
  const bundle = readFileSync(BUNDLE, 'utf8')
  assert.equal(bundle.includes("fetch('/api/plugins/kalshi_desk/snapshot')"), false)
  assert.equal(bundle.includes("fetch('/api/plugins/kalshi_desk/opening/rule')"), false)
  assert.match(bundle, /ctx\.rest\(/)
  const loaded = await loadBundle()
  const calls = []
  const ctx = {
    registerMany: () => () => {},
    onDispose: () => {},
    rest: async (path, opts) => {
      calls.push({ path, method: (opts && opts.method) || 'GET', body: opts && opts.body })
      if (path === '/opening/rule') return { saved: true }
      return shotWith(ON_RULE)
    },
  }
  const previous = globalThis.fetch
  let fetched = 0
  globalThis.fetch = async () => {
    fetched += 1
    throw new Error('relative fetch must not run inside the packaged Desktop')
  }
  globalThis.__kalshiVisible = false
  try {
    const plugin = assertHostHermesPlugin(loaded.plugin, 'kalshi_desk')
    const handle = plugin.register(ctx)
    globalThis.__kalshiVisible = true
    await handle.refresh()
    assert.equal(fetched, 0)
    assert.deepEqual(calls.map(call => call.path), ['/snapshot'])
    assert.equal(calls[0].method, 'GET')
    const host = document.createElement('div')
    document.body.appendChild(host)
    const contributions = []
    const viewCtx = {
      ...ctx,
      registerMany: (items) => { contributions.push(...items); return () => {} },
    }
    plugin.register(viewCtx)
    const root = createRoot(host)
    await React.act(async () => { root.render(contributions[0].render()) })
    await clickTab('Opening limits')
    const save = [...document.querySelectorAll('button')].find(item => item.textContent === 'Save rule')
    assert.ok(save, 'missing Save rule')
    await React.act(async () => {
      save.click()
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    await React.act(async () => { root.unmount() })
    host.remove()
    const saved = calls.find(call => call.path === '/opening/rule')
    assert.ok(saved, 'rule save did not go through ctx.rest')
    assert.equal(saved.method, 'POST')
    assert.equal(saved.body.series, 'KXBTC15M')
    assert.equal(fetched, 0)
  } finally {
    globalThis.__kalshiVisible = false
    globalThis.fetch = previous
    loaded.cleanup()
  }
})

function setupDoor(writable = true) {
  return {
    writable,
    defaults: { cash_usd: 100, max_contracts: 50, fee_rate: 0.07 },
    settings: ['kalshi.ledger_path', 'kalshi.paper_cash_usd', 'kalshi.paper_max_contracts', 'kalshi.fee_rate'],
    fee_source: 'Kalshi fee schedule PDF, last updated and effective July 7, 2026',
  }
}

async function mountWithRest(plugin, answer) {
  const calls = []
  const contributions = []
  const ctx = {
    registerMany: (items) => { contributions.push(...items); return () => {} },
    onDispose: () => {},
    rest: async (path, opts) => {
      calls.push({ path, method: (opts && opts.method) || 'GET', body: opts && opts.body })
      return answer(path, opts)
    },
  }
  globalThis.__kalshiVisible = false
  const handle = plugin.register(ctx)
  globalThis.__kalshiVisible = true
  await handle.refresh()
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await React.act(async () => { root.render(contributions[0].render()) })
  return {
    calls,
    handle,
    async unmount() {
      await React.act(() => { root.unmount() })
      host.remove()
      globalThis.__kalshiVisible = false
    },
  }
}

function button(text) {
  return [...document.querySelectorAll('button')].find(item => item.textContent === text)
}

function factValue(label) {
  const row = [...document.querySelectorAll('.fdesk-facts.stack div')].find(node => node.querySelector('span') && node.querySelector('span').textContent === label)
  return row ? row.querySelector('b').textContent : null
}

function kpiValue(label) {
  const tile = [...document.querySelectorAll('[data-kpi]')].find(node => node.dataset.kpi === label)
  const node = tile ? tile.querySelector('.v') : null
  return node ? node.textContent : null
}

function rowCells(index = 0) {
  const row = document.querySelectorAll('.kalshi-paper-rows tr')[index]
  return row ? [...row.querySelectorAll('td')].map(cell => cell.textContent) : null
}

// t_e20f8100 slice a: the GM's live config has every paper setting NULL, so the desk said "Paper desk is off" and
// he could not book a paper trade at all. The red NULL line now carries the desk's own settings door.
test('a NULL paper desk offers to turn paper trading on, through ctx.rest, then re-reads the snapshot', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor()
    view = await mountWithRest(loaded.plugin, (path) => {
      if (path === '/paper/setup') return { written: shot.paper_setup.settings, sent: false }
      return shot
    })
    await clickTab('Paper desk')
    assert.match(document.body.textContent, /kalshi\.paper_cash_usd is NULL\. Paper desk is off\./)
    assert.match(document.body.textContent, /July 7, 2026/)
    assert.match(document.body.textContent, /Blank keeps kalshi\.fee_rate as it is/, 'UI driver finding 5: blank never means NULL when a rate is set')
    const inputs = [...document.querySelectorAll('.kalshi-paper-setup input')].map(item => item.value)
    assert.deepEqual(inputs, ['100', '50', '0.07'], 'the defaults come from the snapshot, shown for the GM to change')
    const turnOn = button('Turn on paper trading')
    assert.ok(turnOn, 'missing the Turn on paper trading button')
    await React.act(async () => {
      turnOn.click()
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    const setup = view.calls.find(call => call.path === '/paper/setup')
    assert.ok(setup, 'the setup did not go through ctx.rest')
    assert.equal(setup.method, 'POST')
    assert.deepEqual(setup.body, { cash_usd: 100, max_contracts: 50, fee_rate: 0.07 })
    assert.equal(view.calls.filter(call => call.path === '/snapshot').length, 2, 'the desk re-reads itself after the setup')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// Real-host run 5 (12/2): the Paper tab opened before the first snapshot answered, so the door mounted with empty
// fields and kept them; the inputs read '' where the GM should have seen 100 / 50 / 0.07.
test('a door opened before the snapshot answers takes the proposed values when they arrive, unless the GM typed', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const bare = shotWith(ON_RULE)
    delete bare.snapshot_time
    delete bare.paper
    const ready = shotWith(ON_RULE)
    ready.paper_setup = setupDoor()
    let answered = false
    view = await mountWithRest(loaded.plugin, () => (answered ? { ...ready } : { ...bare }))
    await clickTab('Paper desk')
    assert.match(document.body.textContent, /Reading the desk/)
    assert.doesNotMatch(document.body.textContent, /undefined is NULL/, 'UI driver finding 3: the boot state must not name a NULL setting it never read')
    assert.equal(button('Turn on paper trading'), undefined)
    answered = true
    await React.act(async () => { await view.handle.refresh() })
    const inputs = () => [...document.querySelectorAll('.kalshi-paper-setup input')]
    assert.deepEqual(inputs().map(item => item.value), ['100', '50', '0.07'])
    const cash = inputs()[0]
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      setter.call(cash, '25')
      cash.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    assert.equal(inputs()[0].value, '25')
    await React.act(async () => { await view.handle.refresh() })
    assert.equal(inputs()[0].value, '25', 'a later snapshot does not overwrite what the GM typed')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// UI driver finding 3 (12/2) and the GM's 12/1 404: a snapshot read that fails used to reject an unread promise and
// the pane sat on its boot state forever. Every tab says it is reading until the first snapshot, a failed read is
// said in red on every tab, and the next good read clears it.
test('a failed snapshot read is said on the pane and the next good read clears it', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const good = shotWith(ON_RULE)
    good.paper_setup = setupDoor()
    let fail = true
    view = await mountWithRest(loaded.plugin, () => {
      if (fail) throw new Error('404: {"detail":"Plugin not found"}')
      return good
    })
    assert.match(document.body.textContent, /The desk could not be read: Plugin not found/)
    assert.match(document.body.textContent, /Reading the desk/)
    await clickTab('Paper desk')
    assert.match(document.body.textContent, /The desk could not be read: Plugin not found/)
    assert.doesNotMatch(document.body.textContent, /undefined is NULL/)
    fail = false
    await React.act(async () => { await view.handle.refresh() })
    assert.doesNotMatch(document.body.textContent, /could not be read/)
    assert.ok(button('Turn on paper trading'), 'the door shows once the desk was read')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a host that cannot write settings says so and names what stays NULL', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor(false)
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    assert.equal(button('Turn on paper trading'), undefined)
    assert.match(document.body.textContent, /cannot write settings from the desk/)
    assert.match(document.body.textContent, /kalshi\.ledger_path, kalshi\.paper_cash_usd, kalshi\.paper_max_contracts/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a refused setup is said in words on the pane, not swallowed', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper_setup = setupDoor()
    view = await mountWithRest(loaded.plugin, (path) => {
      if (path === '/paper/setup') throw new Error('409: {"detail":"kalshi.paper_max_contracts was not written: managed by the fleet"}')
      return shot
    })
    await clickTab('Paper desk')
    await React.act(async () => {
      button('Turn on paper trading').click()
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    assert.match(document.body.textContent, /kalshi\.paper_max_contracts was not written: managed by the fleet/)
    assert.ok(button('Turn on paper trading'), 'the door stays open for another try')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a paper desk that is on shows cash, fees and after-fee P&L, and names a NULL fee rate', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = {
      on: true,
      setting: 'kalshi.paper_cash_usd',
      cash_cents: 10000,
      book: 'kalshi-paper',
      fee_setting: 'kalshi.fee_rate',
      fee_rate: null,
      before_fees: true,
      summary: { cash_left_cents: 9783, equity_cents: 9996, realized_cents: 0, open_cents: -2, fees_cents: 0, before_fees: true },
      placements: [{
        id: 'paper-1', ticker: 'KXBTC15M-26NOV290330-30', side: 'yes', action: 'buy', limit_cents: 55, contracts: 4,
        filled: 1, cost_cents: 50, fee_cents: 0, before_fees: true, outcome: 'partial', status: 'open', mark_cents: 48,
        unrealized_cents: -2, fills: [{ at: '2026-11-29T08:15:00+00:00', contracts: 1, price_cents: 50, fee_centicents: null }],
      }],
      opening_skips: [],
      days: {},
    }
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    const text = document.body.textContent
    assert.equal(kpiValue('Cash left'), '$97.83')
    assert.equal(kpiValue('Equity'), '$99.96')
    assert.equal(kpiValue('Open P&L'), '−$0.02')
    assert.match(text, /kalshi\.fee_rate is NULL\. P&L is before fees\./)
    const cells = rowCells()
    assert.match(cells[0], /^26NOV290330-30/, 'the contract cell, with the side riding on it at the dock')
    assert.equal(cells[1], 'YES')
    assert.equal(cells[2], '1/4', 'count shows filled over asked')
    assert.equal(cells[3], '50¢', 'entry is the fill price, not the limit')
    assert.equal(cells[4], '48¢')
    assert.equal(cells[5], '−$0.02')
    assert.match(cells[6], /^filled at 50¢ · mark is the live 48¢ bid · fee \$0\.00/)
    const closes = document.querySelectorAll('button[aria-label="Close 26NOV290330-30"]')
    assert.ok(closes.length >= 1, 'a held row offers Close')
    assert.ok([...closes].every(item => item.textContent === 'Close'))
    assert.equal(button('Turn on paper trading'), undefined)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// JocastaNu slice b: nothing pressed Close through the pane. It must post the row id to /paper/close, re-read the
// desk, and say a refusal in words on the row.
test('Close posts the row id through ctx.rest, re-reads the desk, and a refusal is said on the row', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = {
      ...onBook(),
      placements: [{
        id: 'paper-7', ticker: 'KXBTC15M-26NOV290330-30', side: 'yes', action: 'buy', limit_cents: 55, contracts: 2,
        filled: 2, cost_cents: 100, fee_cents: 4, before_fees: false, outcome: 'filled', status: 'filled', mark_cents: 52,
        unrealized_cents: 4, fills: [{ at: '2026-11-29T08:15:00+00:00', contracts: 2, price_cents: 50, fee_centicents: 350 }],
      }],
    }
    let refuse = true
    view = await mountWithRest(loaded.plugin, (path) => {
      if (path === '/paper/close') {
        if (refuse) throw new Error('409: {"detail": "the yes bid shows 1; this position holds 2, and Close sells all of it"}')
        return { placement: { ...shot.paper.placements[0], status: 'closed' } }
      }
      return shot
    })
    await clickTab('Paper desk')
    const press = async () => {
      const close = document.querySelector('button[aria-label="Close 26NOV290330-30"]')
      assert.ok(close, 'the held row offers Close')
      await React.act(async () => {
        close.click()
        await new Promise(resolve => setTimeout(resolve, 0))
      })
    }
    await press()
    const posted = view.calls.find(call => call.path === '/paper/close')
    assert.ok(posted, 'Close went through ctx.rest')
    assert.equal(posted.method, 'POST')
    assert.deepEqual(posted.body, { id: 'paper-7' })
    assert.match(document.body.textContent, /the yes bid shows 1; this position holds 2, and Close sells all of it/)
    refuse = false
    const reads = view.calls.filter(call => call.path === '/snapshot').length
    await press()
    assert.ok(view.calls.filter(call => call.path === '/snapshot').length > reads, 'the desk re-reads itself after a Close')
    assert.doesNotMatch(document.body.textContent, /this position holds 2/, 'the refusal clears once Close goes through')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a paper desk with a fee rate says the P&L is after fees and shows the fee on each row', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = {
      on: true, setting: 'kalshi.paper_cash_usd', cash_cents: 10000, book: 'kalshi-paper', not: 'Not Kessel\'s book.',
      fee_setting: 'kalshi.fee_rate', fee_rate: '0.07', before_fees: false,
      summary: { cash_left_cents: 10048, equity_cents: 10048, realized_cents: 48, open_cents: 0, fees_cents: 2, before_fees: false },
      placements: [{
        id: 'paper-1', ticker: 'T', side: 'yes', action: 'buy', limit_cents: 55, contracts: 1, filled: 1, cost_cents: 50,
        fee_cents: 2, before_fees: false, outcome: 'filled', status: 'settled', result: 'yes', payout_cents: 100, pnl_cents: 48,
        fills: [{ at: '2026-11-29T08:15:00+00:00', contracts: 1, price_cents: 50, fee_centicents: 175 }],
      }],
      opening_skips: [], days: {},
    }
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    const text = document.body.textContent
    assert.equal(kpiValue('Realized'), '+$0.48')
    assert.equal(kpiValue('Fees'), '$0.02')
    assert.match(text, /after fees/)
    assert.doesNotMatch(text, /before fees/)
    const cells = rowCells()
    assert.equal(cells[5], '+$0.48')
    assert.match(cells[6], /^settled yes · paid \$1 a contract · fee \$0\.02/)
    assert.equal(cells[7], '', 'a settled row offers no Close')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

// The GM's live book (12/2) holds two rows booked before the desk charged fees. With the rate set, the book is after
// fees, and those rows say they are not, on the row and in one line under the fees.
test('rows booked before the desk charged fees say so on the row and in one line, and the book stays after fees', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = {
      ...onBook(),
      before_fees_rows: 1,
      summary: { cash_left_cents: 100020, equity_cents: 100020, realized_cents: 20, open_cents: 0, fees_cents: 0, before_fees: true, before_fees_rows: 1 },
      placements: [{
        id: 'paper-1', ticker: 'KXBTC15M-26DEC021515-15', side: 'no', action: 'buy', limit_cents: 98, contracts: 10, filled: 10,
        cost_cents: 980, fee_cents: 0, before_fees: true, outcome: 'filled', status: 'settled', result: 'no', payout_cents: 1000,
        pnl_cents: 20, fills: [{ at: '2026-12-02T20:12:59+00:00', contracts: 10, price_cents: 98 }],
      }],
    }
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    const text = document.body.textContent
    assert.match(text, /after fees/)
    assert.doesNotMatch(text, /kalshi\.fee_rate is NULL/, 'the rate is set: no NULL line for an old row')
    assert.match(text, /1 row was booked before the desk charged fees, so no fee was taken on its fills\./)
    assert.match(rowCells()[6], /^settled no · paid \$1 a contract · fee \$0\.00 · booked before fees/)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

function onBook() {
  return {
    on: true, setting: 'kalshi.paper_cash_usd', cash_cents: 10000, book: 'kalshi-paper',
    fee_setting: 'kalshi.fee_rate', fee_rate: '0.07', fee_error: null, before_fees: false,
    summary: { cash_left_cents: 10000, equity_cents: 10000, realized_cents: 0, open_cents: 0, fees_cents: 0, before_fees: false },
    placements: [], opening_skips: [], days: {},
  }
}

function openMarket() {
  return {
    ticker: 'KXBTC15M-26DEC021115-15', title: 'BTC price up in next 15 mins?', status: 'active', result: '',
    line: 61200.5, open_time: '2026-12-02T17:00:00Z', close_time: '2026-12-02T17:15:00Z',
    yes_bid_cents: 23, yes_ask_cents: 24, no_bid_cents: 76, no_ask_cents: 77,
  }
}

// JocastaNu should-fix 3 (12/2): settle_due's errors and waiting list rode in paper_activity and nothing drew them
test('what the desk did about settlement is said on the Paper tab, errors in red', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.paper_activity = { settled: [], waiting: ['KXBTC15M-26DEC021100-00'], errors: [{ ticker: 'KXBTC15M-26DEC021045-45', error: 'public read failed: timed out' }] }
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    const text = document.body.textContent
    assert.match(text, /Could not read KXBTC15M-26DEC021045-45 to settle it: public read failed: timed out/)
    assert.match(text, /Waiting on a result for KXBTC15M-26DEC021100-00\./)
    const red = [...document.querySelectorAll('.kalshi-null')].map(item => item.textContent)
    assert.ok(red.some(line => line.startsWith('Could not read')), 'a settle read failure is red')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a corrupt stored fee rate is named on the Paper tab and the desk still draws', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.paper.fee_error = "kalshi.fee_rate is set but not a number: 'seven percent'"
    shot.paper_error = shot.paper.fee_error
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    const text = document.body.textContent
    assert.match(text, /kalshi\.fee_rate is set but not a number: 'seven percent' No paper fill is booked until it is fixed\./)
    assert.doesNotMatch(text, /P&L is after fees/)
    assert.equal((text.match(/seven percent/g) || []).length, 1, 'said once, not twice')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('the paper ticket starts at the ask of the selected market and posts one buy limit through ctx.rest', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.selected = openMarket()
    view = await mountWithRest(loaded.plugin, (path) => {
      if (path === '/paper') return { placement: { id: 'paper-1' } }
      return { ...shot }
    })
    await clickTab('Paper desk')
    assert.match(document.body.textContent, /Paper ticket on KXBTC15M-26DEC021115-15 · yes ask 24¢ · no ask 77¢/)
    const inputs = () => [...document.querySelectorAll('.kalshi-paper-ticket input')]
    assert.deepEqual(inputs().map(item => item.value), ['1', '24'], 'count 1, limit at the yes ask')
    const select = document.querySelector('.kalshi-paper-ticket select')
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set
      setter.call(select, 'no')
      select.dispatchEvent(new window.Event('change', { bubbles: true }))
    })
    assert.deepEqual(inputs().map(item => item.value), ['1', '77'], 'the NO side starts at the no ask')
    const count = inputs()[0]
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      setter.call(count, '2')
      count.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    // a fresh snapshot re-renders the pane; the typed count survives only if React took it
    await React.act(async () => { await view.handle.refresh() })
    assert.deepEqual(inputs().map(item => item.value), ['2', '77'], 'the typed count is React state, not only the DOM')
    await React.act(async () => {
      button('Add paper fill').click()
      await new Promise(resolve => setTimeout(resolve, 0))
    })
    const posted = view.calls.find(call => call.path === '/paper')
    assert.ok(posted, 'the fill did not go through ctx.rest')
    assert.equal(posted.method, 'POST')
    assert.deepEqual(posted.body, {
      ticker: 'KXBTC15M-26DEC021115-15', side: 'no', action: 'buy', limit_cents: 77, contracts: 2,
      market_open: '2026-12-02T17:00:00Z', market_close: '2026-12-02T17:15:00Z',
    })
    assert.equal(view.calls.filter(call => call.path === '/snapshot').length, 3, 'the desk re-reads itself after the fill')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('with no open market the paper ticket says so instead of offering a fill', async () => {
  const loaded = await loadBundle()
  let view
  try {
    const shot = shotWith(ON_RULE)
    shot.paper = onBook()
    shot.selected = null
    view = await mountWithRest(loaded.plugin, () => shot)
    await clickTab('Paper desk')
    assert.match(document.body.textContent, /No open market to trade in this read\./)
    assert.equal(button('Add paper fill'), undefined)
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})

test('a null place-within bound stays named NULL', async () => {
  const loaded = await loadBundle()
  let view
  try {
    view = await mount(loaded.plugin, shotWith({
      on: false,
      message: 'kalshi.opening_limits_enabled is NULL. Opening limits are off.',
      place_within_seconds: null,
      live_armed: { message: 'kalshi.opening_live_armed is NULL. Paper only.' },
    }))
    await clickTab('Opening limits')
    assert.equal(factValue('kalshi.opening_limits_enabled'), 'is NULL. Opening limits are off.')
    assert.equal(factValue('kalshi.opening_place_within_seconds'), 'is NULL. Do not place.')
  } finally {
    if (view) await view.unmount()
    loaded.cleanup()
  }
})
