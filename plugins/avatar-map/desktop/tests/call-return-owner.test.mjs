// Design critic 12/2 (screens 05 and 07): after End call her tab read "Bot Chat" instead of her name, and the
// last call's closing line followed the pane onto another bot's chat. End call now re-opens the chat the call came
// from the way the pick opens it (a Bot Mode open under her owner key) when the window is in Bot Mode, and the
// closing line belongs to the chat it ended on.
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadPlugin } from './load-bundle.mjs'

const settle = () => new Promise(resolve => setTimeout(resolve, 20))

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

function findTestId(node, id) {
  let found = null
  walk(node, item => {
    if (!found && item.props && item.props['data-testid'] === id) found = item
  })
  return found
}

const tile = loaded => loaded.contributions.find(item => item.area === 'panes').render()
const expand = node => (node && typeof node.type === 'function' ? node.type(node.props || {}) : node)
const HER = { solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } }, aura: { companion: { slug: 'aura' }, avatar_map: { library_dir: 'D:/companions/aura' } } }

test('End call in Bot Mode re-opens her chat as a Bot Mode open under her owner key', async () => {
  const loaded = await loadPlugin({ profile: 'solara', focused: 'solara', workspaceMode: 'bots' })
  await loaded.actions.open()
  loaded.actions.end()
  await settle()
  const reopened = globalThis.__avatarOpened.find(entry => entry.id === 's-42')
  assert.ok(reopened, 'End call returns to the chat the call came from')
  assert.equal(reopened.opts.workspaceMode, 'bots', 'the way the roster and the pick open her chat')
  assert.equal(reopened.opts.workspaceOwnerKey, 'bot:solara', 'under her owner key, so the tab keeps her name')
  assert.equal(reopened.opts.profile, 'solara')
  assert.equal(reopened.opts.tabTitle, 'Bot Chat')
})

test('End call outside Bot Mode, or on a Desktop without the workspace atom, keeps the plain open', async () => {
  const loaded = await loadPlugin({ profile: 'solara', focused: 'solara' })
  await loaded.actions.open()
  loaded.actions.end()
  await settle()
  const reopened = globalThis.__avatarOpened.find(entry => entry.id === 's-42')
  assert.ok(reopened, 'End call still returns to the chat the call came from')
  assert.equal(reopened.opts, undefined, 'no Bot Mode options to a host that has no workspace to report')
})

test("the closing line stays on the chat the call ended on and leaves with the pane when it follows another owner", async () => {
  const loaded = await loadPlugin({ roster: HER, profile: 'solara', focused: 'solara' })
  await loaded.actions.open()
  loaded.actions.end()
  await settle()
  assert.ok(findTestId(tile(loaded), 'avatar-ended'), 'the tile says the call ended, on her chat')
  // the host's REST door follows the focused owner too, so the fake's /companions answers for her
  globalThis.__avatarFocused = 'aura'
  globalThis.__avatarProfile = 'aura'
  for (const fn of globalThis.__avatarOwnerListeners) fn({ profile: 'aura', route: 'primary' })
  await settle()
  assert.equal(findTestId(tile(loaded), 'avatar-ended'), null, "another bot's chat does not carry her call's closing line")
})

test('the statusbar shows nothing on a chat that is not a companion\'s', async () => {
  const loaded = await loadPlugin({ roster: { desk: {}, solara: { companion: { slug: 'solara' }, avatar_map: { library_dir: 'D:/companions/solara' } } }, profile: 'desk', focused: 'desk',
    hostRequest: method => method === 'plugins.manage' ? Promise.resolve({ plugins: [] }) : Promise.resolve({}) })
  await settle()
  const pill = loaded.contributions.find(item => item.area === 'statusBar.right')
  assert.equal(expand(pill.render()), null, 'no dangling "Avatar map" label on another bot\'s chat')
})
