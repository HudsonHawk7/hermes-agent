// A profile without scene-builder must not call the plugin on open. Not set up is a normal state.
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, scene_builder: { recipes_root: 'D:/recipes/solara' } },
  aura: { companion: { slug: 'evening-aura' }, scene_builder: { recipes_root: 'D:/recipes/aura' } },
}

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  visit(node)
  const kids = node.props && node.props.children
  const list = Array.isArray(kids) ? kids : kids == null ? [] : [kids]
  for (const kid of list) walk(kid, visit)
  // a ListRow carries its label and action as props, not children
  if (node.props && node.props.action) walk(node.props.action, visit)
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
    if (item.props && item.props.className && String(item.props.className).includes('sb-error')) parts.push('RED')
  })
  return parts.join(' ')
}

function hostAnswer(method, params) {
  const profile = (params && params.profile) || 'desk'
  const config = ROSTER[profile] || {}
  if (method === 'plugins.manage') {
    const ready = Boolean(config.scene_builder && config.scene_builder.recipes_root)
    return { plugins: ready ? [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] : [] }
  }
  if (method === 'config.get') return { config }
  return { id: 't_fake' }
}

test('a profile without scene-builder makes no plugin API call and names who has it', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'desk',
    girl: 'desk',
    hostRequest: hostAnswer,
  })
  assert.deepEqual(loaded.calls, [], 'a profile without scene-builder makes zero plugin API calls')
  const shown = textOf(loaded.render())
  assert.equal(/404|Plugin not found|plugin not installed/.test(shown), false, 'not set up is not a 404')
  assert.equal(shown.includes('RED'), false, 'not set up is not a red error')
  assert.equal(shown.includes('solara') && shown.includes('evening-aura'), true, 'the pane names the companions that have it')
})

test('a listed plugin with no recipes folder still makes no plugin API call', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'desk',
    girl: 'desk',
    hostRequest: (method) => {
      if (method === 'plugins.manage') return { plugins: [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] }
      if (method === 'config.get') return { config: {} }
      return { id: 't_fake' }
    },
  })
  assert.deepEqual(loaded.calls, [], 'enabled without scene_builder.recipes_root is not set up')
})

test('a profile with scene-builder installed, enabled and configured still loads', async () => {
  const loaded = await loadPlugin({
    roster: ROSTER,
    profile: 'solara',
    girl: 'solara',
    hostRequest: (method, params) => hostAnswer(method, { ...params, profile: (params && params.profile) || 'solara' }),
  })
  assert.ok(loaded.calls.length > 0, 'a set-up profile still loads the scene pane')
  const shown = textOf(loaded.render())
  assert.equal(/404|Plugin not found/.test(shown), false)
})

function projectedHost(extra, options) {
  const rpc = []
  const hostRequest = (method, params) => {
    rpc.push({ method, key: params && params.key, profile: params && params.profile })
    if (method === 'plugins.manage') {
      if (options && options.alwaysEnabled) {
        return { plugins: [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] }
      }
      const profile = (params && params.profile) || 'desk'
      const config = ROSTER[profile] || {}
      const ready = Boolean(config.scene_builder && config.scene_builder.recipes_root)
      return { plugins: ready ? [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] : [] }
    }
    if (method === 'config.get' && params && params.key === 'full') {
      return { config: { approvals: { mode: 'off' }, voice: {} } }
    }
    if (extra) return extra(method, params)
    return { id: 't_fake' }
  }
  return { rpc, hostRequest }
}

test('a projected full config does not hide recipes_root on the exact key', async () => {
  const { rpc, hostRequest } = projectedHost((method, params) => {
    if (method !== 'config.get') return { id: 't_fake' }
    const profile = (params && params.profile) || 'desk'
    const config = ROSTER[profile] || {}
    if (params.key === 'scene_builder.recipes_root') {
      return { value: (config.scene_builder && config.scene_builder.recipes_root) || '' }
    }
    if (params.key === 'companion.slug') return { value: (config.companion && config.companion.slug) || '' }
    return { value: '' }
  })
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'solara', girl: 'solara', hostRequest })
  assert.equal(rpc.some(call => call.method === 'config.get' && call.key === 'full'), false, 'the gate never asks for full')
  assert.equal(rpc.some(call => call.key === 'scene_builder.recipes_root'), true, 'the gate reads scene_builder.recipes_root')
  assert.ok(loaded.calls.length > 0, 'the exact key makes the gate ready')
})

test('an unset exact key shows the chooser and makes no plugin API call', async () => {
  const { hostRequest } = projectedHost((method, params) => {
    if (method !== 'config.get') return { id: 't_fake' }
    const profile = (params && params.profile) || 'desk'
    if (profile === 'desk') return { value: '' }
    const config = ROSTER[profile] || {}
    if (params.key === 'scene_builder.recipes_root') return { value: (config.scene_builder && config.scene_builder.recipes_root) || '' }
    if (params.key === 'companion.slug') return { value: (config.companion && config.companion.slug) || '' }
    return { value: '' }
  }, { alwaysEnabled: true })
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', girl: 'desk', hostRequest })
  assert.deepEqual(loaded.calls, [], 'an unset key makes no plugin API call')
  const shown = textOf(loaded.render())
  assert.equal(shown.includes('solara') && shown.includes('evening-aura'), true, 'the chooser names who is set up')
})
