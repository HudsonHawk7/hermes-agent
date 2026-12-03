import assert from 'node:assert/strict'
import { test } from 'node:test'

import { COUCH, KITCHEN, loadPlugin } from './load-bundle.mjs'

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  visit(node)
  const children = node.props && node.props.children
  const list = Array.isArray(children) ? children : children != null ? [children] : []
  for (const child of list) walk(child, visit)
}

function findProp(node, key, value) {
  let found = null
  walk(node, n => { if (n && n.props && n.props[key] === value) found = n })
  return found
}

function tree(contribution) {
  const node = contribution.render()
  return typeof node.type === 'function' ? node.type(node.props) : node
}

function deep(node) {
  if (!node || typeof node !== 'object') return node
  if (Array.isArray(node)) return node.map(deep)
  if (typeof node.type === 'function') return deep(node.type(node.props))
  const children = node.props && node.props.children
  return { ...node, props: { ...node.props, children: Array.isArray(children) ? children.map(deep) : deep(children) } }
}

function playingOf(contributions) {
  const call = contributions.find(c => c.id === 'call' && c.area === 'routes')
  let found = ''
  walk(deep(call.render()), n => {
    if (n && n.props && n.props['data-testid'] === 'avatar-her') found = n.props['data-playing']
  })
  return found
}

const ANIME_KITCHEN = {
  ok: true, sceneSet: 'kitchen-morning', name: 'Kitchen, morning', fps: 10, size: [96, 160], primaryAnchor: 'A0',
  anchors: { A0: { name: 'Resting', still: 'D:\\clips\\A0.png' } },
  segments: [
    { id: 'anime-breathe-01', name: 'Anime breathe', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 3000,
      loopable: true, audio: 'muted', tags: {}, file: 'D:\\clips\\anime-breathe-01.mp4', state: 'ready' },
    { id: 'anime-sway-02', name: 'Anime sway', kind: 'base', anchorIn: 'A0', anchorOut: 'A0', durationMs: 3000,
      loopable: true, audio: 'muted', tags: {}, file: 'D:\\clips\\anime-sway-02.mp4', state: 'ready' }
  ],
  weights: {}, settings: { self_view: false, thinking_spark: false, live_lipsync: false }, problems: {}, hiddenProblems: 0
}

const bothLooksReady = async (path) => {
  if (path === '/looks' || path.startsWith('/looks?')) {
    return { ok: true, picked: 'call', looks: [
      { id: 'anime', name: 'Anime', ready: true, reason: null },
      { id: 'call', name: 'Realistic', ready: true, reason: null }
    ] }
  }
}

test('no stored look keeps Pick a look and never loads clips', async () => {
  const { actions, calls, contributions } = await loadPlugin({
    onRest: async (path) => {
      if (path === '/looks' || path.startsWith('/looks?')) {
        return { ok: true, picked: null, looks: [
          { id: 'anime', name: 'Anime', ready: false, reason: 'no clips yet: make a still pack in this look' },
          { id: 'call', name: 'Realistic', ready: true, reason: null }
        ] }
      }
    }
  })
  const clipsBefore = calls.filter(c => c.path.startsWith('/clips')).length
  await actions.open()
  assert.equal(calls.filter(c => c.path.startsWith('/clips')).length, clipsBefore)
  const call = contributions.find(c => c.id === 'call' && c.area === 'routes')
  const select = findProp(tree(call), 'testId', 'avatar-look')
  assert.ok(select, 'Look dropdown is on the call page')
  assert.equal(select.props.picked, null)
})

test('an unready look is never PUT', async () => {
  const { actions, calls } = await loadPlugin()
  await actions.open()
  const before = calls.filter(c => c.path === '/look').length
  await actions.setLook('anime')
  assert.equal(calls.filter(c => c.path === '/look').length, before)
})

test('mid-call switch PUTs with sceneSet and does not load the other skin until ended', async () => {
  const { actions, calls } = await loadPlugin({ onRest: bothLooksReady })
  await actions.open()
  const clipsBefore = calls.filter(c => c.path.startsWith('/clips')).length
  await actions.setLook('anime')
  const put = calls.filter(c => c.path === '/look' && c.method === 'PUT').at(-1)
  assert.ok(put, 'PUT /look fired')
  assert.equal(put.body.look, 'anime')
  assert.equal(put.body.sceneSet, 'kitchen-morning')
  assert.equal(calls.filter(c => c.path.startsWith('/clips')).length, clipsBefore)
})

test('when the current clip ends with a pending look, the other skin base plays, not a zero-duration hold', async () => {
  const { actions, calls, contributions } = await loadPlugin({
    sets: { 'kitchen-morning': KITCHEN, 'couch-evening': COUCH, 'anime:kitchen-morning': ANIME_KITCHEN },
    onRest: bothLooksReady
  })
  await actions.open()
  assert.equal(playingOf(contributions), 'base-breathe-01')
  await actions.setLook('anime')
  const now = Date.now()
  const action = actions.ended({ ready: () => true, now })
  assert.notEqual(action.type, 'hold', 'a pending look is not a stall hold')
  assert.notEqual(action.until, now, 'must not return a zero-duration hold that stall-falls back to the old skin')
  if (action.done) await action.done
  else await new Promise(resolve => setTimeout(resolve, 20))
  assert.equal(playingOf(contributions), 'anime-breathe-01', 'the other look\u2019s base on the same set is what plays')
  assert.ok(!actions.pills().some(p => p.kind === 'warn' && /^loading /.test(p.text)), 'stall pill does not run')
  const persist = calls.filter(c => c.path === '/look' && c.method === 'PUT' && !(c.body && c.body.sceneSet)).at(-1)
  assert.ok(persist, 'the pick is stored once the clip ends')
  assert.equal(persist.body.look, 'anime')
  assert.ok(calls.some(c => c.path.startsWith('/clips') && c.path.includes('look=anime') && c.path.includes('sceneSet=kitchen-morning')),
    'the other skin loads the same scene set')
})

test('packs sidebar and route are registered with a Look dropdown on Make a pack', async () => {
  const { contributions } = await loadPlugin()
  assert.ok(contributions.some(c => c.id === 'packs' && c.area === 'routes'))
  assert.ok(contributions.some(c => c.id === 'packs' && c.area === 'sidebar.nav'))
  const packs = contributions.find(c => c.id === 'packs' && c.area === 'routes')
  const select = findProp(tree(packs), 'testId', 'avatar-packs-look')
  assert.ok(select, 'Make a pack has a Look dropdown')
})
