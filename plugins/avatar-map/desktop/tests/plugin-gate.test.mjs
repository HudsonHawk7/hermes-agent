// A profile without avatar-map must not call the plugin. Not set up is a normal state, not a 404 chip.
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
  aura: { companion: { slug: 'evening-aura' }, avatar_map: { library_dir: 'D:/companions/aura' } },
}

const PLUGIN_PATH = /^\/(companions|library|clips|looks|packs)(\?|\/|$)/

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  if (typeof node.type === 'function') walk(node.type(node.props || {}), visit)
  walk(node.props && node.props.children, visit)
  // a ListRow carries its label and action as props, not children
  walk(node.props && node.props.action, visit)
}

function textOf(node) {
  const parts = []
  walk(node, item => {
    const kids = item.props && item.props.children
    if (typeof kids === 'string') parts.push(kids)
    const title = item.props && item.props.title
    if (typeof title === 'string') parts.push(title)
    const hint = item.props && item.props.hint
    if (typeof hint === 'string') parts.push(hint)
    const style = item.props && item.props.style
    if (style && (style.borderColor === 'var(--ui-red)' || style.color === 'var(--ui-red)')) parts.push('RED')
  })
  return parts.join(' ')
}

function pluginCalls(calls) {
  return calls.filter(call => PLUGIN_PATH.test(call.path))
}

function hostAnswer(method, params) {
  const profile = (params && params.profile) || 'desk'
  const config = ROSTER[profile] || {}
  if (method === 'plugins.manage') {
    const ready = Boolean(config.avatar_map && config.avatar_map.library_dir)
    return {
      plugins: ready ? [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] : [],
    }
  }
  if (method === 'config.get') return { config }
  return {}
}

test('a profile without avatar-map makes no plugin API call and does not show a 404 chip', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'desk',
    hostRequest: hostAnswer,
    onRest: (path) => {
      if (PLUGIN_PATH.test(path)) return { error: '404: {"detail":"Plugin not found"}' }
    },
  })
  assert.deepEqual(pluginCalls(loaded.calls), [], 'a profile without avatar-map makes zero plugin API calls')
  const tile = loaded.contributions.find(item => item.area === 'panes')
  const composer = loaded.contributions.find(item => item.area === 'composer.actions')
  loaded.beginRender()
  const shown = `${textOf(tile.render())} ${textOf(composer.render())}`
  assert.equal(/404|Plugin not found/.test(shown), false, 'the chip does not air out a 404')
  assert.equal(shown.includes('RED'), false, 'not set up is not a red error')
  const names = shown.includes('solara') && (shown.includes('evening-aura') || shown.includes('aura'))
  assert.equal(names, true, 'the pane names the companions that do have avatar-map')
})

test('a listed plugin with no library folder still makes no plugin API call', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'desk',
    hostRequest: (method) => {
      if (method === 'plugins.manage') return { plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] }
      if (method === 'config.get') return { config: {} }
      return {}
    },
  })
  assert.deepEqual(pluginCalls(loaded.calls), [], 'enabled without avatar_map.library_dir is not set up')
})

test('a profile with avatar-map installed, enabled and configured still loads', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'solara',
    hostRequest: (method, params) => hostAnswer(method, { ...params, profile: (params && params.profile) || 'solara' }),
  })
  assert.ok(pluginCalls(loaded.calls).length > 0, 'a set-up profile still loads the call pane')
  const composer = loaded.contributions.find(item => item.area === 'composer.actions')
  loaded.beginRender()
  const shown = textOf(composer.render())
  assert.equal(/404|Plugin not found/.test(shown), false)
})

