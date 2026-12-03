// A desk profile with no companion config must offer the companions from config, never the Probe fixture.
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
  aura: { companion: { slug: 'evening-aura' }, avatar_map: { library_dir: 'D:/companions/aura' } },
  voss: {},
  probe: { avatar_map: { library_dir: 'C:/Force/tests/fixtures/avatar-map' } },
}

function walk(node, visit) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    node.forEach(item => walk(item, visit))
    return
  }
  visit(node)
  if (typeof node.type === 'function') {
    walk(node.type(node.props || {}), visit)
  }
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
  })
  return parts.join(' ')
}

// the GM's tap target: the row's own Button, not the row
function pickButton(row) {
  let found = null
  walk(row, item => {
    if (!found && typeof (item.props && item.props.onClick) === 'function') found = item
  })
  return found
}

function byTestId(node, id) {
  let found = null
  walk(node, item => {
    if (!found && item.props && item.props['data-testid'] === id) found = item
  })
  return found
}

function choices(node) {
  const rows = []
  walk(node, item => {
    if (item.props && item.props['data-testid'] === 'companion-choice') rows.push(item)
  })
  return rows
}

function renderTile(loaded) {
  const tile = loaded.contributions.find(item => item.area === 'panes')
  return tile.render()
}

test('a profile with no companion config shows the companions from config, not the test library', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk',
    hostRequest: (method, params) => {
      if (method === 'session.list') {
        return Promise.resolve({ sessions: params.profile === 'solara' && params.include_hidden === true ? [{ id: 'companion-chat', title: 'Bot Chat', hidden: true }] : [] })
      }
      if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'avatar-map', name: 'avatar-map', status: 'enabled' }] })
      if (method === 'config.get') return Promise.resolve({ config: { avatar_map: { library_dir: 'D:/companions/probe' }, companion: { slug: 'probe' } } })
      return Promise.resolve({})
    } })
  const tile = renderTile(loaded)
  const chooser = byTestId(tile, 'companion-chooser')
  assert.ok(chooser, 'the call pane shows a companion chooser')
  assert.equal(chooser.props['data-profile'], 'desk', 'the chooser names the focused chat owner REST is scoped to (the same profile the host door follows)')
  const names = choices(tile).map(row => row.props['data-profile'])
  assert.deepEqual(names.sort(), ['aura', 'solara'], 'only explicit companions are offered (no probe, darkeyes or aurora)')
  assert.equal(textOf(tile).includes('Breathe'), false, 'nothing from the test library is shown')
  assert.equal(textOf(tile).includes('pose A0'), false)
  const solara = choices(tile).find(row => row.props['data-profile'] === 'solara')
  pickButton(solara).props.onClick()
  await new Promise(resolve => setTimeout(resolve, 20))
  assert.deepEqual(globalThis.__avatarSwitched, [], 'a pick never calls newChat, which would switch the whole app profile')
  assert.ok(globalThis.__avatarNav.includes('session:companion-chat'), 'the pick opens her existing chat')
  await new Promise(resolve => setTimeout(resolve, 300))
  const after = renderTile(loaded)
  assert.equal(textOf(after).includes('solara'), true, 'after the switch the shown name is that profile')
  assert.equal(byTestId(after, 'companion-chooser'), null)
})

// RED for the GM's report (12/1): probe showed in the chooser. probe, darkeyes and aurora carry a bare
// avatar_map.library_dir (agent/test settings) and no companion.slug, so none of them is a companion.
test('probe, darkeyes and aurora with bare library settings are never offered as companions', async () => {
  const roster = {
    desk: {},
    solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
    probe: { avatar_map: { library_dir: 'C:/Force/tests/fixtures/avatar-map', fps: 10 } },
    darkeyes: { avatar_map: { library_dir: 'S:/ForceAgents/darkeyes/avatar-library' } },
    aurora: { avatar_map: { library_dir: 'S:\\ForceAgents\\aurora\\work\\aurora-coder\\solara-call-library-v1', fps: 24 } },
  }
  const loaded = await loadPlugin({ roster, profile: 'desk' })
  const tile = renderTile(loaded)
  const names = choices(tile).map(row => row.props['data-profile'])
  assert.deepEqual(names, ['solara'], 'only the profile with an explicit companion.slug is offered')
  assert.equal(textOf(tile).includes('probe'), false, 'probe is not named anywhere in the chooser')
  assert.equal(textOf(tile).includes('darkeyes'), false)
  assert.equal(textOf(tile).includes('aurora'), false)
})

test('a fixture marker on the loaded library shows Test library', async () => {
  globalThis.__avatarClipsFixture = true
  try {
    const loaded = await loadPlugin({
      roster: { solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } } },
      profile: 'solara',
    })
    const tile = renderTile(loaded)
    const label = byTestId(tile, 'test-library')
    assert.ok(label, 'the call pane labels a fixture library')
    assert.equal(textOf(label), 'Test library')
    assert.equal(textOf(tile).includes('solara'), true, 'the shown name is the focused owner the pane is scoped to')
  } finally {
    globalThis.__avatarClipsFixture = false
  }
})
