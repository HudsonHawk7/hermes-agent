// A desk profile with no companion config must offer the companions from config, never a test library.
import assert from 'node:assert/strict'
import test from 'node:test'
import { findAll, findTestId, loadPlugin, walk } from './load-bundle.mjs'

const ROSTER = {
  desk: {},
  solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } },
  aura: { companion: { slug: 'evening-aura' }, avatar_map: { library_dir: 'D:/companions/aura' } },
  voss: {},
  probe: { avatar_map: { library_dir: 'C:/Force/tests/fixtures/avatar-map' } },
}

function textOf(node) {
  const parts = []
  walk(node, item => {
    const kids = item.props && item.props.children
    if (typeof kids === 'string') parts.push(kids)
  })
  return parts.join(' ')
}

test('a profile with no companion config shows the companions from config, not the test library', async () => {
  const loaded = await loadPlugin({ roster: ROSTER, profile: 'desk', girl: 'desk',
    hostRequest: (method, params) => {
      if (method === 'session.list') {
        return Promise.resolve({ sessions: params.profile === 'solara' && params.include_hidden === true ? [{ id: 'companion-chat', title: 'Bot Chat', hidden: true }] : [] })
      }
      if (method === 'plugins.manage') return Promise.resolve({ plugins: [{ key: 'scene-builder', name: 'scene-builder', status: 'enabled' }] })
      if (method === 'config.get') return Promise.resolve({ config: { scene_builder: { recipes_root: 'D:/recipes' } } })
      return Promise.resolve({ id: 't_fake' })
    } })
  const pane = loaded.render()
  const chooser = findTestId(pane, 'companion-chooser')
  assert.ok(chooser, 'the scene builder pane shows a companion chooser')
  assert.equal(chooser.props['data-profile'], 'desk', 'the chooser names the profile REST is scoped to, not the focused chat')
  const names = findAll(pane, item => item.props && item.props['data-testid'] === 'companion-choice')
    .map(row => row.props.title)
  assert.deepEqual(names.sort(), ['evening-aura', 'solara'])
  assert.equal(textOf(pane).includes('Not set up'), false, 'the probe not-set-up line is not the chooser')
  const solara = findAll(pane, item => item.props && item.props['data-testid'] === 'companion-choice' && item.props['data-profile'] === 'solara')[0]
  const button = findAll(solara, item => typeof (item.props && item.props.onClick) === 'function')[0]
  button.props.onClick()
  await new Promise(resolve => setTimeout(resolve, 30))
  assert.deepEqual(globalThis.__sbSwitched, [], 'a pick never calls newChat, which would switch the whole app profile')
  assert.ok(globalThis.__sbNav.includes('session:companion-chat'), 'the pick opens her existing chat')
})

test('a fixture library shows Test library', async () => {
  globalThis.__sbLibraryKind = { libraryDir: 'D:/companions/solara', fixture: true }
  try {
    const loaded = await loadPlugin({
      roster: { solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } } },
      profile: 'solara',
      girl: 'solara',
    })
    const pane = loaded.render()
    const label = findTestId(pane, 'test-library')
    assert.ok(label, 'the scene builder pane labels a fixture library')
    assert.equal(textOf(label), 'Test library')
    assert.equal(textOf(pane).includes('other-chat'), false, 'the focused chat is not the shown name')
  } finally {
    globalThis.__sbLibraryKind = null
  }
})