// Desktop answers config.get 'full' with a projection that has no avatar_map.
// The gate must read avatar_map.library_dir itself, never that projection.
function projectedHost(extra, options) {
  const rpc = []
  const pluginKey = (options && options.plugin) || 'avatar-map'
  const hostRequest = (method, params) => {
    rpc.push({ method, key: params && params.key, profile: params && params.profile })
    if (method === 'plugins.manage') {
      if (options && options.alwaysEnabled) {
        return { plugins: [{ key: pluginKey, name: pluginKey, status: 'enabled' }] }
      }
      const profile = (params && params.profile) || 'desk'
      const config = ROSTER[profile] || {}
      const ready = Boolean(config.avatar_map && config.avatar_map.library_dir)
      return { plugins: ready ? [{ key: pluginKey, name: pluginKey, status: 'enabled' }] : [] }
    }
    if (method === 'config.get' && params && params.key === 'full') {
      return { config: { approvals: { mode: 'off' }, voice: {} } }
    }
    if (extra) return extra(method, params)
    return {}
  }
  return { rpc, hostRequest }
}

test('a projected full config does not hide a library_dir on the exact key', async () => {
  const { rpc, hostRequest } = projectedHost((method, params) => {
    if (method !== 'config.get') return {}
    const profile = (params && params.profile) || 'desk'
    const config = ROSTER[profile] || {}
    if (params.key === 'avatar_map.library_dir') {
      const dir = config.avatar_map && config.avatar_map.library_dir
      return { value: dir || '' }
    }
    if (params.key === 'companion.slug') {
      const slug = config.companion && config.companion.slug
      return { value: slug || '' }
    }
    return { value: '' }
  })
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'solara', hostRequest })
  assert.equal(rpc.some(call => call.method === 'config.get' && call.key === 'full'), false, 'the gate never asks for full')
  assert.equal(rpc.some(call => call.key === 'avatar_map.library_dir' && call.profile === 'solara'), true, 'the gate reads avatar_map.library_dir')
  assert.ok(pluginCalls(loaded.calls).length > 0, 'the exact key makes the gate ready')
})

test('an unset exact key shows the chooser and makes no plugin API call', async () => {
  let rawReads = 0
  globalThis.hermesDesktop = { api: () => { rawReads += 1; return {} } }
  try {
    const { hostRequest } = projectedHost((method, params) => {
      if (method !== 'config.get') return {}
      const profile = (params && params.profile) || 'desk'
      if (profile === 'desk') return { value: '' }
      const config = ROSTER[profile] || {}
      if (params.key === 'avatar_map.library_dir') return { value: (config.avatar_map && config.avatar_map.library_dir) || '' }
      if (params.key === 'companion.slug') return { value: (config.companion && config.companion.slug) || '' }
      return { value: '' }
    }, { alwaysEnabled: true })
    const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', hostRequest })
    assert.deepEqual(pluginCalls(loaded.calls), [], 'an unset key makes no plugin API call')
    assert.equal(rawReads, 0, 'an answered empty key is not a raw-config read')
    const tile = loaded.contributions.find(item => item.area === 'panes')
    loaded.beginRender()
    const shown = textOf(tile.render())
    assert.equal(shown.includes('solara') && shown.includes('evening-aura'), true, 'the chooser names who is set up')
  } finally {
    delete globalThis.hermesDesktop
  }
})

test('a gateway that rejects the exact key still reads it from the raw config', async () => {
  const raw = []
  globalThis.hermesDesktop = {
    api: request => {
      raw.push(request)
      return ROSTER[request && request.profile] || {}
    },
  }
  try {
    const loaded = await loadPlugin({
      roster: ROSTER,
      profile: 'solara',
      hostRequest: (method, params) => {
        if (method === 'plugins.manage') return { plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] }
        if (method === 'config.get') throw new Error('invalid_params')
        return {}
      },
    })
    assert.ok(raw.some(request => request && request.path === '/api/config' && request.profile === 'solara'), 'the rejected key falls back to the raw config')
    assert.equal(raw.some(request => request && String(request.path || '').includes('full')), false, 'the fallback is not config.get full')
    assert.ok(pluginCalls(loaded.calls).length > 0, 'the raw setting makes the gate ready')
  } finally {
    delete globalThis.hermesDesktop
  }
})
