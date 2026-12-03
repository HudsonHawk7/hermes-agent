// Two ways the call pane told the GM nothing true while a live call showed her picture and no motion (12/1 solara call).
// 1. Details must read the stage's own <video> elements. detailsRows documents "every value is read, never assumed", but
//    the Details component fed it state.nextLoaded and state.playbackRate, which nothing ever writes: the panel said
//    "not loaded yet" and "no clip element yet" on a stage whose elements were loaded and playing.
// 2. Picking a companion whose profile never becomes the REST profile (a primary-shared route serves her chat
//    without moving the socket) returned without a word: no pill, no line, nothing to read.
import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'

import { KITCHEN, loadPlugin } from './load-bundle.mjs'

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  if (typeof node.type === 'function') walk(node.type(node.props || {}), visit)
  walk(node.props && node.props.children, visit)
}

function find(tree, testId) {
  let found = null
  walk(tree, node => {
    if (!found && node.props && node.props['data-testid'] === testId) found = node
  })
  return found
}

function textOf(node) {
  const parts = []
  walk(node, item => {
    const kids = item.props && item.props.children
    if (typeof kids === 'string') parts.push(kids)
  })
  return parts.join(' ')
}

const element = (clip, { readyState = 4, playbackRate = 1 } = {}) => ({
  playbackRate, duration: 3, currentTime: 1, readyState,
  getAttribute: name => (name === 'data-clip' ? clip : null),
})

function stageDocument({ active, hidden }) {
  globalThis.document = {
    querySelector: selector => {
      if (selector.includes('data-avatar-map-active="true"')) return active
      if (selector.includes('data-avatar-map-active="false"')) return hidden
      return null
    },
  }
}

afterEach(() => {
  delete globalThis.document
})

async function openDetails(loaded) {
  await loaded.actions.open()
  const page = loaded.contributions.find(item => item.area === 'routes' && item.id === 'call').render()
  loaded.beginRender()
  find(page.type(page.props), 'avatar-details-toggle').props.onClick()
  loaded.beginRender()
  const tree = page.type(page.props)
  const row = id => textOf(find(tree, `avatar-detail-${id}`))
  return { row, tree }
}

test('Details reports the speed of the stage element that is playing and that the next clip is loaded', async () => {
  const loaded = await loadPlugin()
  stageDocument({ active: element('base-breathe-01'), hidden: element('base-sway-02') })
  const { row } = await openDetails(loaded)
  assert.match(row('playing'), /base-breathe-01/)
  assert.match(row('speed'), /Speed 1\.0x, pinned at 1\.0x/, 'a playing element reports its rate; "no clip element yet" is a lie here')
  assert.doesNotMatch(row('speed'), /no clip element yet/)
  assert.match(row('next'), /base-sway-02 · loaded/, 'the hidden element holds the next clip and has it ready')
})

test('Details says not loaded yet while the hidden element is still buffering the next clip', async () => {
  const loaded = await loadPlugin()
  stageDocument({ active: element('base-breathe-01'), hidden: element('base-sway-02', { readyState: 1 }) })
  const { row } = await openDetails(loaded)
  assert.match(row('next'), /base-sway-02 · not loaded yet/)
})

test('Details says no clip element yet only when the stage really has none', async () => {
  const loaded = await loadPlugin()
  stageDocument({ active: null, hidden: null })
  const { row } = await openDetails(loaded)
  assert.match(row('speed'), /no clip element yet/)
  assert.match(row('next'), /not loaded yet/)
})

test('picking a companion whose profile never becomes the REST profile says so instead of returning in silence', async () => {
  const roster = {
    desk: {},
    solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
  }
  // newChat opens her chat but the focused chat's owner stays on desk, so REST never moves to solara
  Object.defineProperty(globalThis, '__avatarFocused', { configurable: true, get: () => 'desk', set: () => {} })
  let loaded
  try {
    loaded = await loadPlugin({
      roster,
      profile: 'desk',
      focused: 'desk',
      hostRequest: (method, params) => {
        const config = roster[(params && params.profile) || 'desk'] || {}
        if (method === 'plugins.manage') {
          const ready = Boolean(config.avatar_map)
          return { plugins: ready ? [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] : [] }
        }
        if (method === 'config.get') return { config }
        return {}
      },
    })
    await loaded.actions.pickCompanion('solara')
  } finally {
    delete globalThis.__avatarFocused
  }
  const errors = loaded.actions.pills().filter(pill => pill.kind === 'error')
  assert.equal(errors.length, 1, 'one error pill names the switch that did not finish')
  assert.match(errors[0].text, /solara/)
})
